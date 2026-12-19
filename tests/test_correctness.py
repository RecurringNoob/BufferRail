import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import backtest, ingest, make_sample_data  # noqa: E402
import common.planner as planner_module  # noqa: E402
from common.planner import Planner  # noqa: E402
from common.store import DynamoStore  # noqa: E402
from engine.risk import Connection, Series, assess_connection, assess_trip  # noqa: E402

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


def test_backtest_picks_pairs_from_earlier_data_only(tmp_path, files):
    old, new = files
    later = new[new.train_number == "90003"].assign(train_number="90009")  # starts after the test month
    res = backtest.run(prepared(tmp_path, old, pd.concat([new, later])), ["BBB"], "2026-01")
    assert len(res) and "90009" not in set(res.train_b)


@pytest.mark.parametrize("limit", [0.06, 0.10, 0.30])
def test_calibrated_buffer_keeps_shown_risk_within_limit(limit):
    delays = np.arange(200)
    a, b = Series(np.arange(200), delays, delays), Series(np.arange(200), delays * 0, delays * 0)
    cal = planner_module.LEGACY_CALIBRATION
    buffer = assess_connection(Connection(a, b, 30.0), 10, limit, calibration=cal).buffer_min
    assert assess_connection(Connection(a, b, buffer), 10, limit, calibration=cal).p_miss <= limit
    assert assess_connection(Connection(a, b, buffer - 1), 10, limit, calibration=cal).p_miss > limit


def test_calibration_floor_and_single_connection_trip():
    days = np.arange(100)
    zero = Series(days, days * 0, days * 0)
    cal = planner_module.LEGACY_CALIBRATION
    c = Connection(zero, zero, 600.0, p_cancel=0.02)
    r = assess_connection(c, 10, 0.03, calibration=cal)
    assert r.buffer_min is None and 0.01 < r.p_delay < 0.03
    trip = assess_trip([c], 10, calibration=cal)
    assert trip.p_success == pytest.approx(1 - trip.connections[0].p_miss)
    assert trip.ci_low <= trip.p_success <= trip.ci_high


def test_recency_weights_follow_the_trip_date_and_default_to_off(tmp_path, files, monkeypatch):
    old, new = files
    planner = Planner(ingest.build(prepared(tmp_path, old, new)))
    req = {"date": "2026-12-22", "legs": LEGS}
    plain = planner.assess(req)[0]
    assert plain["connections"][0]["p_miss"] == planner.assess(req)[0]["connections"][0]["p_miss"]
    a = planner.leg(LEGS[0], on=date(2026, 12, 22))
    assert planner.series(a, "BBB", "a", a["arr_off"], date(2026, 12, 22).toordinal(), None).w is None
    monkeypatch.setattr(planner_module, "HALF_LIFE", 30.0)
    s = planner.series(a, "BBB", "a", a["arr_off"], date(2026, 12, 22).toordinal(), None)
    age = date(2026, 12, 22).toordinal() - s.dates
    assert np.allclose(s.w, 0.5 ** (np.maximum(age, 0) / 30.0)) and s.w.max() <= 1.0
    weighted = planner.assess(req)[0]["connections"][0]
    assert 0.0 <= weighted["p_miss"] <= 1.0 and weighted["interval"][0] <= weighted["p_miss"] <= weighted["interval"][1]


def current(delay, station="AAA"):
    return {"station": station, "delay_min": delay}


def test_reported_delay_moves_the_risk_and_skips_the_correction(tmp_path, files):
    old, new = files
    planner = Planner(ingest.build(prepared(tmp_path, old, new)))
    req = {"date": "2026-12-22", "legs": LEGS}
    none = planner.assess(req)[0]
    late = planner.assess({**req, "current": current(150)})[0]
    on_time = planner.assess({**req, "current": current(0)})[0]
    assert none["current_report"] is None
    assert late["current_report"]["used"] and late["current_report"]["history_days"] >= planner_module.MIN_REPORT
    assert on_time["connections"][0]["p_miss"] < none["connections"][0]["p_miss"] < late["connections"][0]["p_miss"]
    assert late["connections"][0]["p_miss"] > 0.7  # 150 min late with 60 min of slack; the onward train is late on some of those days too
    # no correction on a conditional estimate: the shown risk equals the raw engine's
    a = planner.leg(LEGS[0], on=date(2026, 12, 22))
    b = planner.leg(LEGS[1], earliest=a["arr"])
    rs = planner.report_series(a, current(0), date(2026, 12, 22).toordinal(), None)
    conn, _ = planner.connection(a, b, True, date(2026, 12, 22).toordinal(), None, rs)
    raw = assess_connection(conn, 10.0, 0.10, n_boot=500).p_miss
    assert on_time["connections"][0]["p_miss"] == pytest.approx(raw, abs=0.05)
    assert on_time["alternatives"]  # alternatives are built from the same conditional arrival


def test_report_is_ignored_when_history_is_too_thin(tmp_path, files, monkeypatch):
    old, new = files
    planner = Planner(ingest.build(prepared(tmp_path, old, new)))
    req = {"date": "2026-12-22", "legs": LEGS}
    monkeypatch.setattr(planner_module, "MIN_REPORT", 10 ** 6)
    said = planner.assess({**req, "current": current(150)})[0]
    assert said["current_report"]["used"] is False and said["current_report"]["history_days"] == 0
    assert said["connections"][0]["p_miss"] == planner.assess(req)[0]["connections"][0]["p_miss"]


@pytest.mark.parametrize("bad", [current(150, "CCC"), current(150, "ZZZ"), current(150, "BBB"),
                                 {"station": "AAA"}, {"station": "AAA", "delay_min": "soon"}, current(5000)])
def test_bad_reports_are_rejected(tmp_path, files, bad):
    old, new = files
    planner = Planner(ingest.build(prepared(tmp_path, old, new)))
    with pytest.raises(planner_module.BadRequest):
        planner.assess({"date": "2026-12-22", "legs": LEGS, "current": bad})


ONWARD_TRAINS = {"91001": [("AAA", None, 360), ("BBB", 720, 730), ("CCC", 900, None)],
                 "91002": [("EEE", None, 600), ("BBB", 770, 780), ("DDD", 1200, None)]}
ONWARD_LEGS = [{"train": "91001", "from": "AAA", "to": "BBB"}, {"train": "91002", "from": "BBB", "to": "DDD"}]


def onward_planner(tmp_path, monkeypatch):
    monkeypatch.setattr(make_sample_data, "TRAINS", ONWARD_TRAINS)
    old = make_sample_data.frame(pd.date_range("2025-12-01", "2026-01-31"), False, 1)
    new = make_sample_data.frame(pd.date_range("2026-10-10", "2026-12-15"), True, 2)
    return Planner(ingest.build(prepared(tmp_path, old, new)))


def test_onward_report_moves_the_risk_both_ways(tmp_path, monkeypatch):
    planner = onward_planner(tmp_path, monkeypatch)
    req = {"date": "2026-12-22", "legs": ONWARD_LEGS}
    none = planner.assess(req)[0]
    late = planner.assess({**req, "onward": {"station": "EEE", "delay_min": 150}})[0]
    on_time = planner.assess({**req, "onward": {"station": "EEE", "delay_min": 0}})[0]
    assert none["onward_report"] is None and late["onward_report"]["used"]
    assert late["onward_report"]["history_days"] >= planner_module.MIN_REPORT
    # the onward train leaving 150 minutes late saves the connection; leaving on time does not
    assert late["connections"][0]["p_miss"] < none["connections"][0]["p_miss"] <= on_time["connections"][0]["p_miss"] + 1e-9
    assert late["connections"][0]["p_miss"] < 0.1  # A can still be later than 150 min on its worst days
    both = planner.assess({**req, "current": {"station": "AAA", "delay_min": 150},
                           "onward": {"station": "EEE", "delay_min": 150}})[0]
    assert both["current_report"]["used"] and both["onward_report"]["used"]
    assert both["connections"][0]["p_miss"] < planner.assess({**req, "current": {"station": "AAA", "delay_min": 150}}
                                                             )[0]["connections"][0]["p_miss"]


@pytest.mark.parametrize("bad", [{"station": "BBB", "delay_min": 5}, {"station": "DDD", "delay_min": 5},
                                 {"station": "ZZZ", "delay_min": 5}, {"station": "EEE"}, {"station": "EEE", "delay_min": 9999}])
def test_bad_onward_reports_are_rejected(tmp_path, monkeypatch, bad):
    planner = onward_planner(tmp_path, monkeypatch)
    with pytest.raises(planner_module.BadRequest):
        planner.assess({"date": "2026-12-22", "legs": ONWARD_LEGS, "onward": bad})


def test_onward_train_that_starts_at_the_change_station_cannot_be_reported(tmp_path, files):
    old, new = files
    planner = Planner(ingest.build(prepared(tmp_path, old, new)))
    with pytest.raises(planner_module.BadRequest):  # 90002 starts at BBB: no earlier stop exists
        planner.assess({"date": "2026-12-22", "legs": LEGS, "onward": {"station": "AAA", "delay_min": 30}})


def test_buffer_limit_lengthens_the_buffer_and_leaves_probabilities_alone():
    delays = np.arange(200)
    a, b = Series(np.arange(200), delays, delays), Series(np.arange(200), delays * 0, delays * 0)
    c = Connection(a, b, 60.0, p_cancel=0.02)
    base = assess_connection(c, 10, 0.10)
    same = assess_connection(c, 10, 0.10, buffer_limit=0.10)
    tight = assess_connection(c, 10, 0.10, buffer_limit=0.07)
    assert same.buffer_min == base.buffer_min and tight.p_miss == base.p_miss and tight.p_delay == base.p_delay
    assert tight.buffer_min > base.buffer_min
    assert assess_connection(Connection(a, b, tight.buffer_min, 0.02), 10, 0.10).p_miss <= 0.07
    assert assess_connection(Connection(a, b, tight.buffer_min - 1, 0.02), 10, 0.10).p_miss > 0.07
    trip = assess_trip([c], 10, 0.10, buffer_limit=0.07)
    assert trip.connections[0].buffer_min == tight.buffer_min


def test_planner_shows_raw_risk_and_advises_the_gap_at_the_december_factor(tmp_path, files):
    old, new = files
    planner = Planner(ingest.build(prepared(tmp_path, old, new)))
    day = date(2026, 12, 22)
    shown = planner.assess({"date": day.isoformat(), "legs": LEGS})[0]["connections"][0]
    a = planner.leg(LEGS[0], on=day)
    b = planner.leg(LEGS[1], earliest=a["arr"])
    conn, _ = planner.connection(a, b, True, day.toordinal(), None)
    raw = assess_connection(conn, 10.0, 0.10, buffer_limit=0.10 * planner_module.buffer_factor(day))
    assert planner_module.CALIBRATION is None
    assert shown["p_miss"] == pytest.approx(raw.p_miss)
    assert shown["recommended_slack_min"] == raw.buffer_min
    plain = assess_connection(conn, 10.0, 0.10).buffer_min
    assert raw.buffer_min is None or (plain is not None and raw.buffer_min >= plain)  # None: no gap reaches the tighter risk
    assert planner.assess({"date": day.isoformat(), "legs": LEGS})[0]["advice_limit"] == pytest.approx(0.10 * planner_module.buffer_factor(day))


def test_report_kernel_is_off_by_default_and_ignored_for_a_report_outside_the_history(tmp_path, files, monkeypatch):
    old, new = files
    planner = Planner(ingest.build(prepared(tmp_path, old, new)))
    day = date(2026, 12, 22).toordinal()
    a = planner.leg(LEGS[0], on=date(2026, 12, 22))
    assert planner_module.REPORT_BANDWIDTH is None
    assert planner.report_series(a, current(60), day, None).w is None
    monkeypatch.setattr(planner_module, "REPORT_BANDWIDTH", 40)
    weighted = planner.report_series(a, current(60), day, None)
    assert weighted.w is not None and len(weighted.w) == len(weighted.arr) and weighted.w.min() > 0
    assert planner.report_series(a, current(1000), day, None).w is None  # nothing like it in the history


def test_buffer_factor_follows_the_month_of_the_trip():
    assert planner_module.BUFFER_FACTOR == 0.7 and planner_module.BUFFER_FACTOR_BY_MONTH == {12: 0.5, 1: 0.5}
    for month in (12, 1):
        assert planner_module.buffer_factor(date(2026, month, 15)) == 0.5
    for month in (2, 3, 10, 11):
        assert planner_module.buffer_factor(date(2026, month, 15)) == 0.7


def test_planner_advises_a_longer_gap_in_december_than_in_february_for_the_same_risk(tmp_path, files):
    old, new = files
    planner = Planner(ingest.build(prepared(tmp_path, old, new)))
    for day, factor in ((date(2026, 12, 22), 0.5), (date(2027, 2, 9), 0.7)):
        shown = planner.assess({"date": day.isoformat(), "legs": LEGS})[0]["connections"][0]
        a = planner.leg(LEGS[0], on=day)
        b = planner.leg(LEGS[1], earliest=a["arr"])
        conn, _ = planner.connection(a, b, True, day.toordinal(), None)
        assert shown["recommended_slack_min"] == assess_connection(conn, 10.0, 0.10, buffer_limit=0.10 * factor).buffer_min
    dec = planner.assess({"date": "2026-12-22", "legs": LEGS})[0]["connections"][0]
    feb = planner.assess({"date": "2027-02-09", "legs": LEGS})[0]["connections"][0]
    # a tighter risk never needs a shorter gap; None means no gap reaches it at all
    assert dec["recommended_slack_min"] is None or (feb["recommended_slack_min"] is not None
                                                    and dec["recommended_slack_min"] >= feb["recommended_slack_min"])
    assert planner.assess({"date": "2027-02-09", "legs": LEGS, "limit": 0.2})[0]["advice_limit"] == pytest.approx(0.14)


def test_store_backtest_with_a_simulated_report(tmp_path, files):
    import store_backtest
    store = ingest.build(prepared(tmp_path, *files))
    path = tmp_path / "store.json.gz"
    store.save(path)
    res = store_backtest.run(str(path), "BBB", "2026-12", report_stops=1)
    assert len(res) and res.cond.notna().any()
    r = res.dropna(subset=["buffer", "buffer_rep"])
    assert len(r) and set(r.broke_rep.unique()) <= {0.0, 1.0}
    assert (r.buffer_rep >= 10).all()
