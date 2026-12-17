import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ingest, make_sample_data  # noqa: E402

NEWER_ONLY = ["arrival_reported", "run_quality"]


@pytest.fixture(scope="module")
def frames():
    old = make_sample_data.frame(pd.date_range("2026-01-01", "2026-01-05"), False, 1)
    new = make_sample_data.frame(pd.date_range("2026-10-10", "2026-10-14"), True, 2)
    return old, new


def write(d, *frames):
    for name, frame in zip("ab", frames):  # files are read in name order
        frame.to_parquet(d / f"{name}.parquet")
    return [str(d / "*.parquet")]


@pytest.mark.parametrize("old_first", [True, False])
@pytest.mark.parametrize("absent", [True, False])  # columns missing, or present but all null
@pytest.mark.parametrize("stations", [None, ["DDD"]])
def test_mismatched_files_load_in_either_order(tmp_path, frames, old_first, absent, stations):
    old, new = frames
    if absent:
        old = old.drop(columns=NEWER_ONLY)
    df = ingest.prepare(ingest.load(write(tmp_path, *((old, new) if old_first else (new, old))), stations))
    expected = pd.concat(frames)
    if stations:
        expected = expected[expected.train_number.isin(["90002", "90003"])]
    assert len(df) == len(expected)
    assert (df.n == 1).sum() == (expected.arrival_reported.notna()).sum()
    assert ingest.build(df).data["delay_stats"]


def test_differing_types_and_time_zones(tmp_path, frames):
    old, new = frames
    new = new.copy()
    for c in ingest.TIMES:
        new[c] = pd.to_datetime(new[c]).dt.tz_localize("Asia/Kolkata").dt.tz_convert("UTC")
    old = old.assign(train_number=old.train_number.astype(int), arrival_delay_min=old.arrival_delay_min.astype("float64"))
    df = ingest.load(write(tmp_path, old, new), ["DDD"])
    assert set(df.train_number) == {"90002", "90003"}
    at_ddd = df[df.station_code == "DDD"]
    assert set((at_ddd.scheduled_arrival - at_ddd.start_date).dt.total_seconds() // 60) == {1200, 1260}


def test_missing_required_column_is_named(tmp_path, frames):
    old, new = frames
    with pytest.raises(SystemExit, match="departure_delay_min"):
        ingest.load(write(tmp_path, old.drop(columns=["departure_delay_min"]), new))


def test_newer_row_without_arrival_reported_stays_newer(tmp_path, frames):
    old, new = frames
    new = new.astype({"arrival_reported": "boolean"})
    row = new.index[(new.train_number == "90002") & (new.station_code == "DDD")][0]
    new.loc[row, ["arrival_reported", "arrival_delay_min", "departure_delay_min"]] = pd.NA
    new.loc[row, "status"] = "diverted"
    df = ingest.prepare(ingest.load(write(tmp_path, old, new)))
    hit = df[(df.train_number == "90002") & (df.station_code == "DDD") & (df.status == "diverted")]
    assert hit[["n", "s"]].values.tolist() == [[1, 1]]
