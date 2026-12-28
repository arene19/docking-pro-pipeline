@echo off
REM Patch this install from a new release folder. Does NOT replace .env or
REM delete workspaces / runs / results / backups.
REM Usage: drag a new docking-pro-*-v*. folder onto this file, or:
REM   update-from-pack.bat "C:\path\to\docking-pro-pro-v1.0.3"
setlocal EnableExtensions
cd /d "%~dp0"

if "%~1"=="" (
  echo Drag-and-drop a NEW pack folder onto this file.
  echo Example: update-from-pack.bat "C:\Users\Public\Downloads\docking-pro-pro-v1.0.3"
  echo.
  echo This keeps proteins, ligands, results, and .env. It is not a reinstall.
  pause
  exit /b 1
)

set "SRC=%~f1"
if not exist "%SRC%\docker-compose.customer.yml" (
  echo Not a valid pack folder: %SRC%
  echo The folder must contain docker-compose.customer.yml
  pause
  exit /b 1
)

echo Stopping services...
docker compose -f docker-compose.customer.yml down >nul 2>&1

echo Copying app files into %CD% ...
echo Keeping workspaces, runs, results, backups, and .env
robocopy "%SRC%" "%CD%" /E /XD workspaces runs results backups .git /XF .env /NFL /NDL /NJH /NJS /nc /ns /np
if errorlevel 8 (
  echo robocopy failed with code %ERRORLEVEL%
  pause
  exit /b 1
)

if exist "%CD%\docking-pro-image.tar" (
  echo Loading CPU image (this can take a few minutes)...
  docker load -i "%CD%\docking-pro-image.tar"
  if errorlevel 1 (
    echo docker load failed. See the message above.
    pause
    exit /b 1
  )
)

echo.
echo Patch complete. Proteins, ligands, and results were not overwritten.
echo Double-click open.bat to start.
pause
endlocal
exit /b 0
