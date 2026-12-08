# Pro beta invite — copy-paste email

**Audience:** 2–3 friendly labs (Windows/Linux desktop first; Mac = browser only).  
**Ship unit:** zip of `docking-pro-pro-v1.0.2/` only (CPU image ~2G; prefer CPU unless NVIDIA toolkit confirmed).  
**Vendor path:** [`BETA_PRO_SMOKE.md`](BETA_PRO_SMOKE.md) → [`../release/README.md`](../release/README.md) Pro ship checklist → send this email + pack.

Replace `[Lab name]`, `[Contact first name]`, and the transfer link before sending. Do **not** paste license keys or `.env` contents into email.

---

## Subject

Arene Docking Pro v1.0.2 — private beta invite

## Body

Hi [Contact first name],

Thanks for agreeing to try **Arene Docking Pro v1.0.2** with us. You’re in a small private beta (a few friendly labs). We’re validating the Pro docking path end-to-end: licensed Pro features (GNINA where you have the GPU edition), the desktop app on Windows/Linux, and a smooth first install.

### What we ship

- One zip: folder **`docking-pro-pro-v1.0.2/`** only (not a full repo).
- Pre-built Docker image tar (~2G CPU). Load once with Docker.
- License key is **already in the pack `.env`** — you do not mint keys and should not overwrite `.env` on upgrade.
- Default UI is the React app at **http://127.0.0.1:8000/app** (desktop window or browser).

### Prerequisites

- **Windows / Mac:** [Docker Desktop](https://www.docker.com/products/docker-desktop/) installed and **Running**.
- **Linux:** Docker Engine (or Docker Desktop) running.
- ~10–15 minutes for first `docker load` on a typical lab network/disk.
- Prefer the **CPU** pack for this beta. Use GPU only if we confirmed NVIDIA Container Toolkit with you.

### First 15 minutes

1. Unzip so you see `docking-pro-pro-v1.0.2/` with `START_HERE.md` at the top.
2. Open Docker and wait until it is running.
3. In a terminal (or PowerShell) from that folder:
   ```bash
   docker load -i docking-pro-image.tar
   ```
4. Start the app:

| OS | Do this |
|----|---------|
| **Windows** | Extract to `C:\AreneDocking`, then double-click `open.bat` |
| **Linux** | `./start-desktop.sh` |
| **Mac** | `./start.sh`, then open **http://127.0.0.1:8000/app** in your browser (no Mac desktop `.dmg` yet — do not rely on `start-desktop.sh` on Mac) |

5. Confirm the sidebar shows a **Pro** badge.
6. Optional chemist path: **Stations** → guided **first docking** (see `docs/FIRST_PAID_HOUR.md` in the pack) or a short dry-run / tiny dock.
7. In the sidebar, try **Download diagnostics** once so you know where it is if anything fails.

Full detail: pack `START_HERE.md` and `CUSTOMER_INSTALL.md`.

### Success looks like

- App opens (desktop window on Win/Linux, or browser at `:8000/app`).
- **Pro** badge visible.
- One dry-run or short dock completes, **or** guided first-run reaches download/export.
- **Download diagnostics** produces a file you could attach to email.

### Known caveats

- **Mac = browser only** for this release (`./start.sh` → `:8000/app`).
- First **`docker load`** of the ~2G CPU tar can take several minutes — that is normal.
- Default ports: React/API on **8000**. Streamlit `:8501` is optional rollback only — ignore unless we ask you to use it.
- On upgrade later: drag the new pack folder onto `update-from-pack.bat` in your install (Linux: `./update-from-pack.sh <new pack>`); it keeps your **existing** `.env` and sets `DOCKING_PRO_IMAGE` for you. **Do not** copy a new pack’s `.env` over yours (that replaces `DOCKING_PRO_LICENSE_KEY` / `DOCKING_PRO_API_KEY`).
- Pack `.env` is sensitive — keep the zip on a private share/USB; don’t forward freely.

### How to get help

1. Sidebar → **Download diagnostics**.
2. Email **arene.docking.support@gmail.com** with the diagnostics file + OS (Windows / Linux / Mac) and whether you used desktop or browser.
3. Beta SLA: best-effort reply within **1 business day** (Europe/Berlin weekday hours). Details: pack `docs/BETA_SUPPORT.md`.

### Feedback we want (reply in a short note is perfect)

1. Did install + first open take under ~30 minutes? Where did you stall?
2. Was the **Pro** badge and first-run / Stations path obvious?
3. Desktop (Win/Linux) vs browser — which did you use, and any friction?
4. One docking/dry-run result — anything confusing in scores, export, or diagnostics?
5. Would you hand this zip to a colleague as-is? If not, what’s missing?

Transfer link / handoff: **[secure link or USB note]**

Thanks again — we’re excited to learn from your lab.

— Arene Docking beta  
arene.docking.support@gmail.com

---

## Vendor send notes (not for the customer)

1. `bash scripts/assert-customer-pack.sh release/docking-pro-pro-v1.0.2` → PASS.
2. Optional but strongly recommended: run [`BETA_PRO_SMOKE.md`](BETA_PRO_SMOKE.md) (<30 min) on the same OS family you’ll send.
3. Zip **only** `docking-pro-pro-v1.0.2/` — treat `.env` as sensitive.
4. Paste this email with light personalization; attach or link the zip securely.
5. Calendar a follow-up (~3–5 business days) for feedback items above.
6. Academic cohort invite kit comes **later** — do not reuse this email for Academic without a separate Academic pack path.
