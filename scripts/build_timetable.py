"""Normalise the open timetable (backend/data/raildrishti/schedules.json) into halts-only tables.

Usage: python scripts/build_timetable.py PATH/TO/schedules.json [OUT_DIR]

Findings this script encodes (see docs/data-findings.md):
 - the file lists every station a train passes, not just halts; pass-through rows have arrival == departure
 - there is no stop-sequence column; `id` is ascending along each route
 - `day` is missing on ~5% of rows, so day offsets are inferred from clock wrap-around and checked against `day`
 - first stop has no arrival, last stop has no departure (kept as halts)
"""
import json, sys
from pathlib import Path
import pandas as pd

src = Path(sys.argv[1]); out = Path(sys.argv[2] if len(sys.argv) > 2 else "build/data"); out.mkdir(parents=True, exist_ok=True)
df = pd.DataFrame(json.load(open(src)))
n0 = len(df)
df = df.drop_duplicates(subset=["train_number", "station_code", "arrival", "departure", "day"]).copy()
print(f"rows {n0} -> {len(df)} after exact-duplicate removal")

def to_min(s):
    t = pd.to_datetime(s.where(s != "None"), format="%H:%M:%S", errors="coerce")
    return t.dt.hour * 60 + t.dt.minute

df["arr_min"], df["dep_min"] = to_min(df["arrival"]), to_min(df["departure"])
df = df.sort_values(["train_number", "id"])
df["seq"] = df.groupby("train_number").cumcount()
df["t"] = df["arr_min"].fillna(df["dep_min"])

# absolute minutes from the train's first event: +1 day whenever the clock goes backwards along arr/dep events
ev = pd.concat([df[["train_number", "id", "arr_min"]].rename(columns={"arr_min": "m"}).assign(k=0),
                df[["train_number", "id", "dep_min"]].rename(columns={"dep_min": "m"}).assign(k=1)]).dropna(subset=["m"])
ev = ev.sort_values(["train_number", "id", "k"])
ev["off"] = (ev["m"] < ev.groupby("train_number")["m"].shift()).astype(int).groupby(ev["train_number"]).cumsum()
ev["abs"] = ev["off"] * 1440 + ev["m"]
df["arr_abs"] = df["id"].map(ev[ev.k == 0].set_index("id")["abs"])
df["dep_abs"] = df["id"].map(ev[ev.k == 1].set_index("id")["abs"])
df["day_off"] = (df["arr_abs"].fillna(df["dep_abs"]) // 1440).astype("Int64")
print(f"rows with no arrival and no departure time: {(df.arr_abs.isna() & df.dep_abs.isna()).sum()}")

given = pd.to_numeric(df["day"], errors="coerce")
base = given.groupby(df["train_number"]).transform("min")
cmp = (given - base).notna() & df["day_off"].notna()
agree = ((given - base)[cmp] == df.loc[cmp, "day_off"].astype(int)).mean()
print(f"inferred day offset agrees with provided `day` on {agree:.1%} of {cmp.sum()} rows with a provided day")

first = df["seq"] == 0
last = df["seq"] == df.groupby("train_number")["seq"].transform("max")
dwell = (df["dep_abs"] - df["arr_abs"])
df["dwell"] = dwell
df["is_halt"] = first | last | (dwell > 0)
print(f"halts: {df.is_halt.sum()} of {len(df)} rows ({df.is_halt.mean():.1%}); trains: {df.train_number.nunique()}")

checks = {
    "arr_abs/dep_abs non-decreasing along route": (df.groupby("train_number")["dep_abs"].apply(lambda s: s.dropna().is_monotonic_increasing | (s.dropna().diff().dropna() >= -1).all())).mean(),
    "halts per train >= 2": (df[df.is_halt].groupby("train_number").size() >= 2).mean(),
    "station_code present": df.station_code.notna().mean(),
}
for k, v in checks.items(): print(f"check  {k}: {v:.1%}")
bad = df[df.groupby("train_number")["dep_abs"].transform(lambda s: (s.dropna().diff().dropna() < -1).any())].train_number.nunique()
print(f"trains whose clock goes backwards after wrap handling: {bad} (inspect these before trusting them)")

cols = ["train_number", "train_name", "seq", "station_code", "arr_abs", "dep_abs", "dwell", "is_halt", "id"]
df[cols].to_csv(out / "timetable_all.csv.gz", index=False)
df.loc[df.is_halt, cols].to_csv(out / "timetable_halts.csv.gz", index=False)
print("wrote", out)
