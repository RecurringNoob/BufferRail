import numpy as np
import pytest
from services.engine.risk import Connection, Series, assess_connection, assess_trip


def S(arr, dep=None, start=0):
    arr = np.asarray(arr, float)
    dep = np.zeros_like(arr) if dep is None else np.asarray(dep, float)
    return Series(np.arange(start, start + len(arr)), arr, dep)


def test_paired_miss_rate_hand_computed():
    # delays 0..39, B on time, slack 40, m 10 -> threshold 30 -> delays 31..39 miss = 9/40
    r = assess_connection(Connection(S(range(40)), S(np.zeros(40)), 40.0))
    assert r.method == "paired" and r.n_paired == 40 and not r.low_data
    assert r.p_miss == pytest.approx(9 / 40)
    assert r.ci_low <= r.p_miss <= r.ci_high


def test_buffer_is_smallest_slack_under_limit():
    c = Connection(S(range(40)), S(np.zeros(40)), 40.0)
    r = assess_connection(c, limit=0.10)
    assert r.buffer_min == 45.0  # slack 45 -> 4/40 = 0.10 ok; slack 44 -> 5/40 breaks it
    ok = assess_connection(Connection(c.a, c.b, 45.0), limit=0.10).p_miss
    bad = assess_connection(Connection(c.a, c.b, 44.0), limit=0.10).p_miss
    assert ok <= 0.10 < bad


def test_cancellation_stacks_and_can_defeat_any_buffer():
    base = Connection(S(range(40)), S(np.zeros(40)), 40.0)
    r = assess_connection(Connection(base.a, base.b, 40.0, p_cancel=0.05))
    assert r.p_miss == pytest.approx(1 - (1 - 9 / 40) * 0.95)
    assert assess_connection(Connection(base.a, base.b, 40.0, p_cancel=0.12), limit=0.10).buffer_min is None


def test_pairing_by_date_beats_independence_when_delays_are_shared():
    d = [0] * 30 + [60] * 10  # both trains hit by the same foggy 10 days
    c = Connection(S(d), S(d, dep=d), 15.0)  # B departs late on the same days A arrives late
    paired = assess_connection(c, min_pairs=30)
    indep = assess_connection(c, min_pairs=100)  # force the fallback
    assert paired.method == "paired" and paired.p_miss == 0.0
    assert indep.method == "independent" and indep.low_data
    assert indep.p_miss == pytest.approx(0.25 * 0.75)


def test_day_shift_aligns_overnight_connection():
    a = S([0] * 35 + [100] * 5, start=0)              # A runs on day d
    b = S(np.zeros(40), start=1)                      # B's records are keyed a day later
    r = assess_connection(Connection(a, b.shifted(1), 30.0))
    assert r.n_paired == 40 and r.p_miss == pytest.approx(5 / 40)


def test_trip_uses_shared_dates_not_independence():
    a1 = S([100 if i < 10 else 0 for i in range(40)])
    a2 = S([100 if 5 <= i < 15 else 0 for i in range(40)])
    z = S(np.zeros(40))
    t = assess_trip([Connection(a1, z, 20.0), Connection(a2, z, 20.0)])
    assert t.method == "paired" and t.n_trip_dates == 40
    assert t.p_success == pytest.approx(25 / 40)  # independence would say 0.5625


def test_seeded_and_deterministic():
    c = Connection(S(np.random.default_rng(1).gamma(2, 15, 60)), S(np.zeros(60)), 40.0)
    assert assess_connection(c, seed=7) == assess_connection(c, seed=7)


def test_no_history_raises():
    e = S([])
    with pytest.raises(ValueError):
        assess_connection(Connection(e, S([1, 2, 3]), 30.0))


def W(arr, w, dep=None):
    s = S(arr, dep)
    return Series(s.dates, s.arr, s.dep, np.asarray(w, float))


def test_equal_weights_match_unweighted():
    arr = np.random.default_rng(3).gamma(2, 15, 80)
    plain = assess_connection(Connection(S(arr), S(np.zeros(80)), 40.0), seed=1)
    flat = assess_connection(Connection(W(arr, np.full(80, 0.3)), W(np.zeros(80), np.full(80, 0.3)), 40.0), seed=1)
    assert flat.p_miss == pytest.approx(plain.p_miss) and flat.buffer_min == plain.buffer_min


def test_recent_dates_count_more():
    # old half of the history is fine, recent half is bad: weighting must raise the risk
    arr = [0] * 40 + [100] * 40
    w = 0.5 ** (np.arange(79, -1, -1) / 10)
    plain = assess_connection(Connection(S(arr), S(np.zeros(80)), 40.0))
    recent = assess_connection(Connection(W(arr, w), W(np.zeros(80), w), 40.0))
    assert plain.p_miss == pytest.approx(0.5)
    assert recent.p_miss == pytest.approx(w[40:].sum() / w.sum()) and recent.p_miss > 0.9
    assert recent.ci_low <= recent.p_miss <= recent.ci_high


def test_weighted_buffer_is_smallest_slack_under_limit():
    arr = np.random.default_rng(4).gamma(2, 20, 120)
    w = 0.5 ** (np.arange(119, -1, -1) / 25)
    c = Connection(W(arr, w), W(np.zeros(120), w), 40.0)
    buf = assess_connection(c, limit=0.10).buffer_min
    ok = assess_connection(Connection(c.a, c.b, buf), limit=0.10).p_miss
    bad = assess_connection(Connection(c.a, c.b, buf - 1), limit=0.10).p_miss
    assert ok <= 0.10 + 1e-9 < bad


def test_weighted_independent_fallback_and_trip():
    w = 0.5 ** (np.arange(19, -1, -1) / 5)
    arr = [0] * 10 + [100] * 10
    c = Connection(W(arr, w), W(np.zeros(20), w), 40.0)
    r = assess_connection(c, min_pairs=100)  # fallback
    assert r.method == "independent" and r.p_miss == pytest.approx(w[10:].sum() / w.sum())
    big = Connection(W(arr * 4, np.tile(w, 4)), W(np.zeros(80), np.tile(w, 4)), 40.0)
    t = assess_trip([big, big])
    assert t.method == "paired" and 0 <= t.ci_low <= t.p_success <= t.ci_high <= 1


def test_one_sided_weights_are_used_as_given():
    w = 0.5 ** (np.arange(79, -1, -1) / 10)
    one = assess_connection(Connection(W([0] * 40 + [100] * 40, w), S(np.zeros(80)), 40.0))
    assert one.p_miss == pytest.approx(w[40:].sum() / w.sum())
