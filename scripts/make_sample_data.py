"""SYNTHETIC delay files in the real schema, for development and tests only. Never demo these as real."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

TRAINS = {"90001": [("AAA", None, 360), ("BBB", 720, 730), ("CCC", 900, None)],
          "90002": [("BBB", None, 780), ("DDD", 1200, None)],
          "90003": [("BBB", None, 900), ("DDD", 1260, None)]}


def frame(days, newer, seed):
    rng, rows = np.random.default_rng(seed), []
    for day in days:
        fog = rng.random() < (0.35 if day.month in (12, 1) else 0.05)  # shared disruption
        for number, stops in TRAINS.items():
            cancelled = newer and rng.random() < (0.12 if fog else 0.02)
            delay = rng.gamma(2, 8) + (rng.gamma(3, 25) if fog else 0)
            for seq, (code, arr, dep) in enumerate(stops, 1):
                at = lambda m: None if m is None else day + pd.Timedelta(minutes=m)
                d = None if cancelled else int(delay + rng.normal(0, 4))
                rows.append(dict(
                    train_number=number, train_name=f"SAMPLE {number}", category="MEX", start_date=day.date(),
                    status="cancelled" if cancelled else "completed", seq=seq, station_code=code,
                    scheduled_arrival=at(arr), scheduled_departure=at(dep),
                    arrival_reported=True if newer else None,
                    arrival_delay_min=None if arr is None else d,
                    departure_delay_min=None if dep is None or (not newer and arr is not None) else d,
                    run_quality=1.0 if newer else None))
    df = pd.DataFrame(rows)
    for c in ("arrival_delay_min", "departure_delay_min"):
        df[c] = df[c].astype("Int32")
    return df


def write(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    frame(pd.date_range("2025-12-01", "2026-01-31"), False, 1).to_parquet(out / "old.parquet")
    frame(pd.date_range("2026-10-10", "2026-12-15"), True, 2).to_parquet(out / "new.parquet")


if __name__ == "__main__":
    write(sys.argv[1] if len(sys.argv) > 1 else "build/sample")
