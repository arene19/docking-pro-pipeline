@echo off
REM Launch Arene Docking desktop shell (Tauri)
cd /d "%~dp0"
set DOCKING_PRO_ROOT=%CD%
set DOCKING_PRO_DESKTOP=1

REM Parity with start-desktop.sh --gpu / DOCKING_PRO_GPU=1
:parse_args
if /I "%~1"=="--gpu" (
  set DOCKING_PRO_GPU=1
  shift
  goto parse_args
)
if /I "%~1"=="--help" goto show_help
if /I "%~1"=="-h" goto show_help
goto launch

:show_help
echo Usage: %~nx0 [--gpu]
echo   --gpu   Use GPU customer/dev compose (sets DOCKING_PRO_GPU=1^)
echo   Or: set DOCKING_PRO_GPU=1 before launching.
exit /b 0

:launch
REM When --gpu was passed, force GPU image tag after any .env CPU default.
set APP_VERSION=1.0.4
if exist VERSION (
  set /p APP_VERSION=<VERSION
)
if defined DOCKING_PRO_GPU (
  if exist ".env" (
    for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do (
      if /I "%%A"=="DOCKING_PRO_IMAGE" set "DOCKING_PRO_IMAGE=%%B"
    )
  )
  echo %DOCKING_PRO_IMAGE% | findstr /I "gpu" >nul
  if errorlevel 1 set DOCKING_PRO_IMAGE=docking-pro-gpu:%APP_VERSION%
)

REM Compose bind-mounts these; create before the desktop binary runs compose
REM so Docker does not invent root-owned dirs on Linux/WSL hosts.
if not exist "results" mkdir results
if not exist "workspaces" mkdir workspaces
if not exist "runs" mkdir runs
if not exist "data" mkdir data
if not exist "config" mkdir config

if exist "bin\Arene Docking.exe" (
  start "" "bin\Arene Docking.exe"
  exit /b 0
)
if exist "bin\docking-pro-desktop.exe" (
  start "" "bin\docking-pro-desktop.exe"
  exit /b 0
)
if exist "desktop\src-tauri\target\release\docking-pro-desktop.exe" (
  start "" "desktop\src-tauri\target\release\docking-pro-desktop.exe"
  exit /b 0
)

echo [Arene Docking] Desktop app not found.
echo.
echo   Build once: cd desktop ^&^& npm ci ^&^& npm run icons ^&^& npm run tauri build
echo   Or place Arene Docking.exe in the bin\ folder.
echo.
echo   Falling back to browser launcher...
call start.bat %*
pause
