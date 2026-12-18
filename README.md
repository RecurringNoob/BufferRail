# Fog Mode

Connection-risk planner for Indian trains in winter fog: probability of missing each connection, a recommended buffer, and ranked alternatives. Built for Winter Hacks, Dec 17 to 20, 2026. See the [architecture plan](docs/architecture.md), [implementation plan](docs/implementation-plan.md) and [work logs](docs/logs/).

## Layout

| Path | What |
| --- | --- |
| `services/engine/risk.py` | Date-paired Monte Carlo risk engine, NumPy only |
| `services/common/` | Planner (itinerary, alternatives, replay) and local/DynamoDB store |
| `services/api/handler.py` | `/v1/health`, `/v1/stations`, `/v1/assess`, `/v1/replay` |
| `scripts/ingest.py` | Delay parquet files to serving items; derives the timetable from them |
| `scripts/backtest.py` | Weekly expanding-window backtest, three baselines, buffer check |
| `scripts/serve.py` | Local server for `web/` and the API |
| `web/` | Static page; set the API address in `config.js` |
| `infra/` | CDK stack |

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

## Deploy

```bash
pip install -r infra/requirements.txt
./scripts/build_layer.sh
cd infra && npx aws-cdk bootstrap && npx aws-cdk deploy -c budget_email=you@example.com && cd ..
python scripts/ingest.py "data/raw/**/*.parquet" --stations CNB,DDU --dynamo
```

Then put the `ApiUrl` output in `web/config.js` and upload `web/` to Amplify Hosting (deploy without Git). Region defaults to `ap-south-1`.

## Model experiments

Recency weighting, calibration transfer, fog and recent delays were tested and not adopted; see [model-experiments.md](docs/model-experiments.md).

## Known gaps

- Fallback for a train with little shared history is independent sampling of its own history only. No category or region fallback; a train with no history at a station returns an error.
- No fog conditioning, Bedrock, Step Functions or versioned data swap. A reload writes in place, then deletes rows it does not contain.
- No preset trips yet: choose them from real data before January 2026.
- Station changes between legs are not supported.
- CORS is `*`; lock it to the frontend origin, and add API throttling, before submission.
- The page is plain HTML, not the React app in the plan.
