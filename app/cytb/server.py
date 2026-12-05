"""The local server between the page and the app. It listens only on 127.0.0.1, and every API call must carry
the random token the window was opened with, so no other web page on the PC can drive the TV."""
import http.server
import json
import os
import secrets
import socketserver
import threading

from . import paths
from .api import Api
from .live import LIVE

TOKEN = secrets.token_urlsafe(24)
PRIVATE = {"queue_apks"}                  # called by the window itself (dropped files), never by the page


class Handler(http.server.BaseHTTPRequestHandler):
    api = None

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _live(self):
        """Relay the TV's H.264 stream to the window as it arrives, until the window or the TV closes it."""
        try:
            sock = LIVE.start(self.api._adb())
        except Exception as e:  # noqa: BLE001 - the window falls back to screenshots
            from . import trace
            trace.note("live view did not start: %s" % e)
            return self._send(503, {"error": str(e)})
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            while True:
                data = sock.recv(65536)
                if not data:
                    break
                self.wfile.write(data)
                self.wfile.flush()
        except OSError:
            pass
        finally:
            LIVE.stop(only=sock)

    def do_GET(self):
        if self.path == "/live":
            if self.headers.get("X-Token") != TOKEN:
                return self._send(403, {"error": "forbidden"})
            return self._live()
        if self.path.split("?")[0] in ("/", "/index.html"):
            with open(os.path.join(paths.program_dir(), "ui", "dashboard.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.headers.get("X-Token") != TOKEN or not self.path.startswith("/api/"):
            return self._send(403, {"error": "forbidden"})
        name = self.path[5:]
        fn = getattr(self.api, name, None) if not name.startswith("_") and name not in PRIVATE else None
        if not callable(fn):
            return self._send(404, {"error": "unknown call"})
        try:
            length = min(int(self.headers.get("Content-Length") or 0), 1 << 20)
            arg = json.loads(self.rfile.read(length) or b"{}")
            self._send(200, {"ok": True, "data": fn(arg if isinstance(arg, dict) else {})})
        except Exception as e:  # noqa: BLE001 - every error goes back to the page in words
            self._send(200, {"ok": False, "error": str(e) or e.__class__.__name__})


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


def start():
    Handler.api = Api()
    srv = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d/#%s" % (srv.server_address[1], TOKEN)
