"""Weekly expanding-window backtest on connections at shared stations.

  python scripts/backtest.py "data/raw/**/*.parquet" --stations CNB,DDU --month 2025-12   # tune here
  python scripts/backtest.py ... --month 2026-01                                          # report only
"""
import argparse, sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine.risk import Connection, Series, assess_connection  # noqa: E402
from ingest import load, prepare  # noqa: E402


def pairs_at(df, station, m, max_pairs, rng):
    """Scheduled connections with slack in [m, m+180] minutes, same service-day alignment."""
    at = df[(df.station_code == station) & (df.s == 0)]
    sched = at.groupby("train_number")[["arr_off", "dep_off"]].median()
    out = []
    for a, ra in sched.dropna(subset=["arr_off"]).iterrows():
        for b, rb in sched.dropna(subset=["dep_off"]).iterrows():
            slack = (rb.dep_off - ra.arr_off) % 1440
            if a != b and m <= slack <= m + 180:
                shift = int((ra.arr_off + slack - rb.dep_off) // 1440)  # B's start date minus A's
                out.append((a, b, float(slack), shift))
    if len(out) > max_pairs:
        out = [out[i] for i in rng.choice(len(out), max_pairs, replace=False)]
    hist = {n: g.drop_duplicates("day").set_index("day") for n, g in at.groupby("train_number")}
    return [(hist[a], hist[b], slack, shift) for a, b, slack, shift in out]


def series(h, field, shift=0):
    h = h.dropna(subset=[field])
    v = h[field].to_numpy(float)
    return Series(h.index.to_numpy() - shift, v, v)


def run(df, stations, month, m=10.0, max_pairs=300):
    rng, rows = np.random.default_rng(0), []
    first = pd.Timestamp(f"{month}-01")
    pairs = [p for s in stations for p in pairs_at(df, s, m, max_pairs, rng)]
    for week in pd.date_range(first, first + pd.offsets.MonthEnd(0), freq="7D"):
        lo, hi = week.toordinal(), min(week + pd.Timedelta(days=7), first + pd.offsets.MonthBegin(1)).toordinal()
        fit = []
        for ha, hb, slack, shift in pairs:
            a, b = series(ha[ha.index < lo], "a"), series(hb[hb.index < lo], "p", shift)
            if len(a.arr) and len(b.arr):
                fit.append((ha, hb, slack, shift, a, b))
        # baseline 1: training miss rate by 15-minute slack bin
        bins = {}
        for *_, slack, shift, a, b in fit:
            _, i, j = np.intersect1d(a.dates, b.dates, return_indices=True)
            bins.setdefault(int(slack // 15), []).extend(a.arr[i] - np.maximum(b.dep[j], 0) > slack - m)
        for ha, hb, slack, shift, a, b in fit:
            conn = Connection(a, b, slack)
            r = assess_connection(conn, m, n_boot=200)
            ind = assess_connection(conn, m, min_pairs=10**9, n_boot=1)
            mean = float(a.arr.mean() - max(b.dep.mean(), 0) > slack - m)
            binned = np.mean(bins[int(slack // 15)]) if bins.get(int(slack // 15)) else np.nan
            test_a, test_b = series(ha, "a"), series(hb, "p", shift)
            days, i, j = np.intersect1d(test_a.dates, test_b.dates, return_indices=True)
            for d, x, y in zip(days, test_a.arr[i], test_b.dep[j]):
                if lo <= d < hi:
                    margin = x - max(y, 0)
                    rows.append(dict(day=d, y=float(margin > slack - m), model=r.p_miss, independent=ind.p_miss,
                                     slack_bin=binned, train_mean=np.clip(mean, 0.01, 0.99),
                                     broke=np.nan if r.buffer_min is None else float(margin > r.buffer_min - m)))
    return pd.DataFrame(rows)


def report(res):
    if res.empty:
        return "no held-out connections: check stations, month and history before it"
    res = res.dropna(subset=["slack_bin"])
    y = res.y.to_numpy()
    base = y.mean()
    lines = [f"held-out connections {len(res)}, days {res.day.nunique()}, base miss rate {base:.3f}",
             f"{'':14}{'Brier':>8}{'skill':>8}{'logloss':>9}{'ECE':>7}"]
    for k in ("model", "independent", "slack_bin", "train_mean"):
        p = res[k].to_numpy()
        q = np.clip(p, 0.001, 0.999)
        brier = np.mean((p - y) ** 2)
        which = np.minimum((p * 10).astype(int), 9)
        ece = sum(abs(p[which == b].mean() - y[which == b].mean()) * np.mean(which == b) for b in np.unique(which))
        ll = -np.mean(y * np.log(q) + (1 - y) * np.log(1 - q))
        skill = 1 - brier / (base * (1 - base)) if 0 < base < 1 else float("nan")
        lines.append(f"{k:14}{brier:8.4f}{skill:8.3f}{ll:9.4f}{ece:7.3f}")
    daily = res.assign(e=(res.model - res.y) ** 2).groupby("day").e.agg(["sum", "count"]).to_numpy()
    idx = np.random.default_rng(0).integers(0, len(daily), (2000, len(daily)))
    boot = daily[idx, 0].sum(1) / daily[idx, 1].sum(1)
    lines.append("model Brier 95%% CI by date: %.4f to %.4f" % tuple(np.percentile(boot, [2.5, 97.5])))
    flag = res.model > 0.10
    lines.append(f"at 10% threshold: precision {y[flag].mean() if flag.any() else float('nan'):.3f}, "
                 f"recall {flag[y == 1].mean() if y.any() else float('nan'):.3f}")
    lines.append(f"buffer check: broken on {res.broke.mean():.1%} of held-out cases (target 10% or less)")
    lines.append("reliability (predicted, observed, n):")
    which = np.minimum((res.model * 10).astype(int), 9)
    for b, g in res.groupby(which):
        lines.append(f"  {g.model.mean():.2f}  {g.y.mean():.2f}  {len(g)}")
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("patterns", nargs="+")
    ap.add_argument("--stations", required=True)
    ap.add_argument("--month", required=True)
    args = ap.parse_args()
    stations = args.stations.upper().split(",")
    print(report(run(prepare(load(args.patterns, stations)), stations, args.month)))
