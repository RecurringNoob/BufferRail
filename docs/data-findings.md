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

## Not yet checked (needs your files or network)

- Hugging Face is not reachable from this workspace, so neither delay config has been profiled. Once downloaded, run `python scripts/profile_delays.py "<older files glob>" "<newer files glob>" --stations CNB,DDU`.
- Iowa Mesonet (METAR) is not on this workspace's allowed domains. Check winter coverage near the main junctions from your machine.

## Delay dataset (from the dataset card, files not yet profiled)

- **No intermediate departure delay in the older config.** It gives departure delay only at the origin. Ingest uses the arrival delay as a stand-in at other stops. This affects both predictions and backtest labels for last winter; say so in the writeup.
- Runs in the older config with any delay over 12 hours are dropped, and premium trains have an empty category.
- The newer config's `start_date` values begin around Oct 2026. Cancellation rates come only from it (at least 20 runs).
- The data carries scheduled timestamps per stop, so ingest derives halts, day offsets and running weekdays from it. The timetable repo is only needed for station names (`--names`).
