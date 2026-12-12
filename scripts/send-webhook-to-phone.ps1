# Sends the webhook URL and signing secret to your phone with Taildrop (end-to-end over your
# tailnet), so you can paste them into the Pebble app. The temporary file is deleted afterwards.
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\send-webhook-to-phone.ps1 -Device <phone name from "tailscale status">
param([Parameter(Mandatory = $true)][string]$Device)
$root = Split-Path -Parent $PSScriptRoot
$ts = Join-Path $env:ProgramFiles "Tailscale\tailscale.exe"
$py = (Get-Command py -ErrorAction Stop).Source
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("duet-webhook-" + [Guid]::NewGuid().ToString("N").Substring(0, 8) + ".txt")
try {
    Push-Location $root
    # The Python code goes in on stdin: Windows PowerShell 5.1 mangles embedded quotes in arguments.
    $code = @'
from bridge.config import load_config
from bridge.receiver import tailnet_ipv4
w = load_config()["webhook"]
ip = tailnet_ipv4() or "<this PC tailnet IP>"
print("URL:")
print("http://%s:%s%s" % (ip, w["port"], w["path"]))
print()
print("Secret:")
print(w["secret"].strip())
'@
    $text = $code | & $py -3 -
    if ($LASTEXITCODE -ne 0) { throw "could not read config.toml" }
    [IO.File]::WriteAllLines($tmp, $text)
    & $ts file cp $tmp "${Device}:"
    if ($LASTEXITCODE -eq 0) { "Sent to $Device. On the phone: Files > Tailscale. Delete it there once pasted." }
    else { "Taildrop failed (is $Device online and yours?)" }
} finally {
    Pop-Location
    Remove-Item $tmp -ErrorAction SilentlyContinue
}
