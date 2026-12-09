import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .assistant import ask
from .benchmark import load_cases


STATIC = Path(__file__).parent / "static"
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}


def request_handler(ledger, model=None):
    class Handler(BaseHTTPRequestHandler):
        def respond(self, status, content_type, body):
            self.send_response(status)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def json(self, status, payload):
            self.respond(status, "application/json", json.dumps(payload).encode("utf-8"))

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/api/scenarios":
                scenarios = [{key: case[key] for key in ("title", "question")} for case in load_cases()]
                self.json(HTTPStatus.OK, {"scenarios": scenarios})
            elif path in FILES:
                name, content_type = FILES[path]
                self.respond(HTTPStatus.OK, content_type, (STATIC / name).read_bytes())
            else:
                self.json(HTTPStatus.NOT_FOUND, {"error": "Page not found."})

        def do_POST(self):
            if urlsplit(self.path).path != "/api/ask":
                self.json(HTTPStatus.NOT_FOUND, {"error": "Page not found."})
                return
            if self.headers.get_content_type() != "application/json":
                self.json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "Send an application/json body."})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 8192:
                    raise ValueError("The request is empty or too large.")
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict) or set(payload) != {"question"}:
                    raise ValueError("Provide a single question field.")
                result = ask(ledger, payload["question"], model)
            except (json.JSONDecodeError, UnicodeDecodeError):
                self.json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON body."})
            except ValueError as error:
                self.json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
            else:
                self.json(HTTPStatus.OK, result)

    return Handler


def serve(ledger, port, model=None):
    with ThreadingHTTPServer(("127.0.0.1", port), request_handler(ledger, model)) as server:
        print(f"Receipt RAG is running at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
