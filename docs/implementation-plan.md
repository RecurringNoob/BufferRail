# Implementation plan, Dec 17 to 20

Design: [architecture.md](architecture.md). Finding IDs (F1 to F9) are defined there.
The milestone that decides everything: **a real-data risk number behind a deployed API by the end
of Dec 18.** Confirm the submission cut-off time before planning Dec 20.

## Done (as of `e0c01af`)

- [x] Risk engine with hand-computed unit tests (15 tests pass, including service tests)
- [x] Planner, API handler, local server, static page
- [x] Ingest, synthetic sample data, backtest with three baselines and buffer check
- [x] CDK stack that synthesizes; timetable repository checked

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

Status: F1, F2, F4 and F5 are fixed and tested on synthetic data. The DynamoDB load waits for the
deploy. The December backtest needs the real files.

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

- [ ] Choose preset trips from data before January 2026; add one-click replay to the page
- [ ] Always keep the planned train in the alternatives (F9)
- [ ] Align replay outcome and cutoff with the engine (F7); label or fix the trip interval (F8)
- [ ] Return training cutoff and sources used in each response
- [ ] Freeze choices, then run the January 2026 backtest once and report it with intervals
- [ ] Lock CORS, add throttling and an error alarm; upload `web/` to Amplify
- [ ] Load test warm and cold; publish p50, p95 and cost per 1,000 assessments. A busy junction
      loads every departing train before the 20-candidate cap, so test one

## Step 4: only if Step 3 is finished

In order: category and region fallback with tuned `k`; fog conditioning with METAR labels and a
forecast poller; two more presets; Bedrock parse and explain; Step Functions; live-status adapter.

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
| No fog labels in the delay data | METAR or reanalysis proxy; drop fog if December does not improve |
| Bedrock not enabled or over quota | Form and template stay the default |
| Is the newer config still updated daily, and where does it start? | Answer during profiling |
| Which junctions have a usable METAR nearby? | Check before any fog work |
| Are public datasets and existing libraries allowed by the rules? | Confirm on the event page |
| Submission cut-off time on Dec 20 | Confirm on the event page |
