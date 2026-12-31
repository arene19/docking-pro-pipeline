# Start here — Arene Docking Pro

**You do not need Python, RDKit, Vina, or other science software.** The
scientific software is bundled in Docker. This pack uses the **CPU image by
default**.

## Windows — two steps

1. Install Docker Desktop, open it, and wait until it says **Running**. Then
   extract the whole pack to a normal local folder such as
   **`C:\AreneDocking`**. Do not run it from a ZIP file, OneDrive-only folder,
   network share, or `\\wsl.localhost\...`.
2. Double-click **`open.bat`**.

`open.bat` checks that Docker Desktop is installed and running, loads the
bundled CPU image on first use, starts the customer services, waits for the
health check, and opens Arene Docking. It also creates one **Arene Docking**
Desktop shortcut when Windows permits it.

If launch fails, read **`launch.log`** in the pack folder. Keep at least **5 GB free**
on `C:` — Docker stores its disk image there, and a full drive can make Arene fail
with overlayfs read-only / `exec format error`. The launcher never stops an
unrelated container or program using port 8000; close the named container/process
yourself and double-click `open.bat` again.

## After opening

1. Confirm the sidebar shows a **Pro** badge.
2. Click **New docking** and follow the guided Protein → Binding area →
   Compounds → Review → Results workflow. On Pro, Review uses **GNINA + PLIP**
   in the GPU edition, or **Vina + PLIP** in the standard edition, so ranking
   plots and contact figures generate automatically when docking finishes. Academic stays on a fast Vina + CSV path.
3. On an issue, use sidebar **Download diagnostics** and email
   **arene.docking.support@gmail.com** (see **Support** in pack-root `CUSTOMER_INSTALL.md`).

## Your proteins, ligands, and results stay on this PC

They are saved under **`workspaces/`**, **`runs/`**, and **`results/`** in this
folder. Closing the app, restarting Docker, or applying a later patch does
**not** delete them.

- Do not delete the install folder, empty Recycle Bin copies of it, or click
  **Delete station** unless you intend to throw the project away.
- Optional extra copy: double-click **`backup-projects`**. It writes a zip
  under **`backups/`** and never removes the originals.

## Later bugfixes (not a reinstall)

There is no automatic Steam-style updater yet. You can still patch the
professor PC without sitting in front of it the whole time:

1. You build a new pack (or image tar) on your machine.
2. Send only that folder over the network (USB, shared drive, or remote
   desktop file copy).
3. On the professor PC, drag the new folder onto **`update-from-pack.bat`**.

That loads the new program image, switches `.env` to it (keeping the license
and API key), and keeps proteins, ligands, and results. Then double-click
**`open.bat`**. It is a patch, not a wipe. True one-click online updates would need
a private Docker registry plus a later small updater — not required for this
handoff.

## Linux and Mac

- Linux desktop: `./start-desktop.sh`
- Mac: `./start.sh`, then open **http://127.0.0.1:8000/app** (browser only;
  no Mac `.dmg` in this release)

## GPU is optional

The professor-facing Windows path remains CPU-first. Only use the GPU image
when your vendor has confirmed a compatible NVIDIA driver and Container
Toolkit. Linux operators can follow the GPU section in `CUSTOMER_INSTALL.md`.

## Preserve `.env`

The Pro license and API key are already in `.env`. On an upgrade, keep your
existing `.env`: `update-from-pack.bat` and `open.bat` update its
`DOCKING_PRO_IMAGE` line for you. Never copy a
new pack's `.env` over the working one: that replaces
`DOCKING_PRO_LICENSE_KEY` and `DOCKING_PRO_API_KEY`.

## More detail

- Full install: `CUSTOMER_INSTALL.md`
- Upgrades / rollback: `RELEASE_NOTES.txt` and `docs/UPDATES.md`
- Support: **Support** in pack-root `CUSTOMER_INSTALL.md`
