# Implementation plan, Dec 17 to 20

Design: [architecture.md](architecture.md). Finding IDs (F1 to F9) are defined there.
The milestone that decides everything: **a real-data risk number behind a deployed API by the end
of Dec 18.** Confirm the submission cut-off time before planning Dec 20.

## Done (updated Dec 18)

- [x] Risk engine with hand-computed unit tests (15 tests pass, including service tests)
- [x] Planner, API handler, local server, static page
- [x] Ingest, synthetic sample data, backtest with three baselines and buffer check
- [x] CDK stack that synthesizes; timetable repository checked
- [x] Real delay files profiled; backtests run at CNB for Nov and Dec 2025 and Nov 2026 (see `docs/results/`)
- [x] Prediction experiments: recency weighting, calibration, fog, recent delays, feature analysis ([model-experiments.md](model-experiments.md))
- [x] Reported-delay input: API field, page field, backtest option; Brier gain of 0.026 to 0.039 on real data
- [x] CNB presets with one-click assess and replay on the page, and a deployed API URL in `web/config.js` (Utk-858, Dec 18; not checked here)
- [ ] Not done: redeploy with the latest code, a preset with a reported delay, the reports-plus-advised-gap check ([log](logs/2026-12-19-reports-buffer.md)). January 2026 was run once on 19 Dec.

## Step 1: unblock deploy and real data (Dec 17 night to Dec 18 morning)

Status: the layer (F6) and schema (F3) rows are done and tested on synthetic data, and the delay
files are profiled. Deploy is still open, as are `run_quality` and failure-rate questions in
[data findings](data-findings.md).

| Task | Files | Done when |
| --- | --- | --- |
| Make the layer script executable; fail synth or deploy when the layer is missing (F6) | `scripts/build_layer.sh`, `infra/stacks/fog_stack.py` | `./scripts/build_layer.sh` runs; deploy without a layer stops with a message |
| Deploy the stack with the budget alarm, loaded with sample data | `infra/` | `/v1/health` answers at the public URL |
| Download the delay files and profile both configs | `scripts/profile_delays.py`, `docs/data-findings.md` | Columns, types, status values, date ranges, shared dates per train pair and cancelled share are written down |
| Unify the schema across files, with a test using mismatched columns (F3) | `scripts/ingest.py` | Old and new files load in either order |
| Check the source test (`arrival_reported` not null), status strings and `run_quality` against real rows | `scripts/ingest.py` | Each assumption confirmed or fixed |

If the two configs share too few dates per pair, say so early: it changes the demo trips.

## Step 2: make the numbers correct (Dec 18)

Status: F1, F2, F4 and F5 are fixed and tested. The Nov and Dec 2025 and Nov 2026 backtests have been run on
the real files at CNB. The DynamoDB load waits for the deploy.

| Task | Files | Done when |
| --- | --- | --- |
| Keep scheduled times per date (or per timetable period) and use the one in force on the replay date (F1) | `scripts/ingest.py`, `services/common/planner.py` | Repro F1 reports 60 min, with a test |
| Run the backtest through the same series and season logic as serving (F5) | `scripts/backtest.py`, `services/common/planner.py` | Backtest and API give the same probability for the same connection and cutoff |
| Search a full week for the next run (F4) | `services/common/planner.py` | Weekly-train test passes |
| Delete or version old rows on reload (F2) | `scripts/ingest.py`, `services/common/store.py` | Reload gives no duplicate alternatives |
| Load a few junctions into DynamoDB | `scripts/ingest.py` | A real trip assesses on the deployed API |
| First December 2025 backtest and reliability plot | `scripts/backtest.py` | Table and plot committed, with slice where the model is worst |

Load the remaining trains only after the above works. Loading without `--stations` reads the
whole dataset into memory.

## Step 3: finish the must-build list (Dec 19)

- [x] Preset trips and one-click replay on the page (three CNB presets)
- [ ] Redeploy so the API accepts `current`; add a preset that carries a reported delay (for example 60 minutes late)
      next to the plain one. Check the presets were chosen from data before January 2026
- [x] Always keep the planned train in the alternatives (F9)
- [x] Align replay outcome and cutoff with the engine (F7); label the trip interval (F8, labelled only; a joint bootstrap is not built)
- [x] Return training cutoff and sources used in each response
- [x] Freeze choices, then run the January 2026 backtest once and report it with intervals (done 19 Dec: [model update, section 8](logs/2026-12-19-model-update.md))
- [ ] Lock CORS, add throttling and an error alarm (`web/` is on Amplify)
- [ ] Load test warm and cold; publish p50, p95 and cost per 1,000 assessments. A busy junction
      loads every departing train before the 20-candidate cap, so test one

## Step 4: only if Step 3 is finished

In order: pooled tails by category for sparse trains; two more presets; Bedrock parse and explain; Step Functions;
live-status adapter. Fog conditioning is dropped: three tests found no gain (see model-experiments.md). Next
model candidate: the same train's previous-run delay as an input (correlation 0.44 after removing the train's
average), which needs a daily data refresh and a backtest first.

## Step 5: freeze and submit (Dec 20)

- [ ] Feature freeze well before the cut-off
- [ ] Demo video under three minutes: problem (20 s), live use (50 s), replay of a foggy January
      date (40 s), architecture and an X-Ray view (40 s), calibration, limits and cost (25 s)
- [ ] README runs from a clean clone, with diagram, limits and cost table
- [ ] Attribution: delay dataset, timetable repository, and Open-Meteo and METAR if used
- [ ] Open every submitted link while logged out; keep the stack up and the budget alarm on

The project must be started during Winter Hacks and use AWS services or an AWS open-source project
to be prize-eligible. Submit the repository, writeup and video.

## Cut order

Everything in Step 4, then extra presets. Never cut: the deployed real-data risk number, the
correctness fixes F1 and F5, and the honest calibration report.

## Risks and open questions

| Risk or question | Response |
| --- | --- |
| Too few shared dates per train pair | Independent fallback with a low-data label |
| One reporting month | Resample by date and state the limit |
| No fog labels in the delay data | Reanalysis weather proxy was tried and did not help; fog is not built |
| Bedrock not enabled or over quota | Form and template stay the default |
| Is the newer config still updated daily, and where does it start? | It starts 2026-10-07 and reaches 2026-12-16 when profiled (no files for Oct 26 and 27). Daily freshness not confirmed |
| Which junctions have a usable METAR nearby? | No longer needed: fog is not built |
| Are public datasets and existing libraries allowed by the rules? | Confirm on the event page |
| Submission cut-off time on Dec 20 | Confirm on the event page |
