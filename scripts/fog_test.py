"""Does fog help? Add fog hours to the December backtest cases and score by leaving one week out.

  python scripts/fog_test.py docs/results/cases-2025-12-CNB.csv data/weather/CNB.csv [--window 6]

Fog hour: visibility under 1,000 m if the weather file has visibility, else relative humidity of 95% or more with
dew point within 1.5 C of the temperature and wind of 10 km/h or less. Features per case, from the arrival date:
fog hours in the window ending at the arrival hour, and fog hours that whole calendar day.
Uses actual (reanalysis) weather, a proxy for the forecast the app would have at serving time.
Tune on December only. The January file is for one final run, not for this test.
"""
import argparse
from datetime import date

import numpy as np
import pandas as pd


def fog_flags(w):
    if "visibility" in w and w["visibility"].notna().mean() > 0.5:
        return (w["visibility"] < 1000).astype(float).where(w["visibility"].notna())
    near = (w["relative_humidity_2m"] >= 95) & ((w["temperature_2m"] - w["dew_point_2m"]) <= 1.5) \
        & (w["wind_speed_10m"] <= 10)
    return near.astype(float).where(w[["relative_humidity_2m", "temperature_2m", "dew_point_2m"]].notna().all(axis=1))


def features(cases, weather, window):
    w = weather.assign(time=pd.to_datetime(weather["time"]))
    w["fog"] = fog_flags(w)
    w["day"] = w.time.dt.date.map(lambda d: d.toordinal())
    w["hour"] = w.time.dt.hour
    by_day = {d: g.set_index("hour")["fog"] for d, g in w.groupby("day")}
    win, tot = [], []
    for day, hour in zip(cases.day, cases.hour):
        g = by_day.get(day)
        if g is None:
            win.append(np.nan); tot.append(np.nan); continue
        lo = max(0, hour - window + 1)
        win.append(g.reindex(range(lo, hour + 1)).mean())   # share of the window's hours in fog
        tot.append(g.mean())
    return np.array(win), np.array(tot)


def logit(p):
    p = np.clip(p, 0.01, 0.99)
    return np.log(p / (1 - p))


def fit(X, t, l2=1e-3):
    w = np.zeros(X.shape[1])
    for _ in range(50):
        p = 1 / (1 + np.exp(-X @ w))
        H = (X * (p * (1 - p))[:, None]).T @ X + l2 * np.eye(len(w))
        w -= np.linalg.solve(H, X.T @ (p - t) + l2 * w)
    return w


def score(X, y, weeks):
    out = np.empty(len(y))
    for wk in np.unique(weeks):
        tr, te = weeks != wk, weeks == wk
        out[te] = 1 / (1 + np.exp(-X[te] @ fit(X[tr], y[tr])))
    return out


def run(cases, weather, window=6, seed=0):
    win, tot = features(cases, weather, window)
    ok = ~(np.isnan(win) | np.isnan(tot))
    c = cases[ok].reset_index(drop=True)
    y, days, weeks = c.y.to_numpy(), c.day.to_numpy(), c.cutoff.to_numpy()
    base = np.c_[np.ones(len(c)), logit(c.model.to_numpy())]
    variants = {"correction only": base, "+ fog in window": np.c_[base, win[ok]], "+ fog that day": np.c_[base, tot[ok]],
                "+ both": np.c_[base, win[ok], tot[ok]]}
    preds = {k: score(X, y, weeks) for k, X in variants.items()}
    ud = np.unique(days)
    draws = np.random.default_rng(seed).integers(0, len(ud), (4000, len(ud)))
    n_day = np.array([(days == d).sum() for d in ud])

    def diff(p, q):
        e = (p - y) ** 2 - (q - y) ** 2
        s = np.array([e[days == d].sum() for d in ud])
        return e.mean(), *np.percentile(s[draws].sum(1) / n_day[draws].sum(1), [2.5, 97.5])

    lines = [f"cases with weather {ok.sum()} of {len(cases)}; fog hours in window: mean share {win[ok].mean():.3f}, "
             f"cases with any fog in window {np.mean(win[ok] > 0):.1%}",
             f"fog in window: observed miss rate {y[win[ok] > 0].mean():.3f} with fog, {y[win[ok] == 0].mean():.3f} without",
             f"{'':20}{'Brier':>8}{'logloss':>9}{'Brier change vs correction only (95% CI)':>46}"]
    for k, p in preds.items():
        q = np.clip(p, 0.001, 0.999)
        d = diff(p, preds["correction only"])
        lines.append(f"{k:20}{np.mean((p - y) ** 2):8.4f}{-np.mean(y * np.log(q) + (1 - y) * np.log(1 - q)):9.4f}"
                     + ("" if k == "correction only" else f"   {d[0]:+.4f} ({d[1]:+.4f} to {d[2]:+.4f})"))
    lines.append("Keep fog only if the interval for the change is below zero. Otherwise it is noise at this sample size.")
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cases")
    ap.add_argument("weather")
    ap.add_argument("--window", type=int, default=6)
    a = ap.parse_args()
    print(run(pd.read_csv(a.cases), pd.read_csv(a.weather), a.window))