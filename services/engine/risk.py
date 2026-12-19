"""Date-paired connection-risk engine. NumPy only (keep pandas out: cold starts).

A connection at station X from train A to train B with scheduled slack s (minutes)
and minimum transfer time m fails on a service date when

    delay_A_arrival - max(delay_B_departure, 0) > s - m

Each historical service date is one scenario, so disruption shared by A and B on
the same day is captured without fitting a dependence model. Where the two trains
share too few dates, fall back to independent sampling of their own histories.
Cancellation risk is optional and applied on top, assuming independence.

Optional recency weights (Series.w, one per date) make recent dates count more. With no weights every
code path below is the original unweighted one, so results are unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

CAP = 300  # max samples per marginal in the independent fallback (latency guard)


@dataclass(frozen=True)
class Series:
    """One train at one station: per-service-date delays in minutes."""
    dates: np.ndarray  # int service-date ordinals, sorted, unique
    arr: np.ndarray    # arrival delay (min)
    dep: np.ndarray    # departure delay (min)
    w: np.ndarray | None = None  # optional per-date weight > 0 (recency); None = all equal

    def shifted(self, days: int) -> "Series":
        """Align to the itinerary's start date: a train running `days` after it."""
        return Series(self.dates - days, self.arr, self.dep, self.w)


@dataclass(frozen=True)
class Connection:
    a: Series
    b: Series
    slack: float            # B scheduled departure minus A scheduled arrival (min)
    p_cancel: float = 0.0   # cancellation/short-run/diversion risk, 0 if unknown


@dataclass
class ConnectionRisk:
    p_miss: float
    ci_low: float
    ci_high: float
    p_delay: float
    p_cancel: float
    n_paired: int
    method: str             # "paired" | "independent"
    low_data: bool
    buffer_min: float | None  # recommended slack; None = no buffer is enough


@dataclass
class TripRisk:
    connections: list[ConnectionRisk]
    p_success: float
    ci_low: float
    ci_high: float
    n_trip_dates: int
    method: str             # "paired" | "mixed" | "independent"


def _combine(p_delay, p_cancel):
    return 1.0 - (1.0 - p_delay) * (1.0 - p_cancel)


def _margin(a_arr, b_dep):
    return a_arr - np.maximum(b_dep, 0.0)


def _cap_idx(n: int) -> np.ndarray:
    # Fixed seed: the estimate must not depend on who is asking (API and backtest have to agree).
    return np.arange(n) if n <= CAP else np.random.default_rng(0).choice(n, CAP, replace=False)


def _ess(w: np.ndarray) -> int:
    """Effective sample size of a weighted sample: what the bootstrap should draw."""
    return max(2, int(round(w.sum() ** 2 / (w ** 2).sum())))


def _wquantile(x: np.ndarray, w: np.ndarray, level: float) -> float:
    """Smallest x whose weighted share of values at or below it reaches `level` (inverted CDF)."""
    order = np.argsort(x, kind="stable")
    cum = np.cumsum(w[order]) / w.sum()
    return float(x[order][min(np.searchsorted(cum, level - 1e-12), len(x) - 1)])


def calibrate(p: float, calibration) -> float:
    """Logistic correction of a delay-only miss probability; calibration = (intercept, slope) or None."""
    if calibration is None:
        return p
    a, b = calibration
    z = min(max(p, 0.01), 0.99)
    return float(1.0 / (1.0 + np.exp(-(a + b * np.log(z / (1 - z))))))


def _uncalibrate(p: float, calibration) -> float | None:
    """Largest raw probability that is shown as `p` or less. None if nothing is shown that low."""
    if calibration is None:
        return p
    if p < calibrate(0.0, calibration):
        return None
    if p >= calibrate(1.0, calibration):
        return 1.0
    a, b = calibration
    return float(1.0 / (1.0 + np.exp(-(np.log(p / (1 - p)) - a) / b)))


def _buffer(x: np.ndarray, m: float, limit: float, q: float, calibration=None, wt=None) -> float | None:
    """Smallest slack keeping total miss risk <= limit. Exact, since risk is monotone in slack."""
    if q >= limit:
        return None  # cancellation risk alone breaks the limit
    allowed = 1.0 - (1.0 - limit) / (1.0 - q)  # delay-only risk we can afford
    raw = _uncalibrate(allowed, calibration)
    if raw is None:
        return None
    level = round(1.0 - raw, 12)
    quant = np.quantile(x, level, method="inverted_cdf") if wt is None else _wquantile(x, wt, level)
    return float(max(m + quant, m))


def _core(c: Connection, m, limit, min_pairs, n_boot, rng):
    common, ia, ib = np.intersect1d(c.a.dates, c.b.dates, assume_unique=True, return_indices=True)
    thr = c.slack - m
    n = len(common)
    if n >= min_pairs:
        x = _margin(c.a.arr[ia], c.b.dep[ib])
        miss = x > thr
        wt = None
        if c.a.w is not None or c.b.w is not None:
            if c.a.w is None or c.b.w is None:  # only one side is weighted: those are the date weights
                wt = (c.a.w[ia] if c.a.w is not None else c.b.w[ib])
            else:  # both are: equal when built from the same dates, geometric mean otherwise
                wt = np.sqrt(c.a.w[ia] * c.b.w[ib])
        if wt is None:
            p = float(miss.mean())
            boots = miss[rng.integers(0, n, (n_boot, n))].mean(axis=1)
        else:
            p = float(np.average(miss, weights=wt))
            boots = miss[rng.choice(n, (n_boot, _ess(wt)), p=wt / wt.sum())].mean(axis=1)
        lo, hi = np.percentile(boots, [2.5, 97.5])
        return dict(x=x, ok=~miss, common=common, p=p, lo=float(lo), hi=float(hi), n=n, method="paired", wt=wt)
    if len(c.a.arr) == 0 or len(c.b.dep) == 0:
        raise ValueError("no delay history for one of the trains")
    ka, kb = _cap_idx(len(c.a.arr)), _cap_idx(len(c.b.dep))
    a, b = c.a.arr[ka], np.maximum(c.b.dep[kb], 0.0)
    wa = None if c.a.w is None else c.a.w[ka]
    wb = None if c.b.w is None else c.b.w[kb]
    x = (a[:, None] - b[None, :]).ravel()
    weighted = wa is not None or wb is not None
    wa_, wb_ = (np.ones(len(a)) if wa is None else wa), (np.ones(len(b)) if wb is None else wb)
    wt = (wa_[:, None] * wb_[None, :]).ravel() if weighted else None
    p = float(np.average(x > thr, weights=wt)) if weighted else float((x > thr).mean())
    boots = np.empty(min(n_boot, 500))
    for i in range(len(boots)):
        if weighted:
            ar = rng.choice(a, _ess(wa_), p=wa_ / wa_.sum())
            br = rng.choice(b, _ess(wb_), p=wb_ / wb_.sum())
        else:
            ar, br = rng.choice(a, len(a)), rng.choice(b, len(b))
        boots[i] = (ar[:, None] - br[None, :] > thr).mean()
    lo, hi = np.percentile(boots, [2.5, 97.5])
    return dict(x=x, ok=None, common=None, p=p, lo=float(lo), hi=float(hi), n=n, method="independent", wt=wt)


def _risk(c: Connection, core, m, limit, min_pairs, calibration=None, buffer_limit=None) -> ConnectionRisk:
    q = c.p_cancel
    p, lo, hi = (calibrate(core[k], calibration) for k in ("p", "lo", "hi"))
    return ConnectionRisk(
        p_miss=_combine(p, q), ci_low=_combine(lo, q), ci_high=_combine(hi, q),
        p_delay=p, p_cancel=q, n_paired=core["n"], method=core["method"],
        low_data=core["n"] < min_pairs, buffer_min=_buffer(core["x"], m, limit if buffer_limit is None else buffer_limit, q, calibration,
                           core["wt"]),
    )


def assess_connection(c: Connection, min_transfer: float = 10.0, limit: float = 0.10,
                      min_pairs: int = 30, n_boot: int = 2000, seed: int = 0, calibration=None,
                      buffer_limit: float | None = None) -> ConnectionRisk:
    """buffer_limit: miss risk the recommended buffer is solved for. None = `limit`. A value below `limit` gives\n    a longer, safer buffer without touching the probabilities that are shown."""
    rng = np.random.default_rng(seed)
    return _risk(c, _core(c, min_transfer, limit, min_pairs, n_boot, rng), min_transfer, limit, min_pairs,
                 calibration, buffer_limit)


def assess_trip(conns: list[Connection], min_transfer: float = 10.0, limit: float = 0.10,
                min_pairs: int = 30, n_boot: int = 2000, seed: int = 0, calibration=None,
                buffer_limit: float | None = None) -> TripRisk:
    """All connections must hold on the same service date. Seeded: same inputs, same answer.
    buffer_limit as in assess_connection."""
    rng = np.random.default_rng(seed)
    cores = [_core(c, min_transfer, limit, min_pairs, n_boot, rng) for c in conns]
    risks = [_risk(c, k, min_transfer, limit, min_pairs, None, buffer_limit) for c, k in zip(conns, cores)]

    def result(success, lo, hi, n_dates, method):
        if calibration is None:
            return TripRisk(risks, success, lo, hi, n_dates, method)
        # Correct each connection, keeping the dependence between legs that the raw estimate found.
        shown = [_risk(c, k, min_transfer, limit, min_pairs, calibration, buffer_limit) for c, k in zip(conns, cores)]
        before = float(np.prod([1 - r.p_miss for r in risks]))
        after = float(np.prod([1 - r.p_miss for r in shown]))
        if before > 0:
            success, lo, hi = (v * after / before for v in (success, lo, hi))
        else:
            success = after
            lo, hi = (float(np.prod([1 - getattr(r, k) for r in shown])) for k in ("ci_high", "ci_low"))
        success = min(success, min(1 - r.p_miss for r in shown))
        return TripRisk(shown, success, min(lo, success), max(min(hi, 1.0), success), n_dates, method)

    paired = [k for k in cores if k["method"] == "paired"]
    surv_other = 1.0  # independent legs and cancellations multiply in
    for c, k in zip(conns, cores):
        surv_other *= (1.0 - c.p_cancel)
        if k["method"] != "paired":
            surv_other *= (1.0 - k["p"])
    if not paired:
        return result(surv_other, float(np.prod([1 - r.ci_high for r in risks])), float(np.prod([1 - r.ci_low for r in risks])), 0, "independent")
    dates = paired[0]["common"]
    for k in paired[1:]:
        dates = np.intersect1d(dates, k["common"], assume_unique=True)
    if len(dates) < min_pairs:  # too little shared history across legs: independence, cautious
        s = surv_other
        for k in paired:
            s *= (1.0 - k["p"])
        return result(s, float(np.prod([1 - r.ci_high for r in risks])), float(np.prod([1 - r.ci_low for r in risks])), len(dates), "independent")
    ok = np.ones(len(dates), dtype=bool)
    for k in paired:
        ok &= k["ok"][np.searchsorted(k["common"], dates)]
    wd = None
    for k in paired:  # weights are per date, so any weighted leg gives them for the shared dates
        if k["wt"] is not None:
            wd = k["wt"][np.searchsorted(k["common"], dates)]
            break
    if wd is None:
        mean = float(ok.mean())
        boots = ok[rng.integers(0, len(dates), (n_boot, len(dates)))].mean(axis=1)
    else:
        mean = float(np.average(ok, weights=wd))
        boots = ok[rng.choice(len(dates), (n_boot, _ess(wd)), p=wd / wd.sum())].mean(axis=1)
    lo, hi = np.percentile(boots, [2.5, 97.5])
    method = "paired" if all(k["method"] == "paired" for k in cores) else "mixed"
    return result(mean * surv_other, float(lo) * surv_other, float(hi) * surv_other, len(dates), method)
