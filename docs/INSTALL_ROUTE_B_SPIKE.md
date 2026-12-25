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

### 14. Mirrored networking — **pass, with one new risk**

Run with the owner's go-ahead, since `C:\Users\Admin\.wslconfig` applies to every distro
on this machine. `networkingMode` was set to `mirrored`, `wsl --shutdown` run so it took
effect, the test done, and the file **restored from a backup and verified byte-identical**;
NAT is confirmed active again (the distro is back on 172.23.x while the host is on
10.185.181.231). No container was running at the time, and all nine images and the
`docking-pro-api` container are still there.

Mirrored mode really was active: inside the distro `hostname -I` returned
**10.185.181.231**, the host's own Wi-Fi address, instead of a 172.x NAT address.

Two listeners were started in the distro with `setsid -f`, one on `127.0.0.1:8010` and
one on `0.0.0.0:8011`, and probed from Windows:

| From Windows | Result |
|---|---|
| `http://127.0.0.1:8010/` (bound to loopback) | **200** |
| `http://127.0.0.1:8011/` | **200** |
| `http://10.185.181.231:8010/` (the host's LAN address, loopback-bound listener) | no answer, as intended |
| `http://10.185.181.231:8011/` (the host's LAN address, `0.0.0.0` listener) | **no answer** — see below |

**The plan's `[spike]` item is answered: Windows reaches a WSL listener bound to
127.0.0.1 in mirrored mode as well as in NAT mode.** So the desktop app's design
(`DOCKING_PRO_API_BIND=127.0.0.1`) works in both networking modes.

**New risk, and it is not small.** It works because the Hyper-V firewall that mirrored
mode puts in front of WSL has `LoopbackEnabled: True`:

```
Get-NetFirewallHyperVVMSetting -PolicyStore ActiveStore
  DefaultInboundAction  : Block
  DefaultOutboundAction : Allow
  LoopbackEnabled       : True        <- this is why 127.0.0.1 works
Get-NetFirewallHyperVProfile -PolicyStore ActiveStore
  Public / Private / Domain : Enabled=True, DefaultInboundAction=Block
```

A managed PC whose policy sets `LoopbackEnabled` to false, in mirrored mode, would stop
**the app reaching its own API** — not a lab-network question but a "it does not open"
question. That belongs in the error catalogue (`E1025`) and on the IT page, and it is one
more thing for the corporate-image probe to read.

**A plan claim needs qualifying.** The plan says that in mirrored mode `0.0.0.0` "is the
lab LAN". Half right. The socket really is on the host's own interfaces — the distro
holds the host's address — but the `0.0.0.0:8011` listener was **not** reachable even on
the host's own LAN address, because `DefaultInboundAction` is `Block` on all three
profiles. So the reason to bind 127.0.0.1 is not that `0.0.0.0` is automatically exposed;
it is that `0.0.0.0` puts the socket on interfaces the lab can see and leaves only a
firewall default we do not control standing in front of it. Exposure from a **second
machine** on the same network was not tested, and a host probing its own address is not
the same test.

**VPN client: still untested.** This machine has none installed — the only adapters up
are the Realtek Wi-Fi NIC and two Hyper-V virtual adapters. It stays on the list.

Scripts: `C:\Users\Admin\AreneSpike\mirrored_test.sh`; the backup it was restored from is
`C:\Users\Admin\AreneSpike\wslconfig.backup-NAT`.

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
- ~~Mirrored networking~~ **done, pass** (14). What is left of that item: **a VPN
  client**, which this machine does not have, and whether a managed PC's policy turns
  `LoopbackEnabled` off on the Hyper-V firewall — both for the corporate image.
- **Whether a `0.0.0.0` listener is reachable from another machine** on the same network
  in mirrored mode (14). Needs a second PC; the host probing its own address is not the
  same test.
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

Written 2026-12-24, updated 2026-12-25 (fifth session).

**Everything below is merged to `main`.** The owner lifted the per-PR merge say-so on
2026-12-25; releases, AWS deployments, force-pushes and deletions still need it.

**Merged (PRs #72–#76 as one verified batch, then #78, #80, #81, #83, #86):**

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

- `claude/report-a-problem-step14` — **plan step 14, Report a problem** (PR #74). The
  server-side bundle (`src/docking_pro/api/report_routes.py`): one builder that both the
  preview and the send route call, so the preview cannot drift from what is posted; the
  preview, send, save-to-file and `fixed/{code}` routes; the licence key as a 16-character
  SHA-256 prefix and never itself. The privacy promise is enforced by three layers rather
  than by the user reading the preview — `scrub` (credentials, user names, IPs), path and
  SMILES redaction plus **a new free-text pass** for a structure pasted bare into "what
  were you doing" (RDKit decides, so `Caffeine` survives and a real SMILES does not), and
  **pseudonymisation** of this install's own ligand, receptor and project names into
  `<ligand-1>`-style tokens, with the map shown to the user and never sent. The React form
  (`web/src/components/ReportProblem.tsx`) with "Show exactly what will be sent", and a
  card in Settings. Also `check_for_update` now passes the manifest's `fixes` list
  through, which is what makes "Already fixed in 1.0.6" possible and what step 12's
  release will fill from the `Fixes: E2104` commit trailers. Verified: 41 new Python tests
  plus 103 in the container sweep, `tsc --noEmit` clean. Two privacy tests failed when
  first written — a pasted SMILES went out intact — which is why the free-text pass
  exists.

- `claude/report-endpoint-step15` — **plan step 15, the report endpoint** (PR #75).
  `infra/reports/` (SAM template, Lambda handler, its own redaction pass) and
  `scripts/report.py` (list, show, reply, publish-fixes, `--group-by code`). The
  second redaction pass is deliberately **not** the client's code: an old client runs
  redaction we have since improved, and two passes from the same regexes fail the same
  way. The privacy statement now describes problem reports in full and says 180 days,
  with a test asserting that number matches the template's. **Nothing is deployed — no
  AWS account has been touched.** Verified: 59 new tests, 121 in the container sweep.
  Two bugs the tests caught: the blanket email rule destroyed `reply_to` and made every
  report unanswerable, and `publish-fixes` validated its arguments after talking to S3.

- `claude/release-script-step12` — **plan step 12, `release.sh`** (PR #76). It
  orchestrates the existing release scripts rather than replacing them, plus
  `update_signing.py` (a key separate from the licence key), `build_update_manifest.py`
  (payload hashes, `Fixes:` trailers, signing), `--promote` (re-signs the beta bytes
  rather than rebuilding them) and `--pull` (repoints the channel, leaves the payload so
  anybody mid-download finishes). The signature covers every field including
  `manifest_url`, with a test per field. **It cannot cut a real release yet** — there are
  no payloads to publish until steps 2–10 exist, and it fails with a message saying so.
  Verified: 37 new tests, and a signed/verified/tampered round trip through the real
  CLIs. No key was written to `vendor.env` and nothing was published.

- `claude/report-ticket-passthrough` — **the customer sees their ticket** (PR #78).
  `send_report` posted the report and kept only the HTTP status, so the `AR-1042` the
  endpoint allocates was read off the socket and thrown away while the UI sat ready to
  show it. `_post_json` now returns `(status, answer)`, `answer` being the endpoint's
  JSON object or `None` when there is nothing usable — not JSON, not an object, or over
  64 kB — so a caller never has to tell a malformed answer from an absent one;
  `send_crash` takes the status and is unchanged. `ticket` and `fixed_in` get the same
  treatment as the `code` and `ref` the UI sends us (a character class, a length cap,
  non-scalars dropped), because the answer crosses the open internet from whatever
  `report_url` names and lands in a dialog the user is already reading, and no other
  field of the answer is carried across. Verified: 3016 passed, 61 skipped in the
  container.

- `claude/report-manifest-url` — **a report names its update host** (PR #80). `channel`
  said *stable or beta* and nothing about *where from*, so the installs that have not
  moved off GitHub Releases were invisible — and a migration whose end you cannot see is
  one you cannot finish. `update_manifest_url()` reads the config key `product_config()`
  already exposes, through `http_url` first (a mistyped or non-http value reads as
  absent, not as a URL we would believe) and `scrub` after, which also drops a query
  string. Verified: 3019 passed, 61 skipped in the container.

- `claude/shared-error-view` — **plan step 13, second half** (PR #81).
  `web/src/components/ErrorNotice.tsx`: a coded failure shows the catalogue's title and
  hint, `E2104 · ref 7KQ-4F2`, a *What this means* link where the entry has a
  `help_url`, and a **Report this problem** button that opens `ReportProblem` with
  `code` and `reference` filled. Anything not coded renders as before. Run and Results
  now hold the caught error as `unknown` rather than `e.message` — a coded body has to
  reach the view whole or there is nothing left to report — and pass the job id and the
  selected run so a report is tied to its run. It fires on real failures today: the
  `AreneError` handler and the `E9000` catch-all in `server.py` both answer with the
  coded body. Verified: `tsc --noEmit` exit 0 and `npm run build` exit 0. **There is no
  frontend test runner in this repo** (`web/package.json` has `dev`, `build`, `preview`
  only), so no automated render test covers it; the check was the type-check, the build
  and reading.

- `claude/coded-errors-jobs` — **plan step 13, the last piece: the job lifecycle answers
  in codes** (PR #83). The survey found **337** `HTTPException(..., detail=...)` sites
  across 13 modules, far more than one reviewable PR, so this converted the 18 a user
  meets most often — submit, dry-run, active, events, status, cancel, results and poses
  in `server.py` — and left the rest listed below. Seven new codes (`E3020`-`E3024`,
  `E4012`, `E4013`) plus `E5003` reused for the tier gate; `src/docking_pro/api/server.py`
  now holds 14 sites, all deliberately.

  `AreneError` gained **`fields`**, the only part of an error besides the catalogue text
  that reaches the browser. It exists because of one real coupling: the Run page recovered
  the terminal status by reading the word back out of *"Job already finished (cancelled)"*
  with a regex, and a coded body has no sentence to read. `E3021` and `E3022` now send
  `{"job_status": "cancelled"}`, `api.ts` has `finishedJobStatus()` (coded field first,
  the old regex as a fallback so an older API still settles the badge), and the two pages
  that had the regex call it instead. `fields` is **not** a second `detail`: small scalars
  the UI acts on, same privacy rule, and it goes in the log line too so the ref still finds
  everything the user saw.

  The SDK was the other reader. `_extract_message` did `body.get("detail", body)`, so a
  coded body would have surfaced as the repr of a dict; `_coded_message` now renders it as
  *title, hint* and `(E3020, ref 7KQ-4F2)`, with the body itself still on `response_body`
  for a caller that branches on `code`.

  **Left alone, with the reason** — the sentence is the information, or something reads
  it as data:
  - the two `ValueError` passthroughs (`_build_runtime_config`, `assert_config_grids_allowed`)
    and the validation-result 400 on `POST /jobs`: the message *is* the actionable fact
    ("the box is larger than..."), and a catalogue hint cannot stand in for a variable
    message. `to_payload` withholds `detail` by design.
  - the 429: no range in the catalogue fits a rate limit, and the SDK already types it
    by status (`AreneRateLimitError`).
  - the `limit`/`offset` 400s: client bugs, never seen by a user.
  - the three `/desktop/*` SSO sites: `desktop/src-tauri/src/lib.rs` parses `detail` out
    of those answers for its own dialog, so they move with a Rust change, not this one.
  - the other 12 modules (323 sites): `setup_ligands_routes` 75, `results_export_routes`
    60, `workspace_routes` 54, `batch_routes` 27, `admin_routes` 26, `scim_router` 15,
    `oauth_browser` 15, `auth.py` 14, `eln_station_routes` 11, `upload_limits` 3,
    `product_routes` 3, `backup_routes` 2.

  **Two traps for whoever does the rest.** `"Station not found"` in five modules is read
  by `isStationMissingError` in `FirstRunPage.tsx` (`/station not found/i`) to decide
  whether a workspace vanished — coding those sites without reworking that check turns a
  recoverable state into a red box. And `server.py:1365` does `except HTTPException:
  continue` around `_assert_job_owner`; `assert_job_readable` in `auth.py` must stay an
  `HTTPException` or `/jobs/active` starts leaking other people's jobs.

  Also: `FirstRunPage` still keeps its error as `string | null` and renders a bare
  `<div className="error">`, so a coded failure there shows the code and ref in the
  sentence but gets no Report button. Moving that page onto `ErrorNotice` is its own
  change — it has 19 `setError` call sites and `isStationMissingError` reads the string.

  Verified: **3081 passed, 61 skipped** in the container, re-run after merging
  `origin/main` (3057/61 before that merge, from a 3019/61 baseline), `tsc --noEmit`
  exit 0, `npm run build` exit 0. The SDK's own suite (58 passed, 3 new) needs
  `requests-mock` and `PYTHONPATH=sdk/python/src` — it is **not** part of the container
  baseline, so run it by hand after touching `sdk/`.

- `claude/coded-errors-setup` — **getting a structure into a project answers in codes**
  (PR #86). The second batch. `setup_ligands_routes.py` has 75 raise sites but about
  fifty are per-field validation (`padding must be 1-30 Angstrom`, `chain_mode must be
  single|multi|all`) where the sentence *is* the information, so converting them all
  would be converting them badly. This took the **11** that are a situation rather than a
  field: the whole RCSB fetch path, the pocket-detection download, the ligand structure
  upload, and the tier gate. Four new codes (`E2003` a malformed PDB ID, `E2004` no such
  entry at RCSB, `E2005` the download could not be saved, `E2006` RCSB sent something
  unusable), `E2002` reused for every transport failure, `E2020` for the structure
  upload, `E5003` for the tier gate — in `results_export_routes.py` too, so one tier
  refusal covers the API rather than one sentence per module.

  **Four statuses became one code.** Timeout (504), no network (503), HTTP error (502)
  and any other `requests` failure (502) all answer `E2002` now. The user's next move is
  the same for all four — proxy, firewall, offline, or upload the file yourself — and
  support would rather be told `E2002` than be asked to tell a 502 from a 504. Which
  exception it actually was stays in the detail, so the log and a report still have it.
  Nothing read those statuses; the one test that asserted 503 now asserts the code.

  **`SetupPage` moved onto `ErrorNotice`**, the same move #81 made for Run and Results:
  its error state was `string | null` rendered as a bare `<div className="error">`, so a
  coded body reached it already flattened to a sentence and the Report button could never
  appear. Thirteen `setError(e.message)` became `setError(e)`. Without this half the
  server change would have been invisible on the tab it is about.

  **`register_error_handlers` now exists** (`src/docking_pro/api/error_handlers.py`). The
  two handlers were written inline in `server.create_app`, so they belonged to that one
  app — and `create_workspace_router` builds the Setup, results and workspace routes,
  which anything can mount on an app of its own. Two existing tests proved the point by
  failing: a coded tier refusal arrived as an unhandled **500** on a bare test app. The
  handlers are one function now, called by `create_app` and by the test apps that mount
  that router.

  **Two more traps for the rest of the conversion**, on top of the two in #83:
  - An app built from `create_workspace_router` needs `register_error_handlers`, or every
    coded failure from those routes is a 500. Production gets it through
    `server.create_app`; a test or tool that mounts the router itself does not.
  - `try: ... except HTTPException: raise / except Exception as exc: raise
    HTTPException(400, str(exc))` appears several times (around `_sanitize_ligand_name`,
    in the benchmark and CSV export routes). An `AreneError` raised inside one of those
    `try` bodies is caught by the broad handler and re-wrapped as a 400 **string**, code
    and ref gone. Check the enclosing `try` before converting a site, or widen the
    handler to let `AreneError` through as well. Nothing in this PR or #83 sits inside
    one — an AST pass over all three modules confirmed it.

  Verified: **3102 passed, 61 skipped** in the container (from 3081/61), and the SDK's own
  58. `tsc --noEmit` and `npm run build` were clean before merging `origin/main`; after
  that merge `tsc` reports two missing type libraries (`vitest/globals`,
  `@testing-library/jest-dom`) **on `origin/main` itself in this worktree**, because the
  junctioned `web/node_modules` is the main checkout's and predates the test-runner PR's
  devDependencies. Nothing in this branch's own files is implicated. Run `npm install` in
  the main checkout before the next web check here.

**Next, in order:**

1. The owner's answer on `.wslconfig` (mirrored networking), then run that test here.
2. The owner's answer on decision 4 (where updates are hosted) — it blocks step 12.
3. Run the three probes on the machines they need. Step 1 cannot close without the
   corporate image.
4. ~~Step 14 (Report a problem)~~ — done, #74. ~~Step 15 (the report endpoint)~~ —
   done, #75. ~~The ticket the customer never saw~~ — done, #78. ~~The manifest URL in a
   report's facts~~ — done, #80. ~~The second half of step 13, the shared error view~~ —
   done, #81.
5. ~~Converting the `HTTPException(..., detail=...)` call sites to codes~~ — the job
   lifecycle is done (#83) and the structure path (#85); **step 13 is closed**. Roughly
   312 sites remain in the other modules, but they are not one job: a large share are
   per-field validation where the sentence is the information and a code would lose it.
   What is worth doing next, in value order, is `results_export_routes` (60) and
   `workspace_routes` (54) — with the four traps above read first.
6. Steps 2–10, the install itself. Nothing in steps 12–15 can cut a real release until
   there are payloads to publish: `release.sh` fails with a message saying so.

**Decided 2026-12-25:** updates ship from **GitHub Releases** for now, from the public
`arene19/arene-docking-releases` repository (created, README for customers and their IT,
no releases yet). The move to our own CloudFront origin stays open because the manifest
now carries a signed `manifest_url` redirect — that field has to ship **before the first
customer**, or the move stops being reversible.

**Still needed from the owner before any of this ships:** three of the four answers, written up with
the reasoning in `docs/decisions/UPDATE_HOSTING_AND_AWS_ACCOUNTS.md` — update hosting
one Organization with two accounts or a single account, the region (it goes in the
privacy statement, so it is awkward to change), and the domain. (Decision 4 is answered:
GitHub Releases now, our own origin later.) Nothing in #75 can be verified against the real services until that account
exists, and SES has to leave the sandbox before a real customer can be answered at all.

**Note on Docker:** Docker Desktop was down when the third session resumed and was
started again to run the container suite; it was already up for the fourth. No container
or image of yours has been stopped or removed.

**Warning about the node_modules junction:** remove it before removing a worktree. Git
follows the junction and deletes the real `web/node_modules` in the main checkout
otherwise, and `git worktree prune` on Windows does the same. The fourth session created
one and removed it before finishing.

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
