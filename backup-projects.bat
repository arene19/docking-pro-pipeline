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

powershell.exe -NoProfile -Command ^
  "Compress-Archive -Path 'workspaces','runs','results' -DestinationPath '%DEST%' -Force"

if errorlevel 1 (
  echo Backup failed. Close Arene Docking and try again.
  pause
  exit /b 1
)

echo.
echo Backup saved. Closing or updating the app does not delete this zip.
pause
endlocal
exit /b 0
