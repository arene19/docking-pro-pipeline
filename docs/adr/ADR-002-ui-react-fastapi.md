# ADR-002: UI migration — Streamlit → React via FastAPI

**Status:** Accepted  
**Date:** 2026-07-12  
**Deciders:** Product (Arene Docking)  
**Context:** Streamlit UX (white flash, tab clunk, slow full-script reruns) is blocking
comfortable lab use. Desktop already embeds a WebView; Pro already ships FastAPI.

---

## Decision

Replace the Streamlit UI with a **Vite + React (TypeScript)** SPA backed by an
**expanded FastAPI** surface. Keep the scientific pipeline (`orchestrator`, Vina,
GNINA, chemistry) unchanged. Tauri continues to wrap the UI URL.

**Feature flag:** `DOCKING_PRO_UI=streamlit|react` (default **`react`** after cutover).
Compose / desktop resolve the WebView URL from this flag:

| Value | UI URL | Notes |
|-------|--------|-------|
| `react` (default) | `http://127.0.0.1:8000/app` (API-served SPA) or Vite `:5173` in dev | Current ship path |
| `streamlit` | `http://127.0.0.1:8501` | Optional rollback (`compose --profile streamlit`) |

Do **not** adopt NiceGUI, Reflex, Gradio, or Panel.

---

## Consequences

- **Positive:** Native SPA navigation (no full-page white tint), faster perceived UI,
  clearer separation of API vs presentation, reusable by LIMS/automation.
- **Negative:** Multi-week UI rewrite; must expand API beyond job-only endpoints.
- **Migration:** Dual-run verified; default flag flipped to React. Streamlit remains
  optional for rollback (not deleted).

## Related

- ADR-001 desktop SSO (WebView still points at UI URL; auth handoff via `/desktop/*`).
- Browser SSO for React: `GET /oauth/login` + `GET /oauth/callback` on the API (:8000),
  then `/app/?desktop_auth_code=` → `/ui/desktop-exchange`.
- Plan: Streamlit tab fix + FastAPI/React migration (2026-07-12).
