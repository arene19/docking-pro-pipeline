# Check that every copy of Arene Docking on this computer has the current UI.
# Exits 1 and lists what is stale. apply-ui-everywhere.ps1 runs it last; run it
# alone any time:  powershell -ExecutionPolicy Bypass -File scripts\check-ui-everywhere.ps1
#
# Checks:
#   - every Windows desktop exe (bin\, the no-Docker install, the packs) is the
#     current build, and that build has the current icon embedded
#   - every Arene Docking shortcut (Desktop, Start menu) draws the current icon
#   - the Windows and Linux builds are newer than the icon and the shell pages
#   - the Docker images, the WSL no-Docker app(s) and the packs serve the
#     current web/dist
param([switch]$Quiet)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Version = (Get-Content (Join-Path $Root "VERSION") -Raw).Trim()
$problems = New-Object System.Collections.Generic.List[string]
$passed = 0
function Bad($m) { $problems.Add($m) }
# A native command that writes to stderr throws under $ErrorActionPreference = "Stop"
# in Windows PowerShell 5.1 when its stderr is redirected, even on success; the exit
# code ($LASTEXITCODE) is what these checks read. Run such calls with Continue (#94).
function Invoke-Native([scriptblock]$Block) {
    $saved = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { & $Block 2>$null } finally { $ErrorActionPreference = $saved }
}
function Good($m) { $script:passed++; if (-not $Quiet) { Write-Host "ok    $m" } }
function Hash($p) { (Get-FileHash -Algorithm SHA256 -LiteralPath $p).Hash }
$latin1 = [System.Text.Encoding]::GetEncoding(28591)

$ico = Join-Path $Root "desktop\src-tauri\icons\icon.ico"
$binExe = Join-Path $Root "bin\Arene Docking.exe"
$webAssets = Join-Path $Root "web\dist\assets"

# The largest image in icon.ico; the exe embeds it byte for byte as an icon resource.
function Get-IconProbe {
    $b = [System.IO.File]::ReadAllBytes($ico)
    $count = [BitConverter]::ToUInt16($b, 4); $best = 0; $bestSize = 0
    for ($i = 0; $i -lt $count; $i++) {
        $e = 6 + 16 * $i; $size = [BitConverter]::ToUInt32($b, $e + 8)
        if ($size -gt $bestSize) { $bestSize = $size; $best = [BitConverter]::ToUInt32($b, $e + 12) }
    }
    $take = [Math]::Min(512, $bestSize)
    return $latin1.GetString($b, [int]($best + [Math]::Floor(($bestSize - $take) / 2)), $take)
}
function Test-HasIcon($exe) {
    return $latin1.GetString([System.IO.File]::ReadAllBytes($exe)).Contains($script:probe)
}
function Get-Newest($paths) {
    ($paths | Where-Object { Test-Path $_ } | ForEach-Object { Get-Item $_ } | Sort-Object LastWriteTime -Descending | Select-Object -First 1).LastWriteTime
}

$probe = Get-IconProbe
$designInputs = @($ico) + (Get-ChildItem (Join-Path $Root "desktop\ui") -File | ForEach-Object FullName)
$designTime = Get-Newest $designInputs

# 1. Windows desktop exe -------------------------------------------------------
if (-not (Test-Path $binExe)) { Bad "bin\Arene Docking.exe is missing" }
else {
    $binHash = Hash $binExe
    if (Test-HasIcon $binExe) { Good "bin\Arene Docking.exe has the current icon" } else { Bad "bin\Arene Docking.exe has an old icon embedded (rebuild: scripts\build-desktop-windows.ps1)" }
    if ((Get-Item $binExe).LastWriteTime -ge $designTime) { Good "bin\Arene Docking.exe is newer than the icon and shell pages" } else { Bad "bin\Arene Docking.exe is older than the icon or desktop\ui pages (rebuild it)" }
    $copies = @(Join-Path $env:USERPROFILE "AreneDocking\NoDocker\Arene Docking.exe")
    $copies += Get-ChildItem (Join-Path $Root "release") -Directory -Filter "docking-pro-*-v$Version" -ErrorAction SilentlyContinue |
        ForEach-Object { Join-Path $_.FullName "bin\Arene Docking.exe"; Join-Path $_.FullName "bin\docking-pro-desktop.exe" }
    foreach ($c in $copies) {
        if (-not (Test-Path -LiteralPath $c)) { continue }
        if ((Hash $c) -eq $binHash) { Good "$c is the current build" } else { Bad "$c is an old build (run apply-ui-everywhere; close the app first)" }
    }
}

# 2. Shortcuts -------------------------------------------------------------------
$wsh = New-Object -ComObject WScript.Shell
$icoHash = Hash $ico
$links = @()
$links += Get-ChildItem ([Environment]::GetFolderPath("Desktop")) -Filter "Arene Docking*.lnk" -ErrorAction SilentlyContinue
$links += Get-ChildItem (Join-Path ([Environment]::GetFolderPath("Programs")) "Arene Docking") -Filter "*.lnk" -ErrorAction SilentlyContinue
foreach ($l in $links) {
    $iconPath = ($wsh.CreateShortcut($l.FullName).IconLocation -replace ",-?\d+$", "")
    $where = "shortcut $($l.Name) ($(Split-Path $l.DirectoryName -Leaf))"
    if (-not $iconPath -or -not (Test-Path -LiteralPath $iconPath)) { Bad "$where has no icon file ($iconPath)"; continue }
    if ($iconPath -like "*.ico") {
        if ((Hash $iconPath) -eq $icoHash) { Good "$where icon is current" } else { Bad "$where uses an old icon file: $iconPath" }
    } elseif (Test-HasIcon $iconPath) { Good "$where icon is current" }
    else { Bad "$where takes its icon from an old exe: $iconPath" }
}
$desktopLinks = @(Get-ChildItem ([Environment]::GetFolderPath("Desktop")) -Filter "Arene Docking*.lnk" -ErrorAction SilentlyContinue).Count
$menuLinks = @(Get-ChildItem (Join-Path ([Environment]::GetFolderPath("Programs")) "Arene Docking") -Filter "*.lnk" -ErrorAction SilentlyContinue).Count
if ($menuLinks -ge $desktopLinks) { Good "Start menu has all $desktopLinks Desktop shortcut(s)" } else { Bad "Start menu has $menuLinks of $desktopLinks Desktop shortcuts (run scripts\sync-shortcuts.ps1)" }

# 3. Linux desktop build -----------------------------------------------------------
$linuxBins = @(Join-Path $Root "bin\docking-pro-desktop")
$linuxBins += Get-ChildItem (Join-Path $Root "release") -Directory -Filter "docking-pro-*-v$Version" -ErrorAction SilentlyContinue | ForEach-Object { Join-Path $_.FullName "bin\docking-pro-desktop" }
foreach ($b in $linuxBins) {
    if (-not (Test-Path -LiteralPath $b)) { continue }
    if ((Get-Item -LiteralPath $b).LastWriteTime -ge $designTime) { Good "$b is newer than the icon and shell pages" } else { Bad "$b is older than the icon or desktop\ui pages (rebuild: scripts/build-desktop-linux.sh)" }
}

# 4. Served web UI -------------------------------------------------------------------
$entry = Get-ChildItem $webAssets -Filter "index-*.js" -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $entry) { Bad "web\dist is not built" }
else {
    $name = $entry.Name
    if (Get-Command docker -ErrorAction SilentlyContinue) {
        $images = @("docking-pro:$Version")
        $envFile = Join-Path $Root ".env"
        if (Test-Path $envFile) {
            $m = Select-String -Path $envFile -Pattern '^DOCKING_PRO_IMAGE=(.+)$' | Select-Object -First 1
            if ($m) { $images += $m.Matches[0].Groups[1].Value.Trim() }
        }
        foreach ($img in ($images | Select-Object -Unique)) {
            $null = Invoke-Native { docker image inspect $img }
            if ($LASTEXITCODE -ne 0) { continue }
            $list = Invoke-Native { docker run --rm --entrypoint ls $img /app/web/dist/assets }
            if ($list -contains $name) { Good "Docker image $img serves the current web UI" } else { Bad "Docker image $img has an old web UI (rebuild it)" }
        }
    }
    if (Get-Command wsl.exe -ErrorAction SilentlyContinue) {
        $distros = ((& wsl.exe -l -q) -join "`n") -replace "`0", "" -split "`r?`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ }
        $running = ((& wsl.exe -l -q --running) -join "`n") -replace "`0", "" -split "`r?`n" | ForEach-Object { $_.Trim() }
        foreach ($d in @("AreneDocking", "AreneDocking-spike")) {
            if ($distros -notcontains $d) { continue }
            $list = Invoke-Native { & wsl.exe -d $d -u root -e ls /app/web/dist/assets }
            if ($running -notcontains $d) { & wsl.exe --terminate $d | Out-Null }
            if ($list -contains $name) { Good "no-Docker app $d serves the current web UI" } else { Bad "no-Docker app $d has an old web UI" }
        }
    }
}

Write-Host ""
if ($problems.Count) {
    Write-Host "STALE: $($problems.Count) problem(s), $passed check(s) passed" -ForegroundColor Red
    $problems | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }
    exit 1
}
Write-Host "All $passed checks passed: every copy has the current UI." -ForegroundColor Green
