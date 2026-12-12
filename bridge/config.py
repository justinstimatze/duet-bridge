"""Config loading and logging. Secrets in config.toml are never written to the log."""
from __future__ import annotations

import os
import sys
import threading
import time
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.environ.get("DUET_BRIDGE_CONFIG", os.path.join(ROOT, "config.toml"))
LOG_PATH = os.environ.get("DUET_BRIDGE_LOG", os.path.join(ROOT, "logs", "bridge.log"))
_lock = threading.Lock()


def config_is_private() -> bool | None:
    """False if any account other than you, SYSTEM and Administrators may read config.toml
    (it holds secrets); None if unknown. Compares account SIDs, so it works in any Windows language."""
    import subprocess
    ps = ("$a = Get-Acl -LiteralPath $env:DB_CFG; "
          "$a.Access | ? { $_.AccessControlType -eq 'Allow' -and ($_.FileSystemRights -band 1) } | "
          "% { try { $_.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value } catch { '?' } }; "
          "'ME ' + [Security.Principal.WindowsIdentity]::GetCurrent().User.Value")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                             capture_output=True, text=True, timeout=20, env={**os.environ, "DB_CFG": CONFIG_PATH},
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return None
    if "ME" not in out:
        return None
    me = out[out.index("ME") + 1]
    trusted = {me, "S-1-5-18", "S-1-5-32-544", "S-1-3-0"}   # you, SYSTEM, Administrators, CREATOR OWNER
    readers = out[:out.index("ME")]
    return all(sid in trusted for sid in readers)


def load_config() -> dict:
    if not os.path.exists(CONFIG_PATH):
        sys.exit(f"missing {CONFIG_PATH}: copy config.example.toml to config.toml and edit it")
    # utf-8-sig: Notepad and Windows PowerShell may save with a byte-order mark.
    with open(CONFIG_PATH, encoding="utf-8-sig") as f:
        return tomllib.loads(f.read())


LOG_MAX_BYTES = 1_000_000   # then rotate to bridge.log.1 (one old file kept)


def log(msg: str) -> None:
    """Log events only: no secrets, transcripts or page content are ever passed in here."""
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    with _lock:
        try:
            print(line, flush=True)
        except (OSError, ValueError):   # no console under pythonw
            pass
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        try:
            if os.path.getsize(LOG_PATH) > LOG_MAX_BYTES:
                os.replace(LOG_PATH, LOG_PATH + ".1")
        except OSError:
            pass
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
