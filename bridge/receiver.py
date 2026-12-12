"""Pebble Index webhook receiver, bound to this PC's tailnet address only.

Verifies the app's signed requests (INDEX_WEBHOOK_API.md in coredevices/mobileapp):
  X-Index-Signature = hex(HMAC-SHA256(secret.strip(),
      "v1\n{X-Index-Timestamp}\n{X-Index-Delivery}\n{X-Index-Trigger}\n{1 if test else 0}\n" + raw body))
Rejects bad signatures, stale timestamps, repeated delivery ids and stale presses
(the app retries for ~10 minutes; a late retry must not ring the phone).
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import subprocess
import threading
import time
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: F401

from .config import log
from .control import ExclusiveServer

TAILNET = ipaddress.ip_network("100.64.0.0/10")
MAX_BODY = 2 * 1024 * 1024    # a minute of the app's 16 kHz AAC is ~200 KB; transcription-only is tiny
MAX_CONNECTIONS = 8
MAX_PER_PEER = 4
BODY_DEADLINE_S = 30
MAX_MESSAGE_CHARS = 2000
TAILSCALE_EXE = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Tailscale", "tailscale.exe")


def tailnet_ipv4() -> str | None:
    """This PC's Tailscale IPv4, or None if Tailscale is not up.

    Asks Tailscale itself: 100.64.0.0/10 is also used by carrier-grade NAT and other VPNs,
    so "first address in that range" could be the wrong interface."""
    try:
        r = subprocess.run([TAILSCALE_EXE, "ip", "-4"], capture_output=True, text=True, timeout=10,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for line in r.stdout.split():
            if ipaddress.ip_address(line.strip()) in TAILNET:
                return line.strip()
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def expected_signature(secret: str, ts: str, delivery: str, trigger: str, is_test: bool, body: bytes) -> str:
    prefix = f"v1\n{ts}\n{delivery}\n{trigger}\n{'1' if is_test else '0'}\n".encode()
    return hmac.new(secret.strip().encode(), prefix + body, hashlib.sha256).hexdigest()


class Verifier:
    def __init__(self, cfg: dict):
        self.secret = cfg["secret"]
        self.max_skew = int(cfg.get("max_clock_skew_s", 300))
        self.seen: OrderedDict[str, float] = OrderedDict()
        self.lock = threading.Lock()
        # Signing is always required: without it anyone on the tailnet who learns the URL could ring you.
        if len(self.secret.strip()) < 32 or "CHANGE-ME" in self.secret:
            raise SystemExit("webhook.secret must be a random value of at least 32 characters (py -3 scripts\\init_config.py makes one)")

    def check(self, headers, body: bytes) -> tuple[bool, str]:
        if headers.get("X-Index-Webhook-Version") != "1":
            return False, "unsupported version"
        delivery = headers.get("X-Index-Delivery", "")
        trigger = headers.get("X-Index-Trigger", "")
        is_test = headers.get("X-Index-Test", "").lower() == "true"
        if not delivery or not trigger:
            return False, "missing headers"
        sig = headers.get("X-Index-Signature", "")
        ts = headers.get("X-Index-Timestamp", "")
        if not sig or not (ts.isascii() and ts.isdigit()) or len(ts) > 12:
            return False, "unsigned"
        if abs(time.time() - int(ts)) > self.max_skew:
            return False, "timestamp skew"
        want = expected_signature(self.secret, ts, delivery, trigger, is_test, body)
        if not hmac.compare_digest(want.encode(), sig.lower().encode("utf-8", "replace")):
            return False, "bad signature"
        return True, "ok"

    def first_time(self, delivery: str) -> bool:
        with self.lock:
            now = time.time()
            while self.seen and next(iter(self.seen.values())) < now - 3600:
                self.seen.popitem(last=False)
            if delivery in self.seen:
                return False
            self.seen[delivery] = now
            return True


def form_field(content_type: str, body: bytes, name: str) -> str | None:
    """A text field from the app's JSON or multipart body (e.g. transcription, recordedAt).
    Audio parts are never decoded. A malformed body yields None, never an exception."""
    try:
        if content_type.startswith("application/json"):
            v = json.loads(body).get(name)
            return str(v) if isinstance(v, (str, int, float)) and not isinstance(v, bool) else None
        if content_type.startswith("multipart/form-data"):
            from email.parser import BytesParser
            from email.policy import HTTP
            msg = BytesParser(policy=HTTP).parsebytes(
                b"Content-Type: " + content_type.encode() + b"\r\nMIME-Version: 1.0\r\n\r\n" + body)
            for part in msg.iter_parts():
                if part.get_param("name", header="content-disposition") == name:
                    if part.get_content_maintype() not in ("text", "application") and part.get_filename():
                        return None   # a file part (audio): not decoded
                    return part.get_payload(decode=True).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return None
    return None


def transcription_of(content_type: str, body: bytes) -> str | None:
    return form_field(content_type, body, "transcription")


def press_age_s(content_type: str, body: bytes) -> float | None:
    """Seconds since the button press (clicks: pressedAt; recordings: recordedAt), or None."""
    for field in ("pressedAt", "recordedAt"):
        v = form_field(content_type, body, field)
        try:
            ms = float(v) if v is not None else 0
        except ValueError:
            ms = 0
        if ms > 0:
            return time.time() - ms / 1000
    return None


def make_handler(cfg: dict, verifier: Verifier, on_trigger, allow_loopback: bool = False, on_message=None):
    path = cfg["path"]
    if not path.startswith("/") or len(path) < 16 or "CHANGE-ME" in path:
        raise SystemExit("webhook.path must be an unguessable path of 16+ characters (py -3 scripts\\init_config.py makes one)")
    triggers = set(cfg.get("triggers", ["double-click", "triple-click"]))
    message_triggers = set(cfg.get("message_triggers", []))
    max_press_age = float(cfg.get("max_press_age_s", 20))
    max_message_age = float(cfg.get("max_message_age_s", 600))
    peer_allowed = make_peer_filter(cfg, allow_loopback)

    class Handler(BaseHTTPRequestHandler):
        server_version = "duet-bridge"
        sys_version = ""
        timeout = 10              # a stalled client can't hold a thread open

        def _read_body(self, n: int) -> bytes | None:
            """Read n bytes within BODY_DEADLINE_S overall, not just 10 s per chunk."""
            end = time.monotonic() + BODY_DEADLINE_S
            chunks, got = [], 0
            while got < n:
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self.connection.settimeout(min(10, left))
                try:
                    c = self.rfile.read1(min(65536, n - got))
                except OSError:
                    return None
                if not c:
                    return None
                chunks.append(c)
                got += len(c)
            return b"".join(chunks)

        def log_message(self, fmt, *args):  # keep the default access log out of the console
            pass

        def _reply(self, code: int, text: str = "") -> None:
            data = text.encode()
            self.send_response(code)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self._reply(404)

        def do_POST(self):
            peer = self.client_address[0]
            if not peer_allowed(peer):   # also checked before a connection gets a thread (see _BoundedServer)
                return self._reply(403)
            cl = self.headers.get("Content-Length") or "0"
            if not (cl.isascii() and cl.isdigit()):
                return self._reply(400)
            n = int(cl)
            if n > MAX_BODY:
                return self._reply(413)
            body = self._read_body(n)   # read before any reply, so the sender isn't cut off mid-upload
            if body is None:
                return                  # too slow: connection dropped
            if self.path.split("?")[0] != path:
                return self._reply(404)
            ok, why = verifier.check(self.headers, body)
            trigger = self.headers.get("X-Index-Trigger") or "?"
            shown = "".join(c for c in trigger[:64] if c.isascii() and c.isprintable())   # log-safe
            if not ok:
                log(f"webhook: rejected {shown} from {peer}: {why}")
                return self._reply(401)
            delivery = self.headers["X-Index-Delivery"]
            # Answer 2xx before doing anything slow, so the app does not retry.
            if not verifier.first_time(delivery):
                return self._reply(200, "duplicate")
            if self.headers.get("X-Index-Test", "").lower() == "true":
                log(f"webhook: test event OK ({shown})")
                return self._reply(200, "test ok")
            ctype = self.headers.get("Content-Type", "")
            age = press_age_s(ctype, body)
            if trigger in message_triggers and on_message:
                if age is None or age > max_message_age:
                    log(f"webhook: {shown} too old or undated, not sent")
                    return self._reply(200, "stale")
                text = transcription_of(ctype, body)
                if not text or not text.strip():
                    log(f"webhook: {shown} had no transcription (set the app's payload to include it)")
                    return self._reply(200, "no transcription")
                if len(text) > MAX_MESSAGE_CHARS:
                    log(f"webhook: {shown} transcription too long ({len(text)} chars), not sent")
                    return self._reply(200, "too long")
                self._reply(202, "sending")
                on_message(f"ring {shown}", text)
                return
            if trigger not in triggers:
                log(f"webhook: ignored trigger {shown}")
                return self._reply(200, "ignored")
            # A call needs a fresh, dated press: the app retries for ~10 min and a late retry must not ring.
            if age is None:
                log(f"webhook: {shown} has no press time, not acted on")
                return self._reply(200, "undated")
            if age > max_press_age:
                log(f"webhook: stale {shown} ({age:.0f}s old) not acted on")
                return self._reply(200, "stale")
            self._reply(202, "calling")
            on_trigger(f"ring {shown} ({age:.1f}s in transit)")

    return Handler


def make_peer_filter(cfg: dict, allow_loopback: bool = False):
    allowed = {str(ipaddress.ip_address(p)) for p in cfg.get("allowed_peers", [])}

    def ok(peer: str) -> bool:
        try:
            ip = ipaddress.ip_address(peer)
        except ValueError:
            return False
        if allow_loopback and ip.is_loopback:
            return True
        if ip not in TAILNET:
            log(f"webhook: rejected non-tailnet peer {peer}")
            return False
        if allowed and peer not in allowed:
            log(f"webhook: rejected tailnet peer {peer} (not in allowed_peers)")
            return False
        return True
    return ok


class _BoundedServer(ExclusiveServer):
    """Checks the peer before giving a connection a thread, and caps connections (in total and per
    peer) instead of spawning unlimited threads."""

    def __init__(self, addr, handler, peer_ok):
        self._slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self._per_peer: dict[str, int] = {}
        self._per_peer_lock = threading.Lock()
        self._peer_ok = peer_ok
        super().__init__(addr, handler)

    def verify_request(self, request, client_address):
        return self._peer_ok(client_address[0])

    def process_request(self, request, client_address):
        peer = client_address[0]
        with self._per_peer_lock:
            if self._per_peer.get(peer, 0) >= MAX_PER_PEER or not self._slots.acquire(blocking=False):
                self.shutdown_request(request)
                return
            self._per_peer[peer] = self._per_peer.get(peer, 0) + 1
        try:
            super().process_request(request, client_address)
        except Exception:
            self._release(peer)
            raise

    def _release(self, peer):
        with self._per_peer_lock:
            self._per_peer[peer] -= 1
            if not self._per_peer[peer]:
                del self._per_peer[peer]
        self._slots.release()

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._release(client_address[0])


def serve(cfg: dict, on_trigger, on_message=None) -> ThreadingHTTPServer:
    wcfg = cfg["webhook"]
    host = wcfg.get("bind", "tailnet")
    if host == "tailnet":
        host = tailnet_ipv4()
        wait_s = float(wcfg.get("wait_for_tailnet_s", 600))   # at login Tailscale often connects late
        deadline = time.time() + wait_s
        if not host:
            log(f"webhook: waiting up to {wait_s:.0f}s for Tailscale to connect")
        while not host and time.time() < deadline:
            time.sleep(5)
            host = tailnet_ipv4()
        if not host:
            raise SystemExit("Tailscale is not connected on this PC (no 100.64.0.0/10 address); not starting")
    elif ipaddress.ip_address(host) not in TAILNET and not ipaddress.ip_address(host).is_loopback:
        raise SystemExit(f"refusing to bind webhook to non-tailnet address {host}")
    loop = ipaddress.ip_address(host).is_loopback
    srv = _BoundedServer((host, int(wcfg["port"])),
                         make_handler(wcfg, Verifier(wcfg), on_trigger, allow_loopback=loop, on_message=on_message),
                         make_peer_filter(wcfg, loop))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    # The path is a secret: never log it.
    log(f"webhook listening on http://{host}:{wcfg['port']}/<path from config.toml>")
    return srv
