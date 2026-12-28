@echo off
REM Snapshot proteins, ligands, configs, runs, and results into backups\
REM without deleting anything. Safe to run while the app is closed.
setlocal EnableExtensions
cd /d "%~dp0"

if not exist workspaces mkdir workspaces
if not exist runs mkdir runs
if not exist results mkdir results
if not exist backups mkdir backups

for /f %%I in ('powershell.exe -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set "STAMP=%%I"
if not defined STAMP set "STAMP=manual"
set "DEST=%CD%\backups\arene-projects-%STAMP%.zip"

echo Saving a copy of your docking data to:
echo   %DEST%

REM Compress-Archive reports a file it cannot read - one the app still has
REM open - as a NON-TERMINATING error: PowerShell exits 0 and the
REM "if errorlevel 1" below never fires, so this script used to print
REM "Backup saved" over a zip that was short or missing entirely, and the lab
REM then deleted originals it believed were in it. So: -ErrorAction Stop, and
REM count the entries actually written against the files on disk before
REM calling the copy good. The destination goes through the environment
REM instead of being interpolated into a quoted PowerShell string, so an
REM install path holding an apostrophe (O'Brien) cannot break the command.
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue';" ^
  "$dest = $env:DEST;" ^
  "try {" ^
  "  $want = @(Get-ChildItem -Path 'workspaces','runs','results' -Recurse -Force -File).Count;" ^
  "  Add-Type -AssemblyName System.IO.Compression.FileSystem;" ^
  "  if ($want -eq 0) {" ^
  "    if (Test-Path -LiteralPath $dest) { Remove-Item -LiteralPath $dest -Force };" ^
  "    [System.IO.Compression.ZipFile]::Open($dest, 'Create').Dispose()" ^
  "  } else {" ^
  "    Compress-Archive -Path 'workspaces','runs','results' -DestinationPath $dest -Force -ErrorAction Stop" ^
  "  };" ^
  "  if (-not (Test-Path -LiteralPath $dest)) { throw 'no zip file was written' };" ^
  "  $zip = [System.IO.Compression.ZipFile]::OpenRead($dest); $got = 0;" ^
  "  try { foreach ($entry in $zip.Entries) { if ($entry.Name -ne '') { $got++ } } } finally { $zip.Dispose() };" ^
  "  if ($got -lt $want) { throw ('the zip holds ' + $got + ' of ' + $want + ' file(s)') };" ^
  "} catch {" ^
  "  Write-Host ('  ' + $_.Exception.Message);" ^
  "  if ($dest -and (Test-Path -LiteralPath $dest)) { Remove-Item -LiteralPath $dest -Force -ErrorAction SilentlyContinue };" ^
  "  exit 1" ^
  "}"

if errorlevel 1 (
  echo.
  echo Backup FAILED - no zip was kept, so nothing here is backed up.
  echo Close Arene Docking and run this again.
  pause
  exit /b 1
)

echo.
echo Backup saved. Closing or updating the app does not delete this zip.
pause
endlocal
exit /b 0
