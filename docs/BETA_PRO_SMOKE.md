# Pro v1.0.2 — vendor pre-send smoke (<30 min)

**Purpose:** Kill install friction before inviting a friendly lab. This is the human gate for Pro CPU desktop (Windows/Linux). It is **not** the Enterprise SSO matrix in [`DESKTOP_TEST_MATRIX.md`](DESKTOP_TEST_MATRIX.md).

**Ship after:** this smoke (or an explicit skip with reason) → zip pack → [`BETA_PRO_INVITE.md`](BETA_PRO_INVITE.md).  
**Pack assert (always):** `bash scripts/assert-customer-pack.sh release/docking-pro-pro-v1.0.2`

**Prefer CPU.** Do not require GPU for beta invites unless the lab has NVIDIA Container Toolkit and you intentionally ship/load `docking-pro-gpu-image.tar`.

**Do not claim smoke PASS unless you ran the steps.** Record date, OS, tester, PASS/FAIL.

---

## Environment under test

| Field | Value |
|-------|-------|
| Date | |
| Tester | |
| Pack path | `release/docking-pro-pro-v1.0.2/` |
| Image | CPU `docking-pro-image.tar` → `docking-pro:1.0.2` |
| Platform row | ☐ Windows · ☐ Linux · ☐ Mac (browser optional) |

---

## Checklist

### A — Prep

- [ ] Docker is **Running** (Docker Desktop on Win/Mac, or Docker Engine on Linux).
- [ ] From the pack folder: `docker load -i docking-pro-image.tar` completes (first load may take several minutes; ~2G).
- [ ] `docker images | grep docking-pro` shows `docking-pro:1.0.2` (or equivalent tag from pack `VERSION` / `.env` `DOCKING_PRO_IMAGE`).

### B — Desktop path (Windows / Linux required for invite)

| Step | Windows | Linux | Pass? |
|------|---------|-------|-------|
| Start | Extract to `C:\AreneDocking`, then double-click `open.bat` | `./start-desktop.sh` | ☐ |
| UI | Native window loads React at `/app` | Same | ☐ |
| Pro badge | Sidebar shows **Pro** | Same | ☐ |
| First-run | Stations → guided first docking **or** follow [`FIRST_PAID_HOUR.md`](FIRST_PAID_HOUR.md) (align — do not invent a second path) | Same | ☐ |
| Tiny dock / dry-run | One short dock **or** Run-tab dry-run validation | Same | ☐ |
| Diagnostics | Sidebar **Download diagnostics** saves a file | Same | ☐ |
| Quit | Choose **Stop services** (preferred for smoke) or **Leave running**; confirm you are not left with a mystery broken stack (`docker compose ps` in pack folder) | Same | ☐ |

**Windows note:** Vendor machines without a Windows host cannot exercise `bin/Arene Docking.exe` — leave Win unchecked and require a human Win pass before broad invites if the lab is Windows-first.

**Linux/WSL note:** Headless CI without a display can still do section C (browser). Desktop binary needs a working display / WebKit deps.

### C — Browser fallback (all platforms; Mac primary path)

- [ ] From pack folder: `./start.sh` (Windows: double-click `open.bat`).
- [ ] Open **http://127.0.0.1:8000/app** (not `:8501`).
- [ ] React UI loads; **Pro** badge visible.
- [ ] `curl -sf http://127.0.0.1:8000/health` → `{"status":"ok"}` (or equivalent ok payload).
- [ ] Stop cleanly (`Ctrl+C` in the launcher terminal, or `docker compose -f docker-compose.customer.yml down` from the pack folder).

### D — Mac browser (optional for Pro cohort)

- [ ] `./start.sh` → http://127.0.0.1:8000/app
- [ ] Do **not** treat native desktop / `.dmg` as available.
- [ ] If `./start-desktop.sh` is run, it should fall back to browser messaging (no silent broken `.exe` path).

### E — Support path sanity

- [ ] Pack has `START_HERE.md` at the top of the folder.
- [ ] `docs/BETA_SUPPORT.md` lists arene.docking.support@gmail.com and diagnostics guidance.
- [ ] You did **not** print or email raw `DOCKING_PRO_LICENSE_KEY` / `.env` secrets (refer by key name only).

---

## Result

| Platform | Result | Evidence (one line) |
|----------|--------|---------------------|
| Windows desktop | ☐ PASS · ☐ FAIL · ☑ NOT RUN | Cannot exercise `Arene Docking.exe` from Linux/WSL vendor host — human-required before Windows-first invites. |
| Linux desktop | ☐ PASS · ☐ FAIL · ☑ NOT RUN (GUI click-through) | Binary present (`bin/docking-pro-desktop`); full Pro-badge / diagnostics click-through not completed in this session. |
| Browser fallback (`:8000/app`) | ☑ PASS · ☐ FAIL · ☐ NOT RUN | 2026-08-03 WSL: `docker compose -f docker-compose.customer.yml up -d` → `/health` `{"status":"ok"}`, `GET /app` 200 (Arene Docking title + assets), `/ui/client-config` `tier=pro` `ui=react` `version=1.0.2`; compose down clean. Fixed pre-smoke root-owned `workspaces/` PermissionError via launcher `mkdir` + chown/recreate. |
| Mac browser | ☐ PASS · ☐ FAIL · ☑ SKIP | Not exercised on this host. |

**Blockers before invite:** Windows desktop human smoke still required if the lab is Windows-first (`docs/DESKTOP_TEST_MATRIX.md` human gate remains unchecked for Win click-through).

**Verdict for this pack build:** ☐ Ready to zip & send · ☑ Ready after Win human smoke · ☐ Not ready

### Session notes (2026-08-03, Linux/WSL vendor)

- `bash scripts/assert-customer-pack.sh release/docking-pro-pro-v1.0.2` → **PASS**
- Friction fix landed: `open.bat` / `start-desktop.sh` now create `workspaces`/`runs`/`results` before compose (avoids root-owned bind mounts → API `PermissionError` on `.api_jobs.json.lock`)
- Do **not** claim Win desktop or full Linux GUI smoke PASS from this environment alone

---

## Alignment pointers (do not fork)

- Chemist first hour: [`FIRST_PAID_HOUR.md`](FIRST_PAID_HOUR.md)
- Customer install detail: pack `CUSTOMER_INSTALL.md` / repo `CUSTOMER_INSTALL.md`
- Invite email: [`BETA_PRO_INVITE.md`](BETA_PRO_INVITE.md)
- Vendor zip steps: [`../release/docking-pro-pro-v1.0.2/SHIP_CHECKLIST.md`](../release/docking-pro-pro-v1.0.2/SHIP_CHECKLIST.md) and [`../release/README.md`](../release/README.md)
