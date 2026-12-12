"""Start and stop Duet's voice mode and send it messages, through the duet-bridge Chrome extension.

Usage, while the bridge is running:
    py -3 -m bridge.duet status     is voice mode on?
    py -3 -m bridge.duet start | stop
    py -3 -m bridge.duet routing    did the page find the virtual cables? (yes/no only)
    py -3 -m bridge.duet probe      labels of voice-related buttons (to tune the patterns)
    py -3 -m bridge.duet devices    audio devices the page sees (labels only)

Only button labels and device names are read. Cookies, storage and conversation text are never
read, logged or copied.
"""
from __future__ import annotations

import sys

from . import auth
from .config import load_config, log
from .extlink import Link


class Duet:
    def __init__(self, cfg: dict, link: Link):
        self.cfg = cfg["duet"]
        self.link = link

    def _page_check(self, r: dict) -> None:
        if r.get("page_ok") is False:
            log("WARNING: claude.ai isn't showing Duet (probably a Cloudflare check): "
                "solve it in the Duet Chrome window")

    def start(self, should_continue=lambda: True) -> bool:
        """Click "Talk with Claude". should_continue() is checked right before, so a slow start for
        a call that already ended never turns voice on."""
        if not should_continue():
            log("duet: call ended before voice started; not starting it")
            return False
        r = self.link.command("start", timeout=float(self.cfg.get("start_timeout_s", 8)) + 12)
        self._page_check(r)
        if r.get("already"):
            log("duet: voice already active")
            return True
        if r.get("clicked"):
            log("duet: clicked %r" % r["clicked"])
            return True
        if r.get("page_ok") is not False:
            log("duet: start button not found; run `py -3 -m bridge.duet probe` and adjust start_button_regex")
        return False

    def stop(self) -> bool:
        r = self.link.command("stop")
        if r.get("clicked"):
            log("duet: clicked %r" % r["clicked"])
            return True
        log("duet: stop button not found; sent Escape")
        return False

    def is_active(self) -> bool:
        return bool(self.link.command("status", timeout=5).get("active"))

    def send_text(self, text: str) -> bool:
        """Type text into Duet's message box and press Send. Never reads what is already there."""
        r = self.link.command("send", {"text": text}, timeout=30)
        if r.get("sent"):
            log(f"duet: sent a {len(text)}-character message")
            return True
        log(f"duet: message not sent ({r.get('why', 'unknown reason')})")
        return False


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "status"
    if cmd not in ("status", "start", "stop", "routing", "probe", "devices"):
        print(__doc__)
        return 2
    try:
        _, out = auth.call(load_config()["bridge"], "/ext/cli", {"cmd": cmd}, timeout=40)
    except OSError as e:
        print(f"bridge not reachable ({e}); is `py -3 -m bridge` running?")
        return 1
    out = out or {}
    if "error" in out:
        print(out["error"])
        return 1
    if cmd == "status":
        print("active" if out.get("active") else "inactive",
              "" if out.get("page_ok", True) else "(claude.ai is showing a check, not Duet)")
    elif cmd == "devices":
        print("\n".join(out.get("devices") or []))
    elif cmd == "probe":
        print("\n".join(out.get("buttons") or []))
    else:
        print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
