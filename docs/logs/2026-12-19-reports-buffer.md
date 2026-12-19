# 2026-12-19: advised gap with a reported delay (check to run)

**Open question.** The advised gap factor (0.7, and 0.5 in December and January) was chosen and checked on
connections without a traveller report, at limit 0.10. With a report the probabilities are conditional on how late
the train already is, and the gap is still solved at `limit * factor`. Whether that gap fails near the target is
not yet known.

`scripts/store_backtest.py --report-stops K` now simulates a report from the run's own delay K stops before the
junction and prints, on the cases where a report is usable: Brier without and with the report, and the advised
gap's failing share and median gap with and without it on the same cases, split by how late the train was reported.

Run (from the store, no raw files), for each month and station already used:

```bash
python scripts/store_backtest.py build/store.json.gz --station CNB --month 2026-01 --report-stops 3
```

The January 2026 run was already spent on the rule as written, so read January only descriptively; use the seven
winter months (Oct, Nov, Dec 2025, Feb 2026, Oct, Nov, Dec 2026) to judge, and December separately.

**Result:** not run yet. Record it here, with the number of cases, whatever it shows. If the gap given a report fails
clearly above 10% (or far below, meaning needlessly long), the options are a different factor when a report is used,
or no factor change; either would be chosen on the seven months and tested on winter 2026-27.

Tested on synthetic data only (the CLI runs and the columns are filled); no real numbers.
