"""Local HTTP API for the window. 127.0.0.1 only, every API call needs the
per-run token, and the Host header must be ours (DNS rebinding). Exception:
POST /gsi/cs2, where CS2 reports kills with its own stable token in the body."""
import hmac
import json
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

log = logging.getLogger(__name__)

GET_API = {"/api/state": "state", "/api/clips": "clips", "/api/settings": "settings", "/api/options": "options"}
# path -> (core method, JSON fields passed as arguments; None = the whole body)
POST_API = {
    "/api/save": ("save_clip", ()),
    "/api/discord": ("discord", ("name",)),
    "/api/open": ("open_clip", ("name",)),
    "/api/reveal": ("reveal", ("name",)),
    "/api/delete": ("delete", ("name",)),
    "/api/folder": ("open_folder", ()),
    "/api/pause": ("set_paused", ("paused",)),
    "/api/settings": ("update_settings", None),
    "/api/show": ("show_ui", ()),
    "/api/quit": ("request_quit", ()),
}
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".woff2": "font/woff2", ".svg": "image/svg+xml",
         ".png": "image/png", ".ico": "image/x-icon", ".jpg": "image/jpeg"}
MAX_BODY = 64 * 1024
MAX_GSI_BODY = 512 * 1024


class _Handler(BaseHTTPRequestHandler):
    server_version = "LiteClip"

    def log_message(self, fmt, *args):
        log.debug("%s " + fmt, self.address_string(), *args)

    # ── helpers ─────────────────────────────────────────────────────────────

    def _send(self, status, body, ctype):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, obj):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _file(self, path, ctype=None):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            return self._json(404, {"error": "Nenalezeno"})
        self._send(200, data, ctype or TYPES.get(os.path.splitext(path)[1].lower(), "application/octet-stream"))

    def _host_ok(self):
        port = self.server.server_address[1]
        return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _token_ok(self, query=""):
        given = self.headers.get("X-Token") or (parse_qs(query).get("t") or [""])[0]
        return hmac.compare_digest(given.encode(), self.server.token.encode())

    def _call(self, fn, *args):
        try:
            result = fn(*args)
        except ValueError as e:
            return self._json(400, {"error": str(e)})
        except LookupError:
            return self._json(404, {"error": "Nenalezeno"})
        except Exception:
            log.exception("API call %s failed", getattr(fn, "__name__", fn))
            return self._json(500, {"error": "Něco se pokazilo, podrobnosti jsou v logu"})
        self._json(200, result if result is not None else {"ok": True})

    def _static(self, name):
        web = os.path.realpath(self.server.web_dir)
        path = os.path.realpath(os.path.join(web, name))
        if os.path.commonpath([path, web]) != web or not os.path.isfile(path):
            return self._json(404, {"error": "Nenalezeno"})
        self._file(path)

    # ── verbs ───────────────────────────────────────────────────────────────

    def do_GET(self):
        url = urlsplit(self.path)
        if not self._host_ok():
            return self._json(403, {"error": "Zakázáno"})
        if url.path in ("/", "/index.html"):
            return self._file(os.path.join(self.server.web_dir, "index.html"))
        if url.path.startswith("/static/"):
            return self._static(unquote(url.path[len("/static/"):]))
        if not self._token_ok(url.query):
            return self._json(403, {"error": "Zakázáno"})
        if url.path.startswith("/thumb/"):
            try:
                path = self.server.core.thumb(unquote(url.path[len("/thumb/"):]))
            except (LookupError, ValueError):
                return self._json(404, {"error": "Nenalezeno"})
            return self._file(path, "image/jpeg")
        if url.path in GET_API:
            return self._call(getattr(self.server.core, GET_API[url.path]))
        self._json(404, {"error": "Nenalezeno"})

    def _gsi(self):
        """CS2 Game State Integration. The game can't send our headers; its
        token (stable, written in its cfg) comes inside the JSON body."""
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_GSI_BODY:
            return self._json(413, {"error": "Moc velké"})
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._json(400, {"error": "Špatný JSON"})
        try:
            ok = self.server.core.cs2_gsi(body)
        except Exception:
            log.exception("CS2 state failed")
            return self._json(500, {"error": "chyba"})
        self._json(200 if ok else 403, {"ok": bool(ok)})

    def do_POST(self):
        url = urlsplit(self.path)
        if url.path == "/gsi/cs2":
            return self._gsi()
        if not (self._host_ok() and self._token_ok()):          # header only: forms can't set it
            return self._json(403, {"error": "Zakázáno"})
        if url.path not in POST_API:
            return self._json(404, {"error": "Nenalezeno"})
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return self._json(413, {"error": "Moc velké"})
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._json(400, {"error": "Špatný JSON"})
        if not isinstance(body, dict):
            return self._json(400, {"error": "Špatný JSON"})
        method, fields = POST_API[url.path]
        args = (body,) if fields is None else tuple(body.get(f) for f in fields)
        self._call(getattr(self.server.core, method), *args)


class Server:
    def __init__(self, core, web_dir, port=9981, token="", host="127.0.0.1"):
        self.core, self.web_dir, self.token, self.host = core, web_dir, token, host
        self.port = port
        self._httpd = None

    def start(self):
        try:
            httpd = ThreadingHTTPServer((self.host, self.port), _Handler)
        except OSError:
            log.warning("port %s busy, picking a free one", self.port)
            httpd = ThreadingHTTPServer((self.host, 0), _Handler)
        httpd.daemon_threads = True
        httpd.core, httpd.web_dir, httpd.token = self.core, self.web_dir, self.token
        self._httpd = httpd
        self.port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, name="http", daemon=True).start()

    def stop(self):
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/?t={self.token}"
