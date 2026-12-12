# Starts Chrome with the dedicated Duet profile (where the duet-bridge extension is installed).
# No remote-debugging port: the bridge talks to the extension, not to Chrome.
# The profile lives outside the code folder so the signed-in session is never copied or committed.
param(
    [string]$Url = "https://claude.ai/duet",
    [string]$ProfileDir = "$env:LOCALAPPDATA\duet-bridge\chrome-profile"
)
$chrome = "$env:ProgramFiles\Google\Chrome\Application\chrome.exe"
if (-not (Test-Path $chrome)) { $chrome = "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe" }
if (-not (Test-Path $chrome)) { throw "Chrome not found" }
New-Item -ItemType Directory -Force $ProfileDir | Out-Null

$running = Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" |
    Where-Object { $_.CommandLine -and $_.CommandLine.Contains($ProfileDir) }
if ($running) { Write-Host "Duet Chrome already running"; return }

$chromeArgs = @(
    "--user-data-dir=`"$ProfileDir`"",
    "--autoplay-policy=no-user-gesture-required",     # Duet may play audio without a click on the page
    "--disable-background-timer-throttling",           # keep the extension responsive while minimized
    "--disable-renderer-backgrounding",
    "--disable-backgrounding-occluded-windows",
    "--no-first-run",
    "--no-default-browser-check",
    $Url
)
Start-Process -FilePath $chrome -ArgumentList $chromeArgs
Write-Host "Started Duet Chrome (profile: $ProfileDir)"
