"""Run the bridge:  py -3 -m bridge            (webhook + control endpoint)
                   py -3 -m bridge --no-webhook   (control endpoint only: setup steps 3-4, before Tailscale)
"""
import sys
import time

from . import control, receiver
from .audio import CallAudioMeter, ensure_audio
from .config import load_config, log
from .duet import Duet
from .extlink import Link, write_extension_config
from .orchestrator import Orchestrator
from .phone import make_phone


def main() -> None:
    cfg = load_config()
    from .config import config_is_private
    if config_is_private() is False:
        log("WARNING: other Windows accounts on this PC can read config.toml (and probably modify this "
            "folder). Run scripts\\lock-down.ps1 to restrict it to your account.")
    try:
        ensure_audio()
    except Exception as e:  # noqa: BLE001  (checked again on every ring)
        log(f"audio setup failed at startup: {e!r}")
    link = Link()
    write_extension_config(cfg)
    orch = Orchestrator(cfg, Duet(cfg, link), make_phone(cfg), meter=CallAudioMeter())
    orch.start_watchdog()
    control.serve(cfg, orch, link)
    if "--no-webhook" not in sys.argv:
        receiver.serve(cfg, orch.trigger, orch.message)
    log("bridge running; Ctrl+C to stop")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


main()
