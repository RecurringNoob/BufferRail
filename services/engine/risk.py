"""Date-paired connection-risk engine. NumPy only (keep pandas out: cold starts).

A connection at station X from train A to train B with scheduled slack s (minutes)
and minimum transfer time m fails on a service date when

    delay_A_arrival - max(delay_B_departure, 0) > s - m

Each historical service date is one scenario, so disruption shared by A and B on
the same day is captured without fitting a dependence model. Where the two trains
share too few dates, fall back to independent sampling of their own histories.
Cancellation risk is optional and applied on top, assuming independence.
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

    def shifted(self, days: int) -> "Series":
        """Align to the itinerary's start date: a train running `days` after it."""
        return Series(self.dates - days, self.arr, self.dep)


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


def _cap(x: np.ndarray) -> np.ndarray:
    # Fixed seed: the estimate must not depend on who is asking (API and backtest have to agree).
    return x if len(x) <= CAP else np.random.default_rng(0).choice(x, CAP, replace=False)


def _buffer(x: np.ndarray, m: float, limit: float, q: float) -> float | None:
    """Smallest slack keeping total miss risk <= limit. Exact, since risk is monotone in slack."""
    if q >= limit:
        return None  # cancellation risk alone breaks the limit
    allowed = 1.0 - (1.0 - limit) / (1.0 - q)  # delay-only risk we can afford
    level = round(1.0 - allowed, 12)
    return float(max(m + np.quantile(x, level, method="inverted_cdf"), m))


def _core(c: Connection, m, limit, min_pairs, n_boot, rng):
    common, ia, ib = np.intersect1d(c.a.dates, c.b.dates, assume_unique=True, return_indices=True)
    thr = c.slack - m
    n = len(common)
    if n >= min_pairs:
        x = _margin(c.a.arr[ia], c.b.dep[ib])
        miss = x > thr
        p = float(miss.mean())
        boots = miss[rng.integers(0, n, (n_boot, n))].mean(axis=1)
        lo, hi = np.percentile(boots, [2.5, 97.5])
        return dict(x=x, ok=~miss, common=common, p=p, lo=float(lo), hi=float(hi), n=n, method="paired")
    if len(c.a.arr) == 0 or len(c.b.dep) == 0:
        raise ValueError("no delay history for one of the trains")
    a, b = _cap(c.a.arr), np.maximum(_cap(c.b.dep), 0.0)
    x = (a[:, None] - b[None, :]).ravel()
    p = float((x > thr).mean())
    boots = np.empty(min(n_boot, 500))
    for i in range(len(boots)):
        ar, br = rng.choice(a, len(a)), rng.choice(b, len(b))
        boots[i] = (ar[:, None] - br[None, :] > thr).mean()
    lo, hi = np.percentile(boots, [2.5, 97.5])
    return dict(x=x, ok=None, common=None, p=p, lo=float(lo), hi=float(hi), n=n, method="independent")


def _risk(c: Connection, core, m, limit, min_pairs) -> ConnectionRisk:
    q = c.p_cancel
    return ConnectionRisk(
        p_miss=_combine(core["p"], q), ci_low=_combine(core["lo"], q), ci_high=_combine(core["hi"], q),
        p_delay=core["p"], p_cancel=q, n_paired=core["n"], method=core["method"],
        low_data=core["n"] < min_pairs, buffer_min=_buffer(core["x"], m, limit, q),
    )


def assess_connection(c: Connection, min_transfer: float = 10.0, limit: float = 0.10,
                      min_pairs: int = 30, n_boot: int = 2000, seed: int = 0) -> ConnectionRisk:
    rng = np.random.default_rng(seed)
    return _risk(c, _core(c, min_transfer, limit, min_pairs, n_boot, rng), min_transfer, limit, min_pairs)


def assess_trip(conns: list[Connection], min_transfer: float = 10.0, limit: float = 0.10,
                min_pairs: int = 30, n_boot: int = 2000, seed: int = 0) -> TripRisk:
    """All connections must hold on the same service date. Seeded: same inputs, same answer."""
    rng = np.random.default_rng(seed)
    cores = [_core(c, min_transfer, limit, min_pairs, n_boot, rng) for c in conns]
    risks = [_risk(c, k, min_transfer, limit, min_pairs) for c, k in zip(conns, cores)]
    paired = [k for k in cores if k["method"] == "paired"]
    surv_other = 1.0  # independent legs and cancellations multiply in
    for c, k in zip(conns, cores):
        surv_other *= (1.0 - c.p_cancel)
        if k["method"] != "paired":
            surv_other *= (1.0 - k["p"])
    if not paired:
        return TripRisk(risks, surv_other, float(np.prod([1 - r.ci_high for r in risks])), float(np.prod([1 - r.ci_low for r in risks])), 0, "independent")
    dates = paired[0]["common"]
    for k in paired[1:]:
        dates = np.intersect1d(dates, k["common"], assume_unique=True)
    if len(dates) < min_pairs:  # too little shared history across legs: independence, cautious
        s = surv_other
        for k in paired:
            s *= (1.0 - k["p"])
        return TripRisk(risks, s, float(np.prod([1 - r.ci_high for r in risks])), float(np.prod([1 - r.ci_low for r in risks])), len(dates), "independent")
    ok = np.ones(len(dates), dtype=bool)
    for k in paired:
        ok &= k["ok"][np.searchsorted(k["common"], dates)]
    boots = ok[rng.integers(0, len(dates), (n_boot, len(dates)))].mean(axis=1)
    lo, hi = np.percentile(boots, [2.5, 97.5])
    method = "paired" if all(k["method"] == "paired" for k in cores) else "mixed"
    return TripRisk(risks, float(ok.mean()) * surv_other, float(lo) * surv_other, float(hi) * surv_other, len(dates), method)
