"""Local demo server. Intentionally binds to loopback; not a public multi-user service."""
import argparse
import json
import re
from urllib.parse import urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from review import Retriever, Cases
from matching import FIELDS, MAX_FILE, SAMPLE, batch_digest, match, parse_upload

STATIC = Path(__file__).parent / "static"
ASSETS = {"/":("index.html","text/html"), "/style.css":("style.css","text/css"),
          "/app.js":("app.js","application/javascript")}


class Handler(BaseHTTPRequestHandler):
    def send(self, value, status=200, mime="application/json"):
        out = json.dumps(value).encode() if mime == "application/json" else value
        self.send_response(status)
        self.send_header("Content-Type", mime+"; charset=utf-8")
        self.send_header("Content-Length", str(len(out)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(out)

    def is_local(self):
        host = self.headers.get("Host", "")
        if not re.fullmatch(r"(?:localhost|127\.0\.0\.1)(?::[0-9]{1,5})?",host,re.I):
            return False
        origin = self.headers.get("Origin")
        if origin is not None:
            parsed = urlsplit(origin)
            if parsed.scheme != "http" or parsed.netloc.lower() != host.lower():
                return False
        return True

    def do_GET(self):
        try:
            if not self.is_local():
                return self.send({"error":"Local demo only."},403)
            if self.path.startswith("/samples/") and self.path[9:] in {f"{kind}.csv" for kind in FIELDS}:
                return self.send((SAMPLE / self.path[9:]).read_bytes(),mime="text/csv")
            if self.path in ASSETS:
                file, mime = ASSETS[self.path]
                return self.send((STATIC / file).read_bytes(), mime=mime)
            if self.path == "/api/cases":
                return self.send({"mode": self.server.engine.mode, "cases": self.server.cases.recent()})
            if re.fullmatch(r"/api/cases/[0-9]+",self.path):
                return self.send(self.server.cases.get(int(self.path.split("/")[3])))
            return self.send({"error": "Not found."}, 404)
        except (KeyError, ValueError):
            return self.send({"error":"Case not found."},404)

    def do_POST(self):
        try:
            if not self.is_local():
                return self.send({"error":"Local demo only."},403)
            if self.path == "/api/matches":
                content_type = self.headers.get("Content-Type","")
                if self.headers.get_content_type() != "multipart/form-data":
                    return self.send({"error":"Upload the three CSV files as multipart data."},415)
                n = int(self.headers.get("Content-Length","0"))
                if not 0 < n <= 4 * MAX_FILE + 8192:
                    return self.send({"error":"Invalid upload size."},400)
                files = parse_upload(content_type,self.rfile.read(n))
                rows, replayed = self.server.cases.import_batch(match(files), batch_digest(files))
                return self.send({"rows": rows, "replayed": replayed}, 200 if replayed else 201)

            # Browser cross-origin forms cannot send a JSON content type without a preflight.
            if self.headers.get_content_type() != "application/json":
                return self.send({"error":"Send application/json."},415)
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 8192:
                return self.send({"error":"Invalid request size."},400)
            obj = json.loads(self.rfile.read(n))
            if not isinstance(obj, dict):
                raise ValueError("Expected a JSON object.")
            if self.path == "/api/cases":
                q = obj.get("query")
                rec = self.server.engine.recommend(q)
                return self.send(self.server.cases.create(q.strip(), rec), 201)
            if re.fullmatch(r"/api/cases/[0-9]+/review",self.path):
                case_id = int(self.path.split("/")[3])
                return self.send(self.server.cases.review(case_id, obj.get("actor"), obj.get("decision"), obj.get("note")))
            return self.send({"error":"Not found."},404)
        except (ValueError, KeyError) as e:
            return self.send({"error": str(e)}, 404 if isinstance(e, KeyError) else 400)


def create_server(host, port, engine, cases):
    server = ThreadingHTTPServer((host, port), Handler)
    server.engine, server.cases = engine, cases
    return server


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--db", default="cases.sqlite3")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--keyword-only", action="store_true", help="The default; dependencies are not needed.")
    mode.add_argument("--hybrid", action="store_true", help="Use optional local embeddings in free-text search only.")
    args = p.parse_args()
    engine = Retriever("hybrid" if args.hybrid else "keyword")
    with create_server("127.0.0.1", args.port, engine, Cases(args.db)) as server:
        print(f"Open http://127.0.0.1:{server.server_port} ({engine.mode}; local simulation)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
