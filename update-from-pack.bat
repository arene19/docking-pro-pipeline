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
REM -----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
goto :main
goto :legacy_resume_lf_endings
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

docker info >nul 2>&1
if errorlevel 1 (
  echo Docker is not running. Open Docker Desktop, wait for "Engine running",
  echo then try again. Nothing was changed.
  pause
  exit /b 1
)

REM Load the new image BEFORE stopping or copying anything: if this fails, the
REM current install is untouched and keeps running.
echo Loading the new image !NEW_IMAGE! (this can take a few minutes)...
docker load -i "!SRC!\docking-pro-image.tar"
if errorlevel 1 goto load_failed
docker image inspect "!NEW_IMAGE!" >nul 2>&1
if errorlevel 1 goto tag_missing

echo Stopping services...
docker compose -f docker-compose.customer.yml down >nul 2>&1

echo Copying app files into %CD% ...
echo Keeping workspaces, runs, results, backups, and .env
robocopy "!SRC!" "%CD%" /E /XD workspaces runs results backups .git /XF .env /NFL /NDL /NJH /NJS /nc /ns /np
if errorlevel 8 goto copy_failed
goto apply_image

:legacy_resume
:legacy_resume_lf_endings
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
echo Now double-click open.bat to start Arene Docking.
pause
exit /b 0

:read_env_image
set "CUR_IMAGE="
if exist ".env" (
  for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do (
    if /I "%%A"=="DOCKING_PRO_IMAGE" set "CUR_IMAGE=%%B"
  )
)
if not defined CUR_IMAGE set "CUR_IMAGE=(not set)"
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
