<#
.SYNOPSIS
  Route B spike, clean Windows 11 PC: first-run WSL, import our distro, run the API,
  and measure how long "Leave running" survives when ours is the ONLY WSL distro.

.DESCRIPTION
  Self-contained. Copy this file and the rootfs (arene-rootfs-<version>.tar.gz) to the
  test PC and run as a NORMAL user from PowerShell:

      .\spike-clean-pc.ps1 -Rootfs C:\path\to\arene-rootfs.tar.gz

  It prints a RESULTS block at the end. Paste that block back.

  Touches nothing but:
    * the distro it creates, named AreneDocking-spike-cleanpc
    * the folder given by -WorkDir (default %LOCALAPPDATA%\AreneSpike)
  It never edits .wslconfig, never stops another distro, never installs software
  unless you pass -EnableWsl (which asks for admin once, to turn WSL on).

  Remove everything afterwards with:  .\spike-clean-pc.ps1 -Cleanup

.PARAMETER Rootfs
  Path to the rootfs tarball (.tar.gz, or .tar on WSL older than 2.4).

.PARAMETER EnableWsl
  If WSL is not installed, run "wsl --install --no-distribution" elevated (one UAC
  prompt). Windows normally needs a restart afterwards; re-run the script after it.

.PARAMETER Port
  Loopback port for the API during the test. Default 8010, to avoid a real install on 8000.

.PARAMETER LifetimeSeconds
  How long to keep probing /health after the launcher exits. Default 420 (7 minutes),
  which crosses WSL's 60 s idle-VM timeout with room to spare.

.PARAMETER Cleanup
  Unregister AreneDocking-spike-cleanpc and delete -WorkDir. Does nothing else.
#>
[CmdletBinding()]
param(
    [string]$Rootfs,
    [string]$WorkDir = "$env:LOCALAPPDATA\AreneSpike",
    [switch]$EnableWsl,
    [int]$Port = 8010,
    [int]$LifetimeSeconds = 420,
    [switch]$Cleanup
)

$ErrorActionPreference = 'Continue'
$DistroName = 'AreneDocking-spike-cleanpc'
$script:Results = [ordered]@{}
function Note($k, $v) { $script:Results[$k] = "$v"; Write-Host ("  {0,-28} {1}" -f $k, $v) }
function Section($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Cyan }

# wsl.exe writes UTF-16LE; PowerShell 5.1 reads it as mojibake unless told otherwise.
function Invoke-Wsl {
    param([string[]]$WslArgs)
    $prev = [Console]::OutputEncoding
    try {
        [Console]::OutputEncoding = [System.Text.Encoding]::Unicode
        & wsl.exe @WslArgs 2>&1 | Out-String
    } finally { [Console]::OutputEncoding = $prev }
}

function Get-DistroList {
    $raw = Invoke-Wsl @('--list', '--verbose')
    $rows = @()
    foreach ($line in ($raw -split "`r?`n")) {
        $t = $line.Trim()
        if (-not $t -or $t -match '^NAME\s') { continue }
        $t = $t -replace '^\*\s*', ''
        $parts = $t -split '\s{1,}'
        if ($parts.Count -ge 2) { $rows += [pscustomobject]@{ Name = $parts[0]; State = $parts[1] } }
    }
    , $rows
}

# ---------------------------------------------------------------- cleanup
if ($Cleanup) {
    Section "Cleanup"
    & wsl.exe --terminate $DistroName 2>&1 | Out-Null
    & wsl.exe --unregister $DistroName 2>&1 | Out-Null
    if (Test-Path $WorkDir) { Remove-Item -Recurse -Force $WorkDir -ErrorAction SilentlyContinue }
    Write-Host "Removed $DistroName and $WorkDir (if they existed)."
    exit 0
}

Write-Host "Arene Docking - route B spike on a clean PC" -ForegroundColor Green

# ---------------------------------------------------------------- A. machine facts
Section "A. Machine"
$os = Get-CimInstance Win32_OperatingSystem
Note 'windows'          ("{0} build {1}" -f $os.Caption, $os.BuildNumber)
$id = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
$isAdmin = $id.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Note 'running_as_admin'  $isAdmin
$cs = Get-CimInstance Win32_ComputerSystem
Note 'ram_gb'            ([math]::Round($cs.TotalPhysicalMemory / 1GB, 1))
Note 'logical_cpus'      $env:NUMBER_OF_PROCESSORS
$free = (Get-PSDrive -Name ($WorkDir.Substring(0, 1)) -ErrorAction SilentlyContinue).Free
Note 'free_disk_gb'      ([math]::Round($free / 1GB, 1))
try {
    $gpu = (Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name) -join '; '
} catch { $gpu = 'unknown' }
Note 'gpu'               $gpu

# ---------------------------------------------------------------- B. WSL present?
Section "B. WSL"
$wslExe = Get-Command wsl.exe -ErrorAction SilentlyContinue
Note 'wsl_exe_present'   ([bool]$wslExe)
$wslVersion = 'none'
if ($wslExe) {
    $vtext = Invoke-Wsl @('--version')
    if ($vtext -match 'WSL version:\s*([0-9.]+)') { $wslVersion = $Matches[1] }
    elseif ($vtext -match '\-\-help') { $wslVersion = 'inbox (pre-2.0, no --version)' }
}
Note 'wsl_version'       $wslVersion

$statusText = if ($wslExe) { Invoke-Wsl @('--status') } else { '' }
$wslUsable = $false
if ($wslExe) {
    $probe = Invoke-Wsl @('--list', '--quiet')
    $wslUsable = ($LASTEXITCODE -eq 0) -or ($statusText -match 'Default Version')
}
Note 'wsl_usable'        $wslUsable
Note 'wsl_status_raw'    (($statusText -split "`r?`n" | Where-Object { $_.Trim() }) -join ' | ')

if (-not $wslUsable) {
    if ($EnableWsl) {
        Section "B2. Turning WSL on (one UAC prompt)"
        Write-Host "Running: wsl --install --no-distribution (elevated)"
        try {
            $p = Start-Process -FilePath 'wsl.exe' -ArgumentList '--install', '--no-distribution' `
                -Verb RunAs -Wait -PassThru
            Note 'enable_wsl_exit_code' $p.ExitCode
            Note 'enable_wsl'           'ran - RESTART Windows, then run this script again'
        } catch {
            Note 'enable_wsl'           "failed: $($_.Exception.Message)"
        }
    } else {
        Note 'enable_wsl' 'skipped (pass -EnableWsl to try; needs admin)'
    }
    Write-Host ""
    Write-Host "WSL is not usable yet. Stopping here." -ForegroundColor Yellow
    Section "RESULTS (paste this back)"
    Write-Host "----8<---- ARENE SPIKE RESULTS ----8<----"
    foreach ($kv in $script:Results.GetEnumerator()) { Write-Host ("{0}={1}" -f $kv.Key, $kv.Value) }
    Write-Host "----8<---- END ----8<----"
    exit 0
}

# ---------------------------------------------------------------- C. other distros
Section "C. Distros already on this PC"
$before = Get-DistroList
$others = @($before | Where-Object { $_.Name -ne $DistroName })
Note 'other_distros_count' $others.Count
Note 'other_distros'       (($others | ForEach-Object { "$($_.Name)[$($_.State)]" }) -join ', ')
Note 'ours_is_only_distro' ($others.Count -eq 0)
if ($others.Count -gt 0) {
    Write-Host "  NOTE: other distros exist. The lifetime answer below is then NOT the" -ForegroundColor Yellow
    Write-Host "        clean-PC answer, because another distro can keep the WSL VM alive." -ForegroundColor Yellow
}

# ---------------------------------------------------------------- D. import
if (-not $Rootfs) {
    Write-Host ""
    Write-Host "No -Rootfs given, so the import and API tests are skipped." -ForegroundColor Yellow
    Section "RESULTS (paste this back)"
    Write-Host "----8<---- ARENE SPIKE RESULTS ----8<----"
    foreach ($kv in $script:Results.GetEnumerator()) { Write-Host ("{0}={1}" -f $kv.Key, $kv.Value) }
    Write-Host "----8<---- END ----8<----"
    exit 0
}
if (-not (Test-Path $Rootfs)) { Write-Error "Rootfs not found: $Rootfs"; exit 1 }

Section "D. Import"
$rootfsItem = Get-Item $Rootfs
Note 'rootfs_file'   $rootfsItem.Name
Note 'rootfs_gb'     ([math]::Round($rootfsItem.Length / 1GB, 2))

$distroDir = Join-Path $WorkDir 'distro'
$dataDir = Join-Path $WorkDir 'data'
New-Item -ItemType Directory -Force -Path $distroDir, $dataDir | Out-Null

if ($before.Name -contains $DistroName) {
    Write-Host "  $DistroName already registered; unregistering it first."
    & wsl.exe --terminate $DistroName 2>&1 | Out-Null
    & wsl.exe --unregister $DistroName 2>&1 | Out-Null
}

$sw = [Diagnostics.Stopwatch]::StartNew()
$importOut = Invoke-Wsl @('--import', $DistroName, $distroDir, $rootfsItem.FullName, '--version', '2')
$sw.Stop()
$imported = (Get-DistroList).Name -contains $DistroName
Note 'import_ok'          $imported
Note 'import_seconds'     ([math]::Round($sw.Elapsed.TotalSeconds, 1))
Note 'import_accepted_gz' ($imported -and $rootfsItem.Extension -eq '.gz')
if (-not $imported) {
    Note 'import_error' (($importOut -split "`r?`n" | Where-Object { $_.Trim() }) -join ' | ')
    Write-Host "Import failed; stopping." -ForegroundColor Red
    Section "RESULTS (paste this back)"
    Write-Host "----8<---- ARENE SPIKE RESULTS ----8<----"
    foreach ($kv in $script:Results.GetEnumerator()) { Write-Host ("{0}={1}" -f $kv.Key, $kv.Value) }
    Write-Host "----8<---- END ----8<----"
    exit 1
}

# ---------------------------------------------------------------- E. set the distro up
Section "E. Set up inside the distro"
$dataWsl = '/mnt/' + $dataDir.Substring(0, 1).ToLower() + ($dataDir.Substring(2) -replace '\\', '/')
$setup = @"
#!/bin/bash
set -euo pipefail
DATA_WIN='$dataWsl'
id arene >/dev/null 2>&1 || useradd -u 1000 -m -s /bin/bash arene
cat > /etc/wsl.conf <<'C'
[user]
default=arene
[boot]
systemd=false
[interop]
appendWindowsPath=false
C
mkdir -p "`$DATA_WIN"
for d in workspaces runs results config data backups; do
  if [ -e "/app/`$d" ] && [ ! -L "/app/`$d" ]; then
    if [ -z "`$(ls -A "`$DATA_WIN/`$d" 2>/dev/null)" ]; then
      mkdir -p "`$DATA_WIN/`$d"; cp -a "/app/`$d/." "`$DATA_WIN/`$d/" 2>/dev/null || true
    fi
    rm -rf "/app/`$d"
  fi
  mkdir -p "`$DATA_WIN/`$d"
done
ln -sfn "`$DATA_WIN" /var/lib/arene
for d in workspaces runs results config data backups; do ln -sfn "/var/lib/arene/`$d" "/app/`$d"; done
if [ ! -f "`$DATA_WIN/.env" ]; then
  printf 'DOCKING_PRO_TIER=academic\n' > "`$DATA_WIN/.env"
fi
mkdir -p /opt/arene/bin
cat > /opt/arene/bin/serve <<'S'
#!/bin/bash
# Spike stand-in for the shipped serve: docker export drops the image ENV, so set it here.
export PATH=/opt/p2rank:/opt/venv/bin:/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin
export LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
export DOCKING_PRO_ROOT=/app BABEL_LIBDIR=/usr/lib/x86_64-linux-gnu/openbabel/3.1.1
export BABEL_DATADIR=/usr/share/openbabel/3.1.1 P2RANK_HOME=/opt/p2rank GNINA_GPU=0
export MPLCONFIGDIR=/tmp/matplotlib
mkdir -p /tmp/matplotlib
set -a; . <(tr -d '\r' < /var/lib/arene/.env); set +a
export DOCKING_PRO_DEPLOY=customer DOCKING_PRO_API_BIND=127.0.0.1 DOCKING_PRO_API_PORT=\${SPIKE_PORT:-$Port}
cd /app
exec python -m docking_pro.api.server
S
chmod +x /opt/arene/bin/serve
cat > /opt/arene/bin/detach <<'D'
#!/bin/bash
setsid -f /opt/arene/bin/serve > /tmp/serve-detached.log 2>&1 < /dev/null
echo detached
D
chmod +x /opt/arene/bin/detach
echo SETUP_OK
"@
$setupPath = Join-Path $WorkDir 'setup.sh'
# LF endings: bash will not run a CRLF script.
[IO.File]::WriteAllText($setupPath, ($setup -replace "`r`n", "`n"), (New-Object Text.UTF8Encoding $false))
$setupWsl = '/mnt/' + $setupPath.Substring(0, 1).ToLower() + ($setupPath.Substring(2) -replace '\\', '/')
$setupOut = Invoke-Wsl @('-d', $DistroName, '-u', 'root', '--exec', '/bin/bash', $setupWsl)
Note 'setup_ok' ($setupOut -match 'SETUP_OK')
if ($setupOut -notmatch 'SETUP_OK') { Note 'setup_tail' (($setupOut -split "`r?`n" | Select-Object -Last 3) -join ' | ') }

$toolOut = Invoke-Wsl @('-d', $DistroName, '-u', 'root', '--exec', '/bin/bash', '-c',
    'export PATH=/opt/p2rank:/opt/venv/bin:/usr/local/bin:/usr/bin:/bin; for b in vina obabel fpocket prank prepare_receptor python; do printf "%s=%s " "$b" "$(command -v $b || echo MISSING)"; done; echo')
Note 'tools' ($toolOut.Trim() -replace "`r?`n", ' ')
$verOut = Invoke-Wsl @('-d', $DistroName, '-u', 'root', '--exec', '/bin/cat', '/app/VERSION')
Note 'app_version' ($verOut.Trim())

# ---------------------------------------------------------------- F. health through loopback
Section "F. API on 127.0.0.1:$Port"
function Test-Health {
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 5 -UseBasicParsing
        return [int]$r.StatusCode
    } catch { return 0 }
}
if ((Test-Health) -ne 0) {
    Note 'port_already_in_use' $true
    Write-Host "  Port $Port already answers. Re-run with -Port <free port>." -ForegroundColor Yellow
} else {
    Note 'port_already_in_use' $false
}

# F1: attached launcher = the desktop app's "Stop services" case
$launcher = Start-Process -FilePath 'wsl.exe' `
    -ArgumentList '-d', $DistroName, '-u', 'root', '--exec', '/opt/arene/bin/serve' `
    -PassThru -WindowStyle Hidden
$up = 0; $waited = 0
while ($waited -lt 90) { Start-Sleep -Seconds 3; $waited += 3; $up = Test-Health; if ($up -eq 200) { break } }
Note 'health_200_attached'   ($up -eq 200)
Note 'seconds_to_health'     $waited

if ($up -eq 200) {
    # F2: Stop services - kill the launcher, the API must go with it
    try { Stop-Process -Id $launcher.Id -Force -ErrorAction Stop } catch {}
    Start-Sleep -Seconds 6
    Note 'stop_services_kills_api' ((Test-Health) -eq 0)
    $st = (Get-DistroList | Where-Object { $_.Name -eq $DistroName }).State
    Note 'distro_state_after_stop' $st
    & wsl.exe --terminate $DistroName 2>&1 | Out-Null
    Start-Sleep -Seconds 3

    # F3: Leave running - detach, let the launcher exit, then watch
    Section "G. 'Leave running' lifetime (the clean-PC question)"
    $d = Invoke-Wsl @('-d', $DistroName, '-u', 'root', '--exec', '/opt/arene/bin/detach')
    Note 'detach_ok' ($d -match 'detached')
    $waited = 0; $up = 0
    while ($waited -lt 90) { Start-Sleep -Seconds 3; $waited += 3; $up = Test-Health; if ($up -eq 200) { break } }
    Note 'health_200_detached' ($up -eq 200)

    if ($up -eq 200) {
        $marks = @(10, 30, 60, 75, 120, 240, 360, 420, 600, 900) | Where-Object { $_ -le $LifetimeSeconds }
        $start = Get-Date
        $lastAlive = 0
        $firstDead = $null
        foreach ($m in $marks) {
            $sleep = $m - [int]((Get-Date) - $start).TotalSeconds
            if ($sleep -gt 0) { Start-Sleep -Seconds $sleep }
            $code = Test-Health
            $state = (Get-DistroList | Where-Object { $_.Name -eq $DistroName }).State
            Write-Host ("    t={0,4}s  health={1}  distro={2}" -f $m, $code, $state)
            if ($code -eq 200) { $lastAlive = $m } elseif (-not $firstDead) { $firstDead = $m }
        }
        $firstDeadText = 'never (still up at the end)'
        if ($null -ne $firstDead) { $firstDeadText = $firstDead }
        Note 'alive_until_seconds'  $lastAlive
        Note 'first_dead_seconds'   $firstDeadText
        Note 'leave_running_passes' ($null -eq $firstDead)
    }
    & wsl.exe --terminate $DistroName 2>&1 | Out-Null
} else {
    try { Stop-Process -Id $launcher.Id -Force -ErrorAction SilentlyContinue } catch {}
    $log = Invoke-Wsl @('-d', $DistroName, '-u', 'root', '--exec', '/bin/sh', '-c', 'tail -20 /tmp/serve-detached.log 2>/dev/null')
    Note 'serve_log_tail' (($log -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -Last 5) -join ' | ')
}

# ---------------------------------------------------------------- results
Section "RESULTS (paste this back)"
Write-Host "----8<---- ARENE SPIKE RESULTS ----8<----"
foreach ($kv in $script:Results.GetEnumerator()) { Write-Host ("{0}={1}" -f $kv.Key, $kv.Value) }
Write-Host "----8<---- END ----8<----"
Write-Host ""
Write-Host "Clean up with:  .\spike-clean-pc.ps1 -Cleanup" -ForegroundColor Green
