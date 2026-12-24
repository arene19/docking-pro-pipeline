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

## Second session, same machine, 2026-12-24 (afternoon)

### 11. Full validation benchmark, Docker vs the WSL distro — **pass, identical**

The question the plan calls the go/no-go for science parity. 20-complex redocking set
(`casf2013_core_subset20`, `scripts/run_validation_benchmark.py`), Vina, **`--n-cpu 1
--seed 42 --fresh`** — single-threaded because AutoDock Vina is only bit-reproducible for
a given seed when it is not multi-threaded, so anything else would compare noise. Both
sides ran the **image's own `/app/src`** (the repo's script mounted at `/app/scripts`,
which puts `/app` on `sys.path`), both wrote their workspace on the **Windows drive**,
and the Docker side used `docking-pro:1.0.4` — the image the spike rootfs was exported
from.

| | Docker | WSL distro |
|---|---|---|
| Evaluated | 19/20 | 19/20 |
| Pass (< 2 Å) | 17 | 17 |
| Success rate | 89.5% | 89.5% |
| Median / mean / worst RMSD | 1.07 / 1.10 / 3.91 | 1.07 / 1.10 / 3.91 |
| Wall clock | **714 s** | **834 s** |

**All 20 complexes agree to the third decimal of RMSD, including the two that do not
pass** (1H23 3.910 Å fail, 1SLN 2.019 Å marginal) and the one with no drug-like
co-crystal ligand (1A30). The recorded `settings` block is identical, and so is the
`environment` block — same Vina 1.2.7, Open Babel 3.2.1, RDKit 2025.09.6, Meeko 0.7.1,
Python 3.11.18, and the same kernel string, because Docker Desktop is itself a WSL 2
distro on this machine. That last point is worth keeping in mind: this test shows the
*rootfs* is faithful, not that WSL matches a non-WSL host.

**WSL is ~17% slower in wall clock.** Not from docking: the two sides ran their Vina
work at the same speed, and the gap is in preparation, which is file-heavy on `/mnt/c`
(finding 7 already measured SQLite at 1.4–2.7× slower there). Acceptable, and worth
re-measuring once the installer puts the data folder where it really goes.

Artifacts: `C:\Users\Admin\AreneSpike\bench\{docker,wsl}\benchmark\casf2013_core_subset20\`
and `bench\logs\`. `C:\Users\Admin\AreneSpike\compare_bench.py` prints the table above
and exits non-zero if any complex differs.

### 12. Antivirus on `ext4.vhdx` — **partial pass (Defender only)**

Everything above ran with **Microsoft Defender real-time protection on, tamper
protection on, and no exclusion for the distro's disk** (3.76 GB `ext4.vhdx` under
`C:\Users\Admin\AreneSpike\distro`). Import, start, the loopback API and a 700-second
benchmark all passed. So on stock Defender an AV exclusion is a **performance** ask, not
a functional one — which is what the IT page should say.

Not answered: a managed EDR product (Defender for Endpoint with ASR rules, CrowdStrike,
SentinelOne), which is the configuration that actually quarantines large opaque files.
That needs the corporate image.

### 13. GPU edition — **cannot be tested on this machine**

This machine's GPU is an **AMD Radeon 860M**, so there is no NVIDIA driver to test
against and no CUDA. Inside the spike distro `/dev/dxg` exists and `/usr/lib/wsl/lib`
holds only `libd3d12.so`, `libd3d12core.so` and `libdxcore.so` — **no `libcuda.so.1`**,
and no `nvidia-smi`. That is the expected picture on a non-NVIDIA host and it confirms
the mechanism the plan relies on: the Windows driver is what projects `libcuda` into
`/usr/lib/wsl/lib`, and on this machine there is none to project. The GNINA question
needs a machine with an NVIDIA GPU; `scripts/spike/spike-gpu.ps1` is written for it.

## Scripts for the machines this one cannot answer for

Three self-contained probes in `scripts/spike/`. Each runs as a normal user, prints a
`----8<---- … RESULTS ----8<----` block to paste back, and touches nothing but the
`AreneDocking-spike-*` distro it creates (each has a `-Cleanup` switch). None of them
edits `.wslconfig`.

| Script | For | What it answers |
|---|---|---|
| `spike-clean-pc.ps1` | A clean Windows 11 PC | Windows and WSL facts; **whether ours is the only distro**; `-EnableWsl` for the first-run `wsl --install --no-distribution`; import time; set-up and tool paths; health on 127.0.0.1; **Stop services** kills the API; and the open question — **Leave running** probed at 10/30/60/75/120/240/360/420 s, which crosses WSL's 60 s idle-VM timeout with no other distro holding the VM up |
| `spike-locked-down.ps1` | A managed corporate image | Read-only by default. Admin/domain/MDM, VBS and WDAC enforcement, WSL version and state, **WSL policy keys**, AppLocker effective policy and its verdict on `wsl.exe`, Smart App Control, SRP, the AV product and whether the vhdx is excluded, user/WinHTTP/PAC proxy and reachability of two hosts, VPN adapters, and whether `%LOCALAPPDATA%` is writable. `-TryImport <rootfs>` adds the one writing step |
| `spike-gpu.ps1` | A PC with an NVIDIA GPU | `nvidia-smi` on Windows; `/dev/dxg` and `libcuda.so.1` inside WSL; then with `-Rootfs`, `gnina --version`, its CUDA linkage, and a one-ligand dock **both `--device 0` and `--cpu`** so the two can be compared |

Both read-only probes were dry-run on this machine (they correctly report that three
distros exist here, so the clean-PC lifetime answer cannot come from this box), and all
three parse clean.

## Still open

- **A clean Windows 11 PC where our distro is the only one.** Run
  `scripts/spike/spike-clean-pc.ps1 -Rootfs <rootfs.tar.gz>`. The one that matters is
  **Leave running**: result 9 passed here only because `docker-desktop` and `Ubuntu`
  were also running and kept the WSL VM alive.
- **A locked-down corporate image.** Run `scripts/spike/spike-locked-down.ps1`.
  The plan's step 1 cannot close without this one.
- **Mirrored networking and a VPN client.** Testable on this machine, but it needs
  `networkingMode=mirrored` in `C:\Users\Admin\.wslconfig`, which applies to **every**
  distro here including `docker-desktop`. **Waiting on the owner's go-ahead**; the file
  is to be restored afterwards. Today's value: `memory=12GB processors=8 swap=8GB
  localhostForwarding=true dnsTunneling=true autoProxy=true networkingMode=NAT`, plus
  `[experimental] autoMemoryReclaim=gradual`.
- **A managed EDR product scanning `ext4.vhdx`** (see 12). Comes with the corporate
  image.
- **GPU: GNINA on the WSL NVIDIA driver** (see 13). Needs an NVIDIA machine;
  `scripts/spike/spike-gpu.ps1` is ready.
- **`wsl --import` of a `.tar.gz` on older WSL** than 2.6.3 (result 2), which decides
  whether the installer has to unpack first.

## Spike files

`C:\Users\Admin\AreneSpike\` holds `rootfs.tar` and `rootfs.tar.gz` (about 4.7 GB together),
`setup.sh` (distro set-up), `serve.log`, the test scripts and `parity\` (the docking
inputs and both outputs). The distro is stopped. The cleanup block at the top removes
all of it.

## Where this is, for the next session

Written 2026-12-24, end of the second session.

**Done and on branches (nothing merged — every merge needs the owner's say-so per PR):**

- `claude/docs-install-route-b` — these two documents committed for the first time, the
  plan re-read against the shipping goals (six changes, listed at the top of the plan),
  `docs/SHIPPING_RUNBOOK.md`, and `scripts/spike/` (the three probes above).
- `claude/error-catalogue-step13` — **plan step 13, first half.** The catalogue as a data
  file (`src/docking_pro/errors/catalogue.json`, 41 codes), the Python `errors` module
  (`AreneError`, refs, `log_error`), the two FastAPI handlers (coded errors, and `E9000`
  for anything unhandled), failed jobs carrying `error_code`/`error_ref`, the same JSON
  embedded in the desktop shell (`desktop/src-tauri/src/errors.rs`, `include_str!`), the
  web client understanding coded errors (`ApiError.coded`), the generated
  `docs/ERROR_CODES.md`, and tests. Verified: 145 new Python tests and 4 Rust tests pass,
  197 existing API tests pass in the container, `tsc --noEmit` clean, the desktop crate
  compiles.

**What step 13 still needs** (second half, a follow-up PR): the shared React error view
that shows `E2104 · ref 7KQ-4F2` with a Report button — deliberately left for step 14,
which is where the button and its form belong — and converting the existing
`HTTPException(..., detail=...)` call sites to codes. That second part changes the
response body on endpoints the UI already parses, so it wants its own reviewable PR
rather than being mixed in with the machinery.

**Next, in order:**

1. The owner's answer on `.wslconfig` (mirrored networking), then run that test here.
2. The owner's answer on decision 4 (where updates are hosted) — it blocks step 12.
3. Run the three probes on the machines they need. Step 1 cannot close without the
   corporate image.
4. Step 14 (Report a problem) and step 15 (report endpoint). Neither depends on WSL, and
   both help today's Docker customers.

**How to run things here:** the Python test suite does not run natively on Windows
(`tests/test_api_server.py` imports `fcntl` through `job_store`). Run it in the image,
with the worktree mounted — `tests/conftest.py` puts the mounted `src` ahead of the
image's own:

```powershell
docker run --rm -v <worktree>:/work -w /work -e MPLCONFIGDIR=/tmp/mpl `
  docking-pro:1.0.4 /opt/venv/bin/python -m pytest tests/<file> -q -p no:cacheprovider
```

The desktop crate builds against the repo's existing `target/` with
`CARGO_TARGET_DIR=<repo>/desktop/src-tauri/target` (22 s warm, instead of a full Tauri
build). The web app needs `web/node_modules`, which only the main checkout has; a
directory junction into the worktree is enough.
