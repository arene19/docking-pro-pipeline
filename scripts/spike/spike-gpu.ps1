<#
.SYNOPSIS
  Route B spike, GPU edition: does GNINA run inside a WSL distro against the Windows
  NVIDIA driver, with no NVIDIA Container Toolkit?

.DESCRIPTION
  Run on a Windows PC WITH AN NVIDIA GPU, as a normal user:

      # stage 1 only - is the WSL CUDA layer there at all? needs no rootfs
      .\spike-gpu.ps1

      # stage 2 - import the GPU rootfs and actually run GNINA
      .\spike-gpu.ps1 -Rootfs C:\path\to\arene-rootfs-gpu.tar.gz

  Stage 1 changes nothing. Stage 2 creates a distro named AreneDocking-spike-gpu and a
  folder under %LOCALAPPDATA%; -Cleanup removes both and nothing else.

  What it checks, in the order that matters:
    1. Windows sees an NVIDIA GPU and nvidia-smi works on Windows.
    2. Inside WSL, /dev/dxg exists and /usr/lib/wsl/lib holds libcuda.so.1 - that file
       is what the Windows driver projects into WSL. On a non-NVIDIA host the directory
       holds only libd3d12/libdxcore and there is no libcuda, which is the fail signal.
    3. nvidia-smi inside the distro reports the GPU.
    4. gnina --version runs, then a one-ligand dock on the sample inputs with
       --device 0, and the same dock with --cpu, so the two can be compared.

.PARAMETER Rootfs
  Path to the GPU rootfs tarball. Without it, only stages 1-2 run.

.PARAMETER Cleanup
  Remove the distro and folder created here.
#>
[CmdletBinding()]
param(
    [string]$Rootfs,
    [string]$WorkDir = "$env:LOCALAPPDATA\AreneSpikeGpu",
    [switch]$Cleanup
)

$ErrorActionPreference = 'Continue'
$DistroName = 'AreneDocking-spike-gpu'
$script:Results = [ordered]@{}
function Note($k, $v) { $script:Results[$k] = "$v"; Write-Host ("  {0,-26} {1}" -f $k, $v) }
function Section($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Cyan }
function Invoke-Wsl {
    param([string[]]$WslArgs)
    $prev = [Console]::OutputEncoding
    try {
        [Console]::OutputEncoding = [System.Text.Encoding]::Unicode
        & wsl.exe @WslArgs 2>&1 | Out-String
    } finally { [Console]::OutputEncoding = $prev }
}
function Sh($cmd, $distro) { Invoke-Wsl @('-d', $distro, '-u', 'root', '--exec', '/bin/bash', '-lc', $cmd) }

if ($Cleanup) {
    & wsl.exe --terminate $DistroName 2>&1 | Out-Null
    & wsl.exe --unregister $DistroName 2>&1 | Out-Null
    if (Test-Path $WorkDir) { Remove-Item -Recurse -Force $WorkDir -ErrorAction SilentlyContinue }
    Write-Host "Removed $DistroName and $WorkDir (if they existed)."
    exit 0
}

Write-Host "Arene Docking - route B spike, GPU edition" -ForegroundColor Green

# ---------------------------------------------------------------- 1. Windows side
Section "1. The GPU, from Windows"
$gpus = @(Get-CimInstance Win32_VideoController)
Note 'gpus'            (($gpus | ForEach-Object { "$($_.Name) [$($_.DriverVersion)]" }) -join ' ; ')
$nv = @($gpus | Where-Object { $_.Name -match 'NVIDIA' })
Note 'nvidia_present'  ($nv.Count -gt 0)
if ($nv.Count -eq 0) {
    Write-Host "No NVIDIA GPU on this machine. The GPU edition cannot be tested here." -ForegroundColor Yellow
}
$smi = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
if ($smi) {
    $out = (& nvidia-smi.exe --query-gpu=name,driver_version,memory.total --format=csv,noheader 2>&1 | Out-String).Trim()
    Note 'nvidia_smi_windows' ($out -replace "`r?`n", ' ; ')
} else { Note 'nvidia_smi_windows' 'nvidia-smi.exe not found' }

# ---------------------------------------------------------------- 2. the WSL driver layer
Section "2. The WSL CUDA layer (any distro will do)"
$probeDistro = $null
if ($Rootfs) { $probeDistro = $DistroName }
else {
    $list = (Invoke-Wsl @('--list', '--quiet')) -split "`r?`n" |
        ForEach-Object { $_.Trim() } | Where-Object { $_ }
    $probeDistro = $list | Select-Object -First 1
    Note 'probe_distro' $(if ($probeDistro) { $probeDistro } else { 'none registered' })
}

if (-not $Rootfs -and $probeDistro) {
    Note 'dev_dxg'       ((Sh 'test -e /dev/dxg && echo yes || echo no' $probeDistro).Trim())
    Note 'wsl_lib'       ((Sh 'ls /usr/lib/wsl/lib 2>/dev/null | tr "\n" " "' $probeDistro).Trim())
    Note 'libcuda_in_wsl' ((Sh 'test -e /usr/lib/wsl/lib/libcuda.so.1 && echo yes || echo no' $probeDistro).Trim())
    Note 'nvidia_smi_wsl' ((Sh 'command -v nvidia-smi >/dev/null && nvidia-smi --query-gpu=name,driver_version --format=csv,noheader 2>&1 | head -2 | tr "\n" ";" || echo "no nvidia-smi in this distro"' $probeDistro).Trim())
}

# ---------------------------------------------------------------- 3. import and run GNINA
if ($Rootfs) {
    Section "3. Import the GPU rootfs"
    if (-not (Test-Path $Rootfs)) { Write-Error "Rootfs not found: $Rootfs"; exit 1 }
    $distroDir = Join-Path $WorkDir 'distro'
    New-Item -ItemType Directory -Force -Path $distroDir | Out-Null
    & wsl.exe --terminate $DistroName 2>&1 | Out-Null
    & wsl.exe --unregister $DistroName 2>&1 | Out-Null
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $out = Invoke-Wsl @('--import', $DistroName, $distroDir, (Resolve-Path $Rootfs).Path, '--version', '2')
    $sw.Stop()
    $ok = (Invoke-Wsl @('--list', '--quiet')) -match [regex]::Escape($DistroName)
    Note 'import_ok'      ([bool]$ok)
    Note 'import_seconds' ([math]::Round($sw.Elapsed.TotalSeconds, 1))
    if (-not $ok) {
        Note 'import_error' (($out -split "`r?`n" | Where-Object { $_.Trim() }) -join ' | ')
    } else {
        Note 'app_version'   ((Sh 'cat /app/VERSION 2>/dev/null' $DistroName).Trim())
        Note 'dev_dxg'       ((Sh 'test -e /dev/dxg && echo yes || echo no' $DistroName).Trim())
        Note 'wsl_lib'       ((Sh 'ls /usr/lib/wsl/lib 2>/dev/null | tr "\n" " "' $DistroName).Trim())
        Note 'libcuda_in_wsl' ((Sh 'test -e /usr/lib/wsl/lib/libcuda.so.1 && echo yes || echo no' $DistroName).Trim())
        Note 'nvidia_smi_wsl' ((Sh 'LD_LIBRARY_PATH=/usr/lib/wsl/lib nvidia-smi --query-gpu=name,driver_version --format=csv,noheader 2>&1 | head -2 | tr "\n" ";"' $DistroName).Trim())

        Section "4. GNINA"
        $envline = 'export PATH=/opt/p2rank:/opt/venv/bin:/usr/local/bin:/usr/bin:/bin; export LD_LIBRARY_PATH=/usr/lib/wsl/lib:${LD_LIBRARY_PATH:-}'
        Note 'gnina_path'    ((Sh "$envline; command -v gnina || echo MISSING" $DistroName).Trim())
        Note 'gnina_version' ((Sh "$envline; gnina --version 2>&1 | head -3 | tr '\n' ';'" $DistroName).Trim())
        Note 'gnina_ldd_cuda' ((Sh "$envline; ldd \$(command -v gnina) 2>/dev/null | grep -iE 'cuda|not found' | head -5 | tr '\n' ';'" $DistroName).Trim())

        # A one-ligand dock on whatever sample inputs the image ships.
        $dock = @'
set -u
export PATH=/opt/p2rank:/opt/venv/bin:/usr/local/bin:/usr/bin:/bin
export LD_LIBRARY_PATH=/usr/lib/wsl/lib:${LD_LIBRARY_PATH:-}
R=$(ls /app/pdbqt_receptors/*.pdbqt 2>/dev/null | head -1)
L=$(ls /app/pdbqt_ligands/*.pdbqt 2>/dev/null | head -1)
if [ -z "$R" ] || [ -z "$L" ]; then echo "NO_SAMPLE_INPUTS"; exit 0; fi
echo "receptor=$(basename "$R") ligand=$(basename "$L")"
for mode in gpu cpu; do
  if [ "$mode" = cpu ]; then EXTRA="--cpu"; else EXTRA="--device 0"; fi
  S=$(date +%s)
  OUT=$(timeout 900 gnina -r "$R" -l "$L" --autobox_ligand "$L" --seed 42 \
        --exhaustiveness 8 --num_modes 3 $EXTRA -o /tmp/gnina_$mode.sdf 2>&1)
  RC=$?
  E=$(date +%s)
  BEST=$(printf '%s\n' "$OUT" | awk '/^ *1 /{print $2; exit}')
  echo "$mode: rc=$RC seconds=$((E-S)) best_affinity=${BEST:-none}"
  printf '%s\n' "$OUT" | grep -iE 'error|cuda|abort' | head -3 | sed "s/^/$mode-msg: /"
done
'@
        $dockOut = Sh ($dock -replace "`r`n", "`n") $DistroName
        Write-Host $dockOut
        foreach ($line in ($dockOut -split "`r?`n")) {
            if ($line -match '^(gpu|cpu):\s*(.*)$') { Note ("gnina_" + $Matches[1]) $Matches[2] }
            if ($line -match '^receptor=') { Note 'gnina_inputs' $line.Trim() }
            if ($line -match 'NO_SAMPLE_INPUTS') { Note 'gnina_inputs' 'image ships no sample pdbqt; supply your own' }
        }
        Write-Host "  Remove it again with:  .\spike-gpu.ps1 -Cleanup" -ForegroundColor Yellow
    }
} else {
    Note 'rootfs_stage' 'not run (pass -Rootfs <gpu rootfs> for the GNINA test)'
}

Section "RESULTS (paste this back)"
Write-Host "----8<---- ARENE GPU RESULTS ----8<----"
foreach ($kv in $script:Results.GetEnumerator()) { Write-Host ("{0}={1}" -f $kv.Key, $kv.Value) }
Write-Host "----8<---- END ----8<----"
