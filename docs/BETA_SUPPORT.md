# Arene Docking — Beta Support

Post-beta rollout and support playbook for the first customer cohort.

**Customers:** start with pack-root `START_HERE.md`, or `CUSTOMER_INSTALL.md` if your pack has no `START_HERE.md`, then use **Download diagnostics** below.  
**Vendors (repo):** Pro invite email [`BETA_PRO_INVITE.md`](BETA_PRO_INVITE.md) · pre-send smoke [`BETA_PRO_SMOKE.md`](BETA_PRO_SMOKE.md) · ship checklist `release/docking-pro-pro-v1.0.2/SHIP_CHECKLIST.md`.

## Rollout order

1. **Pro** — ship to **2–3 friendly labs** first (guided first-hour + desktop on Windows/Linux). Best signal on GNINA (GPU edition only: the **CPU** pack carries no GNINA and docks with Vina), license keys, and REST API. Prefer the **CPU** pack unless the lab has NVIDIA Container Toolkit and you rebuilt the GPU image with React SPA assets.
2. **Academic** — ship to **2 students** after Pro install friction is stable. Prefer the CPU-only Academic pack (~2G), not a GPU bundle. Point them at **Stations → Academic quick start**. (Academic invite kit comes later.)
3. **Enterprise** — quote-only until Pro beta is validated and SSO is enabled for shared labs (`DOCKING_PRO_SSO_ENABLED=1`). Packs already assemble `DOCKING_PRO_AUDIT_HMAC_KEY` into `.env` via `update-customer.sh`. Do not claim full 21 CFR Part 11 WORM — audit rows are HMAC tamper-evident only. Shared-lab IT path: [`ENTERPRISE_SHARED_LAB_CHECKLIST.md`](ENTERPRISE_SHARED_LAB_CHECKLIST.md) (Enterprise pack / vendor docs).

## Customer-facing help (send with every beta pack)

**What to try first**

1. Confirm Docker Desktop is running.
2. From the pack folder:
   - **Windows:** double-click `open.bat`; attach `launch.log` if it fails.
   - **Linux:** `./start-desktop.sh`. GPU is vendor-confirmed only: `./start-desktop.sh --gpu`.
   - **Mac:** `./start.sh` then open http://127.0.0.1:8000/app (no native `.dmg` yet — do not use `start-desktop.sh` on Mac).
3. Browser fallback (all OS): `./start.sh` then open http://127.0.0.1:8000/app
4. In the app sidebar: **Download diagnostics** and attach that file when emailing support.

**Known issues (beta)**

| Symptom | Likely cause | What to send |
|---|---|---|
| Desktop says Docker not running | Docker Desktop / WSL integration off | Screenshot + OS version |
| `docker load` / “No such image” | Image tar not loaded | Output of `docker images \| grep docking-pro` |
| Port 8000 in use | Another stack still up | `docker compose -f docker-compose.customer.yml ps` |
| Academic wants a short path before dense Setup | Prefer the Academic quick start at `/first-run` | Open Stations → Academic quick start / First-run, then Export CSV |
| License / tier wrong | Need vendor-signed `DOCKING_PRO_LICENSE_KEY` only (no customer signing secret); image must embed Ed25519 verify | Redacted `.env` (keys masked) + image tag |

**Support contact:** [arene.docking.support@gmail.com](mailto:arene.docking.support@gmail.com)  
**Hours:** weekday business hours (Europe/Berlin)  
**SLA (beta):** best-effort reply within 1 business day.

## Vendor triage template

When a customer reports an issue, ask for:

1. Diagnostics download from the app sidebar (preferred), **or**
2. Container logs:

```bash
# React / default path (API serves /app)
docker compose -f docker-compose.customer.yml logs docking-pro-api --tail 100

# Optional Streamlit rollback only
docker compose -f docker-compose.customer.yml --profile streamlit logs docking-pro --tail 100
```

Also collect: tier (`DOCKING_PRO_TIER`), image tag (`DOCKING_PRO_IMAGE`), OS (Windows/WSL/Mac/Linux), and whether they use desktop or browser.

Pack `.env` should be mode **600** (not world-readable). `update-customer.sh` chmods 600 on assemble; `scripts/assert-customer-pack.sh` fails if other-read is set.

> Vendor license minting lives in [VENDOR_LICENSE_KEYS.md](VENDOR_LICENSE_KEYS.md) — do not ship that doc in customer packs.
