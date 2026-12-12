"""Create config.toml from config.example.toml with fresh random secrets filled in.

    py -3 scripts\\init_config.py            refuses to overwrite an existing config.toml
Secrets are written to the file only, never printed.
"""
import os
import secrets
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
src, dst = os.path.join(ROOT, "config.example.toml"), os.path.join(ROOT, "config.toml")
if os.path.exists(dst):
    sys.exit("config.toml already exists; edit it, or delete it first to start over")
text = open(src, encoding="utf-8").read()
for old, new in (('control_token = "CHANGE-ME"', f'control_token = "{secrets.token_urlsafe(24)}"'),
                 ('path = "/index/CHANGE-ME"', f'path = "/index/{secrets.token_urlsafe(16)}"'),
                 ('secret = "CHANGE-ME"', f'secret = "{secrets.token_urlsafe(48)}"')):
    assert old in text, old
    text = text.replace(old, new)
with open(dst, "w", encoding="utf-8", newline="\n") as f:
    f.write(text)
print("created config.toml with fresh secrets. Still to fill in: [phone] call_uri.")
print("Then restrict it to your account:  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\lock-down.ps1")
