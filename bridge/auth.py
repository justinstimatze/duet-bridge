"""Request signing for the loopback control endpoint.

The control token never travels over the connection. Each request carries a timestamp, a random
nonce and HMAC-SHA256(token, "req", ts, nonce, path, body); each reply carries
HMAC-SHA256(token, "resp", nonce, status, body). So a program that grabs the port while the bridge
is down learns nothing it can reuse, and the extension refuses commands it didn't get from the bridge.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import time
import urllib.error
import urllib.request

MAX_SKEW_S = 60
_seen: dict[str, float] = {}
_seen_lock = threading.Lock()


def mac(token: str, *parts) -> str:
    msg = b"\n".join(p if isinstance(p, bytes) else str(p).encode() for p in parts)
    return hmac.new(token.encode(), msg, hashlib.sha256).hexdigest()


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8", "replace"), b.encode("utf-8", "replace"))


def verify_request(token: str, headers, path: str, body: bytes) -> str | None:
    """The request's nonce if it is fresh, unseen and signed with the token; else None."""
    ts = headers.get("X-Bridge-Ts") or ""
    nonce = headers.get("X-Bridge-Nonce") or ""
    sig = headers.get("X-Bridge-Sig") or ""
    if not (ts.isascii() and ts.isdigit() and len(ts) <= 12):
        return None
    if not (nonce.isascii() and nonce.isalnum() and 16 <= len(nonce) <= 64):
        return None
    now = time.time()
    if abs(now - int(ts)) > MAX_SKEW_S:
        return None
    if not _same(sig, mac(token, "req", ts, nonce, path, body)):
        return None
    with _seen_lock:
        if nonce in _seen:
            return None
        for k in [k for k, t in _seen.items() if t < now - 2 * MAX_SKEW_S]:
            del _seen[k]
        if len(_seen) > 10000:
            return None
        _seen[nonce] = now
    return nonce


def sign_response(token: str, nonce: str, status: int, body: bytes) -> str:
    return mac(token, "resp", nonce, status, body)


def call(bridge_cfg: dict, path: str, payload: dict | None = None, timeout: float = 10.0,
         extra_headers: dict | None = None) -> tuple[int, dict | None]:
    """POST to the local bridge with a signed request; the reply's signature is checked."""
    token = bridge_cfg["control_token"]
    body = json.dumps(payload or {}).encode()
    ts, nonce = str(int(time.time())), os.urandom(16).hex()
    headers = {"Content-Type": "application/json", "X-Bridge-Ts": ts, "X-Bridge-Nonce": nonce,
               "X-Bridge-Sig": mac(token, "req", ts, nonce, path, body), **(extra_headers or {})}
    req = urllib.request.Request(f"http://127.0.0.1:{int(bridge_cfg.get('control_port', 8766))}{path}",
                                 data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, raw, sig = r.status, r.read(), r.headers.get("X-Bridge-Sig", "")
    except urllib.error.HTTPError as e:
        with e:
            status, raw, sig = e.code, e.read(), e.headers.get("X-Bridge-Sig", "")
    if not _same(sig, sign_response(token, nonce, status, raw)):
        raise PermissionError("reply from 127.0.0.1 is not from the bridge (bad signature)")
    return status, (json.loads(raw) if raw else None)
