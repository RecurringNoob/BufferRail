# Data findings (Dec 17)

## Timetable repo (SamAi0/TrackingTraain), checked against the real files

- **Path.** The README advertises `trains.json` and `stations.json` at the root. They are not there. The usable files are `backend/data/raildrishti/schedules.json` (417,080 stop rows, 5,208 trains, matching the README count) and `stations.json` (GeoJSON). There is no running-days field in either, so "runs on that date" cannot be checked from this source yet.
- **Pass-through rows.** The file lists every station a train passes, not only halts. 12951 Mumbai Rajdhani has 202 rows but only 6 with arrival different from departure (BCT, ST, BRC, RTM, KOTA, NDLS), which is its real halt list. So `dwell > 0` (plus first and last stop) is the halt test. Only 25% of rows are halts. A connection must only be offered at a halt.
- **No stop sequence.** `id` ascends along each route and is used as the order.
- **Missing times.** 22,508 rows (5.4%) have neither arrival nor departure. They are never treated as halts.
- **Duplicates.** 443 exact duplicate rows, removed.
- **Day offsets.** The `day` column is missing on about 5% of rows, so offsets are inferred from the clock wrapping past midnight. The inferred offset agrees with the provided `day` on 94.1% of rows with one, but 246 of 5,191 trains disagree, mostly with the inferred offset ahead by 1 to 3 days. **Open issue:** until checked against known timetables, do not trust overnight connections for those trains.
- **Age.** `isl_wise_train_detail_03082015_v1.csv` at the repo root is a 2015 snapshot. Do not use it. The licence (MIT) covers the repo; the provenance of the schedule data itself is not stated.
- `.env` in that repo is not used.

## Delay dataset, profiled on the real files

Older folder `2025-02-08_2026-02-07`, newer folder `data`. Both have the same 16 columns.

| | Older | Newer |
| --- | --- | --- |
| Rows | 17,522,150 | 10,690,951 |
| Train numbers (approx.) | 4,812 | 11,424 |
| `start_date` | 2025-02-08 to 2026-02-07 | 2026-10-07 to 2026-12-16 |
| Status | `completed` only | `completed` 93.7%, `partially_cancelled` 2.0%, `cancelled` 1.9%, `incomplete` 1.6%, `diverted` 0.6%, `not_started` 0.2% |
| `arrival_reported` | all null | true 63.8%, false 36.0%, null 0.2% |
| `arrival_delay_min` null | 7.1% | 36.2% |
| `departure_delay_min` null | 93.8% | 36.1% |
| `run_quality` | all null | 0 to 3.25, median 0.725, 27.6% below 0.5 |

Timestamps are +05:30. The newer folder has no files for 2026-10-26 and 2026-10-27.

Assumptions checked:

- **Source test: fixed.** About 23,000 newer rows have a null `arrival_reported`, so ingest now decides the source per file.
- **Status strings: match.** `incomplete` and `not_started` rows without delays stay unknown.
- **No intermediate departure delay in older data: consistent** with 93.8% null.
- **`run_quality`: open.** Values go above 1, so it is not a 0 to 1 share. Check its definition before trusting the 0.5 cut.
- **Failure rate: open, likely too high.** Runs without a reported delay, or below the quality cut, leave the denominator, while cancelled and diverted runs stay in the numerator.
- **Partially cancelled and diverted: open.** A row with no delay counts as a failure, but such rows are about as common in completed runs (share with arrival delay: completed 66%, partially cancelled 68%, diverted 76%).

Shared service dates for connecting pairs (10 to 190 min scheduled slack), each source on its own:

| Junction | Source | Pairs | Median dates | At least 30 dates |
| --- | --- | --- | --- | --- |
| CNB | older | 4,811 | 43 | 59% |
| CNB | newer | 24,392 | 9 | 12% |
| DDU | older | 3,029 | 2 | 36% |
| DDU | newer | 32,829 | 2 | 5% |

The engine merges both sources, so real pair counts should be at least the older figures. Enough pairs exist for demo trips.

## Feature analysis at CNB (`scripts/eda_features.py`, Dec 18)

41,870 runs with an arrival delay, 444 trains, Feb 2025 to Dec 16 2026. 40.3% of runs are 30+ minutes late
(median 20 min, 95th percentile 250 min). Full table of findings: [model-experiments.md](model-experiments.md).

- **Category:** very different delay profiles (30+ late: VNDB 15%, RAJ 26%, MEX 35%, SUF 44%, PAS 53%, MEMU 68%,
  TOD 83%; 2,714 rows have no category and a mean delay of 121 min). Each train's own history already
  carries this.
- **Month:** 30+ late share is 40% in Nov 2025, 55% in Dec 2025, 52% in Jan 2026, 47% in Nov 2026 and 35% in
  Dec 2026 (to Dec 16); the April to September months run 27% to 37%.
- **Hour and weekday:** flat, except arrivals 12:00 to 18:00 (49% against 35 to 40%) and Sundays (37% against 39 to 43%).
- **Train history:** the late share is stable (0.90 between halves of a month, 0.68 across winters); the 90th
  percentile is not (0.19 Nov against Dec 2025, 0.50 across winters).
- **Persistence:** a train's delay against its previous run, train average removed: 0.44. Mean of the previous 7
  runs: 0.34. The day explains 11% of delay variance; the daily late share has lag-1 autocorrelation 0.80.
- **Upstream delay:** R² for the delay at CNB is 0.89 from the delay 1 stop before, 0.78 from 3 stops before and 0.63
  from 6 stops before, against 0.42 to 0.47 from the train's own average. Slope about 1.0. This led to the
  reported-delay input.

## Not yet checked

- Iowa Mesonet (METAR) is not on this workspace's allowed domains. Check winter coverage near the main junctions from your machine.

## From the dataset card, not verifiable in the profile

- Runs in the older config with any delay over 12 hours are dropped, and premium trains have an empty category (2.8% of rows are empty).
- The data carries scheduled timestamps per stop, so ingest derives halts, day offsets and running weekdays from it. The timetable repo is only needed for station names (`--names`).
