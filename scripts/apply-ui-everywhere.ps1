# Apply a UI change everywhere on this computer, in one go.
#
#   1. design/tokens.json  -> generated CSS, PDF colours and icons (scripts/apply-design.py)
#   2. web app             -> web/dist (what Docker and the no-Docker app serve)
#   3. Docker app          -> dev image (the tag in .env's DOCKING_PRO_IMAGE), restarted if running
#   4. no-Docker app       -> WSL distros AreneDocking / AreneDocking-spike: new web/dist + PDF colours
#   5. desktop apps        -> Windows .exe (bin\Arene Docking.exe) and Linux .deb / AppImage
#   6. release packs       -> only with -Packs: release\docking-pro-{academic,pro,enterprise}-vVERSION
#   then: Desktop shortcuts mirrored into the Start menu (scripts\sync-shortcuts.ps1), and
#         scripts\check-ui-everywhere.ps1 fails if any copy, shortcut or server is still old
#
# Usage (from the repo root, or double-click apply-ui-everywhere.bat):
#   powershell -ExecutionPolicy Bypass -File scripts\apply-ui-everywhere.ps1
#   ... -Packs                 also rebuild the release packs (slow; publishes nothing)
#   ... -SkipDocker -SkipWsl -SkipDesktop -SkipLinuxDesktop   leave a target alone
#
# Nothing is published or pushed. The no-Docker server is restarted only when no
# docking job is running; otherwise the new web UI is still served and the PDF
# colours apply after its next restart.
param(
    [switch]$Packs,
    [switch]$SkipDocker,
    [switch]$SkipWsl,
    [switch]$SkipDesktop,
    [switch]$SkipLinuxDesktop,
    [string]$LinuxDistro = "Ubuntu",
    [string]$MaintenanceEnd = "",
    [string[]]$AppDistros = @("AreneDocking", "AreneDocking-spike")
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root
$Version = (Get-Content (Join-Path $Root "VERSION") -Raw).Trim()
$results = New-Object System.Collections.Generic.List[string]

function Step($name) { Write-Host ""; Write-Host "=== $name ===" -ForegroundColor Cyan }
function Done($msg) { $results.Add("OK    $msg"); Write-Host "OK: $msg" -ForegroundColor Green }
function Skip($msg) { $results.Add("SKIP  $msg"); Write-Host "Skipped: $msg" -ForegroundColor Yellow }
function Invoke-Checked([string]$what, [scriptblock]$block) {
    & $block
    if ($LASTEXITCODE -ne 0) { throw "$what failed (exit $LASTEXITCODE)" }
}
function Get-Distros {
    $raw = (& wsl.exe -l -q) -join "`n"
    return ($raw -replace "`0", "") -split "`r?`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ }
}
# Path as WSL sees it (C:\x\y -> /mnt/c/x/y).
function ConvertTo-WslPath([string]$p) { return "/mnt/" + $p.Substring(0, 1).ToLower() + ($p.Substring(2) -replace "\\", "/") }
$WslRoot = ConvertTo-WslPath $Root
# Windows PowerShell mangles multi-line arguments to wsl.exe, so shell code goes
# through a temporary LF-only script file instead.
function Invoke-WslScript([string]$distro, [string]$code, [string]$user = "root") {
    $tmp = Join-Path $env:TEMP ("arene-apply-ui-" + [guid]::NewGuid().ToString("N") + ".sh")
    [System.IO.File]::WriteAllText($tmp, ($code -replace "`r", ""), (New-Object System.Text.UTF8Encoding $false))
    try {
        $out = & wsl.exe -d $distro -u $user -e bash (ConvertTo-WslPath $tmp)
        $script:WslExit = $LASTEXITCODE
        return $out
    } finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
}

# 1. Design tokens -------------------------------------------------------------
Step "1/6 Design tokens"
Invoke-Checked "apply-design.py" { python (Join-Path $Root "scripts\apply-design.py") }
Done "generated files from design/tokens.json"

# 2. Web app -------------------------------------------------------------------
Step "2/6 Web app (web/dist)"
Push-Location (Join-Path $Root "web")
try {
    if (-not (Test-Path "node_modules\.bin\vitest.cmd")) { Invoke-Checked "npm ci" { npm ci --no-audit --no-fund } }
    Invoke-Checked "npm run build" { npm run build }
} finally { Pop-Location }
Done "web/dist rebuilt"

# 3. Docker app ----------------------------------------------------------------
Step "3/6 Docker app"
if ($SkipDocker) { Skip "Docker (asked)" }
elseif (-not (Get-Command docker -ErrorAction SilentlyContinue)) { Skip "Docker (docker not found)" }
else {
    $image = "docking-pro:$Version-dev"
    $envFile = Join-Path $Root ".env"
    if (Test-Path $envFile) {
        $line = Select-String -Path $envFile -Pattern '^DOCKING_PRO_IMAGE=(.+)$' | Select-Object -First 1
        if ($line) { $image = $line.Matches[0].Groups[1].Value.Trim() }
    }
    # A customer-mode image ignores DOCKING_PRO_TIER, which a dev Docker app relies on,
    # so this always builds the developer image under the tag the Docker app uses.
    Invoke-Checked "docker build" { docker build -t $image $Root }
    $running = docker ps --filter "name=^docking-pro-api$" --format "{{.Names}}"
    if ($running) {
        Invoke-Checked "docker compose up" { docker compose up -d docking-pro-api }
        Done "Docker image $image rebuilt and the running app restarted"
    } else {
        Done "Docker image $image rebuilt (app not running; it serves the new UI when started)"
    }
}

# 4. No-Docker app (WSL) -------------------------------------------------------
Step "4/6 No-Docker app (WSL)"
if ($SkipWsl) { Skip "no-Docker app (asked)" }
elseif (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) { Skip "no-Docker app (WSL not found)" }
else {
    $distros = Get-Distros
    $running = ((& wsl.exe -l -q --running) -join "`n") -replace "`0", ""
    foreach ($d in $AppDistros) {
        if ($distros -notcontains $d) { Skip "$d (not installed)"; continue }
        $wasRunning = ($running -split "`r?`n" | ForEach-Object { $_.Trim() }) -contains $d
        $copy = @"
set -e
[ -d /app/web ] || { echo "no /app/web in this distro"; exit 3; }
owner=`$(stat -c %U:%G /app/web/dist 2>/dev/null || echo root:root)
rm -rf /app/web/dist.new
cp -r '$WslRoot/web/dist' /app/web/dist.new
chown -R `$owner /app/web/dist.new
rm -rf /app/web/dist
mv /app/web/dist.new /app/web/dist
cp '$WslRoot/src/docking_pro/export/design_tokens.py' /app/src/docking_pro/export/design_tokens.py
"@
        Invoke-WslScript $d $copy | ForEach-Object { Write-Host $_ }
        if ($script:WslExit -ne 0) { throw "copying into $d failed (exit $script:WslExit)" }
        if (-not $wasRunning) {
            & wsl.exe --terminate $d | Out-Null
            Done "$d updated (it was stopped; left stopped)"
            continue
        }
        # Restart the server only when no docking job is running.
        $restart = @'
busy=""; server=""
for p in /proc/[0-9]*; do
  c=$(tr '\0' ' ' < $p/cmdline 2>/dev/null) || continue
  case "$c" in
    *docking_pro.api.server*) server="${p#/proc/}" ;;
    *vina*|*gnina*|*smina*|*fpocket*|*p2rank*|*docking_pro.workflow*|*docking_pro.pipeline*) busy=1 ;;
  esac
done
[ -n "$busy" ] && { echo busy; exit 0; }
[ -n "$server" ] && kill "$server"
for i in $(seq 1 15); do [ -n "$server" ] && [ -d /proc/$server ] && sleep 1; done
[ -x /opt/arene/bin/start ] && su arene -s /bin/sh -c /opt/arene/bin/start >/dev/null && echo restarted
'@
        $out = Invoke-WslScript $d $restart
        if ($out -match "busy") { Done "$d updated (a docking job is running: server not restarted; PDF colours apply after its next restart)" }
        else { Done "$d updated and server restarted" }
    }
}

# 5. Desktop apps ----------------------------------------------------------------
Step "5/6 Desktop apps"
if ($SkipDesktop) { Skip "Windows desktop app (asked)" }
else {
    Invoke-Checked "Windows desktop build" { powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root "scripts\build-desktop-windows.ps1") -SkipInstall -NoDesktopShortcut }
    Done "Windows desktop app rebuilt (bin\Arene Docking.exe, shortcut icon)"
    # The no-Docker install keeps its own copy of the desktop exe.
    $noDockerExe = Join-Path $env:USERPROFILE "AreneDocking\NoDocker\Arene Docking.exe"
    if (Test-Path $noDockerExe) {
        $inUse = Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $noDockerExe }
        if ($inUse) {
            Skip "no-Docker desktop exe (it is open: close Arene Docking and run this again)"
        } else {
            Copy-Item -Force (Join-Path $Root "bin\Arene Docking.exe") $noDockerExe
            Done "no-Docker desktop exe updated ($noDockerExe)"
        }
    }
    & (Join-Path $Root "scripts\sync-shortcuts.ps1")
    Done "Start menu shortcuts match the Desktop ones"
    # Make Windows redraw shortcut icons instead of showing its cached copy.
    $ie4 = Join-Path $env:WINDIR "System32\ie4uinit.exe"
    if (Test-Path $ie4) { & $ie4 -show 2>$null }
}
if ($SkipLinuxDesktop) { Skip "Linux desktop app (asked)" }
elseif ((Get-Distros) -notcontains $LinuxDistro) { Skip "Linux desktop app ($LinuxDistro WSL distro not installed)" }
else {
    & wsl.exe -d $LinuxDistro -e bash -lc "cd '$WslRoot' && ./scripts/build-desktop-linux.sh"
    if ($LASTEXITCODE -ne 0) { throw "Linux desktop build failed (exit $LASTEXITCODE)" }
    # Keep the plain Linux binary in bin\ in step with the installers.
    & wsl.exe -d $LinuxDistro -e bash -lc "cp ~/.cache/docking-pro/desktop-target/release/docking-pro-desktop '$WslRoot/bin/docking-pro-desktop'"
    Done "Linux desktop app rebuilt (.deb, AppImage, bin/docking-pro-desktop)"
}

# 6. Release packs ---------------------------------------------------------------
Step "6/6 Release packs"
if (-not $Packs) { Skip "release packs (add -Packs to rebuild them)" }
elseif ((Get-Distros) -notcontains $LinuxDistro) { Skip "release packs ($LinuxDistro WSL distro not installed)" }
else {
    # --all-tiers cuts paid packs, so update-customer.sh requires a window. Without
    # -MaintenanceEnd this step can only throw, so name the missing flag here rather
    # than surfacing an exit 2 from two layers down.
    if (-not $MaintenanceEnd) {
        throw "release packs need -MaintenanceEnd YYYY-MM-DD (--all-tiers cuts Pro and Enterprise packs, and every paid key needs an update window)"
    }
    & wsl.exe -d $LinuxDistro -e bash -lc "cd '$WslRoot' && ./scripts/update-customer.sh $Version --all-tiers --maintenance-end='$MaintenanceEnd'"
    if ($LASTEXITCODE -ne 0) { throw "pack build failed (exit $LASTEXITCODE)" }
    Done "release packs v$Version rebuilt for all tiers (nothing published)"
}

Write-Host ""
Write-Host "=== Summary ===" -ForegroundColor Cyan
$results | ForEach-Object { Write-Host $_ }

# Last: prove it. Fails (exit 1) and names anything still showing the old UI.
Step "Check every copy"
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root "scripts\check-ui-everywhere.ps1") -Quiet
exit $LASTEXITCODE
