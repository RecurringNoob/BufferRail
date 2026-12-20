# Fog Mode (BufferRail)

**Will your train connection hold?** Fog Mode estimates the probability of missing each connection on Indian trains, recommends how much gap to leave, and ranks alternative trains. It is built from 28.2 million real stop-level delay records and tested against months it never saw.

Built for Winter Hacks (Dec 17 to 20, 2026) by [RecurringNoob](https://github.com/RecurringNoob) and [Utk-858](https://github.com/Utk-858).

| | |
| --- | --- |
| Live app | https://main.d34hwzyytjne0x.amplifyapp.com |
| API | https://0gsgt17qp9.execute-api.ap-south-1.amazonaws.com (`/v1/health`) |
| Demo video | _add link_ |
| Method, results, API | [docs/](docs/README.md) |

---

## The problem

A timetable says a 30-minute change is fine. It does not say how often the first train is late enough to break it. In winter fog on the Delhi to Howrah corridor, trains are often very late: at Kanpur Central (CNB), about 40% of runs in our data arrive 30 minutes or more behind schedule. A traveller with a tight connection has no way to know how risky it is, how much gap to leave, or what to fall back on. An average delay is not the chance of missing this particular connection.

## What it does

For a trip of 2 to 4 legs, Fog Mode returns:

- **Miss risk** for every connection and the chance the whole trip holds, each with an interval.
- **An advised gap**: the smallest slack that keeps risk within your limit (default 10%).
- **Ranked alternatives** for the last leg. Your planned train is always shown so you can compare.
- **Replay**: pick a past date and see what the model would have said using only earlier data, then what actually happened.
- **"My train is running late"**: enter a station before the change and how late the train is there. The risk updates. This is the input that mattered most in testing.
- **Provenance in every answer**: the history window it used and the data sources, so an answer can be checked.

## Results at a glance

Backtests are weekly and expanding: each week is scored using only earlier data, through the same code path the API runs. Full tables and the experiments that failed are in [docs/evaluation.md](docs/evaluation.md).

| Question | Result |
| --- | --- |
| Does a traveller's reported delay help? | Yes. Brier fell 0.026 to 0.039 in all four CNB runs (Dec 2025, Nov 2026), about 32 to 43% at each of five stations, and 34% on held-out January 2026. |
| Does the advised gap hold? | On January 2026, held out and run once on a rule fixed in advance, 4.4% of advised gaps failed (interval 3.6 to 5.3%, 2,948 cases at CNB, DDU, LKO) against a 10% target. January was an easy month, so it does not separate the rules. On the seven winter months used to choose the rule, it failed 9.5% pooled (in sample). |
| What did not work? | Fog from reanalysis weather, recency weighting, recent junction delays and a fixed calibration correction all looked good where tuned and did not hold on a new winter. They are off, and documented. |

Why the reported delay works: delay one stop upstream explains about 89% of the variance in delay at CNB, against 42 to 47% from a train's own average.

## How it works

1. **Each past service date is one scenario.** A connection fails when the first train's arrival delay, minus any lateness of the onward train leaving (never below zero), is more than the slack left after the minimum transfer time. Pairing the two trains by date keeps shared bad days together.
2. **Thin history is handled openly.** With fewer than 30 shared dates the engine samples each train independently and labels the result low data.
3. **A reported delay conditions the first train.** It takes the past delay between the reported stop and the change station and adds the reported delay, keeping the date pairing. With fewer than 20 usable past runs the report is ignored and the response says so.
4. **The advised gap is solved at a tighter risk than the limit** (0.7 times the limit, 0.5 in December and January), because trips in worse weeks fail more often than the average. The response includes `advice_limit` so the page can say exactly what the gap was solved for.

Details, a worked example and the limits of each step: [docs/methodology.md](docs/methodology.md).

## Architecture

```mermaid
flowchart LR
    U[Traveller's browser] --> A[AWS Amplify Hosting<br/>static page]
    U -->|HTTPS| G[API Gateway<br/>HTTP API]
    G --> L[AWS Lambda<br/>Python 3.12 + NumPy layer<br/>planner and risk engine]
    L --> D[(DynamoDB<br/>delay stats, timetable,<br/>departures)]
    P[Delay parquet files<br/>pjay-in/indian-railways-delays] --> I[scripts/ingest.py]
    I --> D
    I -.-> S[(S3 data lake<br/>versioned, private)]
    L --> X[AWS X-Ray + CloudWatch Logs]
    B[AWS Budgets<br/>cost alert]
```

The risk engine is a pure function over per-train delay history, so each request is a small NumPy computation. That is why Lambda and on-demand DynamoDB fit: the stack scales to zero when idle and costs close to nothing. The same store code runs against DynamoDB or a local file, so the complete API also runs on a laptop with no AWS access. More in [docs/architecture.md](docs/architecture.md).

### AWS services used (`ap-south-1`)

| Service | Role |
| --- | --- |
| AWS Lambda | The API: one Python 3.12 function (1024 MB) with a NumPy layer, X-Ray active tracing |
| Amazon API Gateway (HTTP API) | `/v1/health`, `/v1/stations`, `/v1/assess`, `/v1/replay` |
| Amazon DynamoDB | Four on-demand tables (`DelayStats`, `Timetable`, `Departures`, `FogState`) holding the serving data, loaded with real delay history for CNB, DDU and LKO |
| AWS Amplify Hosting | The static web app |
| Amazon S3 | Versioned, private data lake bucket for ingest output (not on the request path) |
| AWS X-Ray, Amazon CloudWatch Logs | Request tracing; function logs with one-week retention |
| AWS Budgets | Monthly cost alert |
| AWS CDK (open source, Python) | The whole stack as code in `infra/`; `cdk deploy` creates it and `cdk destroy` removes it |
| boto3, moto (open source) | The DynamoDB store, and tests of it against mocked AWS |

## Try it

**Live:** open the app, use one of the CNB presets, then press Replay.

**API example:**

```bash
curl -s -X POST https://0gsgt17qp9.execute-api.ap-south-1.amazonaws.com/v1/assess \
  -H 'content-type: application/json' \
  -d '{"date": "2026-12-22", "legs": [{"train": "TRAIN_A", "from": "ORIGIN", "to": "CNB"}, {"train": "TRAIN_B", "from": "CNB", "to": "DEST"}]}'
```

`scripts/find_trips.py CNB` lists connections with enough history and prints the train numbers to substitute above. Every field of the request and response is in [docs/api.md](docs/api.md).

**With a reported delay:** add `"current": {"station": "UPSTREAM", "delay_min": 45}`, where `station` is a stop of the first train before the change station. The response has `current_report` with `used` and `history_days`. An optional `"onward"` report works the same way for the second train; its effect is small.

**Locally, on synthetic data (no downloads, no AWS):**

```bash
pip install -r requirements-dev.txt
python -m pytest -q
python scripts/make_sample_data.py
python scripts/ingest.py "build/sample/*.parquet" --synthetic
python scripts/serve.py        # http://localhost:8000, try 90001 AAA BBB then 90002 DDD
```

**On real data:**

```bash
pip install huggingface_hub
hf download pjay-in/indian-railways-delays --repo-type dataset --local-dir data/raw
python scripts/ingest.py "data/raw/**/*.parquet" --stations CNB,DDU,LKO
python scripts/serve.py
```

## Reproduce the results

Everything in [docs/evaluation.md](docs/evaluation.md) comes from two scripts, and the raw outputs are saved in `docs/results/` and `docs/logs/`.

```bash
# from the raw parquet files
python scripts/backtest.py "data/raw/**/*.parquet" --stations CNB --month 2026-11 --report-stops 3
# from the ingested store alone, no raw files
python scripts/store_backtest.py build/store.json.gz --station DDU --month 2026-11 --report-stops 3
```

The January 2026 rule was written down before it was run: [pre-registration](docs/logs/2026-12-19-jan2026-preregistration.md).

## Deploy

From a Python 3.12 virtual environment with the AWS CLI configured for `ap-south-1`:

```bash
pip install -r infra/requirements.txt
./scripts/build_layer.sh
cd infra
npx aws-cdk bootstrap
npx aws-cdk deploy -c budget_email=you@example.com -c budget_usd=2
cd ..
python scripts/ingest.py "data/raw/**/*.parquet" --stations CNB,DDU,LKO --dynamo
```

Then set `window.API_URL` in `web/config.js` to the `ApiUrl` stack output, zip `web/` (`index.html` and `config.js` at the archive root) and upload it to AWS Amplify Hosting.

## Limits, stated up front

- **One corridor.** Results are at CNB, DDU and LKO (with PRYJ and TDL seen through CNB trains), all on the Delhi to Howrah line. Other corridors are untested.
- **Reports are simulated.** The reported-delay gains replay each run's actual delay as if a traveller had reported it. We have not collected real reports.
- **January 2026 was an easy month.** The advised-gap rule passed, but even no extra margin would have passed (8.9%). Winter 2026-27 is the next real test.
- **The gap factor is untested with a reported delay.** A [check](docs/logs/2026-12-19-reports-buffer.md) is written but its result is not recorded yet.
- **Long advised gaps.** The median is about 98 minutes at factor 0.7 and 167 in January at 0.5. That is the price of keeping the failing share near the target.
- **Older data has no cancellations** and drops runs over 12 hours late, so tail risk is a lower bound.
- **Not built:** weather conditioning (tested, no gain), Bedrock text parsing, Step Functions, station changes between legs, a category or region fallback for trains with no history. CORS is `*` and there is no API throttling yet.
- **The page is plain HTML**, not a React app.

## Repository

| Path | What |
| --- | --- |
| `services/engine/risk.py` | Date-paired Monte Carlo risk engine, NumPy only |
| `services/common/` | Planner (itinerary, alternatives, replay, reported delay) and the local and DynamoDB store |
| `services/api/handler.py` | Lambda handler for the four routes |
| `scripts/ingest.py` | Delay parquet files to serving items; derives the timetable from them |
| `scripts/backtest.py`, `scripts/store_backtest.py` | Weekly expanding-window backtests, with a check that advised gaps hold |
| `scripts/eda_features.py` | Feature analysis on the raw delay files |
| `scripts/fog_test.py`, `fog_transfer.py`, `recent_test.py`, `fetch_weather.py` | The negative-result experiments |
| `scripts/find_trips.py` | Lists connections with enough shared history, to pick demo trips |
| `scripts/serve.py` | Local server for `web/` and the API |
| `web/` | Static page: presets, one-click replay, 2 to 4 leg builder, report fields |
| `infra/` | AWS CDK stack (`FogModeStack`) |
| `tests/` | Engine, planner, ingest, service and backtest tests |
| `docs/` | Method, evaluation, API, architecture, data findings, and dated work logs |

## Documentation

Start at [docs/README.md](docs/README.md). The short version:

- [Methodology](docs/methodology.md): how a probability is produced, with a worked example.
- [Evaluation](docs/evaluation.md): protocol, every headline result, the failures, and threats to validity.
- [API reference](docs/api.md): requests, responses and errors.
- [Architecture](docs/architecture.md): components, data model, known limits in the code.
- [Data findings](docs/data-findings.md) and [model experiments](docs/model-experiments.md).
- [Work logs](docs/logs/): what was done and decided each day.

## Data attribution

- Historical train delays: [pjay-in/indian-railways-delays](https://huggingface.co/datasets/pjay-in/indian-railways-delays) (CC BY 4.0)
- Optional station names reference: [SamAi0/TrackingTraain](https://github.com/SamAi0/TrackingTraain) (MIT)
