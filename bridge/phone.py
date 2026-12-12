"""Softphone control: MicroSIP (portable), driven by its command line.

  dial    -> MicroSIP.exe <uri>
  hang up -> MicroSIP.exe /hangupall
  events  -> MicroSIP.ini hooks cmdCallStart / cmdCallEnd run scripts/sip_event.py,
             which tells the bridge over 127.0.0.1 (see control.py).
For an outgoing call, cmdCallStart fires when the far end answers.
"""
from __future__ import annotations

import os
import subprocess

from .config import ROOT, load_config, log


def microsip_path(cfg: dict | None = None) -> str:
    exe = (cfg or load_config())["phone"]["microsip_exe"]
    return exe if os.path.isabs(exe) else os.path.join(ROOT, exe)


class MicroSIP:
    def __init__(self, cfg: dict):
        p = cfg["phone"]
        self.exe = microsip_path(cfg)
        self.uri = p["call_uri"]
        if not self.uri.lower().startswith(("sip:", "sips:")):
            # MicroSIP treats arguments starting with "/" as commands (e.g. /exit); only dial SIP URIs.
            raise SystemExit("phone.call_uri must start with sip: or sips:")
        if not os.path.exists(self.exe):
            log(f"WARNING: MicroSIP not found at {self.exe}")

    def _run(self, *args: str) -> None:
        # MicroSIP forwards the command to its running instance and exits.
        subprocess.Popen([self.exe, *args], close_fds=True)

    def dial(self) -> None:
        self._run(self.uri)

    def hangup(self) -> None:
        self._run("/hangupall")


def make_phone(cfg: dict):
    kind = cfg["phone"].get("kind", "microsip")
    if kind == "microsip":
        return MicroSIP(cfg)
    raise SystemExit(f"unknown phone.kind {kind!r}")
