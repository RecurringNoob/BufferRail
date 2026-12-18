"""Feature analysis on the raw delay files: what could separate trains that will be late from those that will not.

  python scripts/eda_features.py "data/raw/**/*.parquet" CNB [--out docs/results]

Looks only at arrival delay at one station, for runs that served it (status 0 after ingest.prepare). Sections:
  A  delay by train category, arrival hour, weekday, month
  B  is a train's own history stable? (first half against second half, per winter and across winters)
  C  does a train's delay on its previous run predict today's, after removing the train's average?
  D  how much is a shared day effect (junction-wide bad days)?
  E  how much does the delay a train already has 1, 3 and 6 stops before the station tell about its delay at it?
     (A traveller on the train could supply this number; no live feed is needed.)
Prints a text report and writes it to <out>/eda-<station>.txt. Reads only; changes nothing.
"""
import argparse, sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services"))
from ingest import load, prepare  # noqa: E402

LATE, VERY = 30, 60


def summ(g):
    d = g["a"].astype(float)
    return pd.Series(dict(n=len(d), mean=d.mean(), p50=d.median(), p95=d.quantile(0.95),
                          late30=(d >= LATE).mean(), late60=(d >= VERY).mean()))


def table(df, key, min_n=200, top=12):
    t = df.groupby(key, observed=True).apply(summ, include_groups=False)
    t = t[t.n >= min_n].sort_values("n", ascending=False).head(top)
    return t.round(3).to_string()


def half_corr(df, period, min_runs=15):
    """Correlation of per-train late30 share and mean delay between two periods (train must have min_runs in both)."""
    out = []
    for stat in ("late30", "mean", "p90"):
        g = df.assign(period=period).groupby(["train_number", "period"]).a
        f = {"late30": lambda s: (s >= LATE).mean(), "mean": "mean", "p90": lambda s: s.quantile(0.9)}[stat]
        t = pd.concat([g.agg(f).unstack(), g.size().unstack().add_prefix("n")], axis=1).dropna()
        cols = [c for c in t.columns if not str(c).startswith("n")]
        ncol = [c for c in t.columns if str(c).startswith("n")]
        t = t[(t[ncol] >= min_runs).all(axis=1)]
        if len(t) >= 8:
            out.append(f"  {stat:7} {len(t):4} trains  corr {np.corrcoef(t[cols[0]], t[cols[1]])[0, 1]:.2f}"
                       f"  (rank {t[cols[0]].rank().corr(t[cols[1]].rank()):.2f})")
    return "\n".join(out) if out else "  not enough trains with enough runs in both periods"


def run(df, station):
    at = df[(df.station_code == station) & (df.s == 0) & df.a.notna()].copy()
    at["a"] = at.a.astype(float)
    at["month"] = at.start_date.dt.to_period("M").astype(str)
    at["dow"] = at.start_date.dt.dayofweek
    at["hour"] = (at.arr_off.astype(float) % 1440 // 60).astype("Int64")
    at["hb"] = pd.cut(at.hour.astype(float), [-1, 5, 11, 17, 23], labels=["00-06", "06-12", "12-18", "18-24"])
    at["family"] = at.train_number.str[0]
    at["category"] = at.category.fillna("").replace("", "(empty)")
    L = [f"station {station}: {len(at)} runs with an arrival delay, {at.train_number.nunique()} trains, "
         f"{at.start_date.min().date()} to {at.start_date.max().date()}",
         f"overall: late30 {np.mean(at.a >= LATE):.3f}, late60 {np.mean(at.a >= VERY):.3f}, "
         f"mean {at.a.mean():.1f} min, p95 {at.a.quantile(.95):.0f} min", ""]
    for title, key in (("A1 by category", "category"), ("A2 by train number family (first digit)", "family"),
                       ("A3 by scheduled arrival hour", "hb"), ("A4 by weekday (0 = Monday)", "dow"),
                       ("A5 by month", "month")):
        L += [title, table(at, key, 100, 15), ""]

    L.append("B  train history stability (per-train statistic in period 1 against period 2; trains need 15+ runs in each)")
    ev = at[at.start_date.dt.month.isin([11, 12])]
    for year, g in ev.groupby(ev.start_date.dt.year):
        L += [f" Nov against Dec {year}", half_corr(g, g.start_date.dt.month.astype(str))]
    years = sorted(ev.start_date.dt.year.unique())
    if len(years) >= 2:
        two = ev[ev.start_date.dt.year.isin(years[:2])]
        L += [f" Nov-Dec {years[0]} against Nov-Dec {years[1]} (different winters)",
              half_corr(two, two.start_date.dt.year.astype(str))]
    L += [" first half against second half of each month (same winter, close in time)",
          half_corr(ev, pd.Series(np.where(ev.start_date.dt.day <= 15, "h1", "h2"), index=ev.index))]
    L.append("")

    L.append("C  persistence: today's delay against the same train's previous run (consecutive days only)")
    s = at.sort_values(["train_number", "start_date"]).copy()
    s["prev"] = s.groupby("train_number").a.shift(1)
    s["gap"] = s.groupby("train_number").start_date.diff().dt.days
    s["prev7"] = s.groupby("train_number").a.transform(lambda x: x.shift(1).rolling(7, min_periods=3).mean())
    s["tmean"] = s.groupby("train_number").a.transform("mean")
    k = s[(s.gap == 1) & s.prev.notna()]
    L.append(f"  raw corr {np.corrcoef(k.a, k.prev)[0, 1]:.2f}; after removing each train's mean "
             f"{np.corrcoef(k.a - k.tmean, k.prev - k.tmean)[0, 1]:.2f} ({len(k)} pairs of consecutive runs)")
    k7 = s[s.prev7.notna()]
    L.append(f"  mean of previous 7 runs against today, after removing the train mean: "
             f"{np.corrcoef(k7.a - k7.tmean, k7.prev7 - k7.tmean)[0, 1]:.2f} ({len(k7)} runs)")
    L.append("")

    L.append("D  shared day effect at the station")
    dev = at.a - at.groupby("train_number").a.transform("mean")
    byday = dev.groupby(at.start_date)
    n_d, m_d = byday.size(), byday.mean()
    keep = n_d >= 10
    explained = float((n_d[keep] * m_d[keep] ** 2).sum() / (dev[at.start_date.isin(n_d[keep].index)] ** 2).sum()) if keep.any() else float("nan")
    L.append(f"  days with 10+ runs: {int(keep.sum())}; share of delay variance (train means removed) explained by the day: {explained:.2f}")
    series = at.assign(l=at.a >= LATE).groupby("start_date").l.mean()[keep].asfreq("D")
    for lag in (1, 7):
        L.append(f"  autocorrelation of the daily share of runs {LATE}+ min late, lag {lag}: {series.autocorr(lag):.2f}")
    L.append("")

    L.append("E  delay already carried upstream against delay at the station (same run)")
    keycols = ["train_number", "start_date"]
    at_idx = at[keycols + ["seq", "a"]].rename(columns={"seq": "seq_j", "a": "a_j"}).drop_duplicates(keycols)
    up = df[df.a.notna()][keycols + ["seq", "a", "station_code"]]
    tm = at.groupby("train_number").a.mean().rename("tmean")
    for back in (1, 3, 6):
        m = at_idx.merge(up.assign(seq_j=up.seq + back), on=keycols + ["seq_j"], how="inner", suffixes=("_j", "_u"))
        m = m.join(tm, on="train_number")
        if len(m) < 200:
            L.append(f"  {back} stops before: only {len(m)} runs, skipped")
            continue
        r = np.corrcoef(m.a_j, m.a)[0, 1]
        b = np.polyfit(m.a, m.a_j, 1)
        resid = m.a_j - np.polyval(b, m.a)
        base = 1 - np.var(m.a_j - m.tmean) / np.var(m.a_j)  # R2 of the train's own mean alone
        L.append(f"  {back} stop(s) before: {len(m)} runs, corr {r:.2f}, R2 from upstream delay {1 - resid.var() / m.a_j.var():.2f} "
                 f"against {base:.2f} from the train's own mean; slope {b[0]:.2f} min per min")
        big = m[m.a >= LATE]
        L.append(f"      of runs already {LATE}+ min late {back} stop(s) before: {np.mean(big.a_j >= LATE):.2f} "
                 f"are {LATE}+ late at the station; of runs under 10 min late: {np.mean(m[m.a < 10].a_j >= LATE):.2f}")
    return "\n".join(L)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("patterns", nargs="+")
    ap.add_argument("station")
    ap.add_argument("--out", default="docs/results")
    a = ap.parse_args()
    st = a.station.upper()
    text = run(prepare(load(a.patterns, [st])), st)
    Path(a.out).mkdir(parents=True, exist_ok=True)
    (Path(a.out) / f"eda-{st}.txt").write_text(text + "\n", encoding="utf-8")
    print(text)
