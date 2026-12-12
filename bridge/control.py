"""Loopback-only control endpoint for softphone hooks and manual tests.

POST http://127.0.0.1:<control_port>/event/answered|ended|trigger
signed with the control token (see auth.py; the token itself is never sent).
The duet-bridge Chrome extension uses /ext/poll and /ext/result (see extlink.py), and
`py -3 -m bridge.duet` uses /ext/cli. Replies are signed too.
"""
from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import auth
from .config import log


class ExclusiveServer(ThreadingHTTPServer):
    """Refuses to share its port: a second bridge, or another program already on the port, fails to
    start instead of silently splitting the traffic (Python's default allows address reuse)."""
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve(cfg: dict, orch, link=None) -> ThreadingHTTPServer:
    token = cfg["bridge"]["control_token"]
    if len(token) < 16 or "CHANGE-ME" in token:
        raise SystemExit("bridge.control_token must be a random value of 16+ characters (py -3 scripts\\init_config.py makes one)")
    port = int(cfg["bridge"].get("control_port", 8766))
    actions = {
        "/event/answered": lambda cid: orch.softphone_event("answered", cid),
        "/event/ended": lambda cid: orch.softphone_event("ended", cid),
        "/event/trigger": lambda cid: orch.trigger("manual"),
    }

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        timeout = 5

        nonce = ""

        def _json(self, code: int, obj=None):
            body = b"" if obj is None else json.dumps(obj).encode()
            self.send_response(code)
            if self.nonce:
                self.send_header("X-Bridge-Sig", auth.sign_response(token, self.nonce, code, body))
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _ext(self, raw: bytes):
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                return self._json(400)
            if self.path == "/ext/poll":
                job = link.poll()
                return self._json(200, job) if job else self._json(204)
            if self.path == "/ext/result" and isinstance(body, dict) and str(body.get("id", "")).isdigit():
                link.result(int(body["id"]), body.get("result"))
                return self._json(200)
            if self.path == "/ext/cli" and isinstance(body, dict):
                try:
                    return self._json(200, link.command(str(body.get("cmd", "")), timeout=30))
                except Exception as e:  # noqa: BLE001
                    return self._json(200, {"error": str(e)[:200]})
            return self._json(404)

        def do_POST(self):
            # Read the body first, whatever the answer: replying early makes Windows reset the connection.
            n = self.headers.get("Content-Length", "0")
            if not (n.isascii() and n.isdigit()) or int(n) > 65536:
                return self._json(400)
            raw = self.rfile.read(int(n))
            self.nonce = auth.verify_request(token, self.headers, self.path, raw) or ""
            if not self.nonce:
                return self._json(401)
            if link is not None and self.path.startswith("/ext/"):
                return self._ext(raw)
            fn = actions.get(self.path)
            caller_id = "".join(c for c in (self.headers.get("X-Caller-Id") or "")[:200] if c.isprintable())
            self._json(200 if fn else 404)
            if fn:
                threading.Thread(target=fn, args=(caller_id,), daemon=True).start()

    srv = ExclusiveServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log(f"control endpoint on http://127.0.0.1:{port}")
    return srv
