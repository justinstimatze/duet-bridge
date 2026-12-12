"""Called by the MicroSIP hooks; forwards the event to the bridge on 127.0.0.1.

In MicroSIP.ini, [Settings] (use your own pythonw.exe and project paths):
  cmdCallStart=""<pythonw.exe>" "<project>\\scripts\\sip_event.py" answered"
  cmdCallEnd=""<pythonw.exe>" "<project>\\scripts\\sip_event.py" ended"
MicroSIP appends the caller id; the bridge uses it to ignore events about other calls.
Also usable by hand:  py -3 scripts\\sip_event.py trigger
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bridge import auth  # noqa: E402
from bridge.config import load_config, log  # noqa: E402

event = sys.argv[1] if len(sys.argv) > 1 else ""
# HTTP headers are ASCII; drop control characters too.
caller_id = "".join(c for c in " ".join(sys.argv[2:]) if c.isascii() and c.isprintable())[:200]
if event not in ("answered", "ended", "trigger"):
    sys.exit("usage: sip_event.py answered|ended|trigger [caller-id]")
b = load_config()["bridge"]
for attempt in range(3):          # a lost "ended" would leave the bridge thinking a call is up
    try:
        auth.call(b, f"/event/{event}", timeout=3, extra_headers={"X-Caller-Id": caller_id})
        break
    except (OSError, ValueError, PermissionError) as e:
        if attempt == 2:
            # Under pythonw nobody sees an exception, so leave a trace in the bridge log.
            log(f"softphone hook: could not report {event!r} to the bridge: {e!r}"[:300])
            sys.exit(1)
        time.sleep(1)
