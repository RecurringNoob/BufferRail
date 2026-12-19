# Fog Mode

Connection-risk planner for Indian trains in winter fog: probability of missing each connection, a recommended buffer, and ranked alternatives. A traveller already on the train can also enter how late it is, which cuts the prediction error sharply in backtests. Built for Winter Hacks, Dec 17 to 20, 2026. See the [architecture plan](docs/architecture.md), [implementation plan](docs/implementation-plan.md) and [work logs](docs/logs/).

## Live Deployment (`ap-south-1`)

| Component | Endpoint / Resource | Notes |
| --- | --- | --- |
| Frontend (AWS Amplify Hosting) | https://main.d34hwzyytjne0x.amplifyapp.com | Static web app (`d34hwzyytjne0x`), 3 `CNB` presets + one-click replay |
| API (API Gateway HTTP API) | https://0gsgt17qp9.execute-api.ap-south-1.amazonaws.com | `/v1/health`, `/v1/stations`, `/v1/assess`, `/v1/replay` |
| Compute (AWS Lambda) | `FogModeStack-ApiFn*` | Python 3.12, 1024 MB, NumPy layer, X-Ray active tracing |
| Serving Store (DynamoDB) | `DelayStats`, `Timetable`, `Departures`, `FogState` | Loaded with real `CNB` data (`2025-02-08` to `2026-12-17`, 21,830 items) |
| Data Lake (S3) | `fogmodestack-datalakee54831b2-mxcpoeqbycue` | Versioned bucket (`FogModeStack`) |
| Cost Guardrail (AWS Budgets) | `FogModeStack` Budget | \$2/month limit, 80% email alert |

## Layout

| Path | What |
| --- | --- |
| `services/engine/risk.py` | Date-paired Monte Carlo risk engine, NumPy only |
| `services/common/` | Planner (itinerary, alternatives, replay) and local/DynamoDB store |
| `services/api/handler.py` | `/v1/health`, `/v1/stations`, `/v1/assess` (optional `current` delay report), `/v1/replay` |
| `scripts/ingest.py` | Delay parquet files to serving items; derives the timetable from them |
| `scripts/store_backtest.py` | The same backtest straight from `build/store.json.gz`, no raw parquet, with a buffer check; `--report-stops K` checks the advised gap given a reported delay |
| `scripts/backtest.py` | Weekly expanding-window backtest, three baselines, buffer check. Options `--half-life`, `--report-stops K` (`--no-calibration` is a no-op since the correction was retired) |
| `scripts/eda_features.py` | Feature analysis on the raw delay files for one station |
| `scripts/fog_test.py`, `fog_transfer.py`, `recent_test.py`, `fetch_weather.py` | Negative-result experiments (fog, recent delays) and the weather download |
| `scripts/find_trips.py` | Lists connections with enough shared history, to pick demo trips |
| `scripts/serve.py` | Local server for `web/` and the API |
| `web/` | Static UI with `CNB` presets, one-click replay, 2–4 leg builder; API URL in `config.js` |
| `infra/` | AWS CDK stack (`FogModeStack`) |

## Run locally on sample (synthetic) data

```bash
pip install -r requirements-dev.txt
python -m pytest -q
python scripts/make_sample_data.py
python scripts/ingest.py "build/sample/*.parquet" --synthetic
python scripts/serve.py        # http://localhost:8000, try 90001 AAA BBB then 90002 DDD
```

## Real data

```bash
pip install huggingface_hub
hf download pjay-in/indian-railways-delays --repo-type dataset --local-dir data/raw
python scripts/ingest.py "data/raw/**/*.parquet" --stations CNB,DDU     # start with a few junctions
python scripts/backtest.py "data/raw/**/*.parquet" --stations CNB,DDU --month 2025-12
```

## Using a reported delay

`POST /v1/assess` accepts the train's current delay for the first leg:

```json
{"date": "2026-12-22", "legs": [...], "current": {"station": "NDLS", "delay_min": 45}}
```

`station` must be a stop of the first train before the change station. The response has `current_report` with
`used` and `history_days`. If fewer than 20 past runs have both stops, the report is ignored and `used` is false.
The delay of the onward train can be added the same way, as `"onward": {"station": "LKO", "delay_min": 20}`, with a
stop of that train before the change station (a train that starts at the change station has none). The response
then has `onward_report`. The page has fields for both. Backtest with `python scripts/backtest.py ... --report-stops 3`
and `--report-onward 3`.

## Deploy

From a Python 3.12 virtual environment with AWS CLI configured (`ap-south-1`):

```bash
pip install -r infra/requirements.txt
./scripts/build_layer.sh
cd infra
npx aws-cdk bootstrap
npx aws-cdk deploy -c budget_email=you@example.com -c budget_usd=2
cd ..
python scripts/ingest.py "data/raw/**/*.parquet" --stations CNB --dynamo
```

Then set `window.API_URL` in `web/config.js` to the `ApiUrl` stack output, zip `web/` (`index.html` and `config.js` at the archive root), and upload it to **AWS Amplify Hosting** (manual deploy without Git, or via `aws amplify create-deployment` / `start-deployment`). Region defaults to `ap-south-1`.

## Model experiments

Backtests at CNB (Nov and Dec 2025, Nov 2026) and what was tried: [model-experiments.md](docs/model-experiments.md). The reported delay helped (Brier gain 0.026 to 0.039). Recency weighting, fog, recent delays and re-fitting the correction did not hold up on a new winter.
The fixed correction was retired on Dec 19: shown risk is raw and the advised gap is solved at 0.7 times the limit (0.5 in December and January), see
[the model update](docs/logs/2026-12-19-model-update.md).

## Known gaps

- Fallback for a train with little shared history is independent sampling of its own history only. No category or region fallback; a train with no history at a station returns an error.
- No fog conditioning (tested, no gain), Bedrock, Step Functions or versioned data swap. A reload writes in place, then deletes rows it does not contain.
- Station changes between legs are not supported.
- CORS is `*`; lock it to the Amplify origin, add API throttling, and add a CloudWatch error alarm before submission.
- The page is plain HTML, not the React app in the plan.

## Data attribution

- Historical train delays: [pjay-in/indian-railways-delays](https://huggingface.co/datasets/pjay-in/indian-railways-delays) (CC BY 4.0)
- Optional station names reference: [SamAi0/TrackingTraain](https://github.com/SamAi0/TrackingTraain) (MIT)
