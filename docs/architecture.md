# Fog Mode architecture plan

Dec 17, 2026. Describes the target design and how far the code (commit `e0c01af`) has got.
Status: **Built** (in the repository and exercised on synthetic data), **Partial**, **Planned**.
Nothing has been run on real delay data or deployed to AWS yet.

## Scope

Fog Mode says how likely a train connection is to fail in winter fog and what to do about it.
It is a connection-risk planner with a recommended buffer and ranked alternatives, not a
single-train delay predictor.

| Tier | Scope |
| --- | --- |
| Must build | Per-connection and whole-trip risk with an interval; recommended buffer (default limit 10%); ranked alternatives; replay of a January 2026 date; preset trips chosen from data before January 2026 |
| If time allows | Fog conditioning; Bedrock trip parsing and explanations; Step Functions pipeline; live-status adapter |
| Cut | Alerts and watches, circuit breaker, Athena, gradient-boosted comparison |
| Out of scope | Booking, PNR, fares, seat availability, flights, native app, SMS |

Success criteria:

- Calibration is reported on January 2026 (reliability curve, Brier score, expected calibration
  error), tuned on December 2025, against three baselines, with a check that buffers hold.
- `POST /v1/assess` warm p95 of 500 ms without an LLM and 3 s with one; cold starts reported.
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
| Backtest | `scripts/backtest.py` | Built: scores the served path; not yet run on real data |
| Frontend | `web/` | Partial: static HTML, two legs, no presets. Hosted on Amplify by manual upload |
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
6. **Calibration:** delay risk is corrected by a two-parameter logistic fit on the November and
   December 2025 backtests (CNB only), before cancellation risk is added. The buffer uses the same
   correction. Shown delay risk stays between about 2% and 96%. A fit on one month alone made the
   other month worse, so the correction is mild (slope 0.86) and is not a fix for December. January
   2026 is not used in the fit.
7. **Alternatives:** trains leaving X from 6 hours before to 24 hours after A's scheduled
   arrival (20 scored, 6 returned), within-limit ones first by likely arrival.

The draw is seeded from the request, data version and replay cutoff, so answers repeat.

Planned, not built: category and region fallback weighted by `n / (n + k)`, and fog weighting of
historical dates using the same fog definition for history and forecast. Fog stays only if it
improves December results.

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
| `POST /v1/assess` | `date`, `legs` (2 to 4), `min_transfer`, `limit` | Built |
| `GET /v1/replay` | Same assessment from earlier events only, plus outcome | Built, has look-ahead (below) |
| `GET /v1/stations?q=` | Search by code or name | Built |
| `GET /v1/health` | Data version and range | Built |
| `POST /v1/parse` | Free text to itinerary | Planned |

To add: training cutoff and sources used in each assessment response.

## Known limits in the code

F1 to F4 were reproduced, before the fixes, by [`logs/2026-12-17-repro.py`](logs/2026-12-17-repro.py).

| ID | Limit | Effect |
| --- | --- | --- |
| F1 | Fixed: replay and backtest use the scheduled times stored for that date | The list of stops still comes from the latest run |
| F2 | Fixed: a load deletes rows it does not contain | Loading fewer junctions removes the others; not yet run on real DynamoDB |
| F3 | Fixed: files are read one by one and given the same columns and types | Not yet run on real files |
| F4 | Fixed: a later leg is searched over a full week | A long wait is accepted and shown as a large gap |
| F5 | Fixed: the backtest builds legs and connections through the planner | Scores single connections, not whole trips |
| F6 | Fixed: `build_layer.sh` is executable; synth and deploy fail without the layer | Not yet deployed |
| F7 | Replay outcome ignores a destination cancellation of train B; the cancellation cutoff uses start date, not event date | Small mismatch between what was said and what is scored |
| F8 | Mixed and independent trip intervals are products or scaled bounds, not a joint bootstrap | Interval can be too narrow or poorly calibrated |
| F9 | Only six ranked rows are returned | The planned train can drop out of the list |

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
