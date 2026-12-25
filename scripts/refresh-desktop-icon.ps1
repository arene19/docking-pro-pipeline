$ErrorActionPreference = 'Stop'
$Root = Join-Path $env:LOCALAPPDATA 'DockingProBuild\repo'
$DesktopDir = Join-Path $Root 'desktop'
$VcVars = 'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat'

cmd /c "`"$VcVars`" >nul 2>&1 && set" | ForEach-Object {
    if ($_ -match '^([^=]+)=(.*)$') {
        Set-Item -Path "env:$($matches[1])" -Value $matches[2]
    }
}
$env:Path = "$env:USERPROFILE\.cargo\bin;C:\Program Files\nodejs;$env:Path"

Set-Location $DesktopDir
python (Join-Path $DesktopDir 'scripts\generate-icons.py')
& 'C:\Program Files\nodejs\npx.cmd' tauri icon (Join-Path (Split-Path $DesktopDir -Parent) 'design\icon.png')

Push-Location (Join-Path $DesktopDir 'src-tauri')
cargo build --release
Pop-Location

$exe = Join-Path $DesktopDir 'src-tauri\target\release\docking-pro-desktop.exe'
$iconIco = Join-Path $Root 'desktop\src-tauri\icons\icon.ico'
Copy-Item -Force $exe (Join-Path $Root 'bin\Arene Docking.exe')
Copy-Item -Force $iconIco (Join-Path $Root 'bin\Arene Docking.ico')

$wslBin = $null
$devRootFile = Join-Path $env:LOCALAPPDATA 'DockingProBuild\dev-root.txt'
if (Test-Path $devRootFile) {
    $devRoot = (Get-Content $devRootFile -Raw).Trim()
    if ($devRoot) { $wslBin = Join-Path $devRoot 'bin' }
}
if ($wslBin -and (Test-Path $wslBin)) {
    Copy-Item -Force (Join-Path $Root 'bin\Arene Docking.exe') (Join-Path $wslBin 'Arene Docking.exe')
    Copy-Item -Force (Join-Path $Root 'bin\Arene Docking.ico') (Join-Path $wslBin 'Arene Docking.ico')
}

& (Join-Path $Root 'scripts\link-desktop-to-wsl.ps1')
Write-Host 'Done - Desktop shortcut recreated with molecular icon.'
