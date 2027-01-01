# Checking the first hour against the software

A review of the professor's-first-hour walk: for every step a walk records as
passing, re-run it and say whether it reproduces, with the command and what came
back. Written by session `local_75358e6e` on 2026-12-30. This session reviews
and **merges nothing** of anyone else's; the only thing it merges is this page.

**Two commits, and which claim rests on which.** The baseline below was
pre-registered against `origin/main` **78506e8** and the reading in §1.1 was done
there. While it queued for the suite lock, `main` moved to **2a01b2f** (PR #302,
the walk's own record plus its step-2 fix, and PR #299's levers work), so the
build was restarted at 2a01b2f before it had done anything. Everything in §1.2
onwards therefore describes **2a01b2f**, and the step-2 behaviour it exercises is
the fixed one. The reason for the restart is the whole point of §2: a pack built
from 78506e8 could not re-run what the walk records as passing, because the file
the walk's passes depend on, `web/src/pages/FirstRunPage.tsx`, changed between
the two commits. What did *not* change is the pack build chain —
`git diff --name-only 78506e8 2a01b2f -- scripts/ Dockerfile docker-compose.customer.yml open.bat launch-silent.vbs`
names only `scripts/run_pose_levers.py`, a validation runner no pack step calls —
so §1.1's prediction is about a chain that is byte-identical at both commits.

**Why this exists.** A written walk is a claim about software, and the claim and
the software drift apart silently. The one earlier walk,
`docs/reviews/A5-FIRST-HOUR-2026-12-29.md`, is itself the example: its first
finding was that `main` could not build a customer pack at all, and every step
recorded after it ran on a pack built once that was fixed — so no single pass
went end to end on one build.

## How a step counts here

- **Reproduces** — the command ran, on this machine, from a tree whose SHA is
  named, and the output said what the record says it said.
- **Does not reproduce** — it ran and said something else. Stated with its
  negative result: what is broken, and what that does and does not mean, so
  nobody can close it as fixed without saying why.
- **Could not run** — named as its own outcome, with the reason. It is never
  "ran and found nothing".

Where the record quotes a number or a verdict, the artefact it came from is read
rather than the sentence. Where it says a screen showed something, the screen is
driven.

## What this review does not cover

- Pipeline science and the RMSD metric; the release floors in
  `src/docking_pro/validation/release_floors.json` (settled by the owner); the
  licence and tier gates; `CLAUDE.md`; anything under `docs/validation/<date>/`.
- The 58 held-out benchmark complexes: not run.
- Any other chat's pull request. #288, #296, #297, #299, #300 and #301 were open
  while this was written and none of them is reviewed here. #298 and #302 merged
  during it; #302 is the walk's own, and this page re-runs it rather than
  reviewing its diff.

---

## 1. Baseline: can an Academic pack be built from `main` at all?

Established independently of any walk, because that is the finding the earlier
record got wrong, and because everything downstream rests on it.

### 1.1 What was predicted before the box was touched

Registered here before the build ran, from reading `scripts/update-customer.sh`,
`scripts/assert-customer-pack.sh` and `.gitignore` at `origin/main` 78506e8:

> A clean clone of `main` assembles an Academic pack and then the pack gate
> **refuses** it, at *"pack has launch-silent.vbs but no bin/Arene Docking.exe:
> the desktop shortcut would stop with 'desktop app is missing'"*. `--browser-only`
> is the only documented way past it, and it ships a pack whose desktop shortcut
> reports the app missing.

The reasoning, each half checked at that commit:

| fact | command | what it said |
|---|---|---|
| `launch-silent.vbs` is tracked, so every pack gets it | `git check-ignore -v launch-silent.vbs` | `NOT ignored` (control: `open.bat` also NOT ignored; `bin/` → `.gitignore:77`) |
| `bin/` is gitignored, so a clone has no Windows app | `git check-ignore -v "bin/Arene Docking.exe"` | `.gitignore:77:bin/` |
| the main checkout's exe is untracked, i.e. lives only there | `git -C <main checkout> ls-files --error-unmatch "bin/Arene Docking.exe"` | `did not match any file(s) known to git` (control: `launch-silent.vbs` in the same command resolves) |
| the gate requires the exe once the pack holds the vbs | `scripts/assert-customer-pack.sh` at `origin/main` | the `launch-silent.vbs` block, added in `05cc42e` (2026-12-28) |
| the requirement is tested both ways | `tests/test_customer_pack_asserts.py:214-235` | one test asserts the failure, one asserts `bin/Arene Docking.exe present` |

So this is not a guess about an untested path: it is a gate with its own tests,
and the question is only whether a build on this machine meets it.

### 1.2 The build: the prediction holds, in all three arms

Run 18:03–18:21 UTC in a fresh `git clone --no-hardlinks` of the main checkout,
detached at **2a01b2f**, on ext4 under WSL Ubuntu (releases are not cut on the
Windows host), holding the suite lock, with
`DOCKING_PRO_IMAGE=docking-pro:fhr-review`. The clone's own report, so that
"fresh" is a measurement and not a word: `bin/` **0 files**, `vendor.env`
**absent**, `.env` **absent**, image tar **absent**.

| arm | command | exit | time |
|---|---|---|---|
| 1 — a clean clone, nothing staged | `./scripts/update-customer.sh 1.0.4 --tier=academic` | **1** | 14m10s |
| 2 — the same, plus the main checkout's untracked Windows exe | `… --skip-image` | **0** | 13s |
| 3 — no exe, the documented way past | `… --skip-image --browser-only` | **0** | — |

**Arm 1 failed on exactly the predicted line, and on nothing else:**

```
[assert-customer-pack] FAIL: pack has launch-silent.vbs but no bin/Arene Docking.exe:
the desktop shortcut would stop with 'desktop app is missing'. Build the Windows
desktop app first, or assemble with --browser-only.
```

Everything else in that same gate run passed, which is what makes the failure
specific rather than a pack that is broadly wrong: *no license mint script*,
*.env has no signing secrets*, *.env not world-readable*, *Academic has no GPU
artifacts*, *start.sh has fail-closed banner*, *CPU image has Ed25519
licensing*, *customer compose has no LICENSE_SECRET passthrough*, *open.bat safe
ports + dynamic image + no Python + image self-heal*, *start-windows.bat is a
compatibility alias*, *launch-silent.vbs present*. The image itself was built
and smoke-tested before any of that:
`[smoke-test-image] PASS docking-pro:fhr-review: customer build of 1.0.4, smoke
suite green, API boots in the customer env.`

**So F1 of 2026-12-29 is fixed and the gate's exe requirement is live, at the
same time.** The walk's record says *"`main` builds a customer pack, in one
command, with nothing from the owner, and the pack passes its own release
gate"*, and reports `[assert-customer-pack] PASS`. Both records are right about
what they ran, and the difference between them is one file: the walk's record
states, under its own second deviation, that `update-customer.sh` copies
`bin/Arene Docking.exe` from the repo root's untracked `bin/`, and it staged
that file into its build tree. **This is the experiment that deviation implies
and does not run.** With the file, exit 0; without it, exit 1. On a machine that
has never built the Windows desktop app — which is every machine except this one
— the one command does not produce a shippable Academic pack, and `--browser-only`
is the documented way past, which is arm 3.

**A second run hit the same wall, independently and for a different reason to
be there.** While this page was being written, the walk session began a change
to pack assembly on its own branch, built a pack from a fresh clone to prove it,
and reported that `assert-customer-pack` refused that pack *"for shipping
launch-silent.vbs with no bin/Arene Docking.exe"*, adding that WSL cannot build
a `.exe` and the shared cargo cache holds only the Linux binary, so it now
copies the file in from the main checkout as well. That is its run, not mine,
and it is recorded as its report rather than as a fact I verified — but it is a
second *occurrence* on a different clone for different work, which is a
different thing from a second reading of this one. B1 is not an artefact of how
this review built its pack.

**One honest deviation in arm 1, disclosed because it is the same class of
thing.** The clone carried nothing from the main checkout, but the build still
found Linux desktop artefacts outside the repo, in this machine's WSL cache:

```
[update-customer] Linux deb: /home/amar/.cache/docking-pro/desktop-target/release/bundle/deb/Arene Docking_1.0.4_amd64.deb
[update-customer] Linux AppImage: /home/amar/.cache/docking-pro/desktop-target/release/bundle/appimage/Arene Docking_1.0.4_amd64.AppImage
```

so arm 1's `bin/` holds `Arene Docking_1.0.4_amd64.AppImage`,
`Arene Docking_1.0.4_amd64.deb` and `docking-pro-desktop` — three Linux
artefacts and no Windows one. It does not change the verdict (the gate asks for
the Windows exe, which no arm-1 path produced) but "a clean clone" means a clean
clone **plus whatever `${DESKTOP_LINUX_TARGET_DIR:-$HOME/.cache/docking-pro/desktop-target}`
already holds**, and on a lab's machine that is empty too.

#### The arm-2 pack, as a lab receives it

Read on ext4, so the modes are the real ones rather than what NTFS invents.
23 entries at the pack root, 1.3 G, of which `docking-pro-image.tar` is
**1,226,584,064 bytes**.

- `.env` is **600** and `docking-pro-image.tar` is **600**; the five shipped
  `*.sh` are 755.
- `grep -c '^DOCKING_PRO_LICENSE_KEY=' .env` → **0**, and the three lines that
  are there are `DOCKING_PRO_USE_PREBUILT=true`,
  `DOCKING_PRO_IMAGE=docking-pro:fhr-review`, `DOCKING_PRO_TIER=academic`.
  Correct for Academic, and it matches the walk's record.
- `docs/` holds eight files: `BETA_SUPPORT.md`, `CLI_QUICKSTART.md`,
  `DUAL_TRACK.md`, `FIRST_PAID_HOUR.md`, `SCIENTIFIC_LIMITATIONS.md`,
  `TIER_COMPARISON.md`, `UPDATES.md`, `VALIDATION_CHECKLIST.md`.
- **`START_HERE.md`: absent.** **`data/examples/sample_report_pack`: absent.**

Those last two are §1.4a and F16 confirmed **in a pack**, not in the script that
builds one: the two documents that tell a professor to open `START_HERE.md`
(`BETA_SUPPORT.md`, `FIRST_PAID_HOUR.md`) are both in that list of eight, and the
file they name is not in the pack beside them.

### 1.3 The Windows desktop app a pack would ship

Not part of the prediction; found while establishing where the exe comes from.

`bin/Arene Docking.exe` in the main checkout was written **2026-12-25 22:40**
and is byte-identical to `desktop/src-tauri/target/release/docking-pro-desktop.exe`
(`Get-FileHash` on both). Its version resource reads `FileVersion=1.0.4`, which
matches `desktop/src-tauri/tauri.conf.json` on `main`, so
`RELEASE_NOTES.txt`'s *"Windows ships bin/Arene Docking.exe … at the same
VERSION"* is true as a version string.

It is four days older than the desktop code on `main`: three commits landed
under `desktop/` after it was built — `36e1cbf` (LocalWsl mode starts the API in
its own WSL distro, no Docker), `3abab3c`, `6dda0d1` (2026-12-29). Nothing in
`update-customer.sh` or `assert-customer-pack.sh` checks the binary's
provenance; both only ask whether the file is there. **Negative result:** this
is not shown to break anything a professor meets — the Windows path a pack
documents is `open.bat`, which starts Docker and opens the UI without the exe,
and the exe matters for the desktop shortcut. It is recorded because "the pack
ships a desktop app built from today's tree" is a claim nothing in the build
checks, and on this machine it is false.

**The walk's record reaches the same three commits and says of them that whether
any changes the Windows Docker launch path is "not checked". It is checked
here, and the answer is that one of them does.** The subjects are what the
record says — LocalWsl mode, a failed-start fix, a Linux permission schema — but
subjects are not diffs:

| commit | touches `desktop/src-tauri/src/lib.rs` | changed lines there mentioning docker/compose |
|---|---|---|
| `36e1cbf` | yes, 203 insertions / 30 deletions | **19** |
| `3abab3c` | yes, 15 / 3 | 0 |
| `6dda0d1` | no (one generated schema file) | — |

`git show 36e1cbf -- desktop/src-tauri/src/lib.rs | grep -nE '^[-+].*(docker|compose|Docker)'`
shows the moved lines are the Docker start and quit path itself, not
LocalWsl-only code: `resolve_compose_file(&install_root)` moves into a
match on `wsl_install()`, the quit dialog's inline
`if let Err(err) = docker_compose_down()` becomes
`None => docker_compose_down().map_err(...)`, `let _ = docker_compose_down();`
leaves `exit_cleanup`, and `startup_sequence(&handle, &install_root,
&compose_file, …)` is re-wired. The hunk headers name `exit_app`,
`resolve_quit_choice`, `exit_cleanup`, `run()` and `startup_sequence`.

Control for that filter, because a grep that matches everything proves nothing:
over the last five commits touching `lib.rs` it counts 19, 19, 0, 0, 0 — it
distinguishes.

**What this does and does not mean.** It does **not** mean the shipped exe is
broken: nothing here launched it, and a restructuring is not a regression. It
means the shipped binary and the tree differ *on the Docker start and stop path
specifically*, so "three commits behind, about something else" is not available
as a reason to set it aside. The honest statement is the one the record's own
"not checked" was protecting: unknown, and unexercised by the Academic browser
route — but unknown about the path that route's sibling uses, not about an
unrelated feature.

### 1.4 Three pages the Academic pack ships still give the command the pack cannot run

This is the 2026-12-29 record's **F13** — every bare `docker compose …` in the
install guide fails in a pack, because the pack ships
`docker-compose.customer.yml` and no `docker-compose.yml`. That record fixed
`CUSTOMER_INSTALL.md`, and the fix holds: the three commands it gives a customer
all carry `-f docker-compose.customer.yml` at `origin/main` 78506e8.

**The same commands survive in other files the same pack ships.** Reproduced in
a folder holding nothing but the pack's own compose file:

```
$ docker compose ps                              no configuration file provided: not found   rc=1
$ docker compose logs docking-pro-api --tail 5   no configuration file provided: not found   rc=1
$ docker compose -f docker-compose.customer.yml ps   NAME IMAGE COMMAND … (header, no rows)   rc=0
```

The third line is the control: the instrument reports success when the command
can work, so the first two are the command failing and not the probe.

| shipped to Academic | line | what it tells the reader |
|---|---|---|
| `docs/BETA_SUPPORT.md` | 32 | *Port 8000 in use → run `docker compose ps`* — the support page's own troubleshooting table |
| `docs/BETA_SUPPORT.md` | 49 | `docker compose logs docking-pro-api --tail 100`, in the block headed as what to send with a support request |
| `docs/UPDATES.md` | 284 | `docker compose down`, in the Enterprise private-registry block |
| `CUSTOMER_INSTALL.md` | 68 | *"choose **Stop services** to run `docker compose down`"* |
| `docs/DUAL_TRACK.md` | 23 | *"choose **Stop services** (`docker compose down`)"* |

The last two are a different error and worth separating: they are not
instructions to type anything, they are a **description of the product that is
wrong twice over**. The desktop app's quit path is
`desktop/src-tauri/src/lib.rs:1689 docker_compose_down()`, and it runs
`docker compose -f <resolved compose file> stop` — with `-f`, and `stop`, not
`down`, deliberately (*"`stop`, not `down`: 'Stop services & quit' must not
delete the docking-pro-api container"*). So both pages name a command the app
does not run, in the form that would fail if anyone ran it.

And one customer-facing **string in the product**: `lib.rs:1877`, the non-dev
branch of the port-conflict dialog, tells the user *"Run ./stop-desktop.sh or
docker compose down in the install folder."* On Windows neither half works — the
pack ships no Windows stop script (the 2026-12-29 record's F14) and the bare
compose form answers `no configuration file provided`.

**Negative result.** None of this stops a pass: the professor's documented path
is `open.bat`, and nothing here is on it. It is the first thing a lab reaches
for when something looks stuck, and it is a correction that reached one file and
not the other four — the failure mode `CLAUDE.md` calls *a correction that
reaches the message and not the merged copy*. The F8 block that fixed the
guide's API-key paragraph came in `f91bb8a`, the 2026-12-29 walk's own commit,
and PR #302 did not touch `CUSTOMER_INSTALL.md` at all
(`git diff --name-only 78506e8 2a01b2f -- CUSTOMER_INSTALL.md` is empty), so no
in-flight branch is holding these five lines. **Not fixed here** all the same:
this page's job is to say whether a record reproduces, and a shipped-docs
correction is a change to the product that belongs in its own pull request with
its own gate run, not folded into a review of someone else's walk.

### 1.4a The first page an Academic pack tells a professor to open does not exist, and the badge it tells them to look for cannot appear

This is the 2026-12-29 record's **F3/F4**, which the walk's record also lists as
still live. Re-derived here from `origin/main` rather than from either page,
because both halves are a claim about what one script copies:

| fact | command | what it said |
|---|---|---|
| `START_HERE.md` is written for **pro only** | `git show origin/main:scripts/update-customer.sh \| grep -n START_HERE` | `if [[ "${tier}" == "pro" && -f docs/START_HERE_PRO.md ]]` then `cp … "${release_dir}/START_HERE.md"` — and nothing else writes that path |
| `BETA_SUPPORT.md` ships to **every** tier | the `local docs=(…)` base array | `BETA_SUPPORT.md` is its first entry, before any tier branch |
| `FIRST_PAID_HOUR.md` is added **for Academic** | the tier branches below it | `if [[ "${tier}" == "academic" ]]; then docs+=(FIRST_PAID_HOUR.md)` |
| both of those name the missing file | `grep -n START_HERE` on each | `BETA_SUPPORT.md:5` *"**Customers:** open pack-root `START_HERE.md` first"*; `FIRST_PAID_HOUR.md:5` *"**Install first:** pack-root `START_HERE.md`"* |

Control for the last row, because a grep that matches every doc would prove
nothing: the same pattern over `docs/UPDATES.md`, which also ships to Academic,
counts **0**.

**The second half is new here.** `FIRST_PAID_HOUR.md:5`, the document Academic is
given by name in its own tier branch, reads in full:

> **Install first:** pack-root `START_HERE.md` (Docker load → open app with
> **Pro** badge), then return here for the guided clicks.

So the one guide written for the first hour tells an Academic professor to open
a file their pack does not contain, and to confirm success by a **Pro** badge
their install cannot show — the same app says *"No license key is installed, so
this is the Academic edition"*, which §1.5's container printed on boot. Two
instructions, both unfollowable, in the first line of the document named for the
task.

**Negative result.** Neither stops a pass: the professor's documented route is
`CUSTOMER_INSTALL.md` → `open.bat`, and the walk's two passes went through it
without either file. What it costs is a reader who does what the shipped page
says first, which is the one thing a beta professor is most likely to do. Not
fixed here, for the reason §1.4 gives.

### 1.5 A red control for the first-hour gate, prepared before using it

`scripts/first-hour-check.sh` is the gate's encoding of this whole walk
(`merge-check.sh`'s `first-hour` step). A green run from it means nothing until
it is shown able to go red, so the pair is fixed in advance, from two images
already on this machine:

| image | built | `grep -c BEGIN_RES` in `pose_validity.py` | `grep -c binding_site_targets` in `onboarding.py` |
|---|---|---|---|
| `docking-pro:1.0.4-pre-f11` | 2026-12-29 00:33 UTC | **0** | **0** |
| `docking-pro:1.0.4` | 2026-12-29 15:14 UTC | 3 | 1 |

Both are customer builds of `1.0.4` (`/app/.docking_pro_build_mode` → `customer`).
The first predates `14c1ab1` (F10, a co-crystal ligand is a binding site) and
`a6a7e81` (F11, a flexible-docked pose is the ligand, not the ligand plus two
side-chains); the second carries both. So the gate run against `…-pre-f11` is
expected to **fail at its step 3** and the gate against a current image to pass,
and if the first one passes, the gate is decorative.

**The red arm ran, and it is red.** 18:10 UTC, holding the suite lock:

```
bash scripts/first-hour-check.sh docking-pro:1.0.4-pre-f11 fhr-75358e6e-redctl
```

```
[2] the wizard's step 2: press the button that looks for the site
    pocket detection: 5 pocket(s)
[3] with the structure in hand, does the product say it has a binding site?
FIRST-HOUR CHECK FAILED: first-run/status says the shipped demo structure has NO
binding site, so the guided wizard cannot leave step 2 -- the one screen built
for a new user (F10). status={... "suggested_step": 2, "has_targets": true,
"has_binding_site": false, "has_ligands": true, "ligand_count": 2 ...}
RED CONTROL exit: 1
```

So the gate's step 3 can fail, it fails on precisely the finding it names, and it
fails **after** the structure is on disk and five pockets have been detected —
which is what makes it a test of the product's answer rather than of the
download. The driver mounted into the container is this tree's
`scripts/first_hour_check.py`, identical to `origin/main`'s
(`git diff --stat origin/main HEAD -- scripts/` is empty).

Two things that run also came back from that container, and are worth having:

- the image says its own tier on boot — *"No license key is installed, so this is
  the Academic edition"* — which is the string the walk's record reads off the
  screen at its login step, printed here by the server rather than by the UI;
- `Sample report pack not found — demo config only for First_hour_check`, which
  is F16 of the 2026-12-29 record (a seeded `sample_report_pack` the tree no
  longer contains) reproducing **inside the shipped image**, not merely in the
  repository. §1.4 establishes the tree side; this is the product side.

### 1.6 The one deviation a non-default image tag creates, bounded

Both this review and the walk build with a non-default image tag
(`docking-pro:fhr-review` here, `docking-pro:fhwalk` there), because
`update-customer.sh` otherwise writes `docking-pro:1.0.4`, which is the image
`merge-check.sh` runs its whole suite step against (`MERGE_CHECK_DEV_IMAGE`) —
a pack build on the default tag silently replaces what every other chat's gate
tests against. The tag is therefore a deliberate deviation from what a customer
receives, and this is what it costs, measured rather than argued:

`scripts/set-env-image.ps1`, which `open.bat` runs on every start, against three
`.env` files in a folder whose `VERSION` is `1.0.4`:

| `.env` says | what the script printed | `.env` afterwards |
|---|---|---|
| `docking-pro:1.0.4` (a customer's) | `matches VERSION 1.0.4; unchanged` | unchanged |
| `docking-pro:fhr-review` (this review's) | `WARNING: … is not a docking-pro:<version> tag; left unchanged` | unchanged |
| `docking-pro:1.0.3` (a stale install) | `docking-pro:1.0.3 -> docking-pro:1.0.4 (backup: .env.pre-upgrade…)` | **rewritten** |

The third row is the control: the script can and does edit `.env`, so the first
two rows are it declining to, not an instrument that never acts. The regex is
`^(docking-pro|docking-pro-gpu):([0-9]+(\.[0-9]+)*)$` at
`scripts/set-env-image.ps1:137`. So the deviation is exactly one line of
`launch.log` and no difference in the install path.

---

## 2. The walk's steps, re-run

The record under review is `docs/reviews/FIRST-HOUR-2026-12-30.md`, written by
`local_21886eba` and merged as PR #302 into `main` at **2a01b2f**. It records
three pack builds: pack A at `78506e8`, which it calls a diagnostic and not a
pass, and packs B and C at `4956d9f`, which it calls pass 1 and pass 2.

### 2.0 The steps this review undertakes to re-run, listed before any of them ran

Registered here first so that a step quietly dropped later is visible as a gap
rather than as a step that was never promised. Each row names the claim as the
record makes it and the command that decides it. Results follow in §2.1 onwards.

| # | What the record says passed | How it is decided here |
|---|---|---|
| B1 | `./scripts/update-customer.sh 1.0.4 --tier=academic` exits 0 from a fresh clone, with `[smoke-test-image] PASS`, `[assert-customer-pack] PASS`, `[check-release-secrets] OK` | the same command, in a fresh clone of 2a01b2f on ext4, three arms: with nothing staged, with the untracked exe staged as the record staged it, and `--browser-only` |
| B2 | the pack is 43 files / ~1.3 GB, its `.env` has `DOCKING_PRO_TIER=academic` and **0** `DOCKING_PRO_LICENSE_KEY=` lines | `ls`, `du`, `grep -c '^DOCKING_PRO_LICENSE_KEY=' .env` on my own pack |
| B3 | the build leaves nine **mode-only** `desktop/` changes, `100644`→`100755`, no content change | `git status --porcelain` and `git diff --stat` in the clone afterwards |
| I1 | a zip of the pack extracts 43 files and **43 of 43** carry the mark of the web, `open.bat` included | zip, write `[ZoneTransfer] ZoneId=3`, extract with Explorer's own extractor, count `:Zone.Identifier` streams |
| I2 | with the tag deleted from the daemon, `open.bat` loads the pack's own tar, and build id = tar `index.json` digest = running container's image | `docker image rm`, `.\open.bat`, `docker image inspect --format '{{.Id}}'`, `tar -xOf docking-pro-image.tar index.json` |
| I3 | a non-version tag costs exactly one `[set-env-image] WARNING` line and nothing else | read `launch.log` after the install (the script's own three arms are already in §1.6) |
| I4 | the owner's unrelated `docking-pro-api` on `:8010` is untouched throughout | `docker ps` with the container's id and start time before and after |
| S1 | the login card appears and the key is the install's own `.env` value | drive the screen |
| S2 | the draft agreement appears, accept stays disabled until the Privacy tab is opened, and the app then says *"No license key is installed, so this is the Academic edition."* | drive the screen |
| S3 | step 2 on arrival: Continue **disabled**, titled *"Find a binding site first"*, while the Site line already names SWF | drive the screen |
| S4 | after *Find the binding area*: `Found 3 candidate site(s)`, Continue **enabled**, and the co-crystal explanation shown | drive the screen — this is the fix the walk's two passes rest on |
| S5 | step 3 reads `Library: 2 active compound(s).` | drive the screen |
| S6 | step 4 reads `vina · exhaustiveness 4 · 5 poses · PLIP off` with the SWF box as the site | drive the screen |
| S7 | *Dock now* finishes in well under a minute and step 5 ranks `warfarin_S -10.822` above `aspirin -6.378` | drive the screen; the scores are quoted to three decimals in the record and are checked as stated |
| S8 | the CSV is 18,569 bytes, 48 comment lines, 32 columns, 2 rows, `Pose_Valid=True` both, strain 28.81 / 19.37; the PDF is 14,052 bytes, `%PDF-1.3`, 4 page objects | fetch both endpoints and read the bytes, not the screen |
| T1 | `npx vitest run src/pages/FirstRunPage.step2.test.tsx` is **4 passed** on the fixed source and **1 failed, 3 passed** on `78506e8`'s page source | run both legs, with the record's own `fix_phrase` / `refresh_calls` controls |
| G1 | `scripts/merge-check.sh` printed PASS on all five steps for the tree that landed | an independent full run of the same gate on current `main`, via `/verify-change` for this page's own PR |
| F11 | the gate's `first-hour` step docks with flexible docking ON and reports `Pose_Valid=True` for both compounds | `scripts/first-hour-check.sh`, with the red control prepared in §1.5 |

Two of the record's own statements are **not** re-run, and say so here rather
than in a footnote: `./start.sh` (F12 — it would force-remove the owner's live
container, and the record declines it for the same reason), and the Windows
desktop app and `launch-silent.vbs`, which no step of the Academic browser route
launches. The record does not claim either passes, so there is nothing of its to
reproduce; §3 says what that leaves unknown.

### 2.1 T1 — the step-2 regression test: **reproduces**, both legs

The record says its test is **4 passed** on the fixed page source and
**1 failed, 3 passed** on `78506e8`'s. Run here at 18:15 UTC, in this worktree
after `npm ci`, with the page source swapped under the same test file and
restored afterwards (`git hash-object` on the restored file equals
`origin/main:web/src/pages/FirstRunPage.tsx`, and `git status --porcelain` is
empty):

| leg | page source blob | `above may have just put` | lines with `refresh()` | `npx vitest run src/pages/FirstRunPage.step2.test.tsx` | rc |
|---|---|---|---|---|---|
| green | `e76a443` (= `origin/main`) | 1 | 13 | **4 passed** | 0 |
| red | `31ee54e` (= `78506e8`) | 0 | 12 | **1 failed, 3 passed** | 1 |

The failure is at the assertion the record quotes,
`FirstRunPage.step2.test.tsx:208`,
`expect(vi.mocked(api.firstRunStatus).mock.calls.length).toBeGreaterThan(readsBefore)`
— the status-read count, not the button, which is the whole point of the
record's own correction about its first test.

One number differs and it is the instrument, not the software: the record's
in-run control read `refresh_calls` 11 → 12 and mine reads 12 → 13. The delta is
+1 in both, which is the fix's single `await refresh()`; the absolute counts
differ because we counted with different patterns (mine is lines containing
`refresh()` in that file). Nothing follows from it, and it is recorded because a
number that nearly matches is the kind that gets quietly rounded into agreement.

**What this leg does not establish.** It is a test of the page's behaviour under
a mocked API, not of the product: it never boots the image or downloads 6WV3.
The record is explicit that its first version of this test passed on the unfixed
source because the file's `useAppState` mock returned a fresh object per render,
so the mount effect re-read the status continuously and hid the staleness. The
red leg above is the evidence that the hoisted version no longer has that hole —
a test that cannot fail on the unfixed source would have printed the same green
in the green leg.

### 2.2 The install: **reproduces**, and the image is the pack's own

`docking-pro:fhr-review` was deleted from the daemon by the build script before
anything was installed, so the launcher had no copy to fall back on. Then, from
`C:\AreneDocking-review`, `cmd /c .\open.bat`. `launch.log`:

```
[21:23:26] Starting Arene Docking
[set-env-image] WARNING: DOCKING_PRO_IMAGE=docking-pro:fhr-review is not a docking-pro:<version> tag; left unchanged.
[21:23:28] Expected CPU image: docking-pro:fhr-review
[21:23:28] Loading docking-pro-image.tar.
Loaded image: docking-pro:fhr-review
[21:24:28] Running docker compose up.
 Container arenedocking-review-docking-pro-api-1 Started
[21:24:33] API healthy; opening http://127.0.0.1:8000/app
Desktop shortcut ready: C:\Users\Admin\Desktop\Arene Docking.lnk
```

| claim | result |
|---|---|
| **I2** — build id = tar digest = running container's image | **reproduces.** All three are `sha256:0eb0e469a0ee3f5654d3051ea5f083df531d49bc269e99c07fee41f708131dac`: `docker inspect` on the container, `docker image inspect` on the tag, and `tar -xOf docking-pro-image.tar index.json`, whose annotation also names `docker.io/library/docking-pro:fhr-review`. |
| **I3** — a non-version tag costs one `WARNING` line and nothing else | **reproduces.** One line, quoted above; §1.6's three-arm control is what says the script can act and chose not to. |
| **I4** — the owner's `docking-pro-api` on `:8010` is untouched | **reproduces.** Container `03ef3ac3…`, `running`, `StartedAt 2026-12-30T09:11:23Z`, `RestartCount 0`, read before the install and again after. §2.3 gives the mechanism. |

**`ui_bundle` is `index-DBUZtCDS.js`** — the same hash the walk's record reports
for its passes 1 and 2, and not pack A's `index-BaiIaqNd.js`. That is a third,
independent build of the web bundle on a different clone with a different tag
arriving at the same digest, which is better evidence that the fix is in this
image than any statement about what was built.

**N2 reproduces, at a different count.** 16 `ERROR: Input redirection is not
supported` lines, where the record counted 18. Both are the same defect —
`open.bat`'s `timeout /t 1` health-wait delay fails when stdin is redirected, so
the loop spins — and the count is just how many iterations ran before the API
answered. It changes nothing here: the API was healthy five seconds after
`docker compose up`.

### 2.3 Why the owner's container survived, as a mechanism rather than a hope

The record says *"`open.bat` refuses to disturb containers it does not own"*.
That is true, and it is worth saying what makes it true, because `start.sh` in
the same pack does the opposite (F12) and the difference is not obvious:

- `open.bat` contains **no** `docker rm`, `docker stop` or `docker kill` at all
  — `git show origin/main:open.bat | grep -iE 'docker (rm|stop|kill)'` returns
  nothing. Control, so that an empty result is not just a bad pattern: the same
  file mentions `docker` **44** times.
- Its port check is `docker ps --no-trunc -q --filter "publish=8000"`, and that
  filter matches the **host** port. Verified both ways on this machine while the
  owner's container was running: `--filter publish=8000` returns nothing,
  `--filter publish=8010` returns `docking-pro-api 127.0.0.1:8010->8000/tcp`. So
  a container serving the same application on another host port is invisible to
  the conflict branch, which is exactly the behaviour wanted here.

### 2.4 The five screens: every step the record calls a pass **reproduces**

Driven in the Claude desktop app's browser pane against
`http://127.0.0.1:8000/app`, the same URL `open.bat` opens.

| # | claim | result |
|---|---|---|
| **S1** | the login card appears, key taken from the install's own `.env` | **reproduces.** *"Enter your license API key to continue."*, one password box. The value pasted was `DOCKING_PRO_API_KEY` from `C:\AreneDocking-review\.env`, which is where `CUSTOMER_INSTALL.md` says it is. |
| **S2** | draft agreement, accept gated on opening the Privacy tab, then the tier line | **reproduces, with a two-state control.** With the box ticked and the Privacy tab unopened, `I accept` reads `disabled: true` and the hint *"Open the Privacy statement tab before accepting."* is on screen; after opening that tab, `disabled: false` and the hint is gone. EULA `draft-2026-12-06`, privacy `draft-2026-12-25`, `[Vendor legal entity name, registered address]`, `[Counsel to confirm …]`, `Contact: [legal contact address / email]` all present. The app then reads `Academic · v1.0.4` and *"No license key is installed, so this is the Academic edition."* |
| **S3** | step 2 on arrival: Continue disabled, titled *"Find a binding site first"*, Site line already naming SWF | **reproduces.** The button's DOM state is `{text: "Continue", disabled: true, title: "Find a binding site first"}` while `Site: Search box from the bound molecule SWF.` is on the same screen. |
| **S4** | after *Find the binding area*: 3 candidates, Continue **enabled**, co-crystal explanation shown | **reproduces.** Two seconds after the click the same button is `{text: "Continue", disabled: false}`. On screen: *"Found 3 candidate site(s). 1 overlaps the native ligand or key residues…"*, *"Detected 3 pocket(s) · top score 0.81."*, and the line the record says pack A could not show: *"This structure was solved with SWF in it, so the search box is placed where that molecule sits — an observed site, not a prediction."* |
| **S5** | step 3 reads `Library: 2 active compound(s).` | **reproduces**, with the demo's two SMILES already in the box. |
| **S6** | step 4 summary | **reproduces**, field for field: `VKORC1_Human` / `Search box from the bound molecule SWF.` / `2` / `vina · exhaustiveness 4 · 5 poses · PLIP off`. |
| **S7** | *Dock now* finishes, step 5 ranks warfarin above aspirin | **reproduces.** `run_20261230_182705`, **39 s** from click to *"Docking finished — export your hit table (CSV)."*, then `warfarin_S -10.822` / `aspirin -6.378`, both against `VKORC1_Human`. |

**S4 is the one that matters**, and it is the one with a real before/after on the
same control: the same `Continue` button, disabled with the Site line already
naming SWF, enabled two seconds later with nothing else touched. That is the
record's pack-A blocker not happening, observed rather than inferred from the
fix being present in the diff.

**The 39 seconds is not a measurement.** `mc-ee3aa55c-suite`, another session's
container, was running throughout this window. The record's ~40 s and ~23 s were
taken in its own window and it has since said it did not check `docker ps`
during them either. Three numbers, none of them solo.

### 2.5 S8 — the exports: **reproduces**, to the byte

Fetched from the API with the install's own key rather than read off the screen,
because the record's claim is about what a lab opens:

```
GET /stations/My_first_docking/exports/report.csv?view_scope=selected&timezone=Asia%2FRiyadh&selected_run_id=run_20261230_182705
200 OK · text/csv; charset=utf-8
attachment; filename="My_first_docking__results_csv__run_20261230_182705__20261230-212811.csv"
```

| quantity | record | here |
|---|---|---|
| CSV bytes | 18,569 | **18,569** |
| comment lines | 48 | **48** |
| columns | 32 | **32** |
| data rows | 2 | **2** |
| `warfarin_S` | `-10.822` Strong `Pose_Valid=True` strain `28.81` | **identical** |
| `aspirin` | `-6.378` Medium `Pose_Valid=True` strain `19.37` | **identical** |
| PDF | 14,052 B, `%PDF-1.3`, 4 pages, ends `%%EOF` | **14,052 B, `%PDF-1.3`, `/Count 4`, ends `%%EOF`** |

The preamble carries `app_version: 1.0.4`, `tier: academic`,
`run_id: run_20261230_182705`, `generated_at` with its timezone, and the
scientific-limitations block, as the record says.

One difference, and it is the request rather than the product: the record's PDF
is named `…__report_pdf__comparable__…` and mine `…__report_pdf__run_20261230_182705__…`,
because it exported the comparable view and I exported the selected run. Same
endpoint, same size, different scope parameter.

**Counting the PDF's pages took three instruments and gave three answers**, on
one file, and it is worth the paragraph because only one of them is safe:

| probe over my exported PDF | reads |
|---|---|
| `grep -ao '/Type /Page'` | **5** |
| `grep -ao '/Type /Page[^s]'` | **0** |
| `grep -ac '/Type /Page$'` | **4** |
| `/Count` inside the single `/Type /Pages` node | **4** |

The bare pattern counts **5** because `/Type /Pages`, the node that *holds* the
pages, matches it — a probe counting the container as one of the things it
contains. The obvious repair, excluding a trailing `s`, reads **0** here, and
that is the more interesting failure: in this file each page object's line
*ends* at `/Type /Page`, so there is no character after it for `[^s]` to match.
It is `CLAUDE.md`'s rule about a probe with a required terminator, in a file
that happens to end its lines there.

The walk session reports that the same `[^s]` form reads **4** on its own
exported PDFs, which looked at first like a disagreement about the files. It is
not about the files at all. Run on **the one PDF above**, the same pattern gives
both answers depending only on what runs it:

```
grep -ao '/Type /Page[^s]' fhr.pdf          ->  0
python  re.findall(rb'/Type /Page[^s]', b)  ->  4      (b = the same bytes)
```

The mechanism, demonstrated rather than supposed: `re.match(rb'[^s]', b'\n')` is
**True** — in Python's regex `[^s]` matches a newline, so it consumes the line
break and finds the four page objects. Control, so that this is not a class that
matches everything: `re.match(rb'[^s]', b's')` is **False**. Line-based `grep`
never offers the pattern a newline to match, so it finds none. **A probe whose
answer depends on which tool runs it is not measuring the document.**

*(An earlier version of this paragraph attributed the other reading to a .NET
regex, because the session had used PowerShell elsewhere. That was a guessed
mechanism behind a correct conclusion, which is the failure `CLAUDE.md` warns is
hardest to catch, and it is corrected here with the demonstration above. The
engine is Python's.)*

`/Count`, inside the one `/Type /Pages` node, needs no terminator and no
exclusion, and it is the number both records should be read as claiming.

Three routes now agree on 4. That agreement is two readings of two files by one
session plus one export by another — **not four measurements**, and it is worth
saying so in the place where it would otherwise read as corroboration.

### 2.6 The record's own F11 caveat, confirmed independently

The record says neither pass is evidence about F11, because the guided Academic
path docks rigid. Read from this run's own files inside the running container,
not from the record and not from the source:

```
docker exec arenedocking-review-docking-pro-api-1 … .api_jobs.json  →  run_enable_flexible false,  enable_flexible false
config.yaml / config_master.yaml                                     →  run_enable_flexible: false
```

So both `Pose_Valid=True` values in §2.5 say nothing about F11 either, for the
same reason, and the caveat is the record's own and correct.

### 2.7 F11 — the gate's own run, with the red arm beside it

The record's F11 row says the guided walk is not evidence but the gate is, and
cites the gate's `first-hour` step. Here is that step run twice on this host,
same script, same driver file, two images — which is the pair §1.5 fixed in
advance:

| image | built | `scripts/first-hour-check.sh <image> <name>` | exit |
|---|---|---|---|
| `docking-pro:1.0.4-pre-f11` | 2026-12-29 00:33 UTC | fails at step 3: *"first-run/status says the shipped demo structure has NO binding site, so the guided wizard cannot leave step 2 … (F10)"* | **1** |
| `docking-pro:fhr-review` | this session, from 2a01b2f | all eight steps, `warfarin_S: Pose_Valid=True`, `aspirin: Pose_Valid=True not checked: stereochemistry preserved from input`, *"downloaded CSV header carries the pose-validity columns"* | **0** |

Both runs print *"Flexible docking stays ON"* and dock on the Run tab's
defaults, which is the condition the guided path never creates. So **F11's
symptom does not reproduce on a current image**, and the green run means
something only because the red one exists.

**Negative result, stated as the record states it.** That is one run, two
compounds, one structure. It is not a clearance of F11, and nobody may cite it
as one. What it does rule out is the specific failure the gate was written to
catch — a flexible-docked pose coming back `Pose_Valid=False` because
side-chain atoms were read as part of the ligand — on the image this session
built.

---

### 2.8 N1 — the guide contradicts itself, and this install settles which half is wrong

The record lists this as a smaller finding. It reproduces, and the walk through
§2.4 turns it from an inference into an observation. Both passages are on
`origin/main` in `CUSTOMER_INSTALL.md`, fifty lines apart:

> **If the app asks for an API key**, open `.env` in the install folder and copy
> the value of `DOCKING_PRO_API_KEY` into the box. … on Docker Desktop (Windows
> and Mac) a browser on the host arrives over Docker's own network instead, so
> the login card appears.

and, under the heading **`### Academic React API key`**:

> The desktop/SPA on loopback receives the key automatically via
> `/ui/client-config` — you do not paste it by hand.

**The first is what happens.** §2.4's S1 is that observation: Docker Desktop,
browser on the host, login card, key pasted from the install's own `.env`. So
the sentence in the section named for the tier the beta ships is the wrong one,
and it is the section a professor on Academic would read first.

---

### 2.9 I1 — the mark lands on every file, and the guide's remedy names the one file the product already unblocks by itself

The pack ships as a `.zip`, which is the project's own delivery format and not
my assumption: `docs/SHIPPING_RUNBOOK.md` passes
`--download-url https://<where the pack is>/docking-pro-pro-v1.0.6.zip`. A
professor's copy therefore arrives zone-marked and is extracted by File
Explorer.

**Measured, both arms, same six files and same extractor.** Arm A's zip carries
`[ZoneTransfer] ZoneId=3`; arm B's is identical and unmarked. Extraction goes
through `Shell.Application`'s `CopyHere` — the COM interface Explorer's own
*Extract All* drives, not .NET's `ZipFile`, which propagates nothing and would
have printed a clean result for the wrong reason.

| extracted file | arm A (marked zip) | arm B (unmarked, control) |
|---|---|---|
| `open.bat` | `ZoneId=3` | unmarked |
| `launch-silent.vbs` | `ZoneId=3` | unmarked |
| `start-windows.bat` | `ZoneId=3` | unmarked |
| `scripts/unblock-desktop-exe.ps1` | `ZoneId=3` | unmarked |
| `CUSTOMER_INSTALL.md` | `ZoneId=3` | unmarked |
| `VERSION` | `ZoneId=3` | unmarked |

Six of six marked, zero of six in the control.

**What the pack does about it, read from the shipped files rather than
supposed.** `launch-silent.vbs` calls `UnblockDesktopExe` immediately before
`sh.Run Quote(exe)`, and that runs `scripts\unblock-desktop-exe.ps1 -ExePath
<exe>` under `-ExecutionPolicy Bypass`, so the helper's own mark does not stop
it and the executable is unblocked automatically on every launch. That part is
right, and it is the part a reviewer expects to find missing.

**The defect is in the sentence written to rescue the professor.** The shipped
`CUSTOMER_INSTALL.md` says it twice, in the launch steps and again in the
troubleshooting table:

> If Windows shows **"Open File - Security Warning"** the first time, right-click
> `bin\Arene Docking.exe` → Properties → check **Unblock**, then double-click
> `open.bat` again.

1. **It names the one file the product already unblocks for itself.** By the
   time a professor could follow it, `UnblockDesktopExe` has done it.
2. **It does not name the file they double-click first.** `open.bat` is marked
   and nothing in the pack unblocks it — nor `launch-silent.vbs`, which is what
   the desktop shortcut runs. The sentence ends *"then double-click `open.bat`
   again"*, so it presents `open.bat` as the thing that will now work, having
   changed a different file.
3. **The remedy sits inside the thing it is meant to unblock.** The helper is in
   the extracted folder, is marked like everything else, and is reached only
   through `launch-silent.vbs`.

The repo's unshipped `unblock-desktop.bat` would not have helped: it passes no
path, so it falls back to the same two `Arene Docking.exe` candidates. **The fix
is one line of the guide** — the folder, or `open.bat`, rather than the exe —
with an `Unblock-File` sweep of the install root as the thorough version, which
no shipped script currently does.

**What this does not mean.** It does not mean the install is blocked: that
dialog has a *Run* button, and a professor who clicks it reaches a correct
launcher. **I did not drive the dialog.** That needs Explorer and a real
double-click, so whether Windows raises it for a marked `.bat` in this
configuration is not something I measured, and I am not claiming it. I do not
need to for this finding: the guide asserts the dialog happens, in its own words
above, and what I measured is which file carries the mark when it does. It is
not the file the guide names. **Anyone closing this must say which file they
unblocked.**

## 3. What could not be checked, and why

Each of these is an outcome, not a gap. Where the reason is "it would have
damaged something", that is said; where it is "I ran out of window", that is
said too.

**Not run, with the reason.**

- **I1 — the mark of the web. Ran after all, on six files rather than 1,358, and
  it turned into a finding about the install guide: §2.9.** The install itself
  was staged out of WSL with `cp -a`, so **no zip and no Explorer extractor were
  involved in it, and nothing in `C:\\AreneDocking-review` carries the mark at
  all** — that difference from a professor's download is real, and is why this
  had to be measured apart from the install. The separate measurement zipped the
  six launcher and doc files, not the whole 1.3 GB pack: zone propagation is per
  extracted file and does not depend on the archive's other members, and the
  unmarked arm is the control for exactly that. **The full-pack arm was
  attempted and failed on my own script** — it wrote the zip to `C:\\` root,
  which is denied — after taking and releasing a lock window at 20:13Z for
  nothing. So the *count* 43 of 43 remains the record's and not mine; what I
  checked is the behaviour and what the pack does about it.
- **`./start.sh`. Deliberately not run,** for the record's own reason: F12 is
  live at `start.sh:307,310` and it force-removes containers by name, including
  `docking-pro-api`, which is the owner's live container on this machine. Both
  records decline it; neither is evidence about it.
- **The Windows desktop app and `launch-silent.vbs`. Not launched.** `open.bat`
  is browser mode and that is the Academic route. §1.3 says what is known about
  the shipped binary and what is not.
- **The pack-A dead end itself. Not reproduced here, and it cannot be.** This
  review's packs are built from 2a01b2f, which contains the fix. §1.5's red arm
  reproduces F10's *server-side* half — `has_binding_site: false` after the
  structure is on disk — which is a control for "the gate can go red", not for
  "the wizard stops". **The walk's pack A is the only account of the dead end on
  a screen, and nothing here corroborates it.**
- **The record's own gate run on `2ca5346`. Not re-runnable.** A gate run is
  about the tree it ran on, and that tree is now `main`'s history rather than
  its tip. §2.10 runs the same gate on the tree this page lands in, which is a
  different question with the same command.
- **`update-from-pack.bat`.** Ships, is checked for existence by
  `assert-customer-pack`, not exercised by either record.
- **A real customer licence key, a second machine, a second user, SSO, GPU, Pro
  or Enterprise.** None is in an Academic pack.
- **Any accuracy claim.** Two ligands on the shipped demo is a plausibility
  check and nothing more. The redocking figure and the two unmet release floors
  are the owner's settled decision and are untouched here.
- **CI.** Off until 2027-01-01. Every check on this page ran on this machine,
  and the pull request carrying it will show a wall of red that no diff here can
  reach.

**Ran, but worth less than it looks.**

- **Every timing on this page.** Another session's container, `mc-ee3aa55c-suite`,
  was on the box through the build and the walk. The 14m10s build, the 39 s
  docking run and the 60 s tar load are therefore not measurements, and the
  walk's record has since said the same of its own 23-minute gate figure.
- **The three Linux desktop artefacts in arm 1** (§1.2). "A clean clone" on this
  machine still finds a populated `~/.cache/docking-pro/desktop-target`.

**Mine, not the product's.** Two harness faults cost time and are recorded so
that nobody reads them as findings: `wsl.exe -d Ubuntu -- bash /mnt/c/…` from
Git Bash had its path rewritten to `C:/Program Files/Git/mnt/c/…` and died at
exit 127 (fixed with `MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'`, controlled
both ways); and `cmd //c "open.bat"` with conversion suppressed started an
interactive `cmd` that read EOF and exited **0** without running the launcher —
nothing listened on 8000 and no `launch.log` was written, so an exit code of 0
meant nothing had happened.

---

## 4. The eighteen claims, in one place

Every row was registered in §2.0 before it was run. "Reproduces" means the
command ran here, from a named tree, and the output said what the record says.

| # | claim | outcome |
|---|---|---|
| B1 | one command builds and gates an Academic pack | **does not reproduce as stated** — exit 1 from a clean clone, exit 0 only with the main checkout's untracked Windows exe staged in, or with `--browser-only`. §1.2 |
| B2 | pack `.env` is Academic, no licence key | **reproduces** — `grep -c '^DOCKING_PRO_LICENSE_KEY=' .env` → 0, mode 600 |
| B3 | the build leaves mode-only `desktop/` changes | **reproduces** — `git status --porcelain` in the clone afterwards: nine files, all `desktop/start*.sh`, `git diff --summary` showing `mode change 100644 => 100755` on each and `9 files changed, 0 insertions(+), 0 deletions(-)` |
| I1 | 43 of 43 extracted files carry the mark of the web | **reproduces**, 6 of 6 rather than 43 of 43 — and the guide's remedy names the wrong file; §2.9 |
| I2 | build id = tar digest = running image | **reproduces** — all `sha256:0eb0e469…` |
| I3 | a non-version tag costs one WARNING line | **reproduces** |
| I4 | the owner's container is untouched | **reproduces**, with the mechanism in §2.3 |
| S1 | login card, key from the install's `.env` | **reproduces** |
| S2 | draft agreement, accept gated on the Privacy tab, tier line | **reproduces**, with a two-state control on the button |
| S3 | step 2 arrives with Continue disabled | **reproduces** |
| S4 | the button enables Continue, with the co-crystal line | **reproduces** — the claim the record's two passes rest on |
| S5 | `Library: 2 active compound(s).` | **reproduces** |
| S6 | `vina · exhaustiveness 4 · 5 poses · PLIP off` | **reproduces** |
| S7 | warfarin_S −10.822 above aspirin −6.378 | **reproduces** to three decimals |
| S8 | CSV 18,569 B / 48 / 32 / 2 rows; PDF 14,052 B, 4 pages | **reproduces** to the byte |
| T1 | the step-2 test is green on the fix and red without it | **reproduces**, both legs |
| F11 | the gate docks flexible and reports `Pose_Valid=True` | **reproduces**, with the red arm beside it |
| G1 | the gate printed PASS on the tree that landed | **not re-runnable on that commit**; §2.10 runs it on the tree this page lands in |

**What the record got right and what it did not.** Every screen it calls a pass
is a pass here, on a pack this session built, from a clone that had never seen
its branch. The one claim that does not survive contact is B1, and the record
contains the fact that undoes it: its own second deviation says it staged
`bin/Arene Docking.exe` from the main checkout, and this review is the
experiment that deviation implies. **The professor's first hour works. The
release process that puts it in a professor's hands does not yet work from a
clean checkout**, and `--browser-only`, the documented way past, ships a pack
whose desktop shortcut reports the app missing.

## 5. Suggested order, for whoever acts on this

Offered, not decided. Nothing here is fixed by this page.

1. **B1** — either build the Windows desktop app as part of the release, or make
   `--browser-only` the Academic default and stop shipping `launch-silent.vbs`
   with it. Today a lab's first pack depends on one untracked file on one
   machine.
2. **N1 and §1.4a** — three sentences in two shipped documents, all of them on
   the first screen an Academic professor reads: the API-key contradiction, the
   `START_HERE.md` that is not in the pack, and the **Pro** badge an Academic
   install cannot show.
3. **F9** — the draft agreement with counsel placeholders. Owner and counsel,
   not engineering.
4. **§1.4's five bare `docker compose` lines**, including the two that describe
   the desktop app's quit button as running `down` when it runs `stop`.
5. **F12** — `start.sh` force-removing containers it does not own. Not on the
   Windows route, so it blocks no professor, but it is the one destructive thing
   in the pack.
