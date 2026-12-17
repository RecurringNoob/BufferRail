"""Hello-world API. /v1/assess is deliberately a 501 until the engine is wired to DynamoDB (Dec 18)."""
import json
import os


def _resp(code, body):
    return {"statusCode": code, "headers": {"content-type": "application/json"}, "body": json.dumps(body)}


def handler(event, context):
    route = event.get("routeKey", "")
    if route == "GET /v1/health":
        return _resp(200, {"status": "ok", "data_version": os.environ.get("DATA_VERSION", "none")})
    if route == "POST /v1/assess":
        return _resp(501, {"error": "not_implemented", "detail": "engine not wired to DynamoDB yet"})
    return _resp(404, {"error": "not_found"})
