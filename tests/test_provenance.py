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
