# Link Windows Desktop shortcut to WSL dev project (live src/ bind-mount).
param(
    [string]$WslProjectPath = "",
    [string]$ExePath = ""
)

$ErrorActionPreference = "Stop"
$ScriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$DefaultWslRepo = Split-Path -Parent $ScriptRoot

function Get-WslUncPath {
    param([string]$LinuxPath)
    if ([string]::IsNullOrWhiteSpace($LinuxPath)) { return $null }
    $LinuxPath = $LinuxPath.Trim()
    if ($LinuxPath -match '^\\\\wsl') {
        return $LinuxPath
    }
    if ($LinuxPath -match '^/mnt/([a-zA-Z])/(.*)$') {
        $drive = $Matches[1].ToUpper()
        $rest = $Matches[2] -replace '/', '\'
        return "${drive}:\$rest"
    }
    if ($LinuxPath -match '^/') {
        $distroRaw = (wsl.exe -l -q 2>$null | Where-Object { $_.Trim() -ne '' } | Select-Object -First 1)
        $distro = if ($distroRaw) { ($distroRaw -replace "[\r\n\0]", "").Trim() } else { "Ubuntu" }
        $rest = $LinuxPath.TrimStart('/') -replace '/', '\'
        return "\\wsl.localhost\$distro\$rest"
    }
    return $null
}

function Get-WslDevRootBin {
    $devRootFile = Join-Path $env:LOCALAPPDATA "DockingProBuild\dev-root.txt"
    if (-not (Test-Path $devRootFile)) { return $null }
    $devRoot = (Get-Content $devRootFile -Raw).Trim()
    if ([string]::IsNullOrWhiteSpace($devRoot)) { return $null }
    return Join-Path $devRoot "bin"
}

function Find-WslProjectRoot {
    if ($WslProjectPath) {
        $unc = Get-WslUncPath $WslProjectPath.Trim()
        if ($unc) { return $unc }
        return $WslProjectPath.Trim()
    }
    if ($DefaultWslRepo -match '^\\\\wsl') {
        return $DefaultWslRepo
    }
    $leaf = Split-Path -Leaf $DefaultWslRepo
    $wslPwd = (wsl.exe -e bash -lc "for d in ~/$leaf ~/docking_pro_pipeline; do if [ -f \"`$d/docker-compose.yml\" ]; then cd \"`$d\" && pwd && break; fi; done" 2>$null)
    if ($wslPwd) {
        $wslPwd = ($wslPwd -replace "[\r\n]", "").Trim()
        $unc = Get-WslUncPath $wslPwd
        if ($unc) { return $unc }
    }
    throw @"
Could not detect WSL project root.
Run from repo scripts folder, or pass an explicit path:
  .\link-desktop-to-wsl.ps1 -WslProjectPath '\\wsl.localhost\Ubuntu\home\YOU\docking_pro_pipeline'
"@
}

function Set-EnvPrebuiltFalse {
    param([string]$Root)
    $envFile = Join-Path $Root ".env"
    if (-not (Test-Path $envFile)) {
        Copy-Item (Join-Path $Root ".env.example") $envFile -ErrorAction SilentlyContinue
    }
    if (-not (Test-Path $envFile)) { return }
    $lines = Get-Content $envFile
    $out = @()
    $seen = $false
    foreach ($line in $lines) {
        if ($line -match '^DOCKING_PRO_USE_PREBUILT=') {
            $out += 'DOCKING_PRO_USE_PREBUILT=false'
            $seen = $true
        } else {
            $out += $line
        }
    }
    if (-not $seen) { $out += 'DOCKING_PRO_USE_PREBUILT=false' }
    Set-Content -Path $envFile -Value $out
}

function Clear-WindowsFileBlock {
    param([string]$Path)
    if (-not $Path -or -not (Test-Path -LiteralPath $Path)) { return }
    Unblock-File -LiteralPath $Path -ErrorAction SilentlyContinue
    $zone = "${Path}:Zone.Identifier"
    if (Test-Path -LiteralPath $zone) {
        Remove-Item -LiteralPath $zone -Force -ErrorAction SilentlyContinue
    }
}

function Get-WslDistroFromPath {
    param([string]$UncOrPath)
    if ($UncOrPath -match '^\\\\wsl\.localhost\\([^\\]+)\\') {
        return $Matches[1]
    }
    if ($UncOrPath -match '^\\\\wsl\$\\([^\\]+)\\') {
        return $Matches[1]
    }
    $distroRaw = (wsl.exe -l -q 2>$null | Where-Object { $_.Trim() -ne '' } | Select-Object -First 1)
    if ($distroRaw) {
        return ($distroRaw -replace "[\r\n\0]", "").Trim()
    }
    return "Ubuntu"
}

function Invoke-WslInProject {
    param(
        [string]$LinuxRoot,
        [string]$WslUncRoot,
        [string]$Command
    )
    if ([string]::IsNullOrWhiteSpace($LinuxRoot) -or $LinuxRoot -notmatch '^/') {
        throw "Invalid WSL Linux path: '$LinuxRoot' (expected /home/...)"
    }
    $distro = Get-WslDistroFromPath $WslUncRoot
    Write-Host "  wsl -d $distro --cd $LinuxRoot -- $Command" -ForegroundColor DarkGray
    & wsl.exe -d $distro --cd $LinuxRoot -e bash -lc $Command
    if ($LASTEXITCODE -ne 0) {
        throw "WSL command failed (exit $LASTEXITCODE): $Command"
    }
}

function Get-WslLinuxPath {
    param([string]$UncOrPath)
    if ([string]::IsNullOrWhiteSpace($UncOrPath)) { return $null }
    $UncOrPath = $UncOrPath.Trim()
    if ($UncOrPath -match '^/') {
        return $UncOrPath
    }
    if ($UncOrPath -match '^\\\\wsl\.localhost\\([^\\]+)\\(.+)$') {
        $linuxRest = $Matches[2] -replace '\\', '/'
        return "/$linuxRest"
    }
    return $null
}

function Copy-TierLaunchers {
    param([string]$SourceRoot, [string]$DestRoot)
    if (-not (Test-Path $DestRoot)) {
        New-Item -ItemType Directory -Force -Path $DestRoot | Out-Null
    }
    $patterns = @(
        'start-desktop-academic*',
        'start-desktop-pro*',
        'start-desktop-enterprise*',
        'start-academic.sh',
        'start-pro.sh',
        'start-enterprise.sh',
        'start-desktop-dev.vbs',
        'start-desktop-dev.bat',
        'start-desktop-dev.sh'
    )
    foreach ($pattern in $patterns) {
        Get-ChildItem -Path $SourceRoot -Filter $pattern -ErrorAction SilentlyContinue | ForEach-Object {
            Copy-Item -Force -LiteralPath $_.FullName -Destination $DestRoot
            Clear-WindowsFileBlock -Path (Join-Path $DestRoot $_.Name)
        }
    }
    $loopback = Join-Path $SourceRoot "scripts\ensure-windows-loopback.ps1"
    if (Test-Path -LiteralPath $loopback) {
        $scriptDest = Join-Path $DestRoot "scripts"
        New-Item -ItemType Directory -Force -Path $scriptDest | Out-Null
        Copy-Item -Force -LiteralPath $loopback -Destination (Join-Path $scriptDest "ensure-windows-loopback.ps1")
        Clear-WindowsFileBlock -Path (Join-Path $scriptDest "ensure-windows-loopback.ps1")
    }
}

function New-WscriptDesktopShortcut {
    param(
        [string]$ShortcutPath,
        [string]$VbsPath,
        [string]$WorkDir,
        [string]$IconFile,
        [string]$Description
    )
    # Always target wscript.exe and replace Arguments entirely.
    # If TargetPath is the .vbs, leftover customer-pack arguments stay on the
    # .lnk and Explorer appends them after the script.
    $wscript = Join-Path $env:SystemRoot 'System32\wscript.exe'
    if (-not (Test-Path -LiteralPath $wscript)) {
        $wscript = 'wscript.exe'
    }
    $Wsh = New-Object -ComObject WScript.Shell
    $Sc = $Wsh.CreateShortcut($ShortcutPath)
    $Sc.TargetPath = $wscript
    $Sc.Arguments = "//nologo `"$VbsPath`""
    $Sc.WorkingDirectory = $WorkDir
    $Sc.WindowStyle = 1
    if ($IconFile) {
        $Sc.IconLocation = "$IconFile,0"
    }
    $Sc.Description = $Description
    $Sc.Save()
    return $ShortcutPath
}

function New-TierDesktopShortcut {
    param(
        [string]$TierLabel,
        [string]$LauncherPath,
        [string]$WorkDir,
        [string]$IconFile,
        [string]$Description
    )
    $ShortcutPath = Join-Path ([Environment]::GetFolderPath('Desktop')) "Arene Docking ($TierLabel).lnk"
    return New-WscriptDesktopShortcut -ShortcutPath $ShortcutPath -VbsPath $LauncherPath `
        -WorkDir $WorkDir -IconFile $IconFile -Description $Description
}

function Get-LocalLaunchExe {
    param([string]$AppDataRepo, [string]$PreferredExe)
    if ($PreferredExe -and (Test-Path -LiteralPath $PreferredExe) -and $PreferredExe -notmatch '^\\\\wsl\.') {
        return $PreferredExe
    }
    foreach ($name in @('Arene Docking.exe', 'Docking Pro.exe')) {
        $local = Join-Path $AppDataRepo "bin\$name"
        if (Test-Path -LiteralPath $local) { return $local }
    }
    return $null
}

Write-Host "=== Link Desktop to WSL dev project ===" -ForegroundColor Cyan

$WslRoot = Find-WslProjectRoot
Write-Host "WSL project: $WslRoot"

$WslLinuxRoot = Get-WslLinuxPath $WslRoot
if (-not $WslLinuxRoot) {
    $leaf = Split-Path -Leaf $WslRoot
    $WslLinuxRoot = (wsl.exe -e bash -lc "for d in ~/$leaf ~/docking_pro_pipeline; do if [ -f \"`$d/docker-compose.yml\" ]; then cd \"`$d\" && pwd && break; fi; done" 2>$null)
    if ($WslLinuxRoot) {
        $WslLinuxRoot = ($WslLinuxRoot -replace "[\r\n]", "").Trim()
    }
}

$ConfigDir = Join-Path $env:LOCALAPPDATA "DockingProBuild"
New-Item -ItemType Directory -Force -Path $ConfigDir | Out-Null
Set-Content -Path (Join-Path $ConfigDir "dev-root.txt") -Value $WslRoot -NoNewline
if ($WslLinuxRoot) {
    Set-Content -Path (Join-Path $ConfigDir "dev-root-linux.txt") -Value $WslLinuxRoot -NoNewline
    Write-Host "WSL Linux path: $WslLinuxRoot" -ForegroundColor Gray
}
$WslDistro = Get-WslDistroFromPath $WslRoot
Set-Content -Path (Join-Path $ConfigDir "dev-root-distro.txt") -Value $WslDistro -NoNewline
Write-Host "WSL distro: $WslDistro" -ForegroundColor Gray

$AppDataRepo = Join-Path $ConfigDir "repo"
if (Test-Path (Join-Path $AppDataRepo "docker-compose.yml")) {
    Write-Host "Stopping old AppData prebuilt stack..."
    Push-Location $AppDataRepo
    $ErrorActionPreference = 'Continue'
    docker compose down 2>&1 | Out-Null
    docker compose -f docker-compose.customer.yml down 2>&1 | Out-Null
    $ErrorActionPreference = 'Stop'
    Pop-Location
}

Set-EnvPrebuiltFalse -Root $WslRoot

# Regenerate tier launchers in WSL, then mirror to local AppData repo for shortcuts.
if ($WslLinuxRoot) {
    Write-Host "Regenerating tier launchers in WSL..."
    try {
        Invoke-WslInProject -LinuxRoot $WslLinuxRoot -WslUncRoot $WslRoot -Command "./scripts/generate-tier-launchers.sh"
    } catch {
        Write-Host "Warning: could not regenerate tier launchers in WSL: $_" -ForegroundColor Yellow
        Write-Host "  You can run manually in WSL: cd ~/docking_pro_pipeline && ./scripts/generate-tier-launchers.sh" -ForegroundColor Gray
    }
}

Copy-TierLaunchers -SourceRoot $WslRoot -DestRoot $AppDataRepo

# Always launch from local AppData copy - never from \\wsl UNC (avoids security warning).
$LaunchExe = Get-LocalLaunchExe -AppDataRepo $AppDataRepo -PreferredExe $ExePath
$localBin = Join-Path $AppDataRepo "bin"
$localExe = Join-Path $localBin "Arene Docking.exe"
foreach ($name in @('Arene Docking.exe', 'Docking Pro.exe')) {
    $wslExe = Join-Path $WslRoot "bin\$name"
    if (Test-Path -LiteralPath $wslExe) {
        $copyNeeded = -not (Test-Path -LiteralPath $localExe)
        if (-not $copyNeeded) {
            $copyNeeded = (Get-Item -LiteralPath $wslExe).LastWriteTimeUtc -gt `
                          (Get-Item -LiteralPath $localExe).LastWriteTimeUtc
        }
        if ($copyNeeded) {
            New-Item -ItemType Directory -Force -Path $localBin | Out-Null
            Copy-Item -Force -LiteralPath $wslExe -Destination $localExe
            Clear-WindowsFileBlock -Path $localExe
            Write-Host "Updated native app in local AppData from the newest WSL build." -ForegroundColor Yellow
        }
        $LaunchExe = $localExe
        break
    }
}
if (-not $LaunchExe) {
    Write-Host "Warning: Arene Docking.exe not found - shortcut will use silent VBS launcher." -ForegroundColor Yellow
    $LaunchExe = Join-Path $AppDataRepo "start-desktop-dev.vbs"
    if (-not (Test-Path $LaunchExe)) {
        $LaunchExe = Join-Path $WslRoot "start-desktop-dev.vbs"
    }
} else {
    Clear-WindowsFileBlock -Path $LaunchExe
}

$ShortcutWorkDir = $AppDataRepo
if (-not (Test-Path (Join-Path $AppDataRepo "docker-compose.yml"))) {
    $ShortcutWorkDir = $AppDataRepo
}

$IconCandidates = @(
    (Join-Path $AppDataRepo "bin\Arene Docking.ico"),
    (Join-Path $AppDataRepo "desktop\src-tauri\icons\icon.ico"),
    (Join-Path $WslRoot "bin\Arene Docking.ico")
)
$IconFile = $null
foreach ($candidate in $IconCandidates) {
    if (Test-Path $candidate) { $IconFile = $candidate; break }
}

$tierShortcuts = @()
foreach ($tier in @(
    @{ Name = 'Academic'; Vbs = 'start-desktop-academic-dev.vbs' },
    @{ Name = 'Pro'; Vbs = 'start-desktop-pro-dev.vbs' },
    @{ Name = 'Enterprise'; Vbs = 'start-desktop-enterprise-dev.vbs' }
)) {
    $tierVbs = Join-Path $AppDataRepo $tier.Vbs
    if (-not (Test-Path -LiteralPath $tierVbs)) {
        $tierVbs = Join-Path $WslRoot $tier.Vbs
    }
    if (Test-Path -LiteralPath $tierVbs) {
        Clear-WindowsFileBlock -Path $tierVbs
        $tierShortcuts += New-TierDesktopShortcut -TierLabel $tier.Name -LauncherPath $tierVbs `
            -WorkDir $ShortcutWorkDir -IconFile $IconFile `
            -Description "Arene Docking ($($tier.Name)) - WSL dev, live code sync"
    }
}

# Legacy generic shortcut (current .env tier, same attach path as the tier icons).
$ShortcutPath = Join-Path ([Environment]::GetFolderPath('Desktop')) "Arene Docking.lnk"
$genericVbs = Join-Path $AppDataRepo "start-desktop-dev.vbs"
if (-not (Test-Path -LiteralPath $genericVbs)) {
    $genericVbs = Join-Path $WslRoot "start-desktop-dev.vbs"
}
if (Test-Path -LiteralPath $genericVbs) {
    Clear-WindowsFileBlock -Path $genericVbs
    New-WscriptDesktopShortcut -ShortcutPath $ShortcutPath -VbsPath $genericVbs `
        -WorkDir $ShortcutWorkDir -IconFile $IconFile `
        -Description "Arene Docking (current .env tier - WSL dev)" | Out-Null
} else {
    Write-Host "Warning: start-desktop-dev.vbs missing - generic Desktop shortcut not updated." -ForegroundColor Yellow
}

$LegacyShortcut = Join-Path ([Environment]::GetFolderPath('Desktop')) "Docking Pro.lnk"
if (Test-Path -LiteralPath $LegacyShortcut) {
    Remove-Item -LiteralPath $LegacyShortcut -Force
    Write-Host "Removed legacy Desktop shortcut: Docking Pro.lnk" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "WSL project (dev-root): $WslRoot" -ForegroundColor Green
if ($WslLinuxRoot) {
    Write-Host "WSL Linux path:       $WslLinuxRoot" -ForegroundColor Green
}
Write-Host "Desktop shortcuts -> wscript.exe //nologo <tier VBS> (WindowStyle normal)" -ForegroundColor Green
foreach ($ts in $tierShortcuts) {
    Write-Host "Tier shortcut    -> $ts" -ForegroundColor Green
}
if ($IconFile) {
    Write-Host "Shortcut icon -> $IconFile" -ForegroundColor Green
}
Write-Host "Install root:     $WslRoot (via dev-root.txt)" -ForegroundColor Green
Write-Host ""
Write-Host "Use Arene Docking (Academic|Pro|Enterprise) shortcuts on your Windows Desktop." -ForegroundColor Cyan
Write-Host "Live sync: edit web/src or src/ in Cursor - React hot-reloads; Python API auto-reloads." -ForegroundColor Cyan
Write-Host "First time / after Rust CSP changes: double-click build-desktop-windows.bat" -ForegroundColor Gray
Write-Host "Shortcuts start Vite (:5173) + the live :8001 API from your WSL repo automatically." -ForegroundColor Gray
