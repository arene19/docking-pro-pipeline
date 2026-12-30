# The professor's first hour, walked twice — 2026-12-30

Repeat of `docs/reviews/A5-FIRST-HOUR-2026-12-29.md`: same route, same screens, same
question. **Can a professor who downloads an Academic pack install it, dock something and
export a report, on the app's own screens, without help and without a workaround?**

The 2026-12-29 record could not answer that, for a reason it states itself: its F1 was that
`main` could not build a customer pack at all, and every step after F1 ran on a pack built
once that was fixed. A pass stitched together across a fix is not a pass. This file is two
passes, **one build each**, each walked from the downloaded zip to the exported report
without carrying anything over from the other.

Written by `local_21886eba-2ae8-431f-b708-bd00fdcbbef5`. Commit under test:
`78506e85494fe2980d661665f2389d7fcecbfa24`, which was `origin/main` when both packs were
built.

## What this is not

- **Not a science result.** No accuracy claim is made or re-measured here. The redocking
  figure settled on 2026-12-30 (52.6 %, 10/19) and the two unmet release floors are the
  owner's decision and are untouched.
- **Not a run against a real customer's licence key.** Academic ships without one; that is
  what makes an Academic pack buildable here at all. Nothing in this file says anything
  about paid-tier key handling.
- **Not CI.** CI is off until 2027-01-01. Every check below ran on this machine.

## The two deviations, stated before anything else

Both passes deviate from a real lab's download in exactly two ways, and both are recorded
here rather than buried, because a reader has to be able to discount them.

**1. The image is tagged `docking-pro:fhwalk`, not `docking-pro:1.0.4`.**
`scripts/update-customer.sh` defaults to `docking-pro:${VERSION}`, and
`docking-pro:1.0.4` is `MERGE_CHECK_DEV_IMAGE` — the image every other chat's
`scripts/merge-check.sh` run tests against. Building over it would have corrupted other
sessions' gates. The tag is the only difference, and the install path is unchanged by it,
which was checked rather than assumed:

- `scripts/set-env-image.ps1` leaves such a tag alone. Run in a scratch folder whose
  `VERSION` is `1.0.4`, all three arms, the third being what makes the other two mean
  anything:

  | `.env` names | printed | `.env` md5 | backups written |
  |---|---|---|---|
  | `docking-pro:1.0.4` | `matches VERSION 1.0.4; unchanged.` | UNCHANGED | 0 |
  | `docking-pro:fhwalk` | `WARNING: ... is not a docking-pro:<version> tag; left unchanged.` | UNCHANGED | 0 |
  | `docking-pro:1.0.3` | `docking-pro:1.0.3 -> docking-pro:1.0.4 (backup: .env.pre-upgrade.1.0.3....)` | REWRITTEN | 1 |

  So a non-version tag costs one `WARNING` line in `launch.log` and changes nothing else.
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
matters less than it reads: `open.bat` is browser mode and never launches that exe (see
pass 1 step 3).

---

# Pass 1

## 1.1 The build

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
the previous record unable to produce a single clean pass, and it is the reason this one
can.

Two things the build left behind that are worth naming, neither a defect:

- `git status` in the clone afterwards shows nine modified files under `desktop/`. They are
  **mode-only** (`100644` → `100755`, `9 files changed, 0 insertions(+), 0 deletions(-)`):
  `generate-tier-launchers` chmod'ing its own output. The pack is built from `78506e8`'s
  content unchanged.
- The holder script's own `commit:` line printed empty, so the build log does not name its
  commit. The commit is established instead by `git rev-parse HEAD` in the clone:
  `78506e85494fe2980d661665f2389d7fcecbfa24`.

### A bug in my own instrumentation, reported because it nearly cost a pass

The holder script's next step, zipping the pack, **failed and reported success**:

```
bash: line 5: zip: command not found
[holder] 16:51:02Z zip+copy exit: 0
```

The line was `echo "[holder] $(date ...) zip+copy exit: $?"` — the command substitution ran
first and `$?` reported `date`'s status. This is `CLAUDE.md`'s "CAPTURE `rc=$?` ON ITS OWN
LINE, BEFORE ANYTHING ELSE RUNS", broken in a script written the same hour by a chat that
had read it. It also retracts an earlier claim of mine: **WSL Ubuntu has neither `zip` nor
`unzip`**; an earlier probe reported rc 0 for both because the status I read belonged to
`wsl.exe`, not to `command -v`. Nothing in the pack or the install route needs `zip` —
`update-customer.sh` does not call it. The pack was zipped with `python3 -m zipfile`
instead.

## 1.2 The pack, before anything is installed

`release/docking-pro-academic-v1.0.4/` — 1.3 GB, 43 files, of which
`docking-pro-image.tar` is 1.2 GB.

```
DOCKING_PRO_USE_PREBUILT=true
DOCKING_PRO_IMAGE=docking-pro:fhwalk
DOCKING_PRO_TIER=academic
```

`grep -c '^DOCKING_PRO_LICENSE_KEY=' .env` → **0**. Correct for Academic: the tier carries
no licence key, which is why this pack builds with nothing from the owner.

Zipped the way a lab receives it (1,321,420,808 bytes), and the archive reads back:
51 members, 1,356,777,373 bytes uncompressed, `testzip` clean.
