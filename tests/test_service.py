import json, sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ingest, make_sample_data  # noqa: E402
from api import handler as api  # noqa: E402
from engine.risk import Connection, assess_trip  # noqa: E402
from test_risk import S  # noqa: E402

LEGS = [{"train": "90001", "from": "AAA", "to": "BBB"}, {"train": "90002", "from": "BBB", "to": "DDD"}]


@pytest.fixture(scope="module", autouse=True)
def data(tmp_path_factory):
    d = tmp_path_factory.mktemp("sample")
    make_sample_data.write(d)
    api._store = ingest.build(ingest.prepare(ingest.load([str(d / "*.parquet")])), synthetic=True)


def call(route, body=None, query=None):
    r = api.handler({"routeKey": route, "body": json.dumps(body), "queryStringParameters": query}, None)
    return r["statusCode"], json.loads(r["body"])


def test_assess_returns_risk_buffer_and_alternative():
    code, r = call("POST /v1/assess", {"date": "2026-12-22", "legs": LEGS})
    assert code == 200, r
    c = r["connections"][0]
    assert c["slack_min"] == 60 and 0 < c["p_miss"] < 1 and c["cancellation_risk"] is not None
    assert {a["train"] for a in r["alternatives"]} == {"90002", "90003"}
    assert r["data"]["synthetic"] is True


def test_replay_uses_no_later_data_and_reports_outcome():
    code, r = call("GET /v1/replay", query={"date": "2026-01-20", "legs": "90001:AAA:BBB,90002:BBB:DDD"})
    assert code == 200, r
    c = r["known_then"]["connections"][0]
    assert c["history_days"] == 50 and c["cancellation_risk"] is None  # Dec 1 to Jan 19, no later data
    assert r["outcome"][0]["missed"] in (True, False)


@pytest.mark.parametrize("body", [
    {}, {"date": "bad", "legs": LEGS}, {"date": "2026-12-22", "legs": LEGS[:1]},
    {"date": "2026-12-22", "legs": [LEGS[0], {"train": "nope", "from": "BBB", "to": "DDD"}]}])
def test_bad_requests_are_400(body):
    assert call("POST /v1/assess", body)[0] == 400


def test_independent_trip_interval_contains_estimate():
    c = Connection(S(range(20)), S([0] * 20), 18.0)
    t = assess_trip([c, c])
    assert t.ci_low <= t.p_success <= t.ci_high
