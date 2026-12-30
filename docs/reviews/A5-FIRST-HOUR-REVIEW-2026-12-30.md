# Checking the first hour against the software

A review of the professor's-first-hour walk: for every step a walk records as
passing, re-run it and say whether it reproduces, with the command and what came
back. Written by session `local_75358e6e` on 2026-12-30, from
`origin/main` **78506e8**. This session reviews and **merges nothing** of anyone
else's; the only thing it merges is this page.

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
- Any other chat's pull request. #288, #296, #297, #298 and #299 were open while
  this was written and none of them is reviewed here.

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

### 1.2 The build

*(results — filled in from the run)*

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
reaches the message and not the merged copy*. **Not fixed here**: this review
touches no file outside `docs/reviews/`, to stay disjoint from the walk's own
branch, which edits the installation guide.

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

*(filled in once the walk's record exists on its branch)*

---

## 3. What could not be checked, and why

*(filled in at the end — "could not run" is an outcome, never a silent gap)*
