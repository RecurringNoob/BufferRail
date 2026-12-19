"""Weekly expanding-window backtest on connections at shared stations.

  python scripts/backtest.py "data/raw/**/*.parquet" --stations CNB,DDU --month 2025-12   # tune here
  python scripts/backtest.py ... --month 2026-01                                          # report only
"""
import argparse, sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import common.planner as planner_module  # noqa: E402
from common.planner import FAILED, RAN, BadRequest, Planner  # noqa: E402
from engine.risk import Connection, assess_connection  # noqa: E402
from ingest import build, load, prepare  # noqa: E402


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


def outcome(planner, a, b, m):
    """What happened on this run: True missed, False made it, None not recorded."""
    def on_record(leg, station, field):
        h = planner.history(leg["train"], station)
        if not h or leg["start"] not in h["d"]:
            return None, None
        i = h["d"].index(leg["start"])
        return h["s"][i], h[field][i] if h["s"][i] == RAN else None

    station = a["to"]
    state_a, arrived = on_record(a, station, "a")
    state_b, departed = on_record(b, station, "p")
    if FAILED in (state_a, state_b, on_record(b, b["to"], "a")[0]):
        return True
    if arrived is None or departed is None:
        return None
    return bool(arrived - max(departed, 0) > b["dep"] - a["arr"] - m)


def reported(planner, a, stops_before):
    """What a traveller on train A would report: its delay at the stop `stops_before` stops before the junction,
    on this very run. None where the run has no record there."""
    codes = [x[0] for x in planner.train(a["train"])["stops"]]
    j = codes.index(a["to"])
    if j - stops_before < 0:
        return None
    station = codes[j - stops_before]
    h = planner.history(a["train"], station)
    if not h or a["start"] not in h["d"]:
        return None
    i = h["d"].index(a["start"])
    value = h["a"][i] if h["a"][i] is not None else h["p"][i]
    return None if h["s"][i] != RAN or value is None else {"station": station, "delay_min": float(value)}


def reported_onward(planner, b, stops_before):
    """What a traveller could read for the onward train B: its delay at the stop `stops_before` stops before the
    change station, on the run that leaves it. None where that run has no record there (or B starts here)."""
    codes = [x[0] for x in planner.train(b["train"])["stops"]]
    j = codes.index(b["frm"])
    if j - stops_before < 0:
        return None
    station = codes[j - stops_before]
    h = planner.history(b["train"], station)
    if not h or b["start"] not in h["d"]:
        return None
    i = h["d"].index(b["start"])
    value = h["a"][i] if h["a"][i] is not None else h["p"][i]
    return None if h["s"][i] != RAN or value is None else {"station": station, "delay_min": float(value)}


def run(df, stations, month, m=10.0, max_pairs=300, limit=0.10, report_stops=None, report_onward=None):
    """Weekly expanding window. Legs, series, season filter and cancellation risk all come from the Planner,
    so a prediction here equals what the API gives for the same connection and cutoff."""
    rng, rows = np.random.default_rng(0), []
    planner = Planner(build(df))
    first = pd.Timestamp(f"{month}-01")
    pairs = []
    past = df[df.start_date < first]  # choose pairs from what was known: later trains have no history to use
    for station in stations:
        for ha, hb, *_ in pairs_at(past, station, m, max_pairs, rng):
            a, b = str(ha.train_number.iloc[0]), str(hb.train_number.iloc[0])
            pairs.append((station, {"train": a, "from": planner.train(a)["stops"][0][0], "to": station},
                          {"train": b, "from": station, "to": planner.train(b)["stops"][-1][0]}))
    for week in pd.date_range(first, first + pd.offsets.MonthEnd(0), freq="7D"):
        print(f"week of {week.date()}: {len(pairs)} train pairs", file=sys.stderr)
        lo, hi = week.toordinal(), min(week + pd.Timedelta(days=7), first + pd.offsets.MonthBegin(1)).toordinal()
        bins, cases = {}, []  # bins: baseline 1, training miss rate by 15-minute slack bin
        for station, spec_a, spec_b in pairs:
            binned_pair = False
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
                if not binned_pair:
                    _, i, j = np.intersect1d(conn.a.dates, conn.b.dates, return_indices=True)
                    bins.setdefault(slack // 15, []).extend(
                        conn.a.arr[i] - np.maximum(conn.b.dep[j], 0) > slack - m)
                    binned_pair = True
                y = outcome(planner, a, b, m)
                if y is None:
                    continue
                r = assess_connection(conn, m, limit, n_boot=1, calibration=planner_module.CALIBRATION)
                raw = assess_connection(conn, m, limit, n_boot=1)
                ind = assess_connection(conn, m, limit, min_pairs=10**9, n_boot=1)
                mean = float(conn.a.arr.mean() - max(conn.b.dep.mean(), 0) > slack - m)
                cond, said = np.nan, np.nan  # prediction given a reported delay, and the delay reported
                cond_b, said_b, cond_ab = np.nan, np.nan, np.nan  # same for a report on the onward train, and both
                rs = rsb = None
                if report_stops:
                    rep = reported(planner, a, report_stops)
                    rs = planner.report_series(a, rep, day, lo) if rep else None
                    if rs is not None:
                        cond = assess_connection(Connection(rs, conn.b, conn.slack, conn.p_cancel), m, limit,
                                                 n_boot=1).p_miss  # raw: the correction is not applied to it
                        said = rep["delay_min"]
                if report_onward:
                    repb = reported_onward(planner, b, report_onward)
                    rsb = planner.report_series(b, repb, day, lo, onward=True) if repb else None
                    if rsb is not None:
                        cond_b = assess_connection(Connection(conn.a, rsb, conn.slack, conn.p_cancel), m, limit,
                                                   n_boot=1).p_miss
                        said_b = repb["delay_min"]
                        if rs is not None:
                            cond_ab = assess_connection(Connection(rs, rsb, conn.slack, conn.p_cancel), m, limit,
                                                        n_boot=1).p_miss
                broke = np.nan
                if r.buffer_min is not None:
                    with_buffer = dict(b, dep=a["arr"] + r.buffer_min)  # same run, leaving after the advised gap
                    broke = float(outcome(planner, a, with_buffer, m))
                cases.append(dict(day=day, station=station, train_a=a["train"], train_b=b["train"],
                                  slack=slack, hour=a["arr"] % 1440 // 60, method=r.method, y=float(y),
                                  model=r.p_miss, uncalibrated=raw.p_miss, independent=ind.p_miss,
                                  buffer=np.nan if r.buffer_min is None else r.buffer_min,
                                  train_mean=np.clip(mean, 0.01, 0.99), broke=broke, cutoff=lo,
                                  conditional=cond, reported_delay=said,
                                  conditional_onward=cond_b, reported_onward_delay=said_b, conditional_both=cond_ab))
        for c in cases:
            seen = bins.get(c["slack"] // 15)
            rows.append(dict(c, slack_bin=np.mean(seen) if seen else np.nan))
    return pd.DataFrame(rows)


def slices(res, min_n=100):
    """Predicted against observed by group, worst first. Small groups are left out."""
    groups = {"station": res.station, "method": res.method,
              "gap": pd.cut(res.slack, [-1, 59, 119, 10**6], labels=["under 60 min", "60-119", "120 and over"]),
              "arrival": pd.cut(res.hour, [-1, 5, 11, 17, 23], labels=["00-06", "06-12", "12-18", "18-24"])}
    found = []
    for name, key in groups.items():
        for value, g in res.groupby(key, observed=True):
            if len(g) >= min_n:
                found.append((abs(g.model.mean() - g.y.mean()), f"{name} {value}", len(g), g.model.mean(),
                              g.y.mean(), np.mean((g.model - g.y) ** 2)))
    if not found:
        return f"slices: no group has {min_n} cases"
    lines = [f"slices, worst calibration gap first (groups of {min_n}+):",
             f"  {'':24}{'n':>7}{'predicted':>11}{'observed':>10}{'Brier':>8}"]
    lines += [f"  {label:24}{n:7}{p:11.3f}{y:10.3f}{brier:8.4f}"
              for _, label, n, p, y, brier in sorted(found, reverse=True)]
    return "\n".join(lines)


def plot(res, path, title):
    try:
        import matplotlib
    except ImportError:
        print("matplotlib is not installed: no plot written", file=sys.stderr)
        return
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    g = res.groupby(np.minimum((res.model * 10).astype(int), 9))
    fig, ax = plt.subplots(figsize=(6, 6))
    ax.plot([0, 1], [0, 1], "--", color="gray", label="perfect")
    ax.plot(g.model.mean(), g.y.mean(), "o-", label="model")
    for x, y, n in zip(g.model.mean(), g.y.mean(), g.size()):
        ax.annotate(str(n), (x, y), textcoords="offset points", xytext=(4, -10), fontsize=8)
    ax.set(xlim=(0, 1), ylim=(0, 1), xlabel="predicted miss risk", ylabel="observed miss rate", title=title)
    ax.legend()
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def report(res):
    if res.empty:
        return "no held-out connections: check stations, month and history before it"
    res = res.dropna(subset=["slack_bin"])
    y = res.y.to_numpy()
    base = y.mean()
    lines = [f"held-out connections {len(res)}, days {res.day.nunique()}, base miss rate {base:.3f}",
             f"{'':14}{'Brier':>8}{'skill':>8}{'logloss':>9}{'ECE':>7}"]
    for k in ("model", "uncalibrated", "independent", "slack_bin", "train_mean"):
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
    lines.append(f"advised gap: median {res.buffer.median():.0f} min, none possible for "
                 f"{res.buffer.isna().mean():.1%} of cases")
    cond_cols = [c for c in ("conditional", "conditional_onward", "conditional_both") if c in res and res[c].notna().any()]
    if cond_cols:
        sub = res.dropna(subset=cond_cols)  # only cases where every reported prediction exists, so rows compare
        ys = sub.y.to_numpy()
        what = {"conditional": "first train reported", "conditional_onward": "onward train reported",
                "conditional_both": "both reported"}
        lines.append(f"with a reported delay: {len(sub)} of {len(res)} cases, base miss rate {ys.mean():.3f}")
        lines.append(f"{'':22}{'Brier':>8}{'logloss':>9}{'ECE':>7}")
        for k in ("model", "uncalibrated", *cond_cols):
            p = sub[k].to_numpy()
            q = np.clip(p, 0.001, 0.999)
            which = np.minimum((p * 10).astype(int), 9)
            ece = sum(abs(p[which == b].mean() - ys[which == b].mean()) * np.mean(which == b) for b in np.unique(which))
            lines.append(f"{k:22}{np.mean((p - ys) ** 2):8.4f}"
                         f"{-np.mean(ys * np.log(q) + (1 - ys) * np.log(1 - q)):9.4f}{ece:7.3f}")
        for k in cond_cols:
            e = ((sub[k] - sub.y) ** 2 - (sub.uncalibrated - sub.y) ** 2).groupby(sub.day).agg(["sum", "count"]).to_numpy()
            idx = np.random.default_rng(0).integers(0, len(e), (2000, len(e)))
            lo, hi = np.percentile(e[idx, 0].sum(1) / e[idx, 1].sum(1), [2.5, 97.5])
            lines.append(f"Brier change, {what[k]} against uncalibrated: {e[:, 0].sum() / e[:, 1].sum():+.4f} "
                         f"(95% CI by date {lo:+.4f} to {hi:+.4f})")
        for k, col in (("conditional", "reported_delay"), ("conditional_onward", "reported_onward_delay")):
            if k not in cond_cols:
                continue
            for label, mask in ((f"{what[k]}, under 10 min late", sub[col] < 10),
                                (f"{what[k]}, 10 to 59 min late", sub[col].between(10, 59)),
                                (f"{what[k]}, 60+ min late", sub[col] >= 60)):
                g = sub[mask]
                if len(g) >= 30:
                    lines.append(f"  {label:42}{len(g):6} cases, observed {g.y.mean():.3f}, "
                                 f"unconditional {g.uncalibrated.mean():.3f} (Brier {np.mean((g.uncalibrated - g.y) ** 2):.4f}), "
                                 f"conditional {g[k].mean():.3f} (Brier {np.mean((g[k] - g.y) ** 2):.4f})")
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
    ap.add_argument("--out", default="docs/results", help="folder for the report, plot and per-case CSV")
    ap.add_argument("--no-season", action="store_true", help="experiment: use all months, not only Nov to Feb")
    ap.add_argument("--half-life", type=float, default=None,
                    help="experiment: recency weighting, a date this many days old counts half (default: off)")
    ap.add_argument("--report-stops", type=int, default=None,
                    help="experiment: also predict given train A's actual delay this many stops before the junction")
    ap.add_argument("--report-onward", type=int, default=None,
                    help="experiment: also predict given the onward train's actual delay this many stops before the change station")
    ap.add_argument("--no-calibration", action="store_true",
                    help="experiment: serve the raw model, without the logistic correction")
    args = ap.parse_args()
    planner_module.HALF_LIFE = args.half_life
    if args.no_calibration:
        planner_module.CALIBRATION = None
    if args.no_season:
        planner_module.SEASON = set()
    stations = args.stations.upper().split(",")
    res = run(prepare(load(args.patterns, stations)), stations, args.month, report_stops=args.report_stops,
              report_onward=args.report_onward)
    text = report(res)
    if not res.empty:
        text += "\n" + slices(res)
    name = f"{args.month}-{'-'.join(stations)}" + ("-no-season" if args.no_season else "") \
        + (f"-hl{args.half_life:g}" if args.half_life else "") + ("-nocal" if args.no_calibration else "") \
        + (f"-rep{args.report_stops}" if args.report_stops else "") \
        + (f"-onw{args.report_onward}" if args.report_onward else "")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"backtest-{name}.txt").write_text(text + "\n", encoding="utf-8")
    if not res.empty:
        res.to_csv(out / f"cases-{name}.csv", index=False, float_format="%.4f")
        plot(res, out / f"reliability-{name}.png", f"{args.month} {', '.join(stations)}")
    print(text)
    print(f"written to {out}")
