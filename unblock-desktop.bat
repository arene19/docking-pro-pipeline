@echo off
REM One-time: remove Windows security warning for Arene Docking.exe
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\unblock-desktop-exe.ps1"
echo Done.
pause
