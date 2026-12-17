"""Reproduce the findings in 2026-12-17.md on synthetic data. Run from the repo root:

    python -W ignore docs/logs/2026-12-17-repro.py
"""
import sys
import tempfile
from pathlib import Path

sys.path[:0] = ["services", "scripts"]
import pandas as pd

import ingest
import make_sample_data
from common.planner import Planner

LEGS = [{"train": "90001", "from": "AAA", "to": "BBB"}, {"train": "90002", "from": "BBB", "to": "DDD"}]


def build(**frames):
    d = Path(tempfile.mkdtemp())
    for name, frame in frames.items():
        frame.to_parquet(d / f"{name}.parquet")
    return ingest.build(ingest.prepare(ingest.load([str(d / "*.parquet")])), synthetic=True)


def later_departure(frame, train):
    out = frame.copy()
    hit = (out.train_number == train) & (out.station_code == "BBB")
    out.loc[hit, "scheduled_departure"] += pd.Timedelta(minutes=45)
    return out


src = Path(tempfile.mkdtemp())
make_sample_data.write(src)
old, new = pd.read_parquet(src / "old.parquet"), pd.read_parquet(src / "new.parquet")

# F1: the newer run moves 90002 by 45 minutes; a January replay should still see 60
store = build(a_new=later_departure(new, "90002"), b_old=old)
slack = Planner(store).replay({"date": "2026-01-20", "legs": LEGS})["known_then"]["connections"][0]["slack_min"]
print(f"F1 replay slack: {slack:.0f} min (January schedule: 60)")

# F2: put_item overwrites by key, so a changed departure time leaves the old row behind
store, reload = build(a_new=new, b_old=old), build(a_new=later_departure(new, "90003"), b_old=old)
for table in store.data:
    store.data[table].update(reload.data[table])
alts = Planner(store).assess({"date": "2026-12-22", "legs": LEGS})[0]["alternatives"]
print("F2 alternatives after reload:", [a["train"] for a in alts])

# F3: the first file read sets the schema
try:
    build(a_old=old.drop(columns=["arrival_reported", "run_quality"]), b_new=new)
    print("F3 loaded")
except Exception as e:
    print("F3", type(e).__name__, str(e).split(" in ")[0])
try:
    build(a_old=old, b_new=new)  # same columns, but all-null in the old file
    print("F3b loaded")
except Exception as e:
    print("F3b", type(e).__name__, str(e).splitlines()[0])

# F4: onward train that runs only on Sundays, trip starting on a Monday
both = pd.concat([old, new])
weekly = both[(both.train_number != "90002") | (pd.to_datetime(both.start_date).dt.dayofweek == 6)]
try:
    Planner(build(w=weekly)).assess({"date": "2026-12-21", "legs": LEGS})
    print("F4 accepted")
except Exception as e:
    print("F4", type(e).__name__, e)
