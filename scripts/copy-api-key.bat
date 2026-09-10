@echo off
REM Copy the Pro pack API key. Do not walk parent folders — a Desktop
REM shortcut would otherwise pick up C:\Users\Admin\.env.
setlocal EnableExtensions
set "ENVFILE="
if exist "%~dp0.env" set "ENVFILE=%~dp0.env"
if not defined ENVFILE if exist "%~dp0..\..\AreneDocking\Pro\.env" set "ENVFILE=%~dp0..\..\AreneDocking\Pro\.env"
if not defined ENVFILE if exist "C:\Users\Admin\AreneDocking\Pro\.env" set "ENVFILE=C:\Users\Admin\AreneDocking\Pro\.env"
if not defined ENVFILE (
  echo Could not find AreneDocking\Pro\.env
  pause
  exit /b 1
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "$envFile = $env:ENVFILE; " ^
  "$line = Get-Content -LiteralPath $envFile | Where-Object { $_ -match '^DOCKING_PRO_API_KEY=' } | Select-Object -Last 1; " ^
  "if (-not $line) { Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.MessageBox]::Show('DOCKING_PRO_API_KEY is missing.','Arene Docking') | Out-Null; exit 1 }; " ^
  "$key = $line.Substring('DOCKING_PRO_API_KEY='.Length).Trim().Trim([char]34).Trim([char]39); " ^
  "if ($key.Contains('#')) { $key = $key.Split('#')[0].Trim() }; " ^
  "if (-not $key) { Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.MessageBox]::Show('DOCKING_PRO_API_KEY is empty.','Arene Docking') | Out-Null; exit 1 }; " ^
  "Set-Clipboard -Value $key; " ^
  "Add-Type -AssemblyName System.Windows.Forms; " ^
  "[System.Windows.Forms.MessageBox]::Show('Correct Pro API key copied.`r`n`r`nIn Arene: click the API key box, Ctrl+V, keep Remember this device, then Log in with API key.','Arene Docking') | Out-Null"
exit /b %ERRORLEVEL%
