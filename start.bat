@echo off
REM Arene Docking — one-command launcher (Windows + Docker Desktop)
cd /d "%~dp0"

set DESKTOP_MODE=0
set COMPOSE_GPU=0
:parse_args
if "%~1"=="" goto done_args
if /I "%~1"=="--desktop" (
  set DESKTOP_MODE=1
  set DOCKING_PRO_DESKTOP=1
)
if /I "%~1"=="--gpu" (
  set COMPOSE_GPU=1
  set DOCKING_PRO_GPU=1
)
shift
goto parse_args
:done_args

where docker >nul 2>&1
if errorlevel 1 (
  echo [Arene Docking] Docker is not installed.
  echo.
  echo Install Docker Desktop, then double-click start.bat again:
  echo   https://www.docker.com/products/docker-desktop/
  echo.
  pause
  exit /b 1
)

docker info >nul 2>&1
if errorlevel 1 (
  echo [Arene Docking] Docker Desktop is not running.
  echo Open Docker Desktop, wait until it shows "Running", then try again.
  pause
  exit /b 1
)

set COMPOSE_FILE=
if "%COMPOSE_GPU%"=="1" (
  for /f "delims=" %%F in ('python scripts\resolve-compose-file.py --root . --gpu 2^>nul') do set COMPOSE_FILE=%%F
) else (
  for /f "delims=" %%F in ('python scripts\resolve-compose-file.py --root . 2^>nul') do set COMPOSE_FILE=%%F
)
if not defined COMPOSE_FILE (
  echo [Arene Docking] Could not resolve Docker Compose file.
  if "%COMPOSE_GPU%"=="1" (
    python scripts\resolve-compose-file.py --root . --gpu
  ) else (
    python scripts\resolve-compose-file.py --root .
  )
  pause
  exit /b 1
)

set DOCKING_PRO_IMAGE=docking-pro:1.0.4
if exist ".env" (
  for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do (
    if /I "%%A"=="DOCKING_PRO_IMAGE" set "DOCKING_PRO_IMAGE=%%B"
  )
)
REM Force GPU image after .env load when --gpu was requested.
set APP_VERSION=1.0.4
if exist VERSION (
  set /p APP_VERSION=<VERSION
)
if "%COMPOSE_GPU%"=="1" (
  echo %DOCKING_PRO_IMAGE% | findstr /I "gpu" >nul
  if errorlevel 1 set DOCKING_PRO_IMAGE=docking-pro-gpu:%APP_VERSION%
)
if not defined DOCKING_PRO_IMAGE set DOCKING_PRO_IMAGE=docking-pro:%APP_VERSION%

if /I "%COMPOSE_FILE%"=="docker-compose.customer.yml" goto :check_customer_image
if /I "%COMPOSE_FILE%"=="docker-compose.customer.gpu.yml" goto :check_customer_image
goto :after_customer_image
:check_customer_image
docker image inspect %DOCKING_PRO_IMAGE% >nul 2>&1
if errorlevel 1 (
  echo [Arene Docking] Image %DOCKING_PRO_IMAGE% not found locally.
  echo.
  echo   Customer installs use a pre-built image. Load it once:
  if /I "%COMPOSE_FILE%"=="docker-compose.customer.gpu.yml" (
    echo     docker load -i docking-pro-gpu-image.tar
  ) else (
    echo     docker load -i docking-pro-image.tar
  )
  echo.
  echo   Then run start.bat again.
  pause
  exit /b 1
)
:after_customer_image

echo [Arene Docking] Starting at http://localhost:8000/app
if "%COMPOSE_GPU%"=="1" echo [Arene Docking] GPU mode enabled
echo.

REM Compose bind-mounts ./config, ./data, ./workspaces, ./runs, ./results —
REM create as the current user before compose so Docker does not invent
REM root-owned dirs (Linux/WSL PermissionError on API job locks).
if not exist "config" mkdir config
if not exist "data\examples" mkdir data\examples
if not exist "workspaces" mkdir workspaces
if not exist "runs" mkdir runs
if not exist "results" mkdir results
if not exist "config\default.yaml" (
  docker run --rm --entrypoint cat %DOCKING_PRO_IMAGE% /app/config/default.yaml > config\default.yaml 2>nul
  if exist "config\default.yaml" echo [Arene Docking] Seeded config\default.yaml from %DOCKING_PRO_IMAGE%
)
if not exist "data\examples\sample_report_pack" (
  docker run --rm --entrypoint sh %DOCKING_PRO_IMAGE% -c "tar -C /app/data/examples -cf - sample_report_pack" 2>nul | tar -C data\examples -xf - 2>nul
  if exist "data\examples\sample_report_pack" echo [Arene Docking] Seeded sample_report_pack from %DOCKING_PRO_IMAGE%
)

docker compose -f %COMPOSE_FILE% up -d
if errorlevel 1 (
  pause
  exit /b 1
)

if "%DESKTOP_MODE%"=="1" (
  set DOCKING_PRO_ROOT=%CD%
  if exist "bin\Arene Docking.exe" (
    start "" "bin\Arene Docking.exe"
    exit /b 0
  )
  if exist "desktop\src-tauri\target\release\docking-pro-desktop.exe" (
    start "" "desktop\src-tauri\target\release\docking-pro-desktop.exe"
    exit /b 0
  )
  echo [Arene Docking] Desktop app not found — open http://localhost:8000/app in your browser.
)

start http://localhost:8000/app
echo Press any key to stop services (docker compose down)...
pause >nul
docker compose -f %COMPOSE_FILE% down
