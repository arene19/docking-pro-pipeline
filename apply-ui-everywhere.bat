@echo off
REM Apply a UI change everywhere: edit design\tokens.json (or the UI code), then double-click this.
REM Add -Packs to also rebuild the release packs:  apply-ui-everywhere.bat -Packs
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\apply-ui-everywhere.ps1" %*
echo.
pause
