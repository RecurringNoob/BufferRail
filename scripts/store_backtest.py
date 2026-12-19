"""Weekly expanding-window backtest straight from build/store.json.gz (no raw parquet needed).

  python scripts/store_backtest.py STORE --station CNB --month 2026-11 --out cases.csv

Pairs are chosen from trains with history at the station before the month starts. Predictions come from the
Planner, so they equal what the API would say at that cutoff. Outcomes use Planner.outcome (the engine's rule).
Columns: model (as the API shows it), uncalibrated, independent, buffer (advised gap), broke (1 if the
connection still failed with that gap), plus slack, method, y, cutoff.
"""
import argparse, sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services"))
import common.planner as pm  # noqa: E402
from common.planner import RAN, BadRequest, Planner  # noqa: E402
from common.store import LocalStore  # noqa: E402
from engine.risk import assess_connection  # noqa: E402


def candidate_pairs(planner, station, first, m, max_pairs, rng):
    """Same rule as backtest.pairs_at, rebuilt from the store: slack in [m, m+180] on median schedule."""
    sched = {}
    for (pk, sk), h in planner.store.data["delay_stats"].items():
        if sk != f"S#{station}" or not pk.startswith("T#"):
            continue
        idx = [i for i, (d, s) in enumerate(zip(h["d"], h["s"])) if s == RAN and d < first]
        if not idx:
            continue
        ar = [h["ar"][i] for i in idx if h["ar"][i] is not None]
        dp = [h["dp"][i] for i in idx if h["dp"][i] is not None]
        sched[pk[2:]] = (np.median(ar) if ar else None, np.median(dp) if dp else None)
    out = []
    for a, (ra, _) in sched.items():
        for b, (_, db) in sched.items():
            if a == b or ra is None or db is None:
                continue
            slack = (db - ra) % 1440
            if m <= slack <= m + 180:
                out.append((a, b))
    out.sort()
    if len(out) > max_pairs:
        out = [out[i] for i in rng.choice(len(out), max_pairs, replace=False)]
    return out


def run(store_path, station, month, m=10.0, max_pairs=300, limit=0.10):
    planner = Planner(LocalStore(store_path))
    rng = np.random.default_rng(0)
    first = pd.Timestamp(f"{month}-01")
    end = first + pd.offsets.MonthBegin(1)
    last_data = date.fromisoformat(planner.meta()["to"]).toordinal()
    pairs = []
    for a, b in candidate_pairs(planner, station, first.toordinal(), m, max_pairs, rng):
        ta, tb = planner.train(a), planner.train(b)
        if ta and tb:
            pairs.append(({"train": a, "from": ta["stops"][0][0], "to": station},
                          {"train": b, "from": station, "to": tb["stops"][-1][0]}))
    rows = []
    for week in pd.date_range(first, end - pd.Timedelta(days=1), freq="7D"):
        lo = week.toordinal()
        hi = min(lo + 7, end.toordinal(), last_data + 1)
        for spec_a, spec_b in pairs:
            for day in range(lo, hi):
                try:
                    a = planner.leg(spec_a, on=date.fromordinal(day), dated=True)
                    b = planner.leg(spec_b, earliest=a["arr"], dated=True)
                except BadRequest:
                    continue
                slack = b["dep"] - a["arr"]
                if not m <= slack <= m + 180:
                    continue
                conn, _ = planner.connection(a, b, True, day, lo)
                if not len(conn.a.arr) or not len(conn.b.dep):
                    continue
                y = planner.outcome(a, b, m)["missed"]
                if y is None:
                    continue
                raw = assess_connection(conn, m, limit, n_boot=1)
                ind = assess_connection(conn, m, limit, min_pairs=10**9, n_boot=1)
                shown = assess_connection(conn, m, limit, n_boot=1, calibration=pm.CALIBRATION,
                                          buffer_limit=limit * pm.buffer_factor(date.fromordinal(day)))  # what the API shows and advises
                rows.append(dict(day=day, train_a=a["train"], train_b=b["train"], slack=slack,
                                 hour=a["arr"] % 1440 // 60, method=raw.method, n_paired=raw.n_paired,
                                 y=float(y), uncalibrated=raw.p_miss, independent=ind.p_miss,
                                 p_cancel=conn.p_cancel, cutoff=lo,
                                 model=shown.p_miss, buffer=np.nan if shown.buffer_min is None else shown.buffer_min,
                                 broke=np.nan if shown.buffer_min is None else float(
                                     planner.outcome(a, dict(b, dep=a["arr"] + shown.buffer_min), m)["missed"] or 0)))
    return pd.DataFrame(rows)


def brier(p, y):
    return float(np.mean((np.asarray(p) - np.asarray(y)) ** 2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("store")
    ap.add_argument("--station", default="CNB")
    ap.add_argument("--month", required=True)
    ap.add_argument("--max-pairs", type=int, default=300)
    ap.add_argument("--out")
    a = ap.parse_args()
    res = run(a.store, a.station, a.month, max_pairs=a.max_pairs)
    if a.out:
        res.to_csv(a.out, index=False)
    print(f"{a.month}: cases {len(res)}, base miss {res.y.mean():.3f}, independent share {(res.method == 'independent').mean():.2f}")
    for k in ("model", "uncalibrated", "independent"):
        print(f"  {k:13} Brier {brier(res[k], res.y):.4f}")
    print(f"  buffer check: advised gap failed on {res.broke.mean():.1%} of cases (target 10% or less), "
          f"median gap {res.buffer.median():.0f} min")
