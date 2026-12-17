import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import backtest, ingest, make_sample_data  # noqa: E402
from common.planner import Planner  # noqa: E402
from common.store import DynamoStore  # noqa: E402

LEGS = [{"train": "90001", "from": "AAA", "to": "BBB"}, {"train": "90002", "from": "BBB", "to": "DDD"}]


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    d = tmp_path_factory.mktemp("sample")
    make_sample_data.write(d)
    return pd.read_parquet(d / "old.parquet"), pd.read_parquet(d / "new.parquet")


def prepared(tmp_path, old, new):
    old.to_parquet(tmp_path / "old.parquet")
    new.to_parquet(tmp_path / "new.parquet")
    return ingest.prepare(ingest.load([str(tmp_path / "*.parquet")]))


def moved(frame, train, minutes):
    out = frame.copy()
    hit = (out.train_number == train) & (out.station_code == "BBB")
    out.loc[hit, "scheduled_departure"] += pd.Timedelta(minutes=minutes)
    return out


def test_replay_uses_the_schedule_of_its_date(tmp_path, files):
    old, new = files
    planner = Planner(ingest.build(prepared(tmp_path, old, moved(new, "90002", 45))))
    said = planner.replay({"date": "2026-01-20", "legs": LEGS})
    assert said["known_then"]["connections"][0]["slack_min"] == 60
    assert said["outcome"][0]["departed"].startswith("2026-01-20 13:")
    assert planner.assess({"date": "2026-12-22", "legs": LEGS})[0]["connections"][0]["slack_min"] == 105


@pytest.mark.parametrize("weekday", range(7))
def test_weekly_onward_train_is_found(tmp_path, files, weekday):
    old, new = files
    keep = lambda f: f[(f.train_number != "90002") | (pd.to_datetime(f.start_date).dt.dayofweek == weekday)]
    planner = Planner(ingest.build(prepared(tmp_path, keep(old), keep(new))))
    said, legs = planner.assess({"date": "2026-12-21", "legs": LEGS})  # a Monday
    assert date.fromordinal(legs[1]["start"]).weekday() == weekday
    assert said["connections"][0]["slack_min"] == 60 + 1440 * weekday


@pytest.mark.parametrize("month", ["2026-01", "2026-12"])  # without and with cancellation history
def test_backtest_matches_the_api(tmp_path, files, month):
    df = prepared(tmp_path, *files)
    res = backtest.run(df, ["BBB"], month)
    assert len(res)
    planner = Planner(ingest.build(df))
    for row in res.iloc[::7].itertuples():
        legs = [{"train": row.train_a, "from": "AAA", "to": "BBB"}, {"train": row.train_b, "from": "BBB", "to": "DDD"}]
        said, _ = planner.assess({"date": str(date.fromordinal(row.day)), "legs": legs}, cutoff=row.cutoff)
        assert said["connections"][0]["p_miss"] == row.model
    assert "slices" in backtest.slices(res, min_n=1)


def test_dynamo_reload_removes_stale_rows(tmp_path, files, monkeypatch):
    moto = pytest.importorskip("moto")
    import boto3
    old, new = files
    for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(key, "test")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-south-1")
    names = {t: t for t in ("delay_stats", "timetable", "departures")}
    with moto.mock_aws():
        for name in names:
            boto3.client("dynamodb").create_table(
                TableName=name, BillingMode="PAY_PER_REQUEST",
                KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
                AttributeDefinitions=[{"AttributeName": a, "AttributeType": "S"} for a in ("pk", "sk")])
        store = DynamoStore(names)
        store.put_all(ingest.build(prepared(tmp_path, old, new)))
        store.put_all(ingest.build(prepared(tmp_path, moved(old, "90003", 45), moved(new, "90003", 45))))
        assert [sk for sk, _ in store.query("departures", "ST#BBB")] == [
            "DEP#1210#90001", "DEP#1300#90002", "DEP#1545#90003"]
