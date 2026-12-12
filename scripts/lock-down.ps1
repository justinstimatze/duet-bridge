# Restricts this project folder (code, config.toml secrets, logs, MicroSIP settings) to the current
# Windows user, SYSTEM and Administrators. Folders outside your user profile, like C:\dev, often
# let every signed-in user read AND modify them, which would let another account read the secrets
# or change the code the bridge runs as you.
#   Usage: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\lock-down.ps1
#   Undo:  icacls <project folder> /reset /T   (only if the folder holds no links to elsewhere)
$root = Split-Path -Parent $PSScriptRoot
# Only ever touch the duet-bridge folder this script lives in.
foreach ($must in "bridge\receiver.py", "config.example.toml", "extension\manifest.json") {
    if (-not (Test-Path (Join-Path $root $must))) { "Refusing: $root doesn't look like the duet-bridge folder."; exit 1 }
}
$me = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
"Restricting $root to $me, SYSTEM and Administrators."

# 1. The folder itself: no inheritance from the parent, no other explicit entries, then grant only
#    these three (inherited by everything inside).
$acl = Get-Acl -LiteralPath $root
$acl.SetAccessRuleProtection($true, $false)
foreach ($r in @($acl.Access)) { [void]$acl.RemoveAccessRule($r) }
Set-Acl -LiteralPath $root -AclObject $acl
icacls $root /grant:r "${me}:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" /C /Q
if ($LASTEXITCODE -ne 0) { "icacls failed (exit $LASTEXITCODE)."; exit 1 }

# 2. Everything inside: drop explicit entries and inherit from the folder, one folder level at a
#    time, never descending into junctions or symbolic links (icacls /T follows them out of the
#    folder, even with /L). Granting (OI)(CI) on each file with /T instead would leave files with
#    an empty list, which locks out everyone.
$failed = 0
function Reset-Tree([string]$dir) {
    if (Get-ChildItem -LiteralPath $dir -Force | Select-Object -First 1) {
        icacls "$dir\*" /reset /L /C /Q | Out-Null
        if ($LASTEXITCODE -ne 0) { $script:failed++ }
    }
    Get-ChildItem -LiteralPath $dir -Directory -Force |
        Where-Object { -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) } |
        ForEach-Object { Reset-Tree $_.FullName }
}
Reset-Tree $root
if ($failed) { "icacls reported errors in $failed folder(s)." }

# 3. Verify.
$mine = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$others = (Get-Acl -LiteralPath $root).Access | ForEach-Object {
    try { $_.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value } catch { "?" }
} | Where-Object { $_ -notin @($mine, "S-1-5-18", "S-1-5-32-544") }
if ($others) { "WARNING: other entries remain: $($others -join ', ')"; exit 1 }
"Done."
