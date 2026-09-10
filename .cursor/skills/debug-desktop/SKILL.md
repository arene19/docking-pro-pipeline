---
name: debug-desktop
description: Diagnoses Arene Docking desktop startup, stale UI, API health, Docker, port, and WSL loopback failures using runtime evidence. Use when the desktop app will not open or shows the wrong/unreachable UI.
disable-model-invocation: true
---

# Debug the desktop app

Diagnose before editing. Do not kill processes or rebuild images until ownership and failure mode are known.

1. Record the launcher used, tier, visible error, expected URL, and whether the failure is Windows, WSL, Linux, or Tauri.
2. Read `docs/LIVE_DESKTOP.md`, `docs/DEV_DESKTOP.md`, and recent `logs/dev-api.log`, `logs/docking_pro.log`, or `launch.log` when present. Redact secrets.
3. Check, in order:
   - expected launcher/process still running;
   - Docker daemon and compose service state;
   - `http://127.0.0.1:8000/health` and, for live development, `:8001/health`;
   - the owner of ports 8000/8001 without removing it;
   - WSL/Windows loopback forwarding;
   - `.vite-api-origin` and desktop server/API configuration;
   - whether the UI bundle is current.
4. Reproduce once and map evidence to one root cause. Do not repeat blind restart loops.
5. Prefer the narrowest existing recovery script: `scripts/ensure-live-ui.sh`, `scripts/ensure-windows-loopback.ps1`, or the relevant launcher.
6. Verify with focused desktop/loopback tests and the same user launch path that failed.

Report the root cause, supporting evidence, exact recovery, verification, and any environment-specific check that remains manual.
