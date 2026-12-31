# Every finding on the board, and where it actually is — 2026-12-30

One list, so that nothing which would stop a professor's first hour is sitting in a
document instead of in the product. Written by the session that also made the fixes in
this PR.

**What this is not.** Not a master chat, not a gate, not a queue. It approves nothing and
nobody waits for it. Where a line says another session is carrying a finding, that is a
fact about commits in that session's own worktree, not permission granted to it or a
report relayed from it. Where a line says *fixed in this PR*, the fix is in this PR.

**How each line is derived.** Every status was re-derived at `origin/main` `2a01b2f`, with
the command in the line. Nothing here is taken from another session's report: where a
finding originates in someone else's note, the note is cited for *the finding* and the
*status* is re-derived here. Line numbers are quoted phrases wherever one would otherwise
be load-bearing, because a stale line number resolves to something that looks like an
answer.

Three sessions were live while this was written (`first-hour-walk`, `first-hour-review`,
`heldout-run` / `heldout-oversight`). A finding they hold is marked **carried**, with the
commit that shows it, and was left alone.

---

## 1. The professor's first hour — `docs/reviews/A5-FIRST-HOUR-2026-12-29.md` (F1–F17)

| # | What it is | State at `2a01b2f` | Where it is now |
|---|---|---|---|
| F1 | `main` could not build a customer pack | fixed before today | Two Academic packs built from a worktree in the 2026-12-30 walk |
| F2 | The pack ships two verification scripts that cannot run from a pack | **live** | **Fixed in this PR** — `scripts/verify-release-offline.sh` now refuses with a reason |
| F3/F4 | No `START_HERE.md` in an Academic pack; two shipped pages send the reader to it, and `FIRST_PAID_HOUR.md` is titled for Pro | live at `2a01b2f`, **fixed on `main` at `408283e`** | **Landed as PR #307** while this PR was queued — §6 |
| F5 | `BETA_SUPPORT.md` is an internal rollout playbook and `DUAL_TRACK.md` carries a maintainers section; both ship to customers | **live** | **Not carried.** Deferred — §4 |
| F6 | 19 links in shipped docs do not resolve inside a pack | **live** | **Not carried.** Deferred — §4 |
| F7 | Six scripts named by the pack's own files are not in it | **live, partly** | **Partly fixed in this PR**: `start.sh` no longer offers `./run_local.sh` when it is absent, and `scripts/docking-pro-run.bat` now ships. The rest are named only by the vendor sections of shipped docs — that is F5 |
| F8 | Browser mode asks for an API key no shipped page locates | fixed before today | `CUSTOMER_INSTALL.md` names `DOCKING_PRO_API_KEY` and why the card appears |
| F9 | The first screen after login is a draft legal agreement | **live** | **Owner and counsel.** Not engineering — §5 |
| F10 | The guided wizard dead-ends on its own demo structure | fixed | PR #302, `4956d9f` + `f268557` |
| F11 | With the Run tab's defaults every pose is reported implausible | code fix landed; coverage partial | `pipeline/pose_validity.py` drops `BEGIN_RES` blocks; `merge-check`'s first-hour step docks flexible and reported `Pose_Valid=True` on two compounds. One run of two compounds is not a clearance |
| F12 | `start.sh` force-deletes containers it does not own | **live** | **Fixed in this PR** — §3 |
| F13 | Every bare `docker compose` in the install guide fails in a pack | fixed in one file, **live in four others** | **Fixed in this PR** — §2 |
| F14 | The documented way to stop the app does not exist on Windows | fixed before today | Same `CUSTOMER_INSTALL.md` block |
| F15 | The Step 3 OS table in `CUSTOMER_INSTALL.md` is broken | **fixed before today** | `git show origin/main:CUSTOMER_INSTALL.md \| sed -n '54,58p'` — the three rows are contiguous |
| F16 | Three code paths seed a sample report pack that no longer exists | **live, four paths** | **Partly fixed in this PR** — §3 |
| F17 | The main checkout's compose project is `repo`, the live API's project | live, by design | A machine hazard, already a committed rule in `CLAUDE.md`; not a product defect |

## 2. The first-hour record of today — `docs/reviews/FIRST-HOUR-2026-12-30.md` (N1–N3)

| # | What it is | State | Where it is now |
|---|---|---|---|
| N1 | The install guide contradicts its own API-key fix in the Academic section | live at `2a01b2f`, **fixed on `main` at `408283e`** | **Landed as PR #307** — §6 |
| N2 | `open.bat` uses `timeout /t` for its retry delay, which fails under redirected stdin | **live** | **Fixed in this PR** — §3, with one leg that cannot be closed from a session: the *interactive* branch needs a real console, which means the owner double-clicking the file |
| N3 | The mark of the web lands on all 43 extracted files, while the guide names only the `.exe` | live, measured | Deferred — §4. A measurement, not yet a defect: the dialog itself has never been observed |

## 3. The review of that walk — `first-hour-review`, 2026-12-30 (unpushed branch)

That session writes `docs/reviews/A5-FIRST-HOUR-REVIEW-2026-12-30.md` and nothing else; it
states in the page itself that it fixes none of what it finds. Both of its product findings
were re-derived here before being acted on.

- **Its §1.4 — bare `docker compose` survives in pages other than the install guide.**
  Re-derived, and the sweep found *more* than the five it lists: the three
  `docker compose run --rm docking-pro` blocks in `docs/CLI_QUICKSTART.md` and
  `docs/BETA_SUPPORT.md`'s Streamlit log line are in the same class. **Fixed in this PR**,
  all of them.
- **Its §1.3 — the shipped `bin/Arene Docking.exe` is four days older than `desktop/`, and
  nothing checks its provenance.** Not re-derived here as to *which* commits matter, and not
  fixed: deferred, §4.

## 4. The held-out 58 oversight — PR #301 (F1–F7)

Docs-only PR; none of its seven findings is fixed by it, and `heldout-run`'s branch touches
none of the files they are about (`git diff --name-only origin/main...origin/claude/heldout-58-benchmark-f0a94c`).
The three that are about shipped code or a lab-facing page were re-derived here:

- **F2 — the publication surface will attach the wrong framing to a held-out figure by
  default.** Re-derived at `origin/main`: `scripts/publish_validation_results.py`'s
  `_rate_interval` reads `n_pass` / **`n_evaluated`** only; `RECEPTOR_UNIPROT` has **exactly
  one** key (`casf2013_core_subset20`), so `_set_breadth` returns `None` for any other set;
  and the caveat string asserts *"The evaluated complexes are not independent trials"*
  unconditionally — which is false for the held-out 58, one complex per protein system.
  **Not carried, not fixed here.** It publishes a figure that does not exist yet, and the
  wording belongs with whoever publishes it.
  **Fixed in #305**, which is that wording: both denominators are published and labelled,
  breadth is derived from the set file's own `protein_system`, and the caveat is derived
  from the set rather than hardcoded. The negative result stands - no mis-framed figure
  had been published, because the held-out figure had not reached this surface.
- **F3 — the lab-facing page does not disclose that the published 19 are the complexes the
  code was tuned against.** Re-derived: flattening `docs/VALIDATION_FOR_LABS.md` and
  counting `tuning|held-out|tuned against` returns **0** (control: `RMSD` is present).
  **Not carried, not fixed here**, same reason. **Fixed in #305**: the short version,
  Section 1 and Section 8 of `docs/VALIDATION_FOR_LABS.md` say it, and `docs/VALIDATION.md`
  too.
- **F7 — the silent-empty shape appears four more times in `benchmark_redocking` and
  reaches a rendered report.** Per PR #301; not re-derived here. **Not carried.**

F1 (two systems asserted rather than derived), F4, F5 and F6 (provenance fields: absent
keys, no thread count, a `root_fingerprint` that is the workspace path) are about the run's
own artefacts and are the run's to disclose.

## 5. The rest of the open PRs

- **#297** (accuracy oversight, docs only) — four record-keeping gaps and two owner items.
  One of the four is actionable by any chat and nobody holds it: `merge-check`'s PASS line
  `PASS: every step ran and passed` **is pinned by no test**, while every chat is told to
  read that line and ignore the exit code. Re-derived here:
  `git show origin/main:tests/test_merge_check.py | grep -c 'every step ran and passed'`
  returns 0; the control, `grep -c 'Safe to merge'`, returns a non-zero count. **Not carried.**
  Deferred below.
- **#299, #300** — corrections to the pose-selection pages, carried in their own PRs by
  `headroom-recount` and `selection-levers`. Nothing for this list.
- **#296, #288** — prompt text only; no findings.

## 6. What landed on `main` while this PR was queued, and what it did not

PR #307 merged at 19:17Z, and #299 and #300 with it; `main` is `408283e`. This branch was
then merged with current `main` (`a2016e1`) so the gate runs on the tree that lands rather
than on a base that moved underneath it.

**F3/F4 and N1 are now fixed on `main`, not carried.** Re-derived at `408283e`:

```
git show origin/main:scripts/update-customer.sh | grep -n 'START_HERE\|FIRST_PAID_HOUR'
git cat-file -e origin/main:docs/START_HERE_ACADEMIC.md
git show origin/main:CUSTOMER_INSTALL.md | grep -n -A3 'Academic React API key'
```

`docs/START_HERE_ACADEMIC.md` exists and is copied to pack-root `START_HERE.md` for
`academic`; `FIRST_PAID_HOUR.md` is out of the Academic docs array and stays in the paid
branch; both pointer pages now name `CUSTOMER_INSTALL.md` as the fallback; the build's
closing note is gated on the file rather than the tier. The Academic API-key paragraph no
longer says the key arrives automatically.

**The conflict that was predicted did not happen.** Three files are shared with #307 —
`CUSTOMER_INSTALL.md`, `docs/BETA_SUPPORT.md`, `scripts/update-customer.sh` — and
`git merge-tree --write-tree origin/main HEAD` returned 0, then the merge itself was clean.
The two changes are in different regions of each file, which is what disjointness by *hunk*
rather than by filename means. **Nothing in this PR duplicates #307**: against `408283e`
this branch's entire overlap is the Stop-services sentence, three `docker compose` commands
in the vendor triage block, and the `docking-pro-run.bat` copy — read it with
`git diff origin/main...HEAD -- CUSTOMER_INSTALL.md docs/BETA_SUPPORT.md scripts/update-customer.sh`.
So there was nothing to drop, and no second fix for one sentence.

**The shipped set changed, so the sweep was re-run on it.** Academic now ships a pack-root
`START_HERE.md` and no longer ships `FIRST_PAID_HOUR.md`. `docs/START_HERE_ACADEMIC.md`
gives no `docker compose` command at all — it names `open.bat` and
`update-from-pack.bat`, both of which the pack contains — so there is nothing of §2's kind
in it. After this PR's fixes, three bare `docker compose` strings remain in the Academic
set and each is accounted for rather than counted as clean:

| where | why it stays |
|---|---|
| `CUSTOMER_INSTALL.md:99` | the F13 explanation, quoting the form that fails on purpose |
| `docs/CLI_QUICKSTART.md` (§2's own paragraph) | the same, added by this PR |
| `docs/UPDATES.md:162` | inside *For vendors (release checklist)*, which is F5's territory, deferred below and now carried by #306 |

## Deferred, each with its reason

- **F5, F6 (tier-scoped doc content and 19 dead links).** Real, and nobody was carrying them
  when this list was written. Not folded in here: both are a sweep over every shipped page
  with a decision per page about what an Academic reader should see, and this PR is already
  five shipped pages wide. Neither stops a pass. **Now carried by PR #306**, which reports 44
  unresolved references rather than 19 — a link-only scan cannot see a page named in prose.
- **The stale desktop binary.** A provenance check needs a build-provenance record that
  nothing writes today, and releases are not cut on this box. Nothing in
  `update-customer.sh` or `assert-customer-pack.sh` asks how the binary was built; adding a
  check that compares it to *this* tree would fail every honest pack built from the release
  box.
- **N3 (the mark of the web).** Measured; the dialog has never been observed. Observing it
  needs a desktop session on the pack, not a code change.
- **F16's remaining references.** `scripts/update-customer.sh`'s `if [[ -d
  data/examples/sample_report_pack ]]` copy and `start.bat`'s seeding are inert (the
  directory is absent from the tree, the image and every pack), and `start.bat` is the
  developer flow that is deliberately not shipped. `demo_loader.load_demo_project` already
  handles the absence and is what the two passing walks relied on: left exactly as it is.
- **#301 F2/F3/F7 and #297's unpinned PASS line.** Not first-hour. Each is a change to a
  publication surface or to the gate's own tests, with a reader who is a lab rather than the
  professor installing the pack. **F2 and F3 now have an owner**: PR #305, opened after this
  list was written. #297's unpinned PASS line and #301's F7 still have none.
- **F9 (the draft agreement).** Owner and counsel.

---

## What this PR changes, and what was run

Five shipped pages, three shipped scripts, one launcher and one desktop string.

### The commands that fail in a pack

A pack ships `docker-compose.customer.yml` and no `docker-compose.yml`
(`git show origin/main:scripts/update-customer.sh | grep -n 'cp docker-compose'`), so a
bare `docker compose …` there answers `no configuration file provided: not found`.

| file | was | now |
|---|---|---|
| `docs/BETA_SUPPORT.md` | `docker compose ps` in the troubleshooting table; `logs docking-pro-api`; `--profile streamlit logs docking-pro` | all three carry `-f docker-compose.customer.yml` |
| `docs/UPDATES.md` | `docker compose down` in the Enterprise private-registry block | `-f docker-compose.customer.yml down` |
| `docs/CLI_QUICKSTART.md` | three `docker compose run --rm docking-pro …` blocks, and a description of the wrapper that omitted `-f` | the `-f` form, plus the wrapper described as it is (it resolves `COMPOSE_FILE` itself) and one paragraph saying why `-f` is not optional |

The sweep that found them, and its control:

```
for f in CUSTOMER_INSTALL.md docs/BETA_SUPPORT.md docs/DUAL_TRACK.md docs/CLI_QUICKSTART.md \
         docs/UPDATES.md docs/SCIENTIFIC_LIMITATIONS.md docs/VALIDATION_CHECKLIST.md \
         docs/TIER_COMPARISON.md docs/FIRST_PAID_HOUR.md; do
  git show "origin/main:$f" | grep -nE 'docker compose' | grep -v -- '-f ' | sed "s|^|$f:|"
done
# control: the same files, counting the lines that DO carry -f, is non-zero
```

The file list is the Academic tier's own: the base `docs=(…)` array in
`update-customer.sh` plus its `academic` branch, plus the pack-root `CUSTOMER_INSTALL.md`.

### Two pages that described the product wrongly

`CUSTOMER_INSTALL.md` and `docs/DUAL_TRACK.md` both said **Stop services** runs
`docker compose down`. It does not, in two ways: `docker_compose_down()` in
`desktop/src-tauri/src/lib.rs` runs `docker compose -f <resolved file> stop`, and its own
comment says why — *`stop`, not `down`*, so the API container is not deleted. Both pages
now say what the app does.

The same file's non-dev port-conflict dialog told the user to *"Run ./stop-desktop.sh or
docker compose down in the install folder"*. On Windows neither half works: no Windows stop
script ships (that is F14's other half) and the bare compose form fails as above. It now
names the Stop services choice and the `-f … stop` form for Windows, and `./stop-desktop.sh`
for Linux/macOS.

**What was verified about the Rust change, and what was not.** The edited literal was
extracted with its `format!` call into a standalone program and compiled with `rustc`: it
compiles and prints the three lines as intended. **The crate itself was not built** —
`merge-check` has no Rust step, and a cold `cargo check` in this worktree would be a full
build of the Tauri dependency tree. A string literal in an existing `else` branch is the
change; nothing else in `lib.rs` moved.

### `start.sh` no longer deletes containers it does not own (F12)

`reclaim_arene_ports()` removed **every** container publishing 8000 or 8501 and then force-
removed five fixed names unconditionally — `docking-pro-api` among them, which is the name
the vendor's own live container uses. It now reclaims only containers in this install's own
compose project (`docker compose -f "${COMPOSE_FILE}" ps -aq`) and reports anything else by
name instead of removing it. `preflight_ports` still fails closed when the port stays busy.

`tests/test_start_sh_port_reclaim.py` lifts the function out of `start.sh` and runs it
against a stub `docker`, so the test exercises the shipped text rather than a copy.

**Shown able to fail**, which is the whole point of a test about a deletion that should not
happen: the same driver run against the function as it stands at `origin/main` removes the
foreign id *and* all five names —

```
removals: ['a1b2c3d4e5f6', 'ffeeddccbbaa', 'docking-pro-api', 'docking-pro',
           'pro-docking-pro-api-1', 'academic-docking-pro-api-1',
           'enterprise-docking-pro-api-1']
```

— while after the fix it is `['a1b2c3d4e5f6']`, the one container the install owns. Note
which of the three tests catches that: `test_own_container_is_still_reclaimed` passes
against the defect too.

### `open.bat`'s retry delays survive a redirected stdin (N2)

Both loops used `timeout /t N /nobreak >nul`. Measured here, with the real
`%SystemRoot%\System32\timeout.exe` rather than Git Bash's coreutils `timeout` — which is
what a first attempt at this measured, and it answers a different question:

| form | under redirected stdin |
|---|---|
| `timeout /t 2 /nobreak >nul` | `ERROR: Input redirection is not supported`, `errorlevel=1`, returns in **0.02 s** |
| `timeout /t 2 /nobreak >nul 2>&1 \|\| ping -n 3 127.0.0.1 >nul 2>&1` | silent, returns in **2.04 s** |

`timeout` still runs first, so an interactive console keeps the interruptible form; `ping`
supplies the delay only when `timeout` refuses. This is a latent edge, not a live defect:
`launch-silent.vbs` uses `WshShell.Run`, which does not redirect the child's handles.

### The sample report pack is no longer looked for (F16, partly)

`start.sh`'s `seed_from_image` started one container per launch to extract
`data/examples/sample_report_pack` from the image. That directory was deleted on purpose in
`9a1f451` because it printed molecular weights that did not match the SMILES beside them,
and it is absent from the tree (`git ls-tree origin/main data/examples/`), from the image
and from every pack built since — so the container could only ever find nothing. Removed,
with the reason in the code. The config seeding beside it is untouched.

### The Windows CLI wrapper that the CLI page names (F7, partly)

`docs/CLI_QUICKSTART.md` tells a Windows reader to run `scripts\docking-pro-run.bat`, and
`update-customer.sh` copied only the `.sh`. The `.bat` now ships beside it.

### The pack's vendor-only verification script says so (F2)

`scripts/verify-release-offline.sh` runs pytest over four test files; a pack ships no
`tests/`. It now refuses with a line that says it is a vendor script and names
`scripts/assert-customer-pack.sh` as the pack's own check. It refuses with **exit 2**, not
exit 0: `scripts/release.sh` calls `verify-release.sh`, which calls this, and a vendor
checkout that had lost `tests/` must not read as a pass. Checked both ways — rc 2 in a
pack-shaped directory, and past the guard when a `tests/` directory is present.

## Reproducing the statuses in this list

```
git fetch origin
git log -1 --format=%H origin/main                 # the tree every line was derived from
git show origin/main:<path>                        # never the working tree
python -m pytest tests/test_start_sh_port_reclaim.py -q
```

For a status that says **carried**, the evidence is the other session's worktree, read
directly rather than asked for:

```
git -C .claude/worktrees/first-hour-walk-95451b log --format='%h %s' --name-only 2a01b2f..HEAD
git -C .claude/worktrees/first-hour-walk-95451b status --porcelain
```

Those commits were unpushed when this was written, so a `gh pr list` or a branch sweep
cannot see them, and a list built from either would have reported F3/F4 and N1 as unowned
and had two sessions fix them twice.

**And the limit of that evidence, which the session holding those commits pointed out and
which is worth more than the method it defends.** Part of what those two rows rested on was
that session's *uncommitted working tree* — `docs/BETA_SUPPORT.md` and
`docs/FIRST_PAID_HOUR.md`, modified and not committed. It resolved true: the edits landed in
#307. But a working tree is not a commitment. Had they been abandoned, this list would have
recorded a finding as owned by work that no longer existed, and no reader could have told,
because the artefact it cited would be gone. The committed shas beside them were the sound
half. The form a status like that should take is *claimed by X, not landed* — a claim about
a peer, attributed — followed by a re-derivation from `origin/main` once it lands, which is
what §6 is.
