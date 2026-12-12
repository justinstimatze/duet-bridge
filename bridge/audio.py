"""Keeps Voicemeeter running with the bridge routing and a working clock device."""
from __future__ import annotations

import os
import subprocess
import sys

from .config import ROOT, log

SCRIPT = os.path.join(ROOT, "scripts", "voicemeeter_setup.py")


def ensure_audio() -> bool:
    """Start Voicemeeter if needed and (re)apply routing; switches clock device if one vanished."""
    r = subprocess.run([sys.executable, SCRIPT], capture_output=True, text=True, timeout=30,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    out = (r.stdout + r.stderr).strip().replace("\n", " | ")
    if r.returncode == 0:
        log(f"audio: {out}")
        return True
    log(f"WARNING audio path not ready, the call will be silent: {out}")
    return False
