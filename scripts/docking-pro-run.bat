@echo off
REM Run Arene Docking pipeline CLI inside Docker (no host Python required).
cd /d "%~dp0\.."

if not defined COMPOSE_FILE (
  for /f "delims=" %%F in ('python scripts\resolve-compose-file.py --root . 2^>nul') do set COMPOSE_FILE=%%F
)
if not defined COMPOSE_FILE set COMPOSE_FILE=docker-compose.yml

docker compose -f %COMPOSE_FILE% run --rm docking-pro python -m docking_pro.pipeline.orchestrator %*
exit /b %ERRORLEVEL%
