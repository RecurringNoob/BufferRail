# Fog Mode

Connection-risk planner for Indian trains in winter fog: probability of missing each connection, a recommended buffer, and ranked alternatives. Built for Winter Hacks, Dec 17 to 20, 2026. Architecture plan: see the plan document.

## Layout

| Path | What |
| --- | --- |
| `services/engine/risk.py` | Date-paired Monte Carlo risk engine, NumPy only. Tested. |
| `services/api/handler.py` | Hello-world Lambda: `GET /v1/health`, `POST /v1/assess` (501 until wired) |
| `infra/` | CDK (Python): S3 lake, 4 DynamoDB tables, Lambda, HTTP API, optional budget alarm |
| `scripts/build_timetable.py` | Normalise the open timetable into halts-only tables with day offsets |
| `scripts/profile_delays.py` | Schema-agnostic profile of the delay files (DuckDB) |
| `docs/data-findings.md` | What the data checks found so far |

## Tonight

```bash
pip install -r infra/requirements.txt pytest duckdb numpy pandas
python -m pytest -q                              # engine tests
python scripts/profile_delays.py "data/raw/*.parquet"   # once the delay files are downloaded

# deploy (budget alarm on from the first deploy)
./scripts/build_layer.sh                         # NumPy layer, no Docker needed
cd infra && npx aws-cdk bootstrap && npx aws-cdk deploy -c budget_email=you@example.com
curl "$(aws cloudformation describe-stacks --stack-name FogModeStack --query "Stacks[0].Outputs[?OutputKey=='ApiUrl'].OutputValue" --output text)/v1/health"
```

Region defaults to `ap-south-1`; set `CDK_DEFAULT_REGION` to change it.

## Known gaps

- In Lambda the asset root is `services/`, so the engine imports as `engine.risk` there and `services.engine.risk` in tests. Handle that when wiring `/v1/assess`.
- CORS is `*` for now; lock to the frontend origin before submission.
