# API reference

Base URL (live): `https://0gsgt17qp9.execute-api.ap-south-1.amazonaws.com`. Locally: `python scripts/serve.py` serves the same routes at `http://localhost:8000`. All responses are JSON. The handler is `services/api/handler.py` and the logic is in `services/common/planner.py`.

| Route | Purpose |
| --- | --- |
| `GET /v1/health` | Status and what data is loaded |
| `GET /v1/stations?q=` | Station search |
| `POST /v1/assess` | Risk, advised gap and alternatives for a trip |
| `GET /v1/replay` | What the model would have said on a past date, and what happened |

## `GET /v1/health`

Returns `{"status": "ok", ...}` plus the data metadata written at ingest: `data_version`, `from` and `to` (the first and last start dates loaded), `sources` (the datasets the rows came from, or `["synthetic sample data"]`) and `synthetic` (true for sample data). Check this first: it tells you whether the API is serving real data.

## `GET /v1/stations?q=CN`

Matches station codes that start with `q` or names that contain it, case-insensitive. Returns up to 20: `{"stations": [{"code": "CNB", "name": "..."}]}`.

## `POST /v1/assess`

### Request

```json
{
  "date": "2026-12-22",
  "legs": [
    {"train": "TRAIN_A", "from": "ORIGIN", "to": "CNB"},
    {"train": "TRAIN_B", "from": "CNB", "to": "DEST"}
  ],
  "min_transfer": 10,
  "limit": 0.10,
  "current": {"station": "UPSTREAM", "delay_min": 45},
  "onward": {"station": "BEFORE_CNB_ON_B", "delay_min": 20}
}
```

| Field | Required | Notes |
| --- | --- | --- |
| `date` | yes | `YYYY-MM-DD`, the date the first leg runs |
| `legs` | yes | 2 to 4 legs. Each has `train` (number), `from` and `to` (station codes). Each leg must start where the previous one ended; changing stations between legs is not supported. Later legs take the first departure after arrival |
| `min_transfer` | no | Minutes, 0 to 240, default 10 |
| `limit` | no | Acceptable miss risk, greater than 0 and below 1, default 0.10 |
| `current` | no | The first train's delay now: `station` must be a stop of the first train before the change station; `delay_min` between −60 and 1440 |
| `onward` | no | The same for the onward train: a stop before the one where it leaves the change station. A train that starts at the change station has none. Small effect |

In trips of more than two legs a report applies to the first connection only, and the alternatives list ignores it.

### Response

```json
{
  "connections": [{
    "station": "CNB", "from_train": "TRAIN_A", "to_train": "TRAIN_B",
    "arrives": "...", "departs": "...", "slack_min": 40,
    "p_miss": 0.0, "interval": [0.0, 0.0], "interval_basis": "sampling",
    "history_days": 0, "method": "paired", "low_data": false,
    "recommended_slack_min": 0, "cancellation_risk": null
  }],
  "trip": {"p_success": 0.0, "interval": [0.0, 0.0], "method": "paired", "interval_basis": "sampling"},
  "alternatives": [{"train": "...", "name": "...", "departs": "...", "likely_arrival": "...",
                    "p_miss": 0.0, "within_limit": true, "low_data": false, "planned": true}],
  "limit": 0.10, "advice_limit": 0.07, "min_transfer": 10,
  "data": {"data_version": "...", "from": "...", "to": "...", "history_to": "...", "sources": ["..."]},
  "current_report": {"station": "...", "delay_min": 45, "used": true, "history_days": 0},
  "onward_report": null
}
```

(Values above are placeholders, not output.)

| Field | Meaning |
| --- | --- |
| `connections[].p_miss`, `interval` | Probability of missing this connection and its bootstrap range. Raw model output; no calibration is applied |
| `interval_basis` | Always `"sampling"`: the range from resampling past runs. It does not include model error on a new winter |
| `history_days` | Number of shared past dates used |
| `method` | `"paired"` (date-paired history) or `"independent"` (fewer than 30 shared dates) |
| `low_data` | True when the estimate rests on thin history. Treat it with more caution |
| `recommended_slack_min` | The advised gap in minutes: the smallest slack that keeps risk at or below `advice_limit`. `null` if no gap reaches it (cancellation or tail risk alone exceeds it) |
| `cancellation_risk` | Chance a train never serves the station, or `null` where the data does not cover it |
| `trip` | Whole-trip success probability and range |
| `alternatives` | Up to six trains for the last leg, within-limit first by likely arrival, then by miss risk. The planned train is always included (`planned: true`) |
| `limit` | The risk you asked for |
| `advice_limit` | The risk the advised gap was solved for: `limit` times 0.7, or 0.5 for trips in December and January. Use it to word advice exactly |
| `data` | What the answer is built from: the loaded window (`from`, `to`), the last day of history used (`history_to`; for a replay, the day before the replay date) and the dataset names |
| `current_report`, `onward_report` | `null` if not sent. Otherwise echoes the report with `used` (false if fewer than 20 past runs have both stops, in which case it was ignored) and `history_days` |

Answers repeat: the random draw is seeded from the request, the data version and the replay cutoff.

## `GET /v1/replay`

Query parameters: `date` (`YYYY-MM-DD`), `legs` as `train:from:to` items joined by commas, and optionally `min_transfer` and `limit`. Reports are not accepted on replay.

```
/v1/replay?date=2026-01-20&legs=TRAIN_A:ORIGIN:CNB,TRAIN_B:CNB:DEST
```

The response has `known_then`, the same object `/v1/assess` returns but computed using only runs whose event was before the date, and `outcome`, one entry per connection: `{"station", "arrived", "departed", "missed"}`, where `missed` is `true`, `false`, or `null` when that day has no record. A connection counts as missed if either train never served the change station or the onward train never reached its destination.

## Errors

| Status | Body | When |
| --- | --- | --- |
| 400 | `{"error": "bad_request", "detail": "..."}` | Bad JSON, a missing or malformed field, a train that does not call where stated, a report station not before the change station, a report delay outside its range, a train with no history at a station |
| 404 | `{"error": "not_found"}` | Unknown route |
| 500 | `{"error": "internal"}` | Unexpected failure; details are in the function's logs |

CORS is currently `*`. The API has no authentication and no throttling.
