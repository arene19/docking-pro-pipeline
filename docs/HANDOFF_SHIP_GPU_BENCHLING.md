# Handoff — Ship closeout: GPU tar + live Benchling demo + release hygiene

## Why this chat exists

Sellability audit (2026-07-13) concluded: **Pro CPU pilot is credible**, but two holes remain before calling the NVIDIA / Enterprise ELN story airtight:

1. **`docking-pro-gpu-image.tar` is missing** — customer GPU compose + docs + CI smoke exist; offline GPU customers still bounce without the tar.
2. **Live Benchling** — chemist Results push + Admin dry-run are implemented and unit-tested; **not yet proven on a real Benchling tenant** in this environment.

Also finish **shipping hygiene** so academic/pro/enterprise release folders match what sales/support will send.

---

Copy everything inside the fenced block below as the **entire first message** of a new Agent chat.

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root). VERSION is 1.0.1 unless bumped.

## Who I am / how to talk to me
I am the product owner. Prefer plain language. Ask before burning hours on huge Docker builds if something blocks (no NVIDIA, no Benchling credentials). Keep shipping diffs focused. Do not dump AUDIT_BACKLOG wholesale.

## Product context
Arene Docking = Academic / Pro / Enterprise from one codebase. Sell workflow (stations, first-run, medchem pack, offline Docker) to early biotech/CRO. Enterprise = air-gap + ELN/audit. Do not claim Schrödinger-class physics.

## Already done (do NOT rebuild as new features)
- CPU image + `docking-pro-image.tar` with: checklist fix, redock cancel clear, station transfer, Benchling Results push, first-run guide, medchem pack
- Windows `Arene Docking.exe` rebuilt into `bin/` + release folders
- Linux desktop binary / deb / AppImage in releases
- `docker-compose.customer.gpu.yml`, Linux `start.sh --gpu`, resolver GPU branch, CI `gpu-image-smoke` (Dockerfile.gpu build + --no_gpu import smoke). The professor-facing Windows `open.bat` path remains CPU-first.
- Docs: CUSTOMER_INSTALL.md GPU section, ELN_CONNECTORS.md (Admin dry-run + Results chemist push), FIRST_PAID_HOUR.md, MEDCHEM_PACK.md
- Benchling code paths: Admin dry-run, Results push, auto `maybe_push_eln_hits`

## This chat’s mission
Close shipping so we can hand customers a coherent v1.0.1 (or bumped) drop:

### A) GPU image tar (must ship for NVIDIA SKU)
1. Build GPU customer image: `./scripts/publish-image.sh --gpu`  
   - Expect `docking-pro-gpu:1.0.1` (or VERSION) and `docking-pro-gpu-image.tar` at repo root  
   - Uses `Dockerfile.gpu` / `DOCKING_PRO_BUILD_MODE=customer`  
   - This is large/slow — run with full permissions; report size + image id
2. Assemble releases with GPU: `./scripts/update-customer.sh 1.0.1 --all-tiers --with-gpu`  
   - Confirm each `release/docking-pro-{academic,pro,enterprise}-v1.0.1/` contains:
     - `docking-pro-image.tar` (CPU)
     - `docking-pro-gpu-image.tar` (GPU)
     - `docker-compose.customer.gpu.yml`
     - desktop bins (`docking-pro-desktop`, `Arene Docking.exe`, deb/AppImage as available)
3. Smoke (best-effort):
   - `docker load -i docking-pro-gpu-image.tar` (if not already tagged)
   - `docker run --rm docking-pro-gpu:1.0.1 python -c "…"` import smoke (Feature gates / eln_station_routes / medchem_pack / first_paid_hour markers)
   - If host has NVIDIA Container Toolkit: optional `./start.sh --gpu` health hit; if **no GPU**, document “tar shipped; live CUDA GNINA not exercised on this host” — do not fake success
4. Update RELEASE_NOTES / UPDATES only if GPU tar was previously called optional/missing — one clear line: GPU offline tar now included when `--with-gpu` is used

### B) Live Benchling demo (must prove or produce a runbook)
You likely **cannot** call a real Benchling tenant without my credentials. Do this:

1. Write a short **vendor/demo checklist** (prefer `docs/BENCHLING_LIVE_DEMO.md` or a section in ELN_CONNECTORS.md):
   - Env vars required (BASE_URL, API_KEY, PROJECT_ID, SCHEMA_ID; `DOCKING_PRO_ELN_ENABLED=benchling`)
   - Schema field names Arene posts (ligand_name, smiles, best_affinity, interactions_summary, run_id, …)
   - Step 1: Admin → ELN → readiness ping + optional dry-run sample (labeled ELN_DRYRUN_*)
   - Step 2: Complete or pick a **real** docking run → Results → Push to Benchling → preview → confirm → capture external_id / screenshot notes
   - Failure triage: 401/403 vs schema mismatch vs empty interactions
2. If I provide Benchling credentials / a test tenant in-chat: execute the demo end-to-end and record pass/fail with HTTP/external_id (never commit secrets; never print API keys)
3. If I do **not** provide credentials: stop after the runbook + a “blocked on tenant” note — still complete GPU shipping

### C) Shipping hygiene (do these)
1. **Release folder audit** for all three tiers — table of present/missing:
   - CPU tar, GPU tar, customer compose + gpu compose, start-desktop.*, bin exe/linux, docs (CUSTOMER_INSTALL, ELN, FIRST_PAID_HOUR, MEDCHEM_PACK)
2. **Cold-install smoke (CPU)** on one tier folder if time allows: load tar → start → `/health` → open Stations (or curl health). Fix only blockers.
3. **Windows**: confirm `bin/Arene Docking.exe` and release copies are the rebuilt one (mtime/size); rebuild Windows only if missing/stale relative to current desktop sources
4. **Mac DMG**: leave deferred; one sentence in RELEASE_NOTES if not already there
5. **Version drift**: do not bump VERSION unless I ask; keep 1.0.1 unless a breaking ship reason appears
6. **Secrets**: never commit `.env` with live Benchling keys or license secrets into git

### D) Explicitly out of scope
- New product features (medchem/first-run/Benchling code paths already shipped)
- Schrödinger comparisons, Academic pricing debates
- Full CASF / FEP science
- Dotmatics/CDD one-click UIs
- Re-litigating FIXED audit backlog items

## Acceptance checklist
- [ ] `docking-pro-gpu-image.tar` exists at repo root and in all three release folders
- [ ] `update-customer … --with-gpu` succeeded; compose GPU file present in releases
- [ ] GPU image import/smoke documented (live CUDA optional if no NVIDIA)
- [ ] Benchling live demo either **passed on real tenant** OR **runbook ready** + blocked note
- [ ] Release audit table delivered to me (what ships in each tier folder)
- [ ] CPU health smoke OK or blockers fixed
- [ ] No secrets committed

## First actions
1. Confirm VERSION, whether `docking-pro-gpu-image.tar` is absent, and disk space for a multi‑GB GPU build
2. Start GPU publish (`publish-image.sh --gpu`) then `update-customer.sh 1.0.1 --all-tiers --with-gpu`
3. In parallel draft Benchling live demo runbook; ask me for tenant credentials when ready to execute
4. End with: sellability update (CPU Pro / GPU SKU / Enterprise ELN) + anything still blocking a customer send

Begin with a 5-line plan, then build the GPU tar.
```

## How to use

1. Open a **new Agent chat**.
2. Paste the fenced block as the first message.
3. When they ask for Benchling credentials, paste a **test tenant** key (or say “runbook only”).
4. After they finish, relaunch desktop / `docker load` the GPU tar before demos.
