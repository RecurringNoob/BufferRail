"""Local dev server: web/ plus the Lambda handler. python scripts/serve.py [build/store.json.gz]"""
import os, sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

root = Path(__file__).resolve().parents[1]
os.environ["LOCAL_STORE"] = str(Path(sys.argv[1] if len(sys.argv) > 1 else root / "build/store.json.gz").resolve())
sys.path.insert(0, str(root / "services"))
from api.handler import handler  # noqa: E402


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(root / "web"), **kw)

    def api(self, method):
        url = urlsplit(self.path)
        body = self.rfile.read(int(self.headers.get("content-length") or 0)).decode()
        r = handler({"routeKey": f"{method} {url.path}", "body": body,
                     "queryStringParameters": dict(parse_qsl(url.query))}, None)
        self.send_response(r["statusCode"])
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(r["body"].encode())

    def do_GET(self):
        self.api("GET") if self.path.startswith("/v1/") else super().do_GET()

    def do_POST(self):
        self.api("POST")


print("http://localhost:8000")
ThreadingHTTPServer(("127.0.0.1", 8000), H).serve_forever()
