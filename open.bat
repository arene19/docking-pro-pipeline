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
set "UI_URL="

> "%LOG%" echo [%DATE% %TIME%] Starting Arene Docking
if /I not "%ARENE_SILENT%"=="1" (
  echo.
  echo Arene Docking
  echo -------------
  echo First launch can take several minutes while Docker loads the science environment.
  echo Keep this window open and the PC awake.
  echo.
)

REM Already serving a live UI? Attach to it. Never attach to leftover :8000 first.
call :pick_ui
if not errorlevel 1 (
  >>"%LOG%" echo [%DATE% %TIME%] API already healthy at !UI_URL!; opening without a full restart.
  goto open_app
)

if not exist "%COMPOSE%" (
  call :fail "MISSING_COMPOSE" "The customer compose file is missing: %COMPOSE%. You may have opened a nested copy of the folder."
  exit /b 1
)
if not exist "bin\Arene Docking.exe" (
  >>"%LOG%" echo [%DATE% %TIME%] WARNING MISSING_EXE: desktop exe not present; will open the browser UI if the API comes up.
)

where docker.exe >nul 2>&1
if errorlevel 1 (
  call :fail "DOCKER_MISSING" "Docker is not installed or its command is not on PATH. Install Docker Desktop, wait until it says Running, then restart Windows and try again."
  exit /b 1
)

docker compose version >>"%LOG%" 2>&1
if errorlevel 1 (
  call :fail "COMPOSE_MISSING" "Docker Compose is unavailable. Update Docker Desktop, then try again."
  exit /b 1
)

docker info >nul 2>&1
if not errorlevel 1 goto docker_ready

>>"%LOG%" echo [%DATE% %TIME%] Docker is installed but not running; starting Docker Desktop.
if exist "%ProgramFiles%\Docker\Docker\Docker Desktop.exe" (
  start "" "%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
) else if exist "%ProgramFiles(x86)%\Docker\Docker\Docker Desktop.exe" (
  start "" "%ProgramFiles(x86)%\Docker\Docker\Docker Desktop.exe"
) else (
  call :fail "DOCKER_NOT_RUNNING" "Docker is installed but not running. Open Docker Desktop, wait until it says Running, then open Arene Docking again."
  exit /b 1
)

if /I not "%ARENE_SILENT%"=="1" echo Starting Docker Desktop. This can take one or two minutes the first time...
set /a DOCKER_TRIES=0
:wait_docker
docker info >nul 2>&1
if not errorlevel 1 goto docker_ready
set /a DOCKER_TRIES+=1
if !DOCKER_TRIES! GEQ 90 (
  call :fail "DOCKER_NOT_RUNNING" "Docker Desktop did not become ready. Open it from the Start menu, wait until it says Running, then try again."
  exit /b 1
)
if /I not "%ARENE_SILENT%"=="1" if "!DOCKER_TRIES!"=="15" echo Still waiting for Docker Desktop to say Running...
timeout /t 2 /nobreak >nul
goto wait_docker

:docker_ready
>>"%LOG%" echo [%DATE% %TIME%] Docker Desktop is ready.
if /I not "%ARENE_SILENT%"=="1" echo Docker is ready. Checking the science environment...

REM Docker's VHDX lives on the system drive. A full disk remounts overlayfs
REM read-only and can leave a half-written image ("exec format error").
set "FREE_BYTES="
for /f %%B in ('powershell.exe -NoProfile -Command "(Get-PSDrive -Name ($env:SystemDrive.TrimEnd(':'))).Free" 2^>nul') do set "FREE_BYTES=%%B"
if defined FREE_BYTES if !FREE_BYTES! LSS 5368709120 (
  >>"%LOG%" echo [%DATE% %TIME%] DISK_FULL free=!FREE_BYTES!
  call :fail "DISK_FULL" "The system drive has less than 5 GB free. Docker stores its disk image there; a full drive remounts overlayfs read-only and Arene can fail with exec format error. Free space, then try again."
  exit /b 1
)

if exist "scripts\unblock-desktop-exe.ps1" if exist "bin\Arene Docking.exe" (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "scripts\unblock-desktop-exe.ps1" -ExePath "%CD%\bin\Arene Docking.exe" >>"%LOG%" 2>&1
)

for %%D in (workspaces runs results data config backups) do if not exist "%%D" mkdir "%%D"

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
    call :fail "MISSING_IMAGE_TAR" "The image !IMAGE! is not loaded and docking-pro-image.tar is missing. Use the full extracted pack, not a partial copy."
    exit /b 1
  )
  if /I not "%ARENE_SILENT%"=="1" (
    echo.
    echo Loading the science environment — first time only, usually 3-8 minutes.
    echo This is a large file copy into Docker. The window may look idle; that is normal.
    echo Keep the PC awake. Later launches skip this step.
    echo.
  )
  >>"%LOG%" echo [%DATE% %TIME%] Loading docking-pro-image.tar.
  docker load -i "docking-pro-image.tar" >>"%LOG%" 2>&1
  if errorlevel 1 (
    call :fail "IMAGE_LOAD_FAILED" "Docker could not load docking-pro-image.tar. See launch.log. If Windows blocked the file, right-click the exe, Properties, Unblock, then try again."
    exit /b 1
  )
  docker image inspect "!IMAGE!" >nul 2>&1
  if errorlevel 1 (
    if exist "Dockerfile.handoff" (
      if /I not "%ARENE_SILENT%"=="1" echo Preparing the versioned professor image. This happens once after the first image load...
      >>"%LOG%" echo [%DATE% %TIME%] docker build -t !IMAGE! -f Dockerfile.handoff .
      docker build -t "!IMAGE!" -f Dockerfile.handoff . >>"%LOG%" 2>&1
    )
    docker image inspect "!IMAGE!" >nul 2>&1
    if errorlevel 1 (
      call :fail "IMAGE_TAG_MISMATCH" "The bundled tar did not provide !IMAGE! and Dockerfile.handoff bake failed. Contact support and include launch.log."
      exit /b 1
    )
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

if defined OWN_API (
  call :health_check
  if not errorlevel 1 (
    set "UI_URL=http://127.0.0.1:8000/app"
    goto open_app
  )
  >>"%LOG%" echo [%DATE% %TIME%] Existing Arene API is unhealthy; compose will reconcile it.
)

if /I not "%ARENE_SILENT%"=="1" echo Starting Arene Docking services...
>>"%LOG%" echo [%DATE% %TIME%] Running docker compose up.
docker compose -f docker-compose.customer.yml up -d >>"%LOG%" 2>&1
if errorlevel 1 (
  call :fail "COMPOSE_FAILED" "Docker could not start Arene Docking. No unrelated containers were stopped. See launch.log. Common fix: wait for Docker to say Running, then try again."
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
  call :fail "HEALTH_TIMEOUT" "Arene Docking started but the API did not become healthy. See launch.log. Try closing an old Jupyter or Arene window, then restart Docker Desktop."
  exit /b 1
)
if /I not "%ARENE_SILENT%"=="1" if "!HEALTH_TRIES!"=="15" echo Still starting the local app. First launch after an update can take a minute...
timeout /t 1 /nobreak >nul
goto wait_health

:container_port_conflict
for /f "delims=" %%N in ('docker inspect --format "{{.Name}}" "!PORT_CONTAINER!" 2^>nul') do set "PORT_CONTAINER_NAME=%%N"
>>"%LOG%" echo [%DATE% %TIME%] PORT_8000_CONTAINER_CONFLICT id=!PORT_CONTAINER! name=!PORT_CONTAINER_NAME!
call :fail "PORT_8000_IN_USE" "Port 8000 is already used by another Docker container: !PORT_CONTAINER_NAME!. Common fixes: close an old Arene or Jupyter container, or restart the PC. Nothing was stopped automatically. See launch.log."
exit /b 1

:process_port_conflict
>>"%LOG%" echo [%DATE% %TIME%] PORT_8000_PROCESS_CONFLICT pid=!PORT_PID!
tasklist /FI "PID eq !PORT_PID!" >>"%LOG%" 2>&1
call :fail "PORT_8000_IN_USE" "Port 8000 is already used by another program (PID !PORT_PID!). Common fixes: close an old Arene window, close Jupyter on port 8000, or restart the PC. Nothing was stopped automatically. See launch.log."
exit /b 1

:open_app
if not defined UI_URL call :pick_ui
if not defined UI_URL set "UI_URL=http://127.0.0.1:8000/app"
>>"%LOG%" echo [%DATE% %TIME%] API healthy; opening !UI_URL!
if exist "scripts\create-desktop-shortcuts.ps1" (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "scripts\create-desktop-shortcuts.ps1" >>"%LOG%" 2>&1
  if errorlevel 1 >>"%LOG%" echo [%DATE% %TIME%] WARNING: Desktop shortcut could not be created.
)

if exist "bin\Arene Docking.exe" (
  if /I not "%ARENE_SILENT%"=="1" echo Opening the desktop app...
  set "WRAPPER=%TEMP%\arene-docking-launch.cmd"
  (
    echo @echo off
    echo set "DOCKING_PRO_ROOT=%CD%"
    echo set "DOCKING_PRO_DESKTOP=1"
    echo set "DOCKING_PRO_USE_PREBUILT=true"
    echo set "DOCKING_PRO_DEV=0"
    echo set "DOCKING_PRO_DESKTOP_SERVER_URL=!UI_URL!"
    echo set "DOCKING_PRO_DESKTOP_ATTACH_ONLY=1"
    echo start "" /D "%CD%" "%CD%\bin\Arene Docking.exe"
  ) > "%WRAPPER%"
  call "%WRAPPER%"
  del "%WRAPPER%" >nul 2>&1
  endlocal
  exit /b 0
)

if /I "%ARENE_SILENT%"=="1" (
  >>"%LOG%" echo [%DATE% %TIME%] Silent launcher will open !UI_URL!.
  endlocal
  exit /b 0
)
if /I not "%ARENE_SILENT%"=="1" echo Opening the app...
start "" "!UI_URL!"
endlocal
exit /b 0

:pick_ui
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
  echo If Windows SmartScreen blocked Arene Docking.exe, right-click the file, Properties, Unblock.
  pause
)
exit /b 0
