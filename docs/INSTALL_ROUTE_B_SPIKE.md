# Spike log: option B (bundled WSL distro)

Started 2026-12-24 on the developer machine (Windows 11 Pro 10.0.26200). Plan:
[INSTALL_ROUTE_B_PLAN.md](INSTALL_ROUTE_B_PLAN.md), step 1. This machine already has
WSL and Docker, so it cannot answer the clean-PC or locked-down-PC questions.

## Isolation (safe to stop at any point)

- Test distro `AreneDocking-spike`, disk and data under `C:\Users\Admin\AreneSpike\`.
- API on port **8010**, so it never collides with a Docker stack on 8000.
- No change to Docker containers, images, the repo's code, or git.

**Cleanup** (removes only the spike):

```powershell
wsl --terminate AreneDocking-spike
wsl --unregister AreneDocking-spike
Remove-Item -Recurse -Force C:\Users\Admin\AreneSpike
```

## Results

| # | Question | Result |
|---|---|---|
| 1 | Export the image and import it as a distro | **Pass.** `docker export` of `docking-pro:1.0.4` (built today) gives a 3.35 GB tar; `wsl --import` took **15 s**. |
| 2 | Does `wsl --import` take a compressed rootfs? | **Pass on WSL 2.6.3.** `gzip -1` shrinks it to **1.34 GB** (29 s); importing the `.tar.gz` directly took 18 s and the distro ran (`/app/VERSION` = 1.0.4). Not checked on older WSL versions labs may run. |
| 3 | API runs with no Docker, default user `arene` (uid 1000) | **Pass.** `/health` and `/app` both 200; healthy within a second of the first probe. |
| 4 | Windows reaches a listener bound to **127.0.0.1** inside WSL | **Pass in NAT mode** (this machine: `networkingMode=NAT`, `localhostForwarding=true`). Mirrored mode and VPN clients not tested. |
| 5 | Science tools present and on the same `PATH` as Docker | **Pass.** `vina` `/usr/bin`, `obabel` `/opt/venv/bin`, `fpocket` `/usr/local/bin`, `prank` `/opt/p2rank`, `prepare_receptor` `/usr/local/bin`. With `appendWindowsPath=false`, **no** `/mnt/c` entries reach `PATH`. |
| 6 | Same scores as Docker | **Pass (one case).** Vina, `receptor_A_only.pdbqt` + aspirin, seed 42, exhaustiveness 8, 4 CPUs: output poses **byte-identical** between Docker and WSL (best −6.048). The full validation benchmark has not been run. |
| 7 | SQLite on the Windows drive (`/mnt/c`), the app uses **WAL** (`db/workspace_db.py:41`) | **Pass.** 4 processes × 200 committed inserts, WAL and DELETE modes: 800/800 rows, `integrity_check` ok. Slower than ext4 (WAL 3.1 s vs 2.2 s; DELETE 10.7 s vs 3.9 s), fine at this app's write rate. Only Linux-side writers were tested, which is the design. |
| 8 | **Stop services**: end the launcher | **Pass.** Killing the `wsl.exe` that runs `serve` stopped the API at once and the distro went to *Stopped* by itself. |
| 9 | **Leave running**: API outlives its launcher | **Pass on this machine.** Started with `setsid -f`, the launcher exited, and `/health` still answered at 10, 30, 60, 120 and 240 s. Caveat: `docker-desktop` and `Ubuntu` distros were also running here, which keeps the WSL VM up; confirm on a PC where ours is the only distro. |
| 10 | Memory cap without compose or systemd | **Pass.** cgroup v2 is mounted with the `memory` controller; as root, a cgroup with `memory.max` = 256 MB OOM-killed a 600 MB allocation (exit 137, `oom_kill 1`). |

## Findings that change the plan

1. **`docker export` drops the image's `ENV`.** `PATH`, `BABEL_LIBDIR`, `BABEL_DATADIR`,
   `P2RANK_HOME`, `GNINA_GPU`, `PYTHONDONTWRITEBYTECODE`, `PYTHONUNBUFFERED` and
   `DOCKING_PRO_ROOT` are not in the rootfs. Without them Open Babel cannot find its
   plugins and P2Rank fails. CI must write them from `docker image inspect` into
   `/etc/arene/env`, which `serve` sources, plus a test that the two lists match.
2. **`serve` has to start as root**, create the cgroup and set `memory.max`, then drop to
   `arene` (`setpriv`/`runuser`). The desktop launches it with `wsl.exe -u root`.
3. **Detach for Leave running** with `setsid -f`; the plain child is what Stop services
   ends.
4. **`.env` written or edited on Windows may have CRLF endings**; `serve` strips `\r`
   before loading it (the spike's `serve` does).
5. **Ship the rootfs gzipped** (1.34 GB instead of 3.35 GB), if the minimum supported WSL
   version accepts it; otherwise the installer unpacks first.

## Still open (needs other machines or a longer run)

- A clean Windows 11 PC where our distro is the only one (lifetime, first-run WSL install).
- A locked-down corporate image: WSL policy, AppLocker on `wsl.exe`, antivirus on
  `ext4.vhdx`.
- Mirrored networking and a VPN client.
- The full validation benchmark (`scripts/run_validation_benchmark.py`), Docker vs WSL.
- GPU edition: GNINA on the WSL NVIDIA driver (this machine's GPU was not tested).

## Spike files

`C:\Users\Admin\AreneSpike\` holds `rootfs.tar` and `rootfs.tar.gz` (about 4.7 GB together),
`setup.sh` (distro set-up), `serve.log`, the test scripts and `parity\` (the docking
inputs and both outputs). The distro is stopped. The cleanup block at the top removes
all of it.
