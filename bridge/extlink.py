"""The bridge's side of the duet-bridge Chrome extension.

The extension long-polls POST /ext/poll on the loopback control endpoint (with the control token),
runs the command it gets in the Duet tab, and posts the outcome to /ext/result. Chrome needs no
remote-debugging port, so nothing else on this PC can drive the signed-in claude.ai session
through the bridge without the token.
"""
from __future__ import annotations

import itertools
import json
import os
import threading
import time
from collections import deque

from .config import ROOT, log

EXTENSION_DIR = os.path.join(ROOT, "extension")
POLL_WAIT_S = 20


class NotConnected(RuntimeError):
    pass


class Link:
    def __init__(self):
        self._cv = threading.Condition()
        self._queue: deque[dict] = deque()
        self._results: dict[int, dict] = {}
        self._pending: set[int] = set()
        self._ids = itertools.count(1)
        self.last_poll = 0.0

    def connected(self) -> bool:
        return time.time() - self.last_poll < POLL_WAIT_S + 15

    # --- bridge side --------------------------------------------------------
    def command(self, cmd: str, args: dict | None = None, timeout: float = 15.0) -> dict:
        if not self.connected():
            raise NotConnected("the duet-bridge extension isn't connected (is the Duet Chrome window open?)")
        with self._cv:
            job = {"id": next(self._ids), "cmd": cmd, "args": args or {}}
            self._queue.append(job)
            self._pending.add(job["id"])
            self._cv.notify_all()
            end = time.time() + timeout
            while job["id"] not in self._results:
                left = end - time.time()
                if left <= 0:
                    try:
                        self._queue.remove(job)
                    except ValueError:
                        pass
                    self._pending.discard(job["id"])
                    raise TimeoutError(f"extension did not answer {cmd!r} within {timeout:.0f}s")
                self._cv.wait(left)
            result = self._results.pop(job["id"])
            self._pending.discard(job["id"])
        if isinstance(result, dict) and result.get("error"):
            raise RuntimeError(f"extension: {result['error']}"[:200])
        return result if isinstance(result, dict) else {}

    # --- extension side (called by the control endpoint) -------------------------
    def poll(self, wait: float = POLL_WAIT_S) -> dict | None:
        with self._cv:
            if not self.connected():
                log("extension connected")
            self.last_poll = time.time()
            end = time.time() + wait
            while not self._queue:
                left = end - time.time()
                if left <= 0:
                    return None
                self._cv.wait(left)
                self.last_poll = time.time()
            return self._queue.popleft()

    def result(self, job_id: int, result) -> None:
        with self._cv:
            if job_id in self._pending:          # answers nobody waits for are dropped
                self._results[job_id] = result
                self._cv.notify_all()


def write_extension_config(cfg: dict) -> None:
    """Hand the extension the loopback port, token and Duet settings (git-ignored file)."""
    d = cfg["duet"]
    data = {
        "port": int(cfg["bridge"].get("control_port", 8766)),
        "token": cfg["bridge"]["control_token"],
        "duet_url": d["url"],
        "duet": {k: d[k] for k in ("start_button_regex", "stop_button_regex", "send_button_regex",
                                    "composer_label", "mic_label_regex", "speaker_label_regex",
                                    "start_timeout_s") if k in d},
    }
    path = os.path.join(EXTENSION_DIR, "bridge-config.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)
