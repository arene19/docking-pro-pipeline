# The professor's first hour, walked — 2026-12-30

Repeat of `docs/reviews/A5-FIRST-HOUR-2026-12-29.md`: same route, same screens, same
question. **Can a professor who downloads an Academic pack install it, dock something and
export a report, on the app's own screens, without help and without a workaround?**

The 2026-12-29 record could not answer that, for a reason it states itself: its F1 was that
`main` could not build a customer pack at all, and every step after F1 ran on a pack built
once that was fixed. A pass stitched together across a fix is not a pass.

Written by `local_21886eba-2ae8-431f-b708-bd00fdcbbef5`. The walk was attempted three
times, on three packs built one after another in the same suite-lock window:

| Pack | Image tag | Built from | Outcome |
|---|---|---|---|
| A | `docking-pro:fhwalk` | `78506e8` (= `origin/main`) | **Blocked at wizard step 2.** Diagnostic, not a pass. |
| B | `docking-pro:fhwalk2` | branch, after the fix | Pass 1 — see below |
| C | `docking-pro:fhwalk3` | branch, after the fix | Pass 2 — see below |

Pack A's walk is written up as what it is: the attempt that found the blocker. It is **not**
counted as a pass, and nothing from it is carried into the two that follow.

## What this is not

- **Not a science result.** No accuracy claim is made or re-measured here. The redocking
  figure settled on 2026-12-30 (52.6 %, 10/19) and the two unmet release floors are the
  owner's decision and are untouched.
- **Not a run against a real customer's licence key.** Academic ships without one, which is
  what makes an Academic pack buildable here at all. Nothing in this file says anything
  about paid-tier key handling.
- **Not CI.** CI is off until 2027-01-01. Every check below ran on this machine.
- **Not the desktop app.** `open.bat` is browser mode: it ends at
  `start "" http://127.0.0.1:8000/app`. The shipped `bin/Arene Docking.exe` was never
  launched, so nothing here tests it.

## The two deviations, stated before anything else

Both passes deviate from a real lab's download in exactly two ways, and both are recorded
here rather than buried, because a reader has to be able to discount them.

**1. The image is tagged `docking-pro:fhwalk*`, not `docking-pro:1.0.4`.**
`scripts/update-customer.sh` defaults to `docking-pro:${VERSION}`, and `docking-pro:1.0.4`
is `MERGE_CHECK_DEV_IMAGE` — the image every other chat's `scripts/merge-check.sh` run
tests against. Building over it would have corrupted other sessions' gates. The tag is the
only difference, and the install path is unchanged by it, which was checked rather than
assumed:

- `scripts/set-env-image.ps1` leaves such a tag alone. Run in a scratch folder whose
  `VERSION` is `1.0.4`, all three arms — the third is what makes the other two mean
  anything:

  | `.env` names | printed | `.env` md5 | backups written |
  |---|---|---|---|
  | `docking-pro:1.0.4` | `matches VERSION 1.0.4; unchanged.` | UNCHANGED | 0 |
  | `docking-pro:fhwalk` | `WARNING: ... is not a docking-pro:<version> tag; left unchanged.` | UNCHANGED | 0 |
  | `docking-pro:1.0.3` | `docking-pro:1.0.3 -> docking-pro:1.0.4 (backup: .env.pre-upgrade.1.0.3....)` | REWRITTEN | 1 |

  So a non-version tag costs one `WARNING` line in `launch.log` and changes nothing else.
  That line is visible in pack A's `launch.log` below, exactly as predicted.
- `open.bat:106` reads `DOCKING_PRO_IMAGE` from `.env` and prefers it over its own
  `VERSION` fallback, so the launcher looks for the tag the pack ships.

**2. `bin/Arene Docking.exe` is a staged artefact, not built by this pack's build.**
`update-customer.sh` copies it from the repo root's untracked `bin/`. On this machine that
file is 15,170,048 bytes, mtime 2026-12-25 22:40:09 +0300, and `cmp` reports it
byte-identical to `desktop/src-tauri/target/release/docking-pro-desktop.exe`. **Three
commits under `desktop/` postdate it** — `36e1cbf` (2026-12-29 22:42), `3abab3c` (23:27),
`6dda0d1` (23:32); `33b148d` (2026-12-25 22:38) beat it by two minutes and is in it.
Whether any of those three changes the Windows Docker launch path is **not checked** —
their subjects are LocalWsl mode and a Linux permission schema. "Three commits behind" is
not "three commits that matter", and this file does not claim to have ruled it out. It
matters less than it reads, because nothing in this walk launches that binary.

---

# The attempt that found the blocker (pack A, `78506e8`)

## A.1 The build

One command, in a fresh clone of `78506e8` on the Linux side of this box (WSL Ubuntu —
releases are not cut on the Windows host), holding the suite lock:

```
export DOCKING_PRO_IMAGE=docking-pro:fhwalk
./scripts/update-customer.sh 1.0.4 --tier=academic
```

```
real	15m2.917s
pack build exit: 0
```

It built the web bundle (`npm ci && npm run build`; `web/dist` is untracked and
`Dockerfile:195` COPYs it, so this step is load-bearing), built the image, and ran the
release gate:

```
[smoke-test-image] PASS docking-pro:fhwalk: customer build of 1.0.4, smoke suite green, API boots in the customer env.
[assert-customer-pack] PASS release/docking-pro-academic-v1.0.4
[check-release-secrets] OK: release/docking-pro-academic-v1.0.4 (0 known secret values checked)
[update-customer] Done. Windows customers use open.bat; Linux customers use start-desktop.sh.
```

**F1 of 2026-12-29 is fixed.** `main` builds a customer pack, in one command, with nothing
from the owner, and the pack passes its own release gate. That was the finding that made
the previous record unable to produce a single clean pass.

Two things the build left behind, neither a defect:

- `git status` in the clone afterwards shows nine modified files under `desktop/`. They are
  **mode-only** (`100644` → `100755`, `9 files changed, 0 insertions(+), 0 deletions(-)`):
  `generate-tier-launchers` chmod'ing its own output. The pack is built from `78506e8`'s
  content unchanged.
- The build log does not name its commit — my holder script's `commit:` line printed empty.
  The commit is established instead by `git rev-parse HEAD` in the clone:
  `78506e85494fe2980d661665f2389d7fcecbfa24`.

## A.2 The pack, before anything is installed

`release/docking-pro-academic-v1.0.4/` — 1.3 GB, 43 files, of which `docking-pro-image.tar`
is 1.2 GB.

```
DOCKING_PRO_USE_PREBUILT=true
DOCKING_PRO_IMAGE=docking-pro:fhwalk
DOCKING_PRO_TIER=academic
```

`grep -c '^DOCKING_PRO_LICENSE_KEY=' .env` → **0**. Correct for Academic.

Zipped the way a lab receives it: 1,321,420,808 bytes, 51 members, 1,356,777,373 bytes
uncompressed, archive reads back clean.

## A.3 Install, the documented Windows way

The zip was given the mark of the web a browser writes (`[ZoneTransfer] ZoneId=3`) and
extracted with Explorer's own extractor (`Shell.Application.CopyHere`) into
`C:\AreneDocking\pass1`:

```
extracted in 18s: 43 files, 1,356,777,373 bytes
files carrying the mark of the web after extraction: 43 of 43
  bin\Arene Docking.exe        MARKED
  open.bat                     MARKED
  docking-pro-image.tar        MARKED
```

The byte count matches the zip's uncompressed total exactly.

**All 43 files carry the mark of the web, `open.bat` among them.** `CUSTOMER_INSTALL.md:60`
and its troubleshooting table both name only `bin\Arene Docking.exe` as the file to unblock.
**Not checked:** what Explorer actually shows when a professor double-clicks a marked
`open.bat` — this walk started it from a shell, so no dialog was observed. The mark on
`open.bat` is a measured fact; the consequence is not. See `N3` below.

### The image the install actually runs

Before starting anything, `docking-pro:fhwalk` was **deleted** from the daemon
(`docker rmi` → `Deleted: sha256:07fcee65…e959f`), so the launcher had no choice but to
load the pack's own tar. `launch.log`:

```
[set-env-image] WARNING: DOCKING_PRO_IMAGE=docking-pro:fhwalk is not a docking-pro:<version> tag; left unchanged.
[19:59:43] Expected CPU image: docking-pro:fhwalk
[19:59:44] Loading docking-pro-image.tar.
Loaded image: docking-pro:fhwalk
[20:01:06] Running docker compose up.
 Container docking-pro-academic-v104-docking-pro-api-1 Started
[20:01:12] API healthy; opening http://127.0.0.1:8000/app
Desktop shortcut ready: C:\Users\Admin\Desktop\Arene Docking.lnk
```

The tar took ~82 s to load. The image id it produced,
`sha256:07fcee6543d61efdbdc340165965c85b30e1ff8907e1878ca940382e876e959f`, is **the same
id the build produced and `rmi` deleted**, and it is also what the tar's own `index.json`
names:

```
"digest":"sha256:07fcee6543d61efdbdc340165965c85b30e1ff8907e1878ca940382e876e959f",
"io.containerd.image.name":"docker.io/library/docking-pro:fhwalk"
```

So the screens below are the pack's own image, not a leftover on this machine. `/health`:

```
{"status":"ok","app":"arene-docking","install_id":"cc86c321-...","ui_bundle":"index-BaiIaqNd.js"}
```

The owner's unrelated `docking-pro-api` container on `:8010` was untouched throughout —
`open.bat` refuses to disturb containers it does not own, and did not.

## A.4 Login and the agreement

**F8 is fixed in the shipped guide.** The login card appears, exactly as predicted for
Docker Desktop, and `CUSTOMER_INSTALL.md:79-83` now says where the key is and why:

> **If the app asks for an API key**, open `.env` in the install folder and copy the value
> of `DOCKING_PRO_API_KEY` into the box. The key is filled in for you only when the server
> sees the connection as coming from the machine itself; on Docker Desktop (Windows and Mac)
> a browser on the host arrives over Docker's own network instead, so the login card appears.

**F9 is unchanged.** The first screen after login is still a draft legal agreement —
`DRAFT — needs lawyer review. This text is a placeholder for the beta.`, EULA
`draft-2026-12-06` and privacy statement `draft-2026-12-25`, with
`[Vendor legal entity name, registered address]`, `[Counsel to confirm ...]` and
`Contact: [legal contact address / email]` left as placeholders. A professor must tick
"I have read and accept" to use the product. The gate works as designed: the accept button
stays disabled until the Privacy tab has been opened, and the hint says so.

Accepted here as the vendor, on a local test install. That is not a customer agreeing to
anything.

After accepting, the app names its own tier correctly:

> License: No license key is installed, so this is the Academic edition.

## A.5 The blocker: step 2 of the guided wizard is a dead end on the demo it ships

The wizard opened at **step 2, "Choose the binding area"**, with the shipped demo already
configured:

```
Protein: VKORC1_Human
Site: Search box from the bound molecule SWF.
```

and **Continue disabled**, its title reading *"Find a binding site first"* — on a screen
whose own Site line names the site.

Pressing the one primary button, **"Find the binding area"**:

```
Found 3 candidate site(s). 1 overlaps the native ligand or key residues — apply it below;
nothing is selected automatically.
Detected 3 pocket(s) · top score 0.81.
```

Continue was **still** disabled. Applying each of the three pockets in turn — the control
is behind a disclosure labelled *"Expert: choose a different detected pocket"* — was
refused, every one:

| Pocket | detector score | box edge | result |
|---|---|---|---|
| #1 (the one said to overlap the native ligand) | 0.81 | **32.2 Å** | refused |
| #2 | 0.35 | **40.7 Å** | refused |
| #3 | 0.16 | **35.0 Å** | refused |

> VKORC1_Human: box edge 32.2 Å — docking box edge exceeds 28 Å — a protein-sized box is
> not a binding site. Use the structure's co-crystal ligand, or pick a smaller site.

That is the whole of what step 2 offers. **The guided path cannot be completed.** The only
escape found was reloading the page, after which the wizard jumped to step 4 with "Dock now"
enabled — and nothing on screen tells a professor to reload.

### Why, and why the 2026-12-29 fix did not cover it

The 2026-12-29 F10 fix added the co-crystal ligand as a third binding-site source, server
side. **That half works.** Queried live through the running pack, after the download:

```
GET /stations/My_first_docking/first-run/status
  has_binding_site: true
  binding_site_targets: ["VKORC1_Human"]
  structure_targets: ["VKORC1_Human"]
```

The client never asked again. The two things on screen read **different sources**:

- the **Site line** is `siteSummary(primaryEntry)` (`FirstRunPage.tsx:1389`), which returns
  `Search box from the bound molecule SWF.` from the config field `native_ligand_resname`;
- the **Continue gate** is `entryHasBindingSite(...)`, whose co-crystal branch is
  `serverSaysCocrystal(primaryTarget, status.binding_site_targets)` — the *server's* answer,
  which requires the residue to be present in a structure file that is actually on disk.

A fresh demo station is config-only: no PDB until step 2's button downloads it. So the
status that arrives on mount says `binding_site_targets: []`, correctly. The button then
calls `api.detectPockets(..., { download_if_missing: true })`, which puts 6WV3 on disk and
changes the server's answer — and `findBindingSite()` **never calls `refresh()`**, while
`applyDetectedPocket()` right below it does. The client therefore keeps the empty answer
for the life of the page. Applying a pocket is not a way back either: `patchGrid` throws on
the box limit, so the `refresh()` on its success path is never reached.

**Fixed on this branch** by one `await refresh()` after the download, in the wizard's own
file (`f268557`).

### The test that proved nothing, and the one that does

The first regression test I wrote **passed on the unfixed source**. The cause was in the
test file: its `useAppState` mock built a fresh object per call, so `reportMissingStation`
had a new identity on every render and the mount effect that lists it in its dependency
array — the one calling `refresh()` — re-ran on every render. The status was being re-read
continuously, which the real page does not do, so a stale-status bug was invisible there.
Any of the three pre-existing tests in that file had the same hole.

With the mock hoisted to one stable object (`4956d9f`), and an assertion on the number of
status reads rather than only on the button:

```
RED   (page source 78506e8 + the new test):  1 failed, 3 passed
        AssertionError: expected 1 to be greater than 1
GREEN (page source 4956d9f + the same test): 4 passed
```

Controls that the two legs really ran different trees:

```
78506e8  fix_phrase=0  refresh_calls=11
4956d9f  fix_phrase=1  refresh_calls=12
```

**A correction, because the first control was wrong and reported a clean result anyway.**
The in-run control I originally used was
`grep -c "download_if_missing above may have just put"`, which printed **0 on both legs** —
including the one where the fix is present — because the comment spells that identifier in
backticks and the pattern did not. It would have been read as "the fix is absent in both",
and it is a probe that cannot pass. The phrase/count control above replaces it.

## A.6 Findings from 2026-12-29 checked on this pack

Checked in the shipped pack, not in the tree:

| Finding | State |
|---|---|
| F1 — `main` cannot build a customer pack | **Fixed.** One command, exit 0, release gate PASS. |
| F8 — browser mode asks for a key no shipped page locates | **Fixed.** `CUSTOMER_INSTALL.md:79-83`. |
| F9 — first screen after login is a draft legal agreement | **Still live.** Both documents are DRAFT, with counsel placeholders. |
| F10 — every pocket on the shipped demo is rejected, guide cannot continue | **Still live on `main`**, by the route above. Fixed on this branch. |
| F13 — bare `docker compose` commands fail in a customer pack | **Fixed.** `CUSTOMER_INSTALL.md:95` ships the `-f` form and explains it. |
| F14 — documented stop does not exist on Windows | **Fixed.** Same block: `Ctrl+C` is explicitly called out as not stopping the services. |
| F12 — `start.sh` force-deletes containers it does not own | **Still live** (`start.sh:307,310`), and **not walked**: running it would have force-removed the owner's `docking-pro-api`. |
| F3/F4 — no `START_HERE_ACADEMIC.md`; Academic docs point at a pack-root `START_HERE.md` | **Still live.** The shipped `docs/` holds `BETA_SUPPORT.md` and `FIRST_PAID_HOUR.md`, which point at a `START_HERE.md` the Academic pack does not contain. |

### New, smaller things

**N1 — the shipped install guide contradicts itself about the API key, in the
Academic-specific section.** `CUSTOMER_INSTALL.md:79-83` (the F8 fix) correctly explains
that on Docker Desktop the login card appears and the key must be pasted. Line 133, under
*"Academic React API key"*, says the opposite: *"The desktop/SPA on loopback receives the
key automatically via `/ui/client-config` — you do not paste it by hand."* A Windows
Academic professor reading the section named after their tier is told the thing that does
not happen to them.

**N2 — `open.bat` uses `timeout /t 1` for its health-wait delay, which fails outright when
stdin is redirected.** Running the launcher non-interactively produced 18 ×
`ERROR: Input redirection is not supported, exiting the process immediately.`, so the
90-iteration health loop spins with no delay. It did not matter here (the API was healthy
in ~6 s), and it does **not** affect a professor double-clicking the file in Explorer, which
has a console. **Not checked:** whether `launch-silent.vbs`, the desktop shortcut's entry
point, launches `open.bat` with a redirected stdin — if it does, the retry budget there is
effectively zero.

**N3 — the mark of the web lands on all 43 extracted files**, `open.bat` included, while the
guide names only the `.exe`. Stated as a measurement; the dialog itself was not observed.

### Harness friction, explicitly not findings

- `cmd.exe /c open.bat` failed with *"not recognized"* until invoked as `.\open.bat`. Cause:
  `NoDefaultCurrentDirectoryInExePath=1` in this session's environment, which a professor's
  machine does not have.
- The walk drove the app in the Claude desktop app's own browser pane, not the default
  browser `open.bat` opens. Same URL, same server.

---

# Pass 1 — pack B, commit `4956d9f`, image `docking-pro:fhwalk2`

Walked from the downloaded zip to an exported CSV and an exported PDF, on one build,
without reloading the page and without a workaround. Nothing from pack A was reused:
different install folder, different image, browser storage cleared first.

## 1.1 Build

```
[build] commit under test: 4956d9f87be2161763410241ba580657f2465ea6
[build] tag: docking-pro:fhwalk2   pass: 1
export DOCKING_PRO_IMAGE=docking-pro:fhwalk2
./scripts/update-customer.sh 1.0.4 --tier=academic
real	2m41.460s
[build] update-customer rc=0
```

(Faster than pack A's 15 m only because Docker's layer cache was warm; the web bundle,
image, release gate and pack assembly all ran again.)

```
[smoke-test-image] PASS docking-pro:fhwalk2: customer build of 1.0.4, smoke suite green, API boots in the customer env.
[assert-customer-pack] PASS release/docking-pro-academic-v1.0.4
[check-release-secrets] OK: release/docking-pro-academic-v1.0.4 (0 known secret values checked)
```

Pack: `.env` has `DOCKING_PRO_TIER=academic`, `DOCKING_PRO_IMAGE=docking-pro:fhwalk2`, and
`grep -c '^DOCKING_PRO_LICENSE_KEY=' .env` → **0**. Zip 1,321,418,207 bytes.

## 1.2 Install

Mark of the web written on the zip, extracted with Explorer's own extractor into
`C:\AreneDocking\pass1`:

```
extracted in 18s: 43 files, 1,356,777,379 bytes
files carrying the mark of the web after extraction: 43 of 43
```

`docking-pro:fhwalk2` was **deleted from the daemon first**
(`Deleted: sha256:86d7b439…74c89`), so the launcher had to use the pack's own tar. The
tar's `index.json` names the same digest. `.\open.bat`, 61 s:

```
[set-env-image] WARNING: DOCKING_PRO_IMAGE=docking-pro:fhwalk2 is not a docking-pro:<version> tag; left unchanged.
[20:18:07] Loading docking-pro-image.tar.
Loaded image: docking-pro:fhwalk2
[20:19:00] Running docker compose up.
[20:19:04] API healthy; opening http://127.0.0.1:8000/app
```

The image id after loading is `sha256:86d7b439b1d665c6b408a19e5843711df3098d3032ce5632a3c07db436474c89`
— the build's id, the tar's digest and the running container's image, all the same value.

```
{"status":"ok","app":"arene-docking","install_id":"1c334ad9-...","ui_bundle":"index-DBUZtCDS.js"}
```

The `ui_bundle` hash differs from pack A's `index-BaiIaqNd.js`, which is independent
evidence that the web fix is in this image rather than assumed.

The owner's unrelated `docking-pro-api` on `:8010` was untouched throughout.

## 1.3 Login and agreement

Browser storage for `127.0.0.1:8000` was cleared first, so this is a cold start, not a
session carried over from pack A. The login card appeared and took the key from the
install's own `.env` (`CUSTOMER_INSTALL.md:79-83`). The draft agreement appeared, the
accept button stayed disabled until the Privacy tab was opened, and it was accepted here
as the vendor on a local test install. The app then named its tier: *"No license key is
installed, so this is the Academic edition."*

## 1.4 The guided wizard — five screens, no dead end

**Step 2, on arrival, before anything was pressed** (the observation pack A's walk lacked):

```
button "Find the binding area"
button "Find a binding site first"      <- Continue, disabled
Site: Search box from the bound molecule SWF.
```

Disabled is **correct** here: a fresh demo station is config-only and 6WV3 is not on disk
yet, so the server cannot confirm SWF and answers `binding_site_targets: []`.

**After pressing "Find the binding area"** — the one primary button, which is also what
downloads the structure:

```
Found 3 candidate site(s). 1 overlaps the native ligand or key residues ...
Detected 3 pocket(s) · top score 0.81.
button "Continue"                        <- enabled
```

and the line the designers wrote for exactly this case, absent on pack A because it is
gated on the same server answer:

> This structure was solved with SWF in it, so the search box is placed where that molecule
> sits — an observed site, not a prediction. Continue; only look for a pocket if you want to
> dock somewhere else.

**Step 3** — `Library: 2 active compound(s).` The demo ships warfarin_S and aspirin, so a
professor presses *Review docking*.

**Step 4** —

```
Protein         VKORC1_Human
Binding area    Search box from the bound molecule SWF.
Active compounds 2
Engine          vina · exhaustiveness 4 · 5 poses · PLIP off
```

*Dock now* → `Docking started with fast Vina defaults`, `Current stage: docking.`
Run id `run_20261230_172036`. It finished in **about 40 seconds** from the click.

**Step 5** —

```
Docking finished — export your hit table (CSV).
Compound    Score     Target
warfarin_S  -10.822   VKORC1_Human
aspirin     -6.378    VKORC1_Human
```

Warfarin — the ligand VKORC1 is the target of — ranks first by a wide margin. No claim
about accuracy is made from n = 2; this is a plausibility check on the demo, nothing more.

## 1.5 The exports

*Download hit table (CSV)* fired
`GET /stations/My_first_docking/exports/report.csv?... → 200 OK` and started a browser
download. The same endpoint, fetched again to read what it produced:

```
content-disposition: attachment; filename="My_first_docking__results_csv__run_20261230_172036__20261230-202200.csv"
content-type: text/csv; charset=utf-8
18,569 bytes · 48 comment lines · 32 columns · 2 data rows
```

The preamble carries `app_version: 1.0.4`, `tier: academic`, the run id, the generation
time with its timezone, and the scientific-limitations block. The rows:

| Ligand_ID | Docking_Score_kcal_mol | Band | Pose_Valid | Pose_Strain_kcal_mol | Status | Engine |
|---|---|---|---|---|---|---|
| warfarin_S | -10.822 | Strong | True | 28.81 | Success | vina |
| aspirin | -6.378 | Medium | True | 19.37 | Success | vina |

`Pose_Valid` is read from the export, which is the column a lab sees.

*Export → Download PDF*:

```
content-disposition: attachment; filename="My_first_docking__report_pdf__comparable__20261230-202246.pdf"
content-type: application/pdf
14,052 bytes · %PDF-1.3 · 4 page objects · ends with %%EOF
```

**Pass 1 is a pass.** Clean install to exported report, on one build, through the app's own
screens, no workaround.

## 1.6 What pass 1 did not test

- **F11 (flexible side chains read as part of the ligand) is not exercised by this route.**
  The guided Academic path docks rigid. From the run's own files, not from the source:
  `.api_jobs.json` → `"run_enable_flexible": false`, and `config.yaml` /
  `config_master.yaml` → `enable_flexible: false`. Both poses came back `Pose_Valid=True`,
  which says nothing either way about F11, whose condition was never met.
- The **desktop app** (`bin/Arene Docking.exe`) and `launch-silent.vbs`. `open.bat` is
  browser mode.
- `./start.sh`, which would have force-removed the owner's running container (F12).
- Anything a second machine, a second user or a real licence key would exercise.

---

# Pass 2 — pack C, commit `4956d9f`, image `docking-pro:fhwalk3`

A second build of the same commit, installed into a different folder, walked from a cold
browser. Nothing was carried over from pass 1: different image tag, different
`install_id`, browser storage cleared again.

## 2.1 Build and install

```
[build] commit under test: 4956d9f87be2161763410241ba580657f2465ea6
[build] tag: docking-pro:fhwalk3   pass: 2
real	1m35.849s
[smoke-test-image] PASS docking-pro:fhwalk3: customer build of 1.0.4, smoke suite green, API boots in the customer env.
[assert-customer-pack] PASS release/docking-pro-academic-v1.0.4
[check-release-secrets] OK: release/docking-pro-academic-v1.0.4 (0 known secret values checked)
```

`.env`: `DOCKING_PRO_TIER=academic`, `DOCKING_PRO_IMAGE=docking-pro:fhwalk3`,
licence-key lines **0**. Zip 1,321,420,106 bytes.

```
extracted in 11s: 43 files, 1,356,783,011 bytes
files carrying the mark of the web after extraction: 43 of 43
```

`docking-pro:fhwalk3` deleted from the daemon first. Build id, the tar's `index.json`
digest and the image the launcher loaded are all
`sha256:a050b73d59726d072838ec6cca2df7a5c4b2037c28bede7b335c564ffb98dbbe`.

```
[20:26:08] Loading docking-pro-image.tar.
Loaded image: docking-pro:fhwalk3
[20:26:51] API healthy; opening http://127.0.0.1:8000/app
open.bat exit=0 after 44s
{"status":"ok","app":"arene-docking","install_id":"5911fcf8-...","ui_bundle":"index-DBUZtCDS.js"}
```

The `ui_bundle` matches pass 1's, which is right: same commit, independently rebuilt.

## 2.2 The walk

Identical route, identical behaviour:

| Screen | Pass 2 |
|---|---|
| Login | Card appeared; key taken from the install's own `.env` |
| Agreement | Draft EULA + privacy; accept gated on opening the Privacy tab |
| Step 2 on arrival | Continue **disabled** (`Find a binding site first`) — correct, no structure yet |
| Step 2 after *Find the binding area* | `Found 3 candidate site(s)`, Continue **enabled**, co-crystal explanation shown |
| Step 3 | `Library: 2 active compound(s).` |
| Step 4 | `vina · exhaustiveness 4 · 5 poses · PLIP off`, site = SWF box |
| *Dock now* | run `run_20261230_172752`, finished in **~23 s** |
| Step 5 | `Docking finished — export your hit table (CSV).` |

Hit table, byte-for-byte the same ranking as pass 1:

```
warfarin_S  -10.822  VKORC1_Human
aspirin      -6.378  VKORC1_Human
```

## 2.3 The exports

```
content-disposition: attachment; filename="My_first_docking__results_csv__run_20261230_172752__20261230-202841.csv"
content-type: text/csv; charset=utf-8
18,569 bytes · 48 comment lines · 32 columns · 2 data rows

warfarin_S   score=-10.822  band=Strong  Pose_Valid=True  strain=28.81  status=Success  engine=vina
aspirin      score= -6.378  band=Medium  Pose_Valid=True  strain=19.37  status=Success  engine=vina
```

```
content-disposition: attachment; filename="My_first_docking__report_pdf__comparable__20261230-202907.pdf"
content-type: application/pdf
14,052 bytes · %PDF-1.3 · 4 page objects · ends with %%EOF
```

`run_enable_flexible: false` again, from the run's own `.api_jobs.json` — so pass 2 does
not test F11 either.

**Pass 2 is a pass.**

---

# What a lab actually gets, in order

1. A zip that extracts with Explorer and whose every file carries the mark of the web.
2. `open.bat`, which loads a 1.2 GB image from the pack, starts one container, refuses to
   disturb anything else on port 8000, and opens the browser.
3. A login card, whose key is in `.env` and whose location the install guide now gives —
   while a later section of the same guide says you will not need to type it.
4. A draft legal agreement with counsel placeholders, which must be accepted.
5. A five-step wizard that goes demo → site → compounds → dock → CSV. On `origin/main` it
   stops dead at step 2; with the fix in this PR it does not.
6. A ranked hit table, a 32-column CSV with a provenance and limitations preamble, and a
   four-page PDF report.

## The two passes, side by side

| | Pass 1 | Pass 2 |
|---|---|---|
| Pack | B | C |
| Commit | `4956d9f` | `4956d9f` |
| Image | `docking-pro:fhwalk2` | `docking-pro:fhwalk3` |
| Image id = tar digest = running image | yes | yes |
| Install folder | `C:\AreneDocking\pass1` | `C:\AreneDocking\pass2` |
| `install_id` | `1c334ad9-…` | `5911fcf8-…` |
| Files extracted / marked | 43 / 43 | 43 / 43 |
| Step 2 reached Continue without a reload | yes | yes |
| Docking time | ~40 s | ~23 s |
| CSV rows, all `Status=Success` | 2 | 2 |
| PDF | 4 pages, 14,052 B | 4 pages, 14,052 B |

# What this walk did not check

Stated as plainly as what it did.

- **F11 — not by this walk, but the gate does cover it.** The guided Academic path docks
  rigid (`run_enable_flexible: false` in both runs' own files), so neither pass created the
  flexible-side-chain condition and neither is evidence about F11. `scripts/merge-check.sh`
  **is**: its `first-hour` step says *"Flexible docking stays ON"* and docks on the Run
  tab's defaults. On the merged tree it reported
  `warfarin_S: Pose_Valid=True` and `aspirin: Pose_Valid=True`, and that the downloaded
  CSV carries the pose-validity columns. So F11's symptom does not reproduce there. That is
  one run of two compounds on one structure, not a clearance of the finding.
- **The desktop app.** `bin/Arene Docking.exe` was never launched, and neither was
  `launch-silent.vbs`. `open.bat` is browser mode. The shipped exe is also three `desktop/`
  commits behind the tree; whether any of them matters is not established.
- **`start.sh`.** Deliberately not run: F12 is still live at `start.sh:307,310`, and it
  would have force-removed the owner's running `docking-pro-api` container.
- **What Explorer shows on a marked `open.bat`.** The mark is measured; the dialog is not
  observed, because the launcher was started from a shell.
- **A real customer licence key, a second machine, a second user, SSO, GPU, Pro or
  Enterprise.** None of them is in an Academic pack.
- **Any accuracy claim.** Two ligands on the shipped demo is a plausibility check.
- **CI.** Off until 2027-01-01.
- **Update and rollback.** `update-from-pack.bat` ships and `assert-customer-pack` checks
  it exists; it was not exercised.

# Suggested order of work

1. **N1** — one sentence in `CUSTOMER_INSTALL.md:133` contradicts the F8 fix for exactly
   the tier the beta ships. A professor meets it on the first screen.
2. **F3/F4** — the Academic pack ships two documents pointing at a `START_HERE.md` it does
   not contain.
3. **F9** — the draft agreement. Owner/counsel, not engineering.
4. **F12** — `start.sh` force-deleting containers it does not own. Not on the Windows
   route, so it does not block the professor beta, but it is destructive.
5. **N2** — `open.bat`'s `timeout`-based retry delay, if any shipped launcher ever runs it
   with redirected stdin. `launch-silent.vbs` uses `WshShell.Run`, which does not redirect
   the child's handles, so the one shipped caller looks safe; this is a latent edge, not a
   live defect.

# Reproducing any of this

```
# one pack, from a worktree, on the Linux side of the box
export DOCKING_PRO_IMAGE=docking-pro:<your-own-tag>     # never docking-pro:1.0.4
./scripts/update-customer.sh 1.0.4 --tier=academic

# prove the install uses the pack's own image, not a leftover
docker rmi docking-pro:<your-own-tag>
cd <install folder> && cmd /c .\open.bat
docker image inspect docking-pro:<your-own-tag> --format '{{.Id}}'
tar -xOf docking-pro-image.tar index.json          # same digest

# the step 2 regression, without the machine
cd web && npx vitest run src/pages/FirstRunPage.step2.test.tsx
```

# The gate

`bash scripts/merge-check.sh --session local_21886eba-2ae8-431f-b708-bd00fdcbbef5 --no-lock`

Run on **`2ca534678a6213db429d35666c6057942fdafea1`**, parents
`d4117588…` (this branch) and `d773c1d2…` (`origin/main`). That matters: `origin/main`
moved five commits (PR #298, `pose_levers.py` and a validation folder) while the walk was
running, so main was merged in first and the gate ran on the tree that actually lands
rather than on a base that no longer existed. The two sides are file-disjoint, established
by `git diff --name-only`, not by reading briefs.

```
PASS rules      (from 17:34:01, took 0m1s)
PASS suite      (from 17:34:02, took 20m27s)
PASS web        (from 17:54:29, took 0m28s)
PASS image      (from 17:54:57, took 1m8s)
PASS first-hour (from 17:56:05, took 0m44s)
PASS: every step ran and passed. Safe to merge.
```

`--no-lock` because this session already held the suite lock for the three pack builds and
the two walks, and the script takes the lock with `mkdir` and would have refused itself. It
sets neither `ONLY` nor `QUICK`, so the verdict at `merge-check.sh:192-198` is a full one,
not a *PARTIAL RUN*.

**No CI.** CI is off until 2027-01-01, so the eight checks on the PR die with no runner.
Nothing here was verified by CI; everything above ran on this machine.

One docs-only commit lands after this gate run: this section and the F11 correction above.
