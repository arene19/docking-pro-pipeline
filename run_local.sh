#!/usr/bin/env bash
# Run Arene Docking without Docker (developer convenience).
# Default: FastAPI + React at http://localhost:8000/app
# Legacy: DOCKING_PRO_UI=streamlit → Streamlit at http://localhost:8501
set -euo pipefail
cd "$(dirname "$0")"

export PYTHONPATH="${PWD}/src"
export DOCKING_PRO_ROOT="${PWD}"
export DOCKING_PRO_UI="${DOCKING_PRO_UI:-react}"

if [[ ! -w "${PWD}/logs" ]]; then
  echo "[Arene Docking] Fixing folder permissions (Docker may have created root-owned files)..."
  if command -v sudo &>/dev/null; then
    sudo chown -R "$(id -u):$(id -g)" logs workspaces 2>/dev/null || true
  fi
fi

if [[ ! -d "${PWD}/.venv" ]]; then
  echo "[Arene Docking] Creating .venv and installing package..."
  python3 -m venv .venv
  .venv/bin/pip install -q --upgrade pip
  .venv/bin/pip install -q -r requirements.txt
  .venv/bin/pip install -q -e .
fi

if [[ "${DOCKING_PRO_UI}" == "streamlit" ]]; then
  if [[ ! -x "${PWD}/.venv/bin/streamlit" ]]; then
    .venv/bin/pip install -q 'streamlit>=1.58,<1.60'
  fi
  echo "[Arene Docking] Local Streamlit mode (rollback)"
  echo ""
  echo "============================================================"
  echo "  Open:  http://localhost:8501"
  echo "============================================================"
  echo ""
  if grep -qi microsoft /proc/version 2>/dev/null && command -v cmd.exe &>/dev/null; then
    cmd.exe /c start "http://localhost:8501" >/dev/null 2>&1 || true
  fi
  exec "${PWD}/.venv/bin/streamlit" run src/docking_pro/ui/app.py --server.port=8501
fi

if [[ ! -f "${PWD}/web/dist/index.html" ]]; then
  echo "[Arene Docking] Building React SPA (web/dist missing)..."
  (cd web && npm install && npm run build)
fi

echo "[Arene Docking] Local API + React mode"
echo ""
echo "============================================================"
echo "  Open:  http://localhost:8000/app"
echo "  Health: http://localhost:8000/health"
echo "============================================================"
echo ""

if grep -qi microsoft /proc/version 2>/dev/null && command -v cmd.exe &>/dev/null; then
  cmd.exe /c start "http://localhost:8000/app" >/dev/null 2>&1 || true
fi

export DOCKING_PRO_API_BIND="${DOCKING_PRO_API_BIND:-127.0.0.1}"
export DOCKING_PRO_API_PORT="${DOCKING_PRO_API_PORT:-8000}"
exec "${PWD}/.venv/bin/python" -m docking_pro.api.server
