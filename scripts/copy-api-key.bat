@echo off
REM Copy the API key the RUNNING Arene API process is using.
REM Order: (1) the local API's loopback-only client-config, (2) the Docker
REM container publishing the API port, (3) only when no API is running, the
REM pack .env. Do not walk parent folders — a Desktop shortcut would otherwise
REM pick up C:\Users\Admin\.env.
setlocal EnableExtensions
set "ENVFILE="
if exist "%~dp0.env" set "ENVFILE=%~dp0.env"
if not defined ENVFILE if exist "%~dp0..\..\AreneDocking\Pro\.env" set "ENVFILE=%~dp0..\..\AreneDocking\Pro\.env"
if not defined ENVFILE if exist "%USERPROFILE%\AreneDocking\Pro\.env" set "ENVFILE=%USERPROFILE%\AreneDocking\Pro\.env"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "Add-Type -AssemblyName System.Windows.Forms; " ^
  "function Show-Msg([string]$t) { [System.Windows.Forms.MessageBox]::Show($t,'Arene Docking') | Out-Null }; " ^
  "$port = if ($env:DOCKING_PRO_HOST_API_PORT) { $env:DOCKING_PRO_HOST_API_PORT } else { '8000' }; " ^
  "$key = ''; $source = ''; $apiUp = $false; $sso = $false; " ^
  "try { $cfg = Invoke-RestMethod -Uri ('http://127.0.0.1:' + $port + '/ui/client-config') -TimeoutSec 4; $apiUp = $true; $sso = [bool]$cfg.sso_enabled; if ($cfg.local_api_key) { $key = [string]$cfg.local_api_key; $source = 'the running API on port ' + $port } } catch { }; " ^
  "if (-not $key -and $apiUp -and -not $sso -and (Get-Command docker -ErrorAction SilentlyContinue)) { " ^
  "  $name = docker ps --filter ('publish=' + $port) --format '{{.Names}}' 2>$null | Select-Object -First 1; " ^
  "  if ($name) { $k = docker exec $name printenv DOCKING_PRO_API_KEY 2>$null; if ($k) { $key = ([string]$k).Trim(); $source = 'container ' + $name } } }; " ^
  "if ($sso) { Show-Msg('Enterprise SSO is on: the shared DOCKING_PRO_API_KEY is refused. Use Log in with SSO, or a per-user API key from Admin > User Management.'); exit 1 }; " ^
  "if (-not $key -and $apiUp) { Show-Msg('The Arene API is running on port ' + $port + ' but its API key could not be read (it is only shown to this machine). Nothing was copied.'); exit 1 }; " ^
  "if (-not $key) { " ^
  "  $envFile = $env:ENVFILE; if (-not $envFile) { Show-Msg('The Arene API is not running and AreneDocking\Pro\.env was not found.'); exit 1 }; " ^
  "  $line = Get-Content -LiteralPath $envFile | Where-Object { $_ -match '^DOCKING_PRO_API_KEY=' } | Select-Object -Last 1; " ^
  "  if ($line) { $key = $line.Substring('DOCKING_PRO_API_KEY='.Length).Trim().Trim([char]34).Trim([char]39); if ($key.Contains('#')) { $key = $key.Split('#')[0].Trim() } }; " ^
  "  $source = $envFile + ' (the API is not running; start Arene before logging in)' }; " ^
  "if (-not $key) { Show-Msg('DOCKING_PRO_API_KEY is missing or empty.'); exit 1 }; " ^
  "Set-Clipboard -Value $key; " ^
  "$nl = [Environment]::NewLine; " ^
  "Show-Msg('API key copied from ' + $source + '.' + $nl + $nl + 'In Arene: click the API key box, Ctrl+V, then Log in with API key.')"
exit /b %ERRORLEVEL%
