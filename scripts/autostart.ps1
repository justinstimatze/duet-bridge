# Starts everything the ring needs, in order. Run at login by the shortcut in the Startup folder
# (scripts\install-autostart.ps1). Output goes to logs\autostart.log.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$log = Join-Path $root "logs\autostart.log"
New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null
if ((Test-Path $log) -and (Get-Item $log).Length -gt 1MB) { Move-Item -Force $log "$log.1" }
function Write-Log($m) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $m" | Add-Content $log -Encoding utf8 }
$py = (Get-Command py -ErrorAction SilentlyContinue).Source
if (-not $py) { Write-Log "ERROR: the Python launcher (py.exe) was not found; install Python 3.11+ from python.org"; exit 1 }
$pyw = Join-Path (Split-Path (& $py -3 -c "import sys;print(sys.executable)")) "pythonw.exe"
if (-not (Test-Path $pyw)) { Write-Log "ERROR: pythonw.exe not found next to $py"; exit 1 }
Set-Location $root
Write-Log "autostart begin"

# 1. Voicemeeter Banana + routing (starts Voicemeeter if needed; retries while audio devices appear)
for ($i = 0; $i -lt 6; $i++) {
    $out = & $py -3 scripts\voicemeeter_setup.py 2>&1 | Out-String
    Write-Log "voicemeeter: $($out.Trim())"
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep 10
}

# 2. MicroSIP, minimized
if (-not (Get-Process MicroSIP -ErrorAction SilentlyContinue)) {
    $msip = & $py -3 -c "from bridge.phone import microsip_path; print(microsip_path())"
    Start-Process $msip -ArgumentList "/minimized"
    Write-Log "microsip started"
}

# 3. Duet Chrome window (the duet-bridge extension in it sets up audio routing and connects to the bridge)
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "start-chrome.ps1") | Out-Null
Write-Log "duet chrome started"

# 4. The bridge, hidden (waits for Tailscale itself). Skip if one is already running.
$running = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
    Where-Object { $_.CommandLine -match '-m bridge(\s|$)' -and $_.CommandLine -notmatch 'bridge\.duet' }
if (-not $running) {
    Start-Process $pyw -ArgumentList "-m", "bridge" -WorkingDirectory $root -WindowStyle Hidden
    Write-Log "bridge started"
} else { Write-Log "bridge already running" }
Write-Log "autostart done"
