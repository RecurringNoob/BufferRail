"""Profile the delay files: schema and nulls per glob, source checks, and shared dates per train pair.

Usage: python scripts/profile_delays.py "data/raw/old/*.parquet" "data/raw/new/*.parquet" [--stations CNB,DDU]
Each glob is profiled on its own (use one per config). --stations also reports how many service dates
connecting trains share there; the engine needs 30 to pair them by date.
"""
import argparse
import duckdb
import numpy as np

from backtest import pairs_at
from ingest import load, prepare

ap = argparse.ArgumentParser()
ap.add_argument("patterns", nargs="+")
ap.add_argument("--stations", help="comma-separated junction codes")
args = ap.parse_args()

con = duckdb.connect()
for pattern in args.patterns:
    kind = "read_parquet" if pattern.endswith(".parquet") else "read_csv_auto"
    con.execute(f"CREATE OR REPLACE VIEW t AS SELECT * FROM {kind}('{pattern}', union_by_name=true)")
    n = con.execute("SELECT count(*) FROM t").fetchone()[0]
    cols = con.execute("DESCRIBE t").fetchall()
    print(f"\n=== {pattern}: {n:,} rows, {len(cols)} columns")
    for name, typ, *_ in cols:
        q = f'"{name}"'
        nulls, distinct = con.execute(f"SELECT avg(({q} IS NULL)::INT), approx_count_distinct({q}) FROM t").fetchone()
        line = f"  {name:32} {typ:14} null={nulls:6.1%} distinct~{distinct:,}"
        if any(k in typ.upper() for k in ("DATE", "TIMESTAMP")):
            lo, hi = con.execute(f"SELECT min({q}), max({q}) FROM t").fetchone(); line += f"  range {lo} -> {hi}"
        print(line)
        if distinct <= 12:
            vals = con.execute(f"SELECT {q}, count(*) c FROM t GROUP BY 1 ORDER BY c DESC").fetchall()
            print("      values:", [(v, f"{c/n:.1%}") for v, c in vals])

    # What ingest.py assumes about status, arrival_reported and run_quality
    have = {c[0] for c in cols}
    if "status" in have:
        reported = "arrival_reported IS NOT NULL" if "arrival_reported" in have else "false"
        print("  status by source test (status, arrival_reported not null, rows, share with arrival delay):")
        for row in con.execute(f"SELECT status, {reported}, count(*), round(avg((arrival_delay_min IS NOT NULL)::INT), 3) "
                               "FROM t GROUP BY 1, 2 ORDER BY 2, 3 DESC").fetchall():
            print("     ", row)
        share = con.execute("SELECT avg((status = 'cancelled')::INT) FROM t").fetchone()[0]
        print(f"  rows with status 'cancelled': {share:.2%}")
    if "run_quality" in have:
        q = con.execute("SELECT quantile_cont(run_quality, [0, 0.01, 0.1, 0.5, 1]), "
                        "avg((run_quality < 0.5)::INT) FROM t").fetchone()
        print(f"  run_quality min/p1/p10/median/max {q[0]}, share of non-null below 0.5: {q[1]}")

if args.stations:
    stations = args.stations.upper().split(",")
    df = prepare(load(args.patterns, stations))
    print("\n=== shared service dates per connecting train pair (10 to 190 min scheduled slack)")
    for station in stations:
        for label, part in (("older", df[df.n == 0]), ("newer", df[df.n == 1])):
            pairs = pairs_at(part, station, 10.0, 10**9, np.random.default_rng(0)) if len(part) else []
            shared = np.array([len(np.intersect1d(a.index, b.index - shift)) for a, b, _, shift in pairs])
            if len(shared):
                print(f"  {station} {label}: {len(shared)} pairs, median {np.median(shared):.0f} dates, "
                      f"{np.mean(shared >= 30):.0%} have at least 30")
            else:
                print(f"  {station} {label}: no pairs")
