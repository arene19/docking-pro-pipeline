@echo off
setlocal
set DESKTOP=%LOCALAPPDATA%\DockingProBuild\repo\desktop
set ROOT=%LOCALAPPDATA%\DockingProBuild\repo
call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
set PATH=%USERPROFILE%\.cargo\bin;C:\Program Files\nodejs;%PATH%
cd /d "%DESKTOP%"
echo Building in %CD%
npm install
if errorlevel 1 exit /b 1
npx tauri build
if errorlevel 1 exit /b 1
if not exist "%ROOT%\bin" mkdir "%ROOT%\bin"
copy /Y "src-tauri\target\release\docking-pro-desktop.exe" "%ROOT%\bin\Arene Docking.exe"
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%USERPROFILE%\Desktop\Arene Docking.lnk'); $s.TargetPath='%ROOT%\bin\Arene Docking.exe'; $s.WorkingDirectory='%ROOT%'; $s.Description='Arene Docking'; $s.Save()"
echo DONE: %ROOT%\bin\Arene Docking.exe
echo Shortcut: %USERPROFILE%\Desktop\Arene Docking.lnk
exit /b 0
