"""Do recent delays at the junction predict today's misses? Tested on backtest cases from two or more months.

  python scripts/recent_test.py "data/raw/**/*.parquet" CNB docs/results/cases-2025-11-CNB.csv docs/results/cases-2025-12-CNB.csv

Signal: for each case, how late trains arrived at the junction in the days BEFORE the travel day (all trains,
not only the test connections). Nothing from the travel day or later is used. Each variant is a logistic
correction of the model's uncalibrated risk plus one extra input, scored two ways: leaving one week out, and
fitting on one month and scoring the other. The second is the one to trust. Does not touch January.
"""
import argparse, glob, sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.dataset as ds

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ingest import read_file  # noqa: E402


def daily_levels(patterns, station, min_arrivals=20):
    files = sorted({f for p in patterns for f in glob.glob(p, recursive=True)})
    if not files:
        sys.exit("no input files matched")
    where = ds.field("station_code") == station
    df = pd.concat([read_file(f, where) for f in files], ignore_index=True)
    df = df.drop_duplicates(["train_number", "start_date", "seq"]).dropna(subset=["arrival_delay_min", "scheduled_arrival"])
    df["day"] = df["scheduled_arrival"].dt.normalize().map(pd.Timestamp.toordinal)
    df["late"] = (df["arrival_delay_min"] > 30).astype(float)
    daily = df.groupby("day").agg(late30=("late", "mean"), median=("arrival_delay_min", "median"), n=("late", "size"))
    daily = daily[daily.n >= min_arrivals]  # a day with few arrivals says little
    if daily.empty:
        sys.exit(f"no day has {min_arrivals} arrivals at {station}: check the station code, or lower --min-arrivals")
    return daily.reindex(range(int(daily.index.min()), int(daily.index.max()) + 1))


def past_mean(series, day, k):
    """Mean over the k days before `day`, if at least half of them are on record."""
    window = series.reindex(range(day - k, day))
    return float(window.mean()) if window.notna().sum() >= max(1, k // 2) else np.nan


def logit(p):
    p = np.clip(p, 0.01, 0.99)
    return np.log(p / (1 - p))


def fit(X, t, l2=1e-3):
    w = np.zeros(X.shape[1])
    for _ in range(60):
        p = 1 / (1 + np.exp(-X @ w))
        H = (X * (p * (1 - p))[:, None]).T @ X + l2 * np.eye(len(w))
        w -= np.linalg.solve(H, X.T @ (p - t) + l2 * w)
    return w


def score(X, y, groups):
    out = np.empty(len(y))
    for g in np.unique(groups):
        tr, te = groups != g, groups == g
        out[te] = 1 / (1 + np.exp(-X[te] @ fit(X[tr], y[tr])))
    return out


def run(cases, daily, seed=0):
    days = cases["day"].to_numpy()
    feats = {"late 30+ min, last 3 days": ("late30", 3, 1.0), "late 30+ min, last 7 days": ("late30", 7, 1.0),
             "median delay, last 7 days": ("median", 7, 60.0)}
    cols = {k: np.array([past_mean(daily[c], d, n) for d in days]) / s for k, (c, n, s) in feats.items()}
    ok = ~np.isnan(np.c_[tuple(cols.values())]).any(axis=1)
    c = cases[ok].reset_index(drop=True)
    y, days = c.y.to_numpy(), c.day.to_numpy()
    raw = c["uncalibrated"].to_numpy() if "uncalibrated" in c else c["model"].to_numpy()
    base = np.c_[np.ones(len(c)), logit(raw)]
    variants = {"correction only": base, **{f"+ {k}": np.c_[base, v[ok]] for k, v in cols.items()}}
    month = np.array([date.fromordinal(int(d)).strftime("%Y-%m") for d in days])
    schemes = {"leave one week out": c["cutoff"].to_numpy()}
    if len(np.unique(month)) > 1:
        schemes["fit on one month, score the other"] = month
    ud = np.unique(days)
    draws = np.random.default_rng(seed).integers(0, len(ud), (4000, len(ud)))
    n_day = np.array([(days == d).sum() for d in ud])
    lines = [f"cases {ok.sum()} of {len(cases)} have recent history; months {sorted(set(month))}"]
    s = daily["late30"].dropna()
    prior = np.array([past_mean(daily["late30"], d, 7) for d in s.index])
    good = ~np.isnan(prior)
    lines.append(f"do bad days cluster? correlation of a day's share of 30+ min late arrivals with the previous 7 days': "
                 f"{np.corrcoef(s.to_numpy()[good], prior[good])[0, 1]:.2f} over {good.sum()} days")
    for name, groups in schemes.items():
        preds = {k: score(X, y, groups) for k, X in variants.items()}
        lines += ["", name, f"  {'':40}{'Brier':>8}{'logloss':>9}{'Brier change vs correction only (95% CI)':>44}"]
        for k, p in preds.items():
            q = np.clip(p, 0.001, 0.999)
            line = f"  {k:40}{np.mean((p - y) ** 2):8.4f}{-np.mean(y * np.log(q) + (1 - y) * np.log(1 - q)):9.4f}"
            if k != "correction only":
                e = (p - y) ** 2 - (preds["correction only"] - y) ** 2
                sums = np.array([e[days == d].sum() for d in ud])
                lo, hi = np.percentile(sums[draws].sum(1) / n_day[draws].sum(1), [2.5, 97.5])
                line += f"   {e.mean():+.4f} ({lo:+.4f} to {hi:+.4f})"
            lines.append(line)
    lines += ["", "Worth building only if the interval for the change is below zero in BOTH schemes."]
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("patterns", help="glob of the delay parquet files")
    ap.add_argument("station")
    ap.add_argument("cases", nargs="+", help="cases-*.csv from backtest.py, one per month")
    ap.add_argument("--min-arrivals", type=int, default=20)
    a = ap.parse_args()
    cases = pd.concat([pd.read_csv(f) for f in a.cases], ignore_index=True)
    print(run(cases, daily_levels([a.patterns], a.station.upper(), a.min_arrivals)))