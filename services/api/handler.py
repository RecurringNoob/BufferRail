import base64, json, logging, os

from common.planner import BadRequest, Planner
from common.store import DynamoStore, LocalStore

log = logging.getLogger()
log.setLevel(logging.INFO)
_store = None


def store():
    global _store
    if _store is None:
        _store = LocalStore(os.environ["LOCAL_STORE"]) if os.environ.get("LOCAL_STORE") else DynamoStore()
    return _store


def _resp(code, body):
    return {"statusCode": code, "headers": {"content-type": "application/json"}, "body": json.dumps(body)}


def handler(event, context):
    route = event.get("routeKey", "")
    query = event.get("queryStringParameters") or {}
    try:
        planner = Planner(store())  # per request, so a reload of the data is picked up
        if route == "GET /v1/health":
            return _resp(200, {"status": "ok", **planner.meta()})
        if route == "GET /v1/stations":
            q = query.get("q", "").strip().upper()
            rows = planner._load("timetable", [("STATIONS", "ALL")])[0] or []
            hits = [r for r in rows if q and (r[0].startswith(q) or q in r[1].upper())]
            return _resp(200, {"stations": [{"code": c, "name": n} for c, n in hits[:20]]})
        if route == "POST /v1/assess":
            raw = event.get("body") or "{}"
            if event.get("isBase64Encoded"):
                raw = base64.b64decode(raw)
            return _resp(200, planner.assess(json.loads(raw))[0])
        if route == "GET /v1/replay":
            legs = [dict(zip(("train", "from", "to"), x.split(":"))) for x in query.get("legs", "").split(",")]
            return _resp(200, planner.replay({**query, "legs": legs}))
        return _resp(404, {"error": "not_found"})
    except (BadRequest, json.JSONDecodeError) as e:
        return _resp(400, {"error": "bad_request", "detail": str(e)})
    except Exception:
        log.exception("unhandled")
        return _resp(500, {"error": "internal"})
