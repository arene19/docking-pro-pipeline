# Arene Docking React UI

Vite + React (TypeScript) front-end that talks to the FastAPI workspace/job APIs.
See [ADR-002](../docs/adr/ADR-002-ui-react-fastapi.md).

## Dev

```bash
# Terminal 1 — API (Pro or DOCKING_PRO_UI=react)
DOCKING_PRO_UI=react DOCKING_PRO_TIER=pro ./start.sh   # or: python -m docking_pro.api.server

# Terminal 2 — Vite
cd web && npm ci && npm run dev
# open http://127.0.0.1:5173/app/
```

## Production build

```bash
cd web && npm ci && npm run build
# Serves from FastAPI at http://127.0.0.1:8000/app/ when web/dist exists
```

Set in `.env`:

```bash
DOCKING_PRO_UI=react
DOCKING_PRO_REACT_URL=http://127.0.0.1:8000/app
```

Default is `DOCKING_PRO_UI=react` for client ship.
