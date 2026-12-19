import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ingest  # noqa: E402
import common.planner as planner_module  # noqa: E402
from common.planner import Planner  # noqa: E402
from test_correctness import LEGS, files, prepared  # noqa: E402,F401


@pytest.fixture
def planner(tmp_path, files):
    return Planner(ingest.build(prepared(tmp_path, *files)))


def test_answer_names_its_data_window_and_sources(planner):
    said, _ = planner.assess({"date": "2026-12-22", "legs": LEGS})
    d = said["data"]
    assert d["history_to"] == d["to"]
    assert d["from"] < d["to"]
    assert d["sources"] == ["pjay-in/indian-railways-delays (older config)",
                            "pjay-in/indian-railways-delays (newer config)"]


def test_replay_window_ends_the_day_before(planner):
    said = planner.replay({"date": "2026-01-20", "legs": LEGS})["known_then"]
    assert said["data"]["history_to"] == "2026-01-19"
    assert said["data"]["to"] > "2026-01-19"  # the store holds later runs, the answer did not use them


def test_synthetic_data_is_labelled_as_such(tmp_path, files):
    store = ingest.build(prepared(tmp_path, *files), synthetic=True)
    assert Planner(store).meta()["sources"] == ["synthetic sample data"]


def test_intervals_say_what_they_measure(planner):
    said, _ = planner.assess({"date": "2026-12-22", "legs": LEGS})
    assert said["trip"]["interval_basis"] == "sampling"
    assert all(c["interval_basis"] == "sampling" for c in said["connections"])


def test_planned_train_is_always_among_the_alternatives(planner, monkeypatch):
    monkeypatch.setattr(planner_module, "MAX_SHOWN", 20)
    full = {}
    for limit in (0.02, 0.05, 0.10, 0.3, 0.6):
        alts = planner.assess({"date": "2026-12-22", "legs": LEGS, "limit": limit})[0]["alternatives"]
        full[limit] = alts
    assert any(not a[0]["planned"] for a in full.values()), "need a case where another train ranks first"
    monkeypatch.setattr(planner_module, "MAX_SHOWN", 1)
    for limit, before in full.items():
        alts = planner.assess({"date": "2026-12-22", "legs": LEGS, "limit": limit})[0]["alternatives"]
        assert len(alts) == 1 and alts[0]["planned"]
        want = next(x for x in before if x["planned"])
        assert alts[0]["p_miss"] == want["p_miss"]


# F7: replay and backtest score a connection by one rule

def patched(planner, monkeypatch, edits):
    """edits: {(train, station): fn(history_dict, index_of_run)}; the run is the one starting on the leg's date."""
    orig = planner.history

    def history(number, station):
        h = orig(number, station)
        fn = edits.get((number, station))
        if h and fn:
            h = {k: list(v) for k, v in h.items()}
            fn(h)
        return h
    monkeypatch.setattr(planner, "history", history)


def legs_for(planner, day="2026-01-20"):
    said, legs = planner.assess({"date": day, "legs": LEGS})
    return legs


def test_destination_cancellation_counts_as_a_miss(planner, monkeypatch):
    a, b = legs_for(planner)
    assert planner.outcome(a, b, 10)["missed"] in (True, False)

    def cancel(h):
        h["s"][h["d"].index(b["start"])] = 1  # FAILED

    patched(planner, monkeypatch, {("90002", "DDD"): cancel})
    assert planner.outcome(a, b, 10)["missed"] is True


def test_early_departure_does_not_count_as_extra_time(planner, monkeypatch):
    a, b = legs_for(planner)
    slack, m = b["dep"] - a["arr"], 10
    arrived = slack - m - 10  # 10 minutes inside the margin

    def set_arrival(h):
        i = h["d"].index(a["start"]); h["s"][i] = 0; h["a"][i] = arrived

    def leave_early(h):
        i = h["d"].index(b["start"]); h["s"][i] = 0; h["p"][i] = -30

    patched(planner, monkeypatch, {("90001", "BBB"): set_arrival, ("90002", "BBB"): leave_early})
    # the engine never credits a departure before schedule, so the connection holds
    assert planner.outcome(a, b, m)["missed"] is False


def test_replay_and_backtest_agree_on_the_outcome(planner):
    import backtest
    for day in ("2026-01-12", "2026-01-20", "2026-02-02"):
        a, b = legs_for(planner, day)
        said = planner.replay({"date": day, "legs": LEGS})
        assert said["outcome"][0]["missed"] == backtest.outcome(planner, a, b, said["known_then"]["min_transfer"])


def test_cancellation_history_is_cut_by_event_date_not_start_date(planner, monkeypatch):
    leg = {"train": "90002"}
    runs = list(range(100, 160))

    def fake(number, station):
        return dict(d=runs, s=[0] * 59 + [1], n=[1] * 60)

    monkeypatch.setattr(planner, "history", fake)
    assert planner.fail_rate(leg, "X", 0, 160) == pytest.approx(1 / 60)      # run 159 happened before day 160
    assert planner.fail_rate(leg, "X", 1440, 160) == 0.0                     # its event is on day 160: not known yet
