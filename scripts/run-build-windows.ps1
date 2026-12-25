$ErrorActionPreference = 'Stop'
$DesktopDir = Join-Path $env:LOCALAPPDATA 'DockingProBuild\repo\desktop'
$Root = Join-Path $env:LOCALAPPDATA 'DockingProBuild\repo'
$VcVars = 'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat'

Write-Host "Loading MSVC environment..."
cmd /c "`"$VcVars`" >nul 2>&1 && set" | ForEach-Object {
    if ($_ -match '^([^=]+)=(.*)$') {
        Set-Item -Path "env:$($matches[1])" -Value $matches[2]
    }
}
$env:Path = "$env:USERPROFILE\.cargo\bin;C:\Program Files\nodejs;$env:Path"

Set-Location $DesktopDir
Write-Host "Building in $DesktopDir"

Write-Host "Regenerating icons from source artwork..."
$iconScript = Join-Path $DesktopDir 'scripts\generate-icons.py'
python $iconScript
Write-Host "Running tauri icon (Windows-optimized embed)..."
npx tauri icon (Join-Path (Split-Path $DesktopDir -Parent) 'design\icon.png')

npm install
Write-Host "Cleaning stale build artifacts..."
Push-Location (Join-Path $DesktopDir 'src-tauri')
cargo clean
Pop-Location
npx tauri build
if ($LASTEXITCODE -ne 0) {
    throw "tauri build failed with exit code $LASTEXITCODE"
}

$exe = Join-Path $DesktopDir 'src-tauri\target\release\docking-pro-desktop.exe'
if (-not (Test-Path $exe)) {
    throw "Build finished but missing $exe"
}

$binDir = Join-Path $Root 'bin'
New-Item -ItemType Directory -Force -Path $binDir | Out-Null
$dest = Join-Path $binDir 'Arene Docking.exe'
Copy-Item -Force $exe $dest
Write-Host "Built: $dest"

$iconIco = Join-Path $Root 'desktop\src-tauri\icons\icon.ico'
if (Test-Path $iconIco) {
    Copy-Item -Force $iconIco (Join-Path $binDir 'Arene Docking.ico')
}

$wslBin = $null
$devRootFile = Join-Path $env:LOCALAPPDATA 'DockingProBuild\dev-root.txt'
if (Test-Path $devRootFile) {
    $devRoot = (Get-Content $devRootFile -Raw).Trim()
    if ($devRoot) { $wslBin = Join-Path $devRoot 'bin' }
}
if ($wslBin -and (Test-Path $wslBin)) {
    Copy-Item -Force $dest (Join-Path $wslBin 'Arene Docking.exe')
    if (Test-Path $iconIco) {
        Copy-Item -Force $iconIco (Join-Path $wslBin 'Arene Docking.ico')
    }
    Write-Host "Copied to WSL bin folder"
}

$linkScript = Join-Path $Root 'scripts\link-desktop-to-wsl.ps1'
if (Test-Path $linkScript) {
    Write-Host "Creating Desktop shortcut (WSL dev + icon)..."
    & $linkScript
} else {
    $shortcut = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Arene Docking.lnk'
    $wsh = New-Object -ComObject WScript.Shell
    $sc = $wsh.CreateShortcut($shortcut)
    $sc.TargetPath = $dest
    $sc.WorkingDirectory = $Root
    if (Test-Path $iconIco) { $sc.IconLocation = "$iconIco,0" }
    $sc.Description = 'Arene Docking'
    $sc.Save()
    Write-Host "Desktop shortcut: $shortcut"
}

Write-Host "SUCCESS"
