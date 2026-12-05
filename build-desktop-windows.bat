@echo off
REM Build Arene Docking.exe on Windows and create a Desktop shortcut.
REM
REM IMPORTANT: Run from Windows Explorer (double-click), NOT from WSL bash.
REM UNC paths (\\wsl.localhost\...) are mapped via pushd below.
REM
cd /d "%~dp0" 2>nul
if errorlevel 1 pushd "%~dp0"
echo.
echo === Arene Docking - Windows .exe builder ===
echo Project folder: %CD%
echo.
echo Step 1 may take 5-15 min (first-time copy from WSL to AppData).
echo You will see robocopy progress — wait until npm/cargo output appears.
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\build-desktop-windows.ps1" %*
set BUILD_ERR=%ERRORLEVEL%
if defined PUSHDRIVE popd
if %BUILD_ERR% neq 0 (
  echo.
  echo Build failed. Common fix: install "Desktop development with C++" or
  echo "Build Tools for Visual Studio 2022" from:
  echo   https://visualstudio.microsoft.com/visual-cpp-build-tools/
  echo Then open a NEW PowerShell and run this .bat again.
  pause
) else (
  echo.
  echo Success! Look for "Arene Docking" on your Windows Desktop.
  pause
)
