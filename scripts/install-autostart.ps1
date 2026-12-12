# Adds (or with -Remove, deletes) a shortcut in this user's Startup folder that runs autostart.ps1 at login.
param([switch]$Remove)
$lnk = Join-Path ([Environment]::GetFolderPath("Startup")) "duet-bridge.lnk"
if ($Remove) { Remove-Item $lnk -ErrorAction SilentlyContinue; "removed $lnk"; return }
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
$s.TargetPath = "powershell.exe"
$s.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$PSScriptRoot\autostart.ps1`""
$s.WorkingDirectory = Split-Path -Parent $PSScriptRoot
$s.WindowStyle = 7
$s.Description = "duet-bridge: ring -> call -> Duet"
$s.Save()
"created $lnk"
