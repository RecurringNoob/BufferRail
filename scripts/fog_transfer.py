"""Does fog transfer? Fit on one set of backtest cases, score on another winter's.

  python scripts/fog_transfer.py --train docs/results/cases-2025-11-CNB.csv docs/results/cases-2025-12-CNB.csv \
      --train-weather data/weather/CNB.csv --test docs/results/cases-2026-11-CNB.csv --test-weather data/weather2026/CNB.csv

Same fog definition and features as fog_test.py. Each variant is fitted on the train cases only (logistic on the
model's log-odds plus fog) and scored on the test cases, so nothing is tuned on the test winter. The interval is
a bootstrap over test dates; keep fog only if it is entirely below zero.
"""
import argparse, sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fog_test import features, fit, logit  # noqa: E402


def prep(paths, weather, window):
    cases = pd.concat([pd.read_csv(p) for p in paths], ignore_index=True)
    win, tot = features(cases, pd.read_csv(weather), window)
    ok = ~(np.isnan(win) | np.isnan(tot))
    return cases[ok].reset_index(drop=True), win[ok], tot[ok], int(ok.sum()), len(cases)


def design(c, win, tot, which):
    cols = [np.ones(len(c)), logit(c.model.to_numpy())]
    if "w" in which:
        cols.append(win)
    if "d" in which:
        cols.append(tot)
    return np.c_[tuple(cols)]


def run(train, train_weather, test, test_weather, window=6):
    a, wa, ta, na, ta_all = prep(train, train_weather, window)
    b, wb, tb, nb, tb_all = prep([test], test_weather, window)
    ya, yb, days = a.y.to_numpy(), b.y.to_numpy(), b.day.to_numpy()
    preds = {"as served": b.model.to_numpy()}
    for name, which in (("correction refit", ""), ("+ fog in window", "w"), ("+ fog that day", "d"), ("+ both", "wd")):
        w = fit(design(a, wa, ta, which), ya)
        preds[name] = 1 / (1 + np.exp(-design(b, wb, tb, which) @ w))
    ud = np.unique(days)
    draws = np.random.default_rng(0).integers(0, len(ud), (4000, len(ud)))
    n_day = np.array([(days == d).sum() for d in ud])

    def diff(p, q):
        e = (p - yb) ** 2 - (q - yb) ** 2
        s = np.array([e[days == d].sum() for d in ud])
        return e.mean(), *np.percentile(s[draws].sum(1) / n_day[draws].sum(1), [2.5, 97.5])

    lines = [f"train cases with weather {na} of {ta_all}; test {nb} of {tb_all}",
             f"fog in window, share of cases with any: train {np.mean(wa > 0):.1%}, test {np.mean(wb > 0):.1%}",
             f"test observed miss rate: {yb[wb > 0].mean() if (wb > 0).any() else float('nan'):.3f} with fog, "
             f"{yb[wb == 0].mean():.3f} without",
             f"{'':18}{'Brier':>8}{'change vs correction refit (95% CI)':>44}"]
    for k, p in preds.items():
        d = diff(p, preds["correction refit"])
        lines.append(f"{k:18}{np.mean((p - yb) ** 2):8.4f}" + ("" if k in ("as served", "correction refit")
                     else f"   {d[0]:+.4f} ({d[1]:+.4f} to {d[2]:+.4f})"))
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", nargs="+", required=True)
    ap.add_argument("--train-weather", required=True)
    ap.add_argument("--test", required=True)
    ap.add_argument("--test-weather", required=True)
    ap.add_argument("--window", type=int, default=6)
    a = ap.parse_args()
    print(run(a.train, a.train_weather, a.test, a.test_weather, a.window))