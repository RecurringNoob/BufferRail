"""Delay parquet files -> serving items. The timetable is derived from the delay data itself.

  python scripts/ingest.py "data/raw/**/*.parquet" --stations CNB,DDU            # -> build/store.json.gz
  python scripts/ingest.py "data/raw/**/*.parquet" --stations CNB --dynamo       # also load the deployed tables
"""
import argparse, glob, json, sys, time
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.dataset as ds

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services"))
from common.store import DynamoStore, LocalStore  # noqa: E402

COLS = ["train_number", "train_name", "category", "start_date", "status", "seq", "station_code",
        "scheduled_arrival", "scheduled_departure", "arrival_reported", "arrival_delay_min",
        "departure_delay_min", "run_quality"]
TIMES = ["scheduled_arrival", "scheduled_departure"]
NUMBERS = ["seq", "arrival_delay_min", "departure_delay_min", "run_quality"]
OPTIONAL = {"arrival_reported", "run_quality"}  # only the newer source has to carry these
MIN_QUALITY = 0.5


def read_file(path, where=None):
    """One file as a frame with every column in COLS and the same types, whatever the file declares."""
    data = ds.dataset(path, format="parquet")
    missing = set(COLS) - set(data.schema.names)
    if missing - OPTIONAL:
        sys.exit(f"{path}: missing columns {sorted(missing - OPTIONAL)}")
    df = data.to_table(columns=[c for c in COLS if c not in missing], filter=where).to_pandas()
    df = df.reindex(columns=COLS)
    df["train_number"] = df["train_number"].astype(str)
    df["start_date"] = pd.to_datetime(df["start_date"])
    for c in TIMES:
        df[c] = pd.to_datetime(df[c])
        if df[c].dt.tz is not None:
            df[c] = df[c].dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    for c in NUMBERS:
        df[c] = pd.to_numeric(df[c]).astype("float64")
    # Decide the source per file: some newer rows have no arrival_reported value.
    df["newer"] = bool(df["arrival_reported"].notna().any())
    return df


def load(patterns, stations=None):
    files = sorted({f for p in patterns for f in glob.glob(p, recursive=True)})
    if not files:
        sys.exit("no input files matched")
    where = None
    if stations:  # every stop of every train that calls at one of these stations
        trains = set()
        for f in files:
            hit = ds.dataset(f, format="parquet").to_table(
                columns=["train_number"], filter=ds.field("station_code").isin(stations))
            trains.update(str(t) for t in hit["train_number"].to_pylist())
        where = ds.field("train_number").cast(pa.string()).isin(pa.array(sorted(trains), pa.string()))
    # Read file by file: a single dataset takes its schema from the first file only.
    df = pd.concat([read_file(f, where) for f in files], ignore_index=True)
    return df.drop_duplicates(["train_number", "start_date", "seq"], keep="last")


def prepare(df):
    for col, t in (("arr_off", TIMES[0]), ("dep_off", TIMES[1])):
        df[col] = ((df[t] - df["start_date"]).dt.total_seconds() // 60).astype("Int64")
    a, p = df["arrival_delay_min"].astype("Int64"), df["departure_delay_min"].astype("Int64")
    newer = df["newer"]
    # The older source has no departure delay at intermediate stops: use the arrival delay there.
    p = p.where(p.notna() | newer, a)
    ran = (a.notna() | p.notna()) & ~(newer & (df["run_quality"] < MIN_QUALITY))
    failed = ~(a.notna() | df["departure_delay_min"].notna()) & df["status"].isin(
        ["cancelled", "partially cancelled", "partially_cancelled", "diverted"])
    df["a"], df["p"], df["n"] = a, p, newer.astype(int)
    df["s"] = 2  # missing: unknown, never counted as on time
    df.loc[ran, "s"] = 0
    df.loc[failed, "s"] = 1
    df["day"] = df["start_date"].map(pd.Timestamp.toordinal)
    return df.sort_values(["train_number", "start_date", "seq"])


def ints(s):
    return [None if pd.isna(x) else int(x) for x in s]


SOURCE_NAMES = {0: "pjay-in/indian-railways-delays (older config)", 1: "pjay-in/indian-railways-delays (newer config)"}


def sources(df, synthetic=False):
    """Which datasets the rows came from, for the answer to name."""
    if synthetic:
        return ["synthetic sample data"]
    kinds = sorted(int(k) for k in df["n"].dropna().unique()) if "n" in df else []
    return [SOURCE_NAMES[k] for k in kinds if k in SOURCE_NAMES]


def build(df, names=None, synthetic=False):
    store = LocalStore()
    for number, g in df.groupby("train_number", sort=False):
        last = g[g["start_date"] == g["start_date"].max()]
        recent = g[g["start_date"] >= g["start_date"].max() - pd.Timedelta(days=60)]
        stops = [[c, a, d] for c, a, d in zip(last["station_code"], ints(last["arr_off"]), ints(last["dep_off"]))]
        store.put("timetable", f"T#{number}", "META", {
            "name": str(last["train_name"].iloc[0]), "category": str(last["category"].iloc[0] or ""),
            "days": sorted({int(x) for x in recent["start_date"].dt.weekday}), "stops": stops})
        for code, _, dep in stops:
            if dep is not None:
                store.put("departures", f"ST#{code}", f"DEP#{dep % 1440 // 60:02d}{dep % 60:02d}#{number}", {})
        for station, h in g.drop_duplicates(["day", "station_code"]).groupby("station_code", sort=False):
            store.put("delay_stats", f"T#{number}", f"S#{station}", {
                "d": ints(h["day"]), "a": ints(h["a"]), "p": ints(h["p"]), "s": ints(h["s"]), "n": ints(h["n"]),
                "ar": ints(h["arr_off"]), "dp": ints(h["dep_off"])})  # scheduled offsets on that date
    codes = sorted(df["station_code"].dropna().unique())
    store.put("timetable", "STATIONS", "ALL", [[c, (names or {}).get(c, c)] for c in codes])
    store.put("timetable", "META", "META", {
        "data_version": time.strftime("%Y%m%dT%H%M%S"), "synthetic": synthetic,
        "from": str(df["start_date"].min().date()), "to": str(df["start_date"].max().date()),
        "sources": sources(df, synthetic)})
    return store


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("patterns", nargs="+")
    ap.add_argument("--stations", help="comma-separated junction codes; keeps trains calling there")
    ap.add_argument("--names", help="stations.json (GeoJSON) from the timetable repo")
    ap.add_argument("--out", default="build/store.json.gz")
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--dynamo", action="store_true", help="table names from stack outputs")
    ap.add_argument("--stack", default="FogModeStack")
    args = ap.parse_args()
    names = None
    if args.names:
        feats = json.load(open(args.names))["features"]
        names = {f["properties"].get("code"): f["properties"].get("name") for f in feats}
    df = prepare(load(args.patterns, args.stations.upper().split(",") if args.stations else None))
    store = build(df, names, args.synthetic)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    store.save(args.out)
    print({t: len(v) for t, v in store.data.items()}, "->", args.out)
    if args.dynamo:
        import boto3
        out = boto3.client("cloudformation").describe_stacks(StackName=args.stack)["Stacks"][0]["Outputs"]
        o = {x["OutputKey"]: x["OutputValue"] for x in out}
        DynamoStore({"delay_stats": o["DelayStatsTable"], "timetable": o["TimetableTable"],
                     "departures": o["DeparturesTable"]}).put_all(store)
        print("loaded DynamoDB; rows not in this load were deleted")
