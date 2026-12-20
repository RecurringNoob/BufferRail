# Fog Mode architecture plan

Dec 17, 2026, updated Dec 18. Describes the target design and how far the code has got.
Status: **Built** (in the repository and tested), **Partial**, **Planned**.
Backtests have been run on real delay data at CNB (Nov and Dec 2025, Nov 2026). `web/config.js` holds a
deployed API URL (committed Dec 18); this document has not checked it, and the deployed code needs the
latest engine and planner for the `current` field to work. What was tried to improve the predictions, and what held up, is in
[model-experiments.md](model-experiments.md).

## Scope

Fog Mode says how likely a train connection is to fail in winter fog and what to do about it.
It is a connection-risk planner with a recommended buffer and ranked alternatives, not a
single-train delay predictor.

| Tier | Scope |
| --- | --- |
| Must build | Per-connection and whole-trip risk with an interval; recommended buffer (default limit 10%); ranked alternatives; replay of a January 2026 date; preset trips chosen from data before January 2026 |
| If time allows | Bedrock trip parsing and explanations; Step Functions pipeline; live-status adapter. Fog conditioning was tested on three sets and did not help, so it is not planned |
| Cut | Alerts and watches, circuit breaker, Athena, gradient-boosted comparison |
| Out of scope | Booking, PNR, fares, seat availability, flights, native app, SMS |

Success criteria:

- January 2026 is reported once, as held out: the advised-gap failing share (4.4%, rule fixed in advance, see
  `docs/logs/2026-12-19-jan2026-preregistration.md`), Brier of the raw model, and the reported-delay gain. The shown
  probabilities are raw; the fixed correction was retired.
- `POST /v1/assess` warm p95 of 500 ms without an LLM and 3 s with one; cold starts reported (target; not measured yet).
- Works with live data switched off, and says which data it used.
- Runs on AWS, deploys from code, ships with a cost estimate.

## Overview

Solid lines exist in code. Dashed lines are planned.

```mermaid
flowchart LR
  subgraph request [Request path]
    W[web/index.html] --> G[API Gateway HTTP API]
    G --> L[API Lambda: handler, planner, risk engine]
    L --> D[(DynamoDB: delay_stats, timetable, departures)]
    L -.-> F[(DynamoDB: fog_state)]
    L -.-> B[Bedrock: parse and explain]
  end
  subgraph data [Data path]
    H[Delay parquet files] --> I[scripts/ingest.py]
    I --> D
    H --> T[scripts/backtest.py]
    I -.-> S[(S3 data lake)]
    P[Forecast poller] -.-> F
  end
```

The risk engine is the only component that produces probabilities. A language model, if added,
only parses and words.

## Components

| Part | Where | Status |
| --- | --- | --- |
| Risk engine (NumPy only) | `services/engine/risk.py` | Built |
| Planner: itinerary, alternatives, replay | `services/common/planner.py` | Built, see [limits](#known-limits-in-the-code) |
| Store: local file or DynamoDB | `services/common/store.py` | Built |
| API | `services/api/handler.py` | Built: health, stations, assess, replay. `/v1/parse` planned |
| Ingest | `scripts/ingest.py` | Partial: no versioning or S3 |
| Backtest | `scripts/backtest.py` | Built: scores the served path; run on real data at CNB. Options `--half-life`, `--report-stops` (`--no-calibration` does nothing now that the correction is retired); `scripts/store_backtest.py` runs the same from the store, with `--report-stops` and a buffer check |
| Experiments | `scripts/fog_test.py`, `fog_transfer.py`, `recent_test.py`, `eda_features.py` | Built: negative results and feature analysis, see [model-experiments.md](model-experiments.md) |
| Frontend | `web/` | Partial: static HTML, up to four legs, three CNB presets with one-click assess and replay, optional field for the train's current delay. Hosted on Amplify by manual upload |
| Infrastructure | `infra/` (CDK, Python) | Partial: synthesizes, not deployed |
| S3 lake, `fog_state` table | `infra/` | Created by the stack, unused |
| CI (GitHub Actions) | none | Planned |
| Forecast poller, Step Functions, Bedrock | none | Planned |

## Risk engine

A connection at station X from train A to train B, with scheduled slack `s` and minimum transfer
time `m`, fails on delay when `arrival_delay_A - max(departure_delay_B, 0) > s - m`.

1. **Pair by date.** Each historical service date is one scenario for every train, shifted by the
   itinerary's day offsets, so shared disruption is captured without a dependence model.
2. **Season filter.** For trips from November to February, use only those months when at least
   30 such runs exist.
3. **Fall back** to independent sampling of the two trains' own histories when they share fewer
   than 30 dates, and label the result low data.
4. **Cancellations** (newer source only, at least 20 runs) multiply in assuming independence:
   `1 - (1 - p_A)(1 - p_B)(1 - q)`. Without coverage the result is delay-only and says so.
5. **Outputs:** miss probability with a bootstrap interval, whole-trip success, and the smallest
   slack that keeps risk under the limit, or none.
6. **Calibration and advised gap:** shown probabilities are raw. A fixed two-parameter correction (fitted on Nov and
   Dec 2025 at CNB) was retired on 19 Dec: over seven winter months it scored worse than the raw model
   (Brier +0.0008). The advised gap is solved at `limit * factor`, where the factor is 0.7, and 0.5 for trips in
   December and January (`buffer_factor`). The response carries `advice_limit`, the risk the gap was solved for,
   and the page words its advice with it. January 2026 was held out and run once on the rule as fixed in advance:
   4.4% of advised gaps failed (target 10% or less), though January was an easy month. The factor was not checked
   with a reported delay. See `docs/logs/2026-12-19-model-update.md`.
7. **Alternatives:** trains leaving X from 6 hours before to 24 hours after A's scheduled
   arrival (20 scored, 6 returned), within-limit ones first by likely arrival.

The draw is seeded from the request, data version and replay cutoff, so answers repeat.

8. **Reported delay (optional).** If the traveller says how late their train already is at an earlier stop,
   train A's arrival delays at the junction become that delay plus what the train added or lost between the
   two stops on each past date (at least 20 past runs needed, else the report is ignored). Only the first
   connection uses it, and the correction in step 6 is not applied. In the backtest, with the report taken
   from the run's actual delay 3 or 6 stops before the junction, Brier improves by 0.026 to 0.039, including
   0.027 and 0.029 on Nov 2026. Weakness: the onward train's delays come from other dates, so a disruption
   that hits both trains at once makes the risk look too high.
   The onward train can be reported the same way (`onward`): its departure delays at the change station become the
   reported delay plus what it added or lost between its earlier stop and the change station. In the backtest it
   is a small effect (Brier change -0.0049 in Dec 2025, -0.0005 in Nov 2026 alone, +0.0025 on top of the
   first-train report); see [model-experiments.md](model-experiments.md).
9. **Recency weighting (optional, off).** `HALF_LIFE` in the planner makes recent dates count more. It helped in
   2025 and not on Nov 2026, so it is off.

Tested and not built: fog conditioning (weather from Open-Meteo reanalysis; no gain on Dec 2025, Nov 2025 or
Dec 2026), recent junction delays, per-feature models (see [model-experiments.md](model-experiments.md)).
Planned, not built: category and region fallback weighted by `n / (n + k)`; pooling per-train tails toward
the category, since the 90th percentile of a train is unstable between months.

## Data

| Source | Role | Caveat |
| --- | --- | --- |
| [Indian Railways delays](https://huggingface.co/datasets/pjay-in/indian-railways-delays), newer config | Cancellation rates, out-of-time check, recent schedule | Starts about Oct 2026. Not profiled |
| Same dataset, older config (Feb 2025 to Feb 2026) | Last winter's delays | Completed runs only, runs over 12 h late dropped, no intermediate departure delay. Not profiled |
| [Timetable repository](https://github.com/SamAi0/TrackingTraain) | Station names (`--names`) | Schedule is otherwise derived from the delay data. See [data findings](data-findings.md) |
| [Airport METARs](https://mesonet.agron.iastate.edu/request/download.phtml?network=IN__ASOS) | Fog labels (planned) | Airports, not stations. Coverage and terms not checked |
| [Open-Meteo](https://open-meteo.com/en/terms) | Forecast and proxy (planned) | Free tier is non-commercial; attribution required |
| [IMD API](https://api.imd.gov.in/public/api_reference.html) | Not used | Terms not confirmed |
| Live status feeds | Not used | Unofficial |

Biases to state in the product and writeup:

- Last winter has no cancellations, so risk from it alone is optimistic.
- Dropped 12-hour runs remove the worst days, so tail risk is a lower bound.
- Older actual times are rebuilt from scheduled time plus delay; some are estimates.
- Arrival delay stands in for departure delay at intermediate stops in the older data.
- A missing record is unknown, never on time.

## Serving data model (as built)

Every item is `{pk, sk, d: <JSON string>}`.

| Table | Key | Holds |
| --- | --- | --- |
| `delay_stats` | `T#<train>` / `S#<station>` | Per-date arrays: day, arrival delay, departure delay, status, source flag |
| `timetable` | `T#<train>` / `META` | Name, category, running weekdays, stops with minute offsets |
| `timetable` | `STATIONS` / `ALL`, `META` / `META` | Station list; data version and date range |
| `departures` | `ST#<station>` / `DEP#<hhmm>#<train>` | Trains leaving a station |
| `fog_state` | `CITY#<id>` / `TS#<valid time>` | Planned; expires by TTL |

## API

| Route | Purpose | Status |
| --- | --- | --- |
| `POST /v1/assess` | `date`, `legs` (2 to 4), `min_transfer`, `limit`, optional `current` and `onward` (`station`, `delay_min` for the first and the onward train). The response carries `current_report` and `onward_report` (`used`, `history_days`) | Built |
| `GET /v1/replay` | Same assessment from earlier events only, plus outcome | Built, has look-ahead (below) |
| `GET /v1/stations?q=` | Search by code or name | Built |
| `GET /v1/health` | Data version and range | Built |
| `POST /v1/parse` | Free text to itinerary | Planned |

Each assessment response carries `data.from`, `data.history_to` (the last day of history used; for a replay, the day before the replay date) and `data.sources` (the datasets the rows came from, or "synthetic sample data"). Intervals carry `interval_basis: "sampling"`: they are bootstrap ranges over past runs and do not include model error on a new winter.

## Known limits in the code

F1 to F4 were reproduced, before the fixes, by [`logs/2026-12-17-repro.py`](logs/2026-12-17-repro.py).

| ID | Limit | Effect |
| --- | --- | --- |
| F1 | Fixed: replay and backtest use the scheduled times stored for that date | The list of stops still comes from the latest run |
| F2 | Fixed: a load deletes rows it does not contain | Loading fewer junctions removes the others; run on real DynamoDB |
| F3 | Fixed: files are read one by one and given the same columns and types | Run on the real delay files (backtests and the CNB load) |
| F4 | Fixed: a later leg is searched over a full week | A long wait is accepted and shown as a large gap |
| F5 | Fixed: the backtest builds legs and connections through the planner | Scores single connections, not whole trips |
| F6 | Fixed: `build_layer.sh` is executable; synth and deploy fail without the layer | Deployed (see the README); the live API's code version is not checked here |
| F7 | Replay outcome ignores a destination cancellation of train B; the cancellation cutoff uses start date, not event date | Fixed: `Planner.outcome` is the one rule for replay and backtest (destination cancellation counts, early departure is not credited), and the cancellation rate cuts by event date as the delay series do |
| F8 | Mixed and independent trip intervals are products or scaled bounds, not a joint bootstrap | Interval can be too narrow or poorly calibrated. Labelled "sampling range" in the API and page; the method is unchanged |
| F9 | Only six ranked rows are returned | Fixed: the planned train is always shown, replacing the last row when it ranks below sixth |

## Reliability, security, observability

- **Now:** read-only Lambda role on the four tables, X-Ray tracing flag, one-week logs, optional
  budget alarm, unhandled errors logged and returned as 500.
- **Before submission:** CORS limited to the frontend origin (currently `*`), API throttling,
  structured logs with a request ID, error alarm, billing alarm confirmed.
- **With data refresh:** write under a new data version and switch the pointer only on success.
- **With fog:** timeouts and retries on the forecast call; fall back to cached forecast, then
  history alone, and say which was used.
- No accounts and no stored personal data.

## Decisions

| Decision | Chosen | Rejected | Tradeoff accepted |
| --- | --- | --- | --- |
| Compute | Lambda, API Gateway | ECS, EKS | Cold starts for no servers and scale to zero |
| Serving data | Precomputed items in DynamoDB | Athena per request | Freshness of the last load for fast key lookups |
| Store | DynamoDB to serve, S3 for history | RDS, Aurora | No request-time joins |
| Model | Delays paired by date, with fallback | Copula, day-severity score, deep model | Dependence only where both trains share dates |
| Language model | Parse and explain only | Model as predictor | Plainer wording, no unverifiable numbers |
| Live status | Deferred | Depending on one feed | No live conditioning at first |
| Hosting | Amplify | Hand-built S3 and CloudFront | Less control, faster setup |
| Pipeline | Script first | Step Functions from day one | More time for the engine |
| Schedule source | Derived from delay data | Open timetable repository | Schedule changes need care (F1) |

## AI layer (planned)

- **Parse:** the model returns JSON in a fixed itinerary schema; the API checks trains, stations
  and running days, and falls back to the form with parsed fields filled in.
- **Explain:** the model sees only the engine's JSON with preformatted numbers. A check rejects
  any number not in it. A template is the default and the fallback.
- User text is data, the model has no side-effect tools, and calls are capped and cached.
- Confirm model access in the region before building.
