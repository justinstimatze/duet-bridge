"""Keeps Voicemeeter running with the bridge routing and a working clock device."""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading

from .config import ROOT, log

SCRIPT = os.path.join(ROOT, "scripts", "voicemeeter_setup.py")


def voicemeeter_dir() -> str:
    """Voicemeeter's install folder: VOICEMEETER_DIR, else the default paths, else the folder its
    uninstaller is registered in (covers installs to a custom location)."""
    cands = [os.environ.get("VOICEMEETER_DIR", "")]
    for pf in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if pf:
            cands.append(os.path.join(pf, "VB", "Voicemeeter"))
    try:
        import winreg
        for root in (r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
                     r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"):
            try:
                k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root)
            except OSError:
                continue
            for i in range(winreg.QueryInfoKey(k)[0]):
                name = winreg.EnumKey(k, i)
                if name.startswith("VB:Voicemeter") or name.startswith("VB:Voicemeeter"):
                    try:
                        u = winreg.QueryValueEx(winreg.OpenKey(k, name), "UninstallString")[0]
                        cands.append(os.path.dirname(u.strip('"')))
                    except OSError:
                        pass
    except ImportError:
        pass
    for d in cands:
        if d and os.path.exists(os.path.join(d, "VoicemeeterRemote64.dll")):
            return d
    raise FileNotFoundError("Voicemeeter not found; install Voicemeeter Banana, or set VOICEMEETER_DIR")


class CallAudioMeter:
    """Reads Voicemeeter's input levels for the two call paths: the call's incoming audio (VAIO
    strip) and Duet's voice (AUX strip). Used to end a call whose hang-up report got lost."""
    VAIO_IN = range(6, 14)
    AUX_IN = range(14, 22)

    def __init__(self):
        self._vm = None
        self._lock = threading.Lock()

    def level(self) -> float | None:
        """Loudest of the two paths right now (0..1+), or None if Voicemeeter can't be read."""
        with self._lock:
            try:
                if self._vm is None:
                    vm = ctypes.WinDLL(os.path.join(voicemeeter_dir(), "VoicemeeterRemote64.dll"))
                    if vm.VBVMR_Login() not in (0, 1):
                        return None
                    self._vm = vm
                self._vm.VBVMR_IsParametersDirty()
                best = 0.0
                for c in (*self.VAIO_IN, *self.AUX_IN):
                    f = ctypes.c_float()
                    if self._vm.VBVMR_GetLevel(0, c, ctypes.byref(f)) == 0:
                        best = max(best, f.value)
                return best
            except (OSError, AttributeError):
                self._vm = None
                return None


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
