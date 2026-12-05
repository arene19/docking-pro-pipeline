# Repair Windows loopback for the live WSL API on :8001.
#
# Symptoms this fixes:
# - Arene popup: "Cannot reach the local API at http://127.0.0.1:8001/health"
#   while WSL `curl http://127.0.0.1:8001/health` still works.
# - Stale Cursor auto-forward (NodeService) holding 127.0.0.1:8001 after the
#   WSL API restarted.
# - Leftover Docker on :8000 serving an older SPA (no ligand drawings).
#
# Called by start-desktop-*-dev.vbs before Arene Docking.exe attaches.
param(
    [string]$WslDistro = "Ubuntu",
    [string]$LinuxRoot = "",
    [switch]$ClearWebView
)

$ErrorActionPreference = "Continue"

function Test-Health([string]$url, [int]$sec = 3) {
    try {
        $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec $sec
        return [int]$r.StatusCode
    } catch {
        return 0
    }
}

function Get-ListenOwner([int]$port) {
    $c = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $c) { return $null }
    return Get-CimInstance Win32_Process -Filter ("ProcessId=" + $c.OwningProcess) -ErrorAction SilentlyContinue
}

Write-Host "[ensure-windows-loopback] checking Windows health on :8001, :8000, and :8002"

function Write-UiStamp([string]$url) {
    $folder = Join-Path $env:LOCALAPPDATA "DockingProBuild"
    Set-Content -Path (Join-Path $folder "active-ui.txt") -Value "$url`n" -NoNewline
    Set-Content -Path (Join-Path $folder "dev-url.txt") -Value "$url`n" -NoNewline
}

$health8001 = Test-Health "http://127.0.0.1:8001/health" 3
$health8000 = Test-Health "http://127.0.0.1:8000/health" 3
$health8002 = Test-Health "http://127.0.0.1:8002/health" 3
if ($health8001 -ge 200) {
    Write-Host "[ensure-windows-loopback] :8001 already reachable from Windows"
    Write-UiStamp "http://127.0.0.1:8001/app"
    exit 0
}
if ($health8000 -ge 200) {
    Write-Host "[ensure-windows-loopback] :8000 already reachable from Windows"
    Write-UiStamp "http://127.0.0.1:8000/app"
    exit 0
}
if ($health8002 -ge 200) {
    Write-Host "[ensure-windows-loopback] :8002 already reachable from Windows"
    Write-UiStamp "http://127.0.0.1:8002/app"
    exit 0
}

Write-Host "[ensure-windows-loopback] no live API yet; checking stale listeners"

# Leftover customer/dev Docker on :8000 hides the current Ligands drawings.
try {
    docker rm -f pro-docking-pro-api-1 academic-docking-pro-api-1 enterprise-docking-pro-api-1 `
        docking-pro-api docking-pro 2>$null | Out-Null
    docker ps -aq --filter "publish=8000" | ForEach-Object { docker rm -f $_ 2>$null | Out-Null }
} catch { }

$hadLeftover8000 = [bool](Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue)
if ($hadLeftover8000) {
    $owner8000 = Get-ListenOwner 8000
    if ($owner8000 -and $owner8000.Name -match "wslrelay|wslhost|docker-proxy") {
        Write-Host ("[ensure-windows-loopback] stopping leftover :8000 pid=" + $owner8000.ProcessId + " " + $owner8000.Name)
        Stop-Process -Id $owner8000.ProcessId -Force -ErrorAction SilentlyContinue
        $ClearWebView = $true
    }
}

if ((Test-Health "http://127.0.0.1:8001/health" 3) -ge 200) {
    Write-Host "[ensure-windows-loopback] :8001 already reachable from Windows"
    exit 0
}

$owner = Get-ListenOwner 8001
if ($owner) {
    Write-Host ("[ensure-windows-loopback] :8001 owner=" + $owner.Name + " pid=" + $owner.ProcessId)
    $cmd = [string]$owner.CommandLine
    $staleCursor = ($owner.Name -eq "Cursor.exe" -and $cmd -match "node.mojom.NodeService")
    $staleRelay = ($owner.Name -match "wslrelay|wslhost")
    if ($staleCursor) {
        Write-Host "[ensure-windows-loopback] Cursor NodeService owns :8001 — not killing it (crashes Cursor and it rebinds)."
        Write-Host "[ensure-windows-loopback] Unforward 8000/8001 in Cursor Ports so WSL can own :8001."
    } elseif ($staleRelay) {
        Write-Host "[ensure-windows-loopback] freeing stale Windows :8001 listener"
        Stop-Process -Id $owner.ProcessId -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 2
        $ClearWebView = $true
    }
}

if (-not $LinuxRoot) {
    $linuxFile = Join-Path $env:LOCALAPPDATA "DockingProBuild\dev-root-linux.txt"
    if (Test-Path -LiteralPath $linuxFile) {
        $LinuxRoot = (Get-Content -LiteralPath $linuxFile -Raw).Trim()
    }
}
$distroFile = Join-Path $env:LOCALAPPDATA "DockingProBuild\dev-root-distro.txt"
if (Test-Path -LiteralPath $distroFile) {
    $fromFile = (Get-Content -LiteralPath $distroFile -Raw).Trim()
    if ($fromFile) { $WslDistro = $fromFile }
}

if ($LinuxRoot) {
    Write-Host "[ensure-windows-loopback] rebinding WSL API on :8001"
    & wsl.exe -d $WslDistro --cd $LinuxRoot -e bash -lc "./scripts/ensure-live-ui.sh --rebind"
}

$ok = 0
for ($i = 1; $i -le 20; $i++) {
    $ok = Test-Health "http://127.0.0.1:8001/health" 3
    if ($ok -ge 200) { break }
    Start-Sleep -Seconds 1
}
Write-Host ("[ensure-windows-loopback] windows :8001 health=" + $ok)

if ($ClearWebView) {
    Write-Host "[ensure-windows-loopback] clearing Arene WebView cache/history so it cannot reopen :8000"
    Get-Process -ErrorAction SilentlyContinue |
        Where-Object { $_.ProcessName -in @("Arene Docking", "docking-pro-desktop") } |
        Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 1
    $profile = Join-Path $env:LOCALAPPDATA "com.dockingpro.desktop\EBWebView\Default"
    @(
        "Cache", "Code Cache", "GPUCache", "History", "Visited Links",
        "Sessions", "Current Session", "Last Session", "Session Storage"
    ) | ForEach-Object {
        $p = Join-Path $profile $_
        if (Test-Path -LiteralPath $p) {
            Remove-Item -LiteralPath $p -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

$stampUrl = "http://127.0.0.1:8001/app"
if ($ok -lt 200) {
    $ok8002 = Test-Health "http://127.0.0.1:8002/health" 3
    Write-Host ("[ensure-windows-loopback] windows :8002 health=" + $ok8002)
    if ($ok8002 -ge 200) {
        $stampUrl = "http://127.0.0.1:8002/app"
        $ok = $ok8002
    }
}

$stamp = Join-Path $env:LOCALAPPDATA "DockingProBuild\active-ui.txt"
Set-Content -Path $stamp -Value "$stampUrl`n" -NoNewline
Set-Content -Path (Join-Path $env:LOCALAPPDATA "DockingProBuild\dev-url.txt") -Value "$stampUrl`n" -NoNewline

if ($ok -lt 200) { exit 1 }
exit 0
