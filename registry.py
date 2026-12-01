"""A tiny local npm registry for tests. It only serves publish times, and it needs the token."""
import json
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

TOKEN = "test-token"


def ago(hours):
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


class Registry:
    def __init__(self, packages, fail_first=0, fail_how="503", redirect_to=None):
        self.requests, self.tokens, self.fails = [], [], fail_first
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.requests.append(self.path)
                outer.tokens.append(self.headers.get("Authorization"))
                if redirect_to and not self.path.startswith("/moved/"):
                    self.send_response(302)
                    self.send_header("Location", (redirect_to if redirect_to != "self" else outer.url + "moved/")
                                     + self.path.lstrip("/"))
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return None
                name = unquote(self.path.removeprefix("/moved").lstrip("/"))
                if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                    return self.reply(401, {})
                if outer.fails > 0:
                    outer.fails -= 1
                    if fail_how == "drop":  # close the connection without replying
                        self.close_connection = True
                        return None
                    if fail_how == "cut off":  # promise 500 bytes, send 1
                        self.send_response(200)
                        self.send_header("Content-Length", "500")
                        self.end_headers()
                        self.wfile.write(b"{")
                        self.close_connection = True
                        return None
                    if fail_how == "not an object":
                        return self.reply(200, [])
                    return self.reply(503, {})
                if name not in packages:
                    return self.reply(404, {"error": "not found"})
                self.reply(200, {"name": name, "time": packages[name]})

            def reply(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.server.shutdown()
        self.server.server_close()
