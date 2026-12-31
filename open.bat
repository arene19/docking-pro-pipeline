@echo off
REM Arene Docking customer launcher for Windows.
REM This file owns Docker startup; the desktop app only attaches to the healthy API.
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

set "DOCKING_PRO_ROOT=%CD%"
set "DOCKING_PRO_DESKTOP=1"
set "DOCKING_PRO_USE_PREBUILT=true"
set "DOCKING_PRO_DEV=0"
set "LOG=%CD%\launch.log"
set "COMPOSE=docker-compose.customer.yml"
set "HEALTH_URL=http://127.0.0.1:8000/health"

> "%LOG%" echo [%DATE% %TIME%] Starting Arene Docking

REM Already serving a newer dev UI (:8001 / :5173)? Open it. A healthy :8000 is
REM only attached once its container is this install's and runs the expected
REM image (see "Refuse to disrupt" below), so a leftover old version is never reused.
call :pick_ui dev
if not errorlevel 1 (
  >>"%LOG%" echo [%DATE% %TIME%] API already healthy at !UI_URL!; opening without Docker/Vite.
  goto open_app
)
set "API_8000_HEALTHY="
call :health_check
if not errorlevel 1 set "API_8000_HEALTHY=1"

if not exist "%COMPOSE%" (
  if defined API_8000_HEALTHY goto attach_unchecked
  call :fail "MISSING_COMPOSE" "The customer compose file is missing: %COMPOSE%"
  exit /b 1
)

where docker.exe >nul 2>&1
if errorlevel 1 (
  if defined API_8000_HEALTHY goto attach_unchecked
  call :fail "DOCKER_MISSING" "Docker is not installed or its command is not on PATH. Install Docker Desktop, then restart Windows."
  exit /b 1
)

docker compose version >>"%LOG%" 2>&1
if errorlevel 1 (
  if defined API_8000_HEALTHY goto attach_unchecked
  call :fail "COMPOSE_MISSING" "Docker Compose is unavailable. Update Docker Desktop, then try again."
  exit /b 1
)

docker info >nul 2>&1
if not errorlevel 1 goto docker_ready
if defined API_8000_HEALTHY goto attach_unchecked

>>"%LOG%" echo [%DATE% %TIME%] Docker is installed but not running; starting Docker Desktop.
if exist "%ProgramFiles%\Docker\Docker\Docker Desktop.exe" (
  start "" "%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
) else if exist "%ProgramFiles(x86)%\Docker\Docker\Docker Desktop.exe" (
  start "" "%ProgramFiles(x86)%\Docker\Docker\Docker Desktop.exe"
) else (
  call :fail "DOCKER_NOT_RUNNING" "Docker is installed but not running. Open Docker Desktop, wait for Running, then try again."
  exit /b 1
)

if /I not "%ARENE_SILENT%"=="1" echo Starting Docker Desktop. First launch can take a minute...
set /a DOCKER_TRIES=0
:wait_docker
docker info >nul 2>&1
if not errorlevel 1 goto docker_ready
set /a DOCKER_TRIES+=1
if !DOCKER_TRIES! GEQ 90 (
  call :fail "DOCKER_NOT_RUNNING" "Docker Desktop did not become ready. Open it, wait for Running, then try again."
  exit /b 1
)
timeout /t 2 /nobreak >nul 2>&1 || ping -n 3 127.0.0.1 >nul 2>&1
goto wait_docker

:docker_ready
>>"%LOG%" echo [%DATE% %TIME%] Docker Desktop is ready.

REM Docker's VHDX lives on the system drive. A full disk remounts overlayfs
REM read-only and can leave a half-written image ("exec format error").
set "FREE_BYTES="
for /f %%B in ('powershell.exe -NoProfile -Command "(Get-PSDrive -Name ($env:SystemDrive.TrimEnd(':'))).Free" 2^>nul') do set "FREE_BYTES=%%B"
if defined FREE_BYTES if !FREE_BYTES! LSS 5368709120 (
  >>"%LOG%" echo [%DATE% %TIME%] DISK_FULL free=!FREE_BYTES!
  call :fail "DISK_FULL" "The system drive has less than 5 GB free. Docker stores its disk image there; a full drive remounts overlayfs read-only and Arene can fail with exec format error. Free space, then try again."
  exit /b 1
)

for %%D in (workspaces runs results data config) do if not exist "%%D" mkdir "%%D"

REM Self-heal after a manual upgrade: point DOCKING_PRO_IMAGE in .env at this
REM pack's VERSION (older docking-pro tags only; pins, custom images and newer
REM tags are left alone, and a backup is kept). Older layouts lack the script.
if exist "scripts\set-env-image.ps1" (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "scripts\set-env-image.ps1" "%CD%\." >>"%LOG%" 2>&1
  if errorlevel 1 >>"%LOG%" echo [%DATE% %TIME%] WARNING: set-env-image.ps1 failed; using .env as is.
)

REM Resolve the CPU image from the preserved customer .env, then VERSION.
set "APP_VERSION="
if exist "VERSION" set /p APP_VERSION=<"VERSION"
if not defined APP_VERSION set "APP_VERSION=latest"
set "IMAGE=docking-pro:!APP_VERSION!"
if exist ".env" (
  for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do (
    if /I "%%A"=="DOCKING_PRO_IMAGE" if not "%%B"=="" set "IMAGE=%%B"
  )
)
>>"%LOG%" echo [%DATE% %TIME%] Expected CPU image: !IMAGE!

docker image inspect "!IMAGE!" >nul 2>&1
if errorlevel 1 (
  if not exist "docking-pro-image.tar" (
    call :fail "MISSING_IMAGE_TAR" "The image !IMAGE! is not loaded and docking-pro-image.tar is missing."
    exit /b 1
  )
  if /I not "%ARENE_SILENT%"=="1" echo Loading the bundled CPU image. This first-time step may take a few minutes...
  >>"%LOG%" echo [%DATE% %TIME%] Loading docking-pro-image.tar.
  docker load -i "docking-pro-image.tar" >>"%LOG%" 2>&1
  if errorlevel 1 (
    call :fail "IMAGE_LOAD_FAILED" "Docker could not load docking-pro-image.tar. See launch.log for details."
    exit /b 1
  )
  docker image inspect "!IMAGE!" >nul 2>&1
  if errorlevel 1 (
    call :fail "IMAGE_TAG_MISMATCH" "The bundled tar did not provide !IMAGE!. Contact your vendor and include launch.log."
    exit /b 1
  )
)

REM Refuse to disrupt unrelated containers or host processes on the API port.
set "OWN_API="
for /f "delims=" %%I in ('docker compose -f "%COMPOSE%" ps -q docking-pro-api 2^>nul') do if not defined OWN_API set "OWN_API=%%I"
set "PORT_CONTAINER="
set "PORT_CONTAINER_NAME="
set "PORT_CONFLICT="
for /f "delims=" %%I in ('docker ps --no-trunc -q --filter "publish=8000" 2^>nul') do (
  if not defined PORT_CONTAINER set "PORT_CONTAINER=%%I"
  if /I not "%%I"=="!OWN_API!" (
    set "PORT_CONTAINER=%%I"
    set "PORT_CONFLICT=1"
  )
)
if defined PORT_CONFLICT goto container_port_conflict

if not defined PORT_CONTAINER (
  set "PORT_PID="
  for /f "tokens=5" %%P in ('netstat -ano -p tcp 2^>nul ^| findstr /R /C:":8000 .*LISTENING"') do if not defined PORT_PID set "PORT_PID=%%P"
  if defined PORT_PID goto process_port_conflict
)

REM The image tag on this install's API container is the version signal
REM (/health reports none). A different tag means an older version is still
REM running: compose recreates the container because the image changed.
if defined OWN_API (
  set "OWN_IMAGE="
  for /f "delims=" %%G in ('docker inspect --format "{{.Config.Image}}" "!OWN_API!" 2^>nul') do set "OWN_IMAGE=%%G"
  if /I not "!OWN_IMAGE!"=="!IMAGE!" (
    >>"%LOG%" echo [%DATE% %TIME%] STALE_CONTAINER running=!OWN_IMAGE! expected=!IMAGE!; recreating with docker compose up -d.
    goto compose_up
  )
  call :health_check
  if not errorlevel 1 (
    set "UI_URL=http://127.0.0.1:8000/app"
    goto open_app
  )
  >>"%LOG%" echo [%DATE% %TIME%] Existing Arene API is unhealthy; compose will reconcile it.
)

:compose_up
if /I not "%ARENE_SILENT%"=="1" echo Starting Arene Docking services...
>>"%LOG%" echo [%DATE% %TIME%] Running docker compose up.
docker compose -f docker-compose.customer.yml up -d >>"%LOG%" 2>&1
if errorlevel 1 (
  call :fail "COMPOSE_FAILED" "Docker could not start Arene Docking. No unrelated containers were stopped. See launch.log."
  exit /b 1
)

set /a HEALTH_TRIES=0
:wait_health
call :health_check
if not errorlevel 1 (
  set "UI_URL=http://127.0.0.1:8000/app"
  goto open_app
)
set /a HEALTH_TRIES+=1
if !HEALTH_TRIES! GEQ 90 (
  docker compose -f "%COMPOSE%" ps >>"%LOG%" 2>&1
  docker compose -f "%COMPOSE%" logs --tail 80 docking-pro-api >>"%LOG%" 2>&1
  call :fail "HEALTH_TIMEOUT" "Arene Docking started but the API did not become healthy. See launch.log."
  exit /b 1
)
timeout /t 1 /nobreak >nul 2>&1 || ping -n 2 127.0.0.1 >nul 2>&1
goto wait_health

:container_port_conflict
for /f "delims=" %%N in ('docker inspect --format "{{.Name}}" "!PORT_CONTAINER!" 2^>nul') do set "PORT_CONTAINER_NAME=%%N"
>>"%LOG%" echo [%DATE% %TIME%] PORT_8000_CONTAINER_CONFLICT id=!PORT_CONTAINER! name=!PORT_CONTAINER_NAME!
call :fail "PORT_8000_IN_USE" "Port 8000 belongs to another Docker container: !PORT_CONTAINER_NAME! (!PORT_CONTAINER!). Stop that container yourself, then try again."
exit /b 1

:attach_unchecked
>>"%LOG%" echo [%DATE% %TIME%] WARNING: Docker is not reachable, but an API is healthy at :8000; attaching without checking its image version.
set "UI_URL=http://127.0.0.1:8000/app"
goto open_app

:process_port_conflict
>>"%LOG%" echo [%DATE% %TIME%] PORT_8000_PROCESS_CONFLICT pid=!PORT_PID!
tasklist /FI "PID eq !PORT_PID!" >>"%LOG%" 2>&1
call :fail "PORT_8000_IN_USE" "Port 8000 belongs to another local process (PID !PORT_PID!). Close it yourself, then try again."
exit /b 1

:open_app
if not defined UI_URL call :pick_ui
if not defined UI_URL set "UI_URL=http://127.0.0.1:8000/app"
>>"%LOG%" echo [%DATE% %TIME%] API healthy; opening !UI_URL!
if exist "scripts\create-desktop-shortcuts.ps1" (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "scripts\create-desktop-shortcuts.ps1" >>"%LOG%" 2>&1
  if errorlevel 1 >>"%LOG%" echo [%DATE% %TIME%] WARNING: Desktop shortcut could not be created.
)
if /I "%ARENE_SILENT%"=="1" (
  >>"%LOG%" echo [%DATE% %TIME%] Silent launcher will open !UI_URL! in the native app.
  endlocal
  exit /b 0
)
start "" "!UI_URL!"
endlocal
exit /b 0

:pick_ui
REM "call :pick_ui dev" probes only the dev UIs (:8001, :5173), never :8000.
set "UI_URL="
call :http_ok "http://127.0.0.1:8001/health"
if not errorlevel 1 (
  set "UI_URL=http://127.0.0.1:8001/app"
  exit /b 0
)
call :http_ok "http://127.0.0.1:5173/app/"
if not errorlevel 1 (
  set "UI_URL=http://127.0.0.1:5173/app/"
  exit /b 0
)
if /I "%~1"=="dev" exit /b 1
call :http_ok "http://127.0.0.1:8000/health"
if not errorlevel 1 (
  set "UI_URL=http://127.0.0.1:8000/app"
  exit /b 0
)
exit /b 1

:http_ok
where curl.exe >nul 2>&1
if not errorlevel 1 (
  curl.exe --silent --fail --max-time 2 "%~1" >nul 2>&1
  exit /b !ERRORLEVEL!
)
powershell.exe -NoProfile -NonInteractive -Command "try { $r=Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 -Uri '%~1'; if ($r.StatusCode -eq 200) { exit 0 }; exit 1 } catch { exit 1 }" >nul 2>&1
exit /b !ERRORLEVEL!

:health_check
call :http_ok "%HEALTH_URL%"
exit /b !ERRORLEVEL!

:fail
>>"%LOG%" echo [%DATE% %TIME%] ERROR %~1: %~2
if /I not "%ARENE_SILENT%"=="1" (
  echo.
  echo ERROR: %~2
  echo.
  echo Details: "%LOG%"
  pause
)
exit /b 0
