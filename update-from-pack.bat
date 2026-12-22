@echo off
REM Arene Docking: update this install from a NEW release pack folder.
REM Keeps .env (API key, license key, settings) and workspaces / runs / results
REM / backups. Loads the new image, then points DOCKING_PRO_IMAGE in .env at it
REM (backup: .env.pre-upgrade.*), so open.bat runs the new version.
REM Usage: drag the NEW pack folder onto this file, or:
REM   update-from-pack.bat "C:\Users\Public\Downloads\docking-pro-enterprise-v1.0.4"
REM
REM Layout note: installs from 1.0.1-1.0.3 run their OLD copy of this file,
REM which robocopy overwrites while it runs. cmd then resumes reading THIS file
REM at byte 1052 (old copy with LF endings) or 1083 (CRLF). The two
REM "goto :legacy_resume..." lines below must start exactly at those offsets;
REM tests/test_update_from_pack.py checks it. Edit only below ":main".
REM CRLF on purpose: cmd label lookup is unreliable in LF-only batch files.
REM ---------------------------------------------------------------------------------------------------------------------
goto :main
goto :legacy_resume_lf_ending
goto :legacy_resume
:main
setlocal EnableExtensions EnableDelayedExpansion
if not defined ARENE_UPDATE_INSTALL_DIR (
  REM Run from a temp copy: copying the new pack overwrites this file, and cmd
  REM reads a batch file line by line while it runs.
  set "ARENE_UPDATE_SELF=%TEMP%\arene-update-from-pack-%RANDOM%%RANDOM%.bat"
  copy /y "%~f0" "!ARENE_UPDATE_SELF!" >nul
  if errorlevel 1 (
    echo Could not copy this script to %TEMP%. Nothing was changed.
    pause
    exit /b 1
  )
  set "ARENE_UPDATE_INSTALL_DIR=%~dp0"
  call "!ARENE_UPDATE_SELF!" %* & set "ARENE_RC=!ERRORLEVEL!" & del "!ARENE_UPDATE_SELF!" >nul 2>&1 & exit /b !ARENE_RC!
)
cd /d "%ARENE_UPDATE_INSTALL_DIR%"
set "ARENE_UPDATE_INSTALL_DIR="

if "%~1"=="" (
  echo Drag-and-drop the NEW pack folder onto this file.
  echo Example: update-from-pack.bat "C:\Users\Public\Downloads\docking-pro-enterprise-v1.0.4"
  echo.
  echo This keeps proteins, ligands, results, and .env. It is not a reinstall.
  pause
  exit /b 1
)

set "SRC=%~f1"
if "!SRC:~-1!"=="\" set "SRC=!SRC:~0,-1!"
if /I "!SRC!"=="%CD%" (
  echo That is this install folder: !SRC!
  echo Drag the NEW pack folder onto this file instead. Nothing was changed.
  pause
  exit /b 1
)
set "MISSING="
for %%F in (VERSION docker-compose.customer.yml docking-pro-image.tar) do (
  if not exist "!SRC!\%%F" if not defined MISSING set "MISSING=%%F"
)
if defined MISSING (
  echo Not a valid pack folder: !SRC!
  echo The folder must contain VERSION, docker-compose.customer.yml and docking-pro-image.tar.
  echo Missing: !MISSING!. Nothing was changed.
  pause
  exit /b 1
)

set "OLD_VERSION=unknown"
if exist "VERSION" set /p OLD_VERSION=<"VERSION"
set "NEW_VERSION="
set /p NEW_VERSION=<"!SRC!\VERSION"
if not defined NEW_VERSION (
  echo The pack's VERSION file is empty: !SRC!\VERSION. Nothing was changed.
  pause
  exit /b 1
)
set "NEW_IMAGE=docking-pro:!NEW_VERSION!"
set "NEW_GPU_IMAGE=docking-pro-gpu:!NEW_VERSION!"

docker info >nul 2>&1
if errorlevel 1 (
  echo Docker is not running. Open Docker Desktop, wait for "Engine running",
  echo then try again. Nothing was changed.
  pause
  exit /b 1
)

REM GPU installs run docking-pro-gpu:VERSION, which only the pack's
REM docking-pro-gpu-image.tar provides, and set-env-image bumps a GPU tag to
REM the new VERSION: load that image too, or stop before changing anything.
call :detect_gpu "!SRC!"
if "!GPU_INSTALL!"=="2" if "!LOAD_GPU!"=="0" goto gpu_tar_missing

REM Load the new image BEFORE stopping or copying anything: if this fails, the
REM current install is untouched and keeps running.
echo Loading the new image !NEW_IMAGE! (this can take a few minutes)...
docker load -i "!SRC!\docking-pro-image.tar"
if errorlevel 1 goto load_failed
docker image inspect "!NEW_IMAGE!" >nul 2>&1
if errorlevel 1 goto tag_missing
call :load_gpu_image
if errorlevel 1 goto gpu_load_failed

REM Snapshot what a customer may have edited (config is bind-mounted as
REM /app/config) and .env before anything is stopped or copied.
set "STAMP="
for /f %%T in ('powershell.exe -NoProfile -Command "Get-Date -Format yyyyMMdd-HHmmss" 2^>nul') do set "STAMP=%%T"
if not defined STAMP set "STAMP=%RANDOM%%RANDOM%"
set "SNAP=backups\pre-upgrade-!OLD_VERSION!-!STAMP!"
if exist "!SNAP!" set "SNAP=!SNAP!-%RANDOM%"
mkdir "!SNAP!" >nul 2>&1
if not exist "!SNAP!\" goto snapshot_failed
if not exist "config\" goto snapshot_env
robocopy "config" "!SNAP!\config" /E /NFL /NDL /NJH /NJS /nc /ns /np >nul
if errorlevel 8 goto snapshot_failed
:snapshot_env
if not exist ".env" goto snapshot_done
copy /y ".env" "!SNAP!\.env" >nul
if errorlevel 1 goto snapshot_failed
:snapshot_done

echo Stopping services...
docker compose -f docker-compose.customer.yml down >nul 2>&1

echo Copying app files into %CD% ...
echo Keeping workspaces, runs, results, backups, .env, and your config and data files
robocopy "!SRC!" "%CD%" /E /XD workspaces runs results backups .git "!SRC!\config" "!SRC!\data" /XF .env /NFL /NDL /NJH /NJS /nc /ns /np
if errorlevel 8 goto copy_failed
REM robocopy's quick check skips a file whose size AND timestamp both match,
REM and "1.0.3" and "1.0.4" are the same size: a pack VERSION stamped in the
REM same tick as this install's is left behind, and /IS and /IT do not override
REM that check. set-env-image.ps1 reads the INSTALL's VERSION, so a stale
REM VERSION would leave .env pinned to the old image while this script reports
REM success. update-from-pack.sh avoids this with rsync --ignore-times; here the
REM one file that decides the image tag is copied unconditionally and checked.
copy /y "!SRC!\VERSION" "VERSION" >nul
if errorlevel 1 goto version_copy_failed
set "COPIED_VERSION="
set /p COPIED_VERSION=<"VERSION"
if not "!COPIED_VERSION!"=="!NEW_VERSION!" goto version_copy_failed
REM config and data: add only files this install does not have yet
REM (/XC /XN /XO skip every file that already exists here).
if not exist "!SRC!\config\" goto merge_data
robocopy "!SRC!\config" "config" /E /XC /XN /XO /NFL /NDL /NJH /NJS /nc /ns /np
if errorlevel 8 goto copy_failed
REM A config file the pack changes: keep this install's copy and put the
REM pack's next to it as FILE.pack-VERSION.
set "CONFIG_KEPT="
for %%F in ("!SRC!\config\*") do call :keep_config "%%~fF" "%%~nxF"
:merge_data
if not exist "!SRC!\data\" goto apply_image
robocopy "!SRC!\data" "data" /E /XC /XN /XO /NFL /NDL /NJH /NJS /nc /ns /np
if errorlevel 8 goto copy_failed
goto apply_image

:legacy_resume
:legacy_resume_lf_ending
REM Reached only from a pre-1.0.4 copy of this file, right after its robocopy
REM replaced this file: SRC is set, services are stopped, the new files are in
REM place, and the working folder is the install. Load the image from here.
set "ARENE_ROBOCOPY_RC=%ERRORLEVEL%"
setlocal EnableExtensions EnableDelayedExpansion
if !ARENE_ROBOCOPY_RC! GEQ 8 goto copy_failed
set "NEW_VERSION="
set /p NEW_VERSION=<"VERSION"
set "NEW_IMAGE=docking-pro:!NEW_VERSION!"
set "OLD_VERSION=the previous version"
call :read_env_image
for /f "tokens=2 delims=:" %%V in ("!CUR_IMAGE!") do set "OLD_VERSION=%%V"
echo Loading the new image !NEW_IMAGE! (this can take a few minutes)...
docker load -i "%CD%\docking-pro-image.tar"
if errorlevel 1 goto load_failed_after_copy
docker image inspect "!NEW_IMAGE!" >nul 2>&1
if errorlevel 1 goto load_failed_after_copy
set "NEW_GPU_IMAGE=docking-pro-gpu:!NEW_VERSION!"
call :detect_gpu "%CD%"
if "!GPU_INSTALL!"=="2" if "!LOAD_GPU!"=="0" goto gpu_tar_missing_after_copy
call :load_gpu_image
if errorlevel 1 goto load_failed_after_copy
goto apply_image

:apply_image
if not exist "scripts\set-env-image.ps1" (
  echo ERROR: scripts\set-env-image.ps1 is missing, so .env was not updated.
  echo Set DOCKING_PRO_IMAGE=!NEW_IMAGE! in .env by hand, then run open.bat.
  pause
  exit /b 1
)
set "SEI_LOG=%TEMP%\arene-set-env-image-%RANDOM%%RANDOM%.log"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "scripts\set-env-image.ps1" "%CD%\." >"%SEI_LOG%" 2>&1
set "SEI_RC=%ERRORLEVEL%"
type "%SEI_LOG%"
set "BACKUP_NOTE="
for /f "tokens=2 delims=()" %%B in ('findstr /C:"backup: .env.pre-upgrade" "%SEI_LOG%"') do set "BACKUP_NOTE=%%B"
del "%SEI_LOG%" >nul 2>&1
if not "%SEI_RC%"=="0" (
  echo.
  echo ERROR: .env could not be updated. Set DOCKING_PRO_IMAGE=!NEW_IMAGE! in .env
  echo by hand, then run open.bat.
  pause
  exit /b 1
)
call :read_env_image
REM The image .env now names must be loaded, or the next launch fails.
set "CHECK_IMAGE="
if /I "!CUR_IMAGE!"=="!NEW_IMAGE!" set "CHECK_IMAGE=!CUR_IMAGE!"
if /I "!CUR_IMAGE!"=="!NEW_GPU_IMAGE!" set "CHECK_IMAGE=!CUR_IMAGE!"
if not defined CHECK_IMAGE goto env_image_checked
docker image inspect "!CHECK_IMAGE!" >nul 2>&1
if errorlevel 1 goto env_image_missing
:env_image_checked

echo.
if defined BACKUP_NOTE (
  echo Updated !OLD_VERSION! -^> !NEW_VERSION!. Image: !CUR_IMAGE!. Your .env keys were kept ^(!BACKUP_NOTE!^).
) else (
  echo Updated !OLD_VERSION! -^> !NEW_VERSION!. Image: !CUR_IMAGE!. Your .env keys were kept.
)
if /I not "!CUR_IMAGE!"=="!NEW_IMAGE!" if /I not "!CUR_IMAGE!"=="docking-pro-gpu:!NEW_VERSION!" (
  echo Note: .env names !CUR_IMAGE!, not !NEW_IMAGE! ^(see the message above^).
)
echo Proteins, ligands, and results were not overwritten.
if defined SNAP echo Your config and data files were kept. Snapshot of config and .env: !SNAP!
if defined CONFIG_KEPT echo The new pack changes!CONFIG_KEPT!: your copy was kept; the pack's copy is next to it as FILE.pack-!NEW_VERSION!.
if "!GPU_INSTALL!"=="1" if "!LOAD_GPU!"=="0" echo Note: this pack has no docking-pro-gpu-image.tar, so GPU mode needs !NEW_GPU_IMAGE!, which is not loaded. Ask your vendor for the GPU pack.
echo Now double-click open.bat to start Arene Docking.
pause
exit /b 0

:read_env_image
set "CUR_IMAGE="
set "ENV_GPU="
if exist ".env" (
  for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do (
    if /I "%%A"=="DOCKING_PRO_IMAGE" set "CUR_IMAGE=%%B"
    if /I "%%A"=="DOCKING_PRO_GPU" set "ENV_GPU=%%B"
  )
)
if not defined CUR_IMAGE set "CUR_IMAGE=(not set)"
exit /b 0

:detect_gpu
REM %1 = the folder that holds the pack's image tars.
REM GPU_INSTALL: 2 = .env says GPU, 1 = a GPU image is loaded on this computer,
REM 0 = CPU only. LOAD_GPU=1 when GPU_INSTALL is set and the pack has the tar.
set "GPU_INSTALL=0"
set "GPU_REASON="
set "LOAD_GPU=0"
set "GPU_TAR=%~1\docking-pro-gpu-image.tar"
call :read_env_image
if /I "!CUR_IMAGE:~0,16!"=="docking-pro-gpu:" (
  set "GPU_INSTALL=2"
  set "GPU_REASON=.env names !CUR_IMAGE!"
)
if "!GPU_INSTALL!"=="0" if "!ENV_GPU!"=="1" (
  set "GPU_INSTALL=2"
  set "GPU_REASON=.env sets DOCKING_PRO_GPU=1"
)
if not "!GPU_INSTALL!"=="0" goto detect_gpu_tar
for /f %%I in ('docker image ls -q docking-pro-gpu 2^>nul') do set "GPU_INSTALL=1"
if "!GPU_INSTALL!"=="1" set "GPU_REASON=a docking-pro-gpu image is loaded on this computer"
:detect_gpu_tar
if not "!GPU_INSTALL!"=="0" if exist "!GPU_TAR!" set "LOAD_GPU=1"
exit /b 0

:load_gpu_image
if not "!LOAD_GPU!"=="1" exit /b 0
echo GPU install, !GPU_REASON!: loading !NEW_GPU_IMAGE! too. This can take a few minutes...
docker load -i "!GPU_TAR!"
if errorlevel 1 exit /b 1
docker image inspect "!NEW_GPU_IMAGE!" >nul 2>&1
if errorlevel 1 exit /b 1
exit /b 0

:keep_config
REM %1 = the pack's file, %2 = its name. Called only for files in config.
if not exist "config\%~2" exit /b 0
fc /b "%~1" "config\%~2" >nul 2>&1
if not errorlevel 1 exit /b 0
copy /y "%~1" "config\%~2.pack-!NEW_VERSION!" >nul
set "CONFIG_KEPT=!CONFIG_KEPT! config\%~2"
exit /b 0

:load_failed
echo.
echo docker load failed. See the message above.
echo Nothing was changed: this install and its .env still run !OLD_VERSION!.
echo Start it as usual with open.bat.
pause
exit /b 1

:tag_missing
echo.
echo The pack's docking-pro-image.tar did not provide !NEW_IMAGE!.
echo Nothing was changed: this install and its .env still run !OLD_VERSION!.
echo Start it as usual with open.bat, and contact your vendor.
pause
exit /b 1

:gpu_tar_missing
echo.
echo This install runs the GPU image: !GPU_REASON!.
echo The pack has no docking-pro-gpu-image.tar. After this update .env would name
echo !NEW_GPU_IMAGE!, which is not loaded, and Arene Docking would not start.
echo Nothing was changed: this install and its .env still run !OLD_VERSION!.
echo Ask your vendor for the pack with docking-pro-gpu-image.tar.
pause
exit /b 1

:gpu_load_failed
echo.
echo Could not load !NEW_GPU_IMAGE! from the pack's docking-pro-gpu-image.tar.
echo Nothing was changed: this install and its .env still run !OLD_VERSION!.
echo Start it as usual with open.bat, and contact your vendor.
pause
exit /b 1

:gpu_tar_missing_after_copy
echo.
echo This install runs the GPU image: !GPU_REASON!.
echo The pack has no docking-pro-gpu-image.tar, so !NEW_GPU_IMAGE! cannot be loaded.
echo .env was not changed. Ask your vendor for the pack with docking-pro-gpu-image.tar,
echo copy it into this folder, then run: docker load -i docking-pro-gpu-image.tar
pause
exit /b 1

:snapshot_failed
echo.
echo Could not back up config and .env to !SNAP!.
echo Nothing was changed: this install and its .env still run !OLD_VERSION!.
pause
exit /b 1

:env_image_missing
echo.
echo ERROR: .env names !CUR_IMAGE!, which is not loaded, so Arene Docking will not start.
echo Load it from the pack folder with docker load -i, then run open.bat.
pause
exit /b 1

:version_copy_failed
echo.
echo This install's VERSION still reads !COPIED_VERSION!, not !NEW_VERSION!, so the
echo pack's VERSION file was not copied and .env was not changed.
echo Copy "!SRC!\VERSION" into this folder by hand, then run this update again.
pause
exit /b 1

:copy_failed
echo.
echo robocopy failed. .env was not changed. Some app files may already be new.
echo Run this update again, or start the previous version from this folder with:
echo   docker compose -f docker-compose.customer.yml up -d
pause
exit /b 1

:load_failed_after_copy
echo.
echo The new image !NEW_IMAGE! could not be loaded. See the message above.
echo .env was not changed. Start the previous version from this folder with:
echo   docker compose -f docker-compose.customer.yml up -d
echo then run this update again once Docker has enough disk space.
pause
exit /b 1
