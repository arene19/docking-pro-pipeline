# docking-pro-pipeline — working rules

A **constraint** says never do X; a **guard** says do X *this* way, because the other way fails
silently, and carries the command that makes it mechanical. **If you are adding to this file: a
guard that is not a command, a script or a check that fails loudly has not earned a line.**
Incidents, retracted wordings and the 2026-12-31 cuts are in
`docs/reviews/CLAUDE-MD-SHORTENING-2026-12-31.md` and
`docs/reviews/CLAUDE-MD-SHORTENING-2026-12-29.md`.

## The goal

**One professor installs the Academic pack and gets a believable docking result without help**
(owner, 2026-12-29). A pass runs from a clean install to an exported report, through the app's
own screens, with no workaround. `docs/reviews/A5-FIRST-HOUR-2026-12-29.md` is the walk to
repeat. After that comes selling to small labs.

- **Until it has passed twice, work only on what stops it.** Not now: new features, new review
  sweeps, or edits to this file other than corrections and deletions.
- **Spare usage is not a reason to start work:** asked to "find more to do", answer with the next
  step towards the goal. The owner naming a specific task overrides this section.

## Who decides

**There is no master chat** (owner, 2026-12-29): `scripts/merge-check.sh` does mechanically what
one checked by hand. **This section names no session id, and neither may its replacement:**
name the role, never the session.

- **One chat builds, and merges its own verified work** once the one command prints PASS; it owns
  its task, branch, PR, sequencing and continuation. No chat approves another's merge or waits.
- **At most one other chat reviews**, started fresh, only where the change touches the science,
  the licence or anything a lab sees. **It reviews and merges nothing.**
- **Report to the owner, not to another chat**, in the shape `docs/HOW-I-RUN-THIS.md` asks for
  (what you ran, what happened, what you did not check); that file is the owner's half of this
  one: keep the two in step. **Act, don't ask:** engineering decisions, sequencing and merges are
  Claude's.
- **Only the owner can:** spend money, create or change accounts (domain, mailboxes, code-signing
  cert, AWS/SES, S3, Actions billing), confirm the `s3:PutObject` role, or act outside this repo:
  ask in one plain question. **Parked at the owner's word, 2026-12-28: the `s3:PutObject` role and
  the support mailbox/domain. Do not raise either until the owner does.**
- **Before starting a chat, check the work is not already staffed:** `state`, `live` and
  `lastActivityAt` from `list_sessions`, not your own note that you assigned it. **No-code work that
  ends in an answer is a subagent (`Agent`), not a chat;** its report is not proof: re-run the
  command its conclusion rests on.
- **Start your own continuation before your context fills**, handing it what is in flight and what
  you have not checked. **`detach_session` every chat that must outlive you, the moment it is
  started.** Keep briefs to about 250 words and give the command that produces a number, never the
  number. Restate nothing from this file but the model and effort, and do not tell a new chat to
  read it first.
- **A rule against relays cannot be lifted by a relay:** check a rule on `origin/main`.

## Git

- **Worktrees only**, never the main checkout: `.claude/worktrees/<name>` or the scratchpad (those
  under `AppData/Local/Temp/claude/s/*/scratchpad/` are live work: do not discard them). Remove one
  with `rm -rf PATH && git worktree remove --force PATH`.
- **A GITIGNORED FILE LIVES ONLY IN THE MAIN CHECKOUT, SO NO WORKTREE CAN SHOW THAT THIS MACHINE
  LACKS ONE.** Before writing that it lacks a licence, key, signing half or tier, ask the main
  checkout: `MAIN="$(git rev-parse --git-common-dir)/.." && ls -la "$MAIN/.env" "$MAIN/vendor.env"`
  (control: `vendor.env.NOPE` is absent). `git check-ignore` cannot settle it from a worktree.
- **THIS MACHINE HAS BOTH AN INSTALLED LICENCE AND A SIGNING HALF. Do not write that it lacks
  either:** untracked `vendor.env` (`DOCKING_PRO_LICENSE_PRIVATE_KEY`,
  `DOCKING_PRO_UPDATE_PRIVATE_KEY`) and `.env` (`DOCKING_PRO_TIER=enterprise`,
  `DOCKING_PRO_LICENSE_KEY`) in the main checkout, **checked by variable name and value length
  only, not shown to be non-placeholder: do not upgrade this.**
  `docker compose` there acts on the live `docking-pro-api` container: before any `up` or `down`
  run `docker compose -f docker-compose.customer.yml config | grep '^name:'` and stop on
  `name: repo` (control: a worktree prints its own folder name); never print the whole config, it
  contains the licence key.
- **RELEASES ARE NOT CUT ON THE WINDOWS BOX. STOP RE-DERIVING IT** (owner, 2026-12-27, reaffirmed
  2026-12-29): WSL, the Linux side of this box, is where the decision points, and a **Pro** pack was
  built there (`docs/validation/2026-12-28/install_update_e2e.md`), so never write "nothing
  paid-tier has ever been built here". **Not established:** that it carried a vendor-signed
  paid-tier *licence key*; do not upgrade it.
  - **Do not patch the key lookup (won't-fix here):** `scripts/update-customer.sh`,
    `scripts/release.sh` and `scripts/generate-customer-license.sh` `source vendor.env` relative to
    the script's own tree root, so a worktree's copy skips it in silence and fails with *"set
    `DOCKING_PRO_LICENSE_PRIVATE_KEY` in vendor.env to sign <tier> keys"*: **which copy ran** is the
    cause, not a missing key.
  - **Do not ask the owner for the signing key or an exception to work in the main checkout, and
    do not copy a private signing key into a worktree** (`scripts/check_release_secrets.py`). **An
    Academic pack, which is what the beta ships, builds from a worktree with nothing from the owner.**
- **Never `git stash`** (the stack is shared across worktrees). **Merge commits only:**
  `gh pr merge --merge`, never squash, never rebase. **Never force-push. Never `--delete-branch`.
  Never delete a branch.**
- **Keep `docs/local-backup-2026-12-25/` out of the tree; do not stage
  `docs/UPGRADE_IMAGE_PIN_PROMPT.md`** (tracked: leave it, no `git rm --cached`).
- **Standing authorization (owner, 2026-12-27, widened 2026-12-28):** commit, push, open PRs and
  merge without asking, once verified.
- `.claude/hooks/git_guard.py` (PreToolUse; Bash and PowerShell) blocks stash, force-push, branch
  deletion, squash/rebase merges and `git commit` in the main checkout. Its matcher in
  `.claude/settings.json` and its tool check must agree: after changing either run
  `python -I .claude/hooks/test_git_guard.py`. **It is a backstop, not the rule.**

## Sharing the machine

One heavy run at a time across every chat. **Heavy means anything that loads the box** — a
container run, a host pytest leg, `docker build`, `docker export`, an image save.

- **Lock:** `C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock`, taken with `mkdir`, which
  fails if held. **Take the lock first, then check `docker ps`**, and take it and start your first
  container in one process. **Name every container `<job>-<session tag>`.** Release in a trap on
  EXIT/INT/TERM guarded by a flag set only on your own successful `mkdir` (`TaskStop` skips it).
- **Write the owner file with the helper, never by hand** (`LOCK_DIR` is required, no default):
  `LOCK_DIR=C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock bash C:/Users/Admin/AppData/Local/DockingProBuild/write-lock-owner.sh "<job>" "<local_… id>" <minutes> "<container-prefix->"`
  - From a subshell pass `$$`, your own **MSYS** pid, as arg 5, never a resolved Windows pid.
    `DRY_RUN=1` touches nothing.
  - Exits: **2** `LOCK_DIR` unset; **3** an `owner` file exists (replacing it needs `FORCE=1`, after
    reading it); **4** arg 5 is no live process: **you still hold the lock**, so fix the call and
    re-run, or release it.
  - `scripts/write-lock-owner.sh` is the tracked copy and callers invoke the live one; check:
    `diff <(git show origin/main:scripts/write-lock-owner.sh) C:/Users/Admin/AppData/Local/DockingProBuild/write-lock-owner.sh`
- **Never clear a lock you did not take:** tell the holder, whom the owner file names. **BEFORE
  JUDGING A LOCK STALE, READ THE OWNER FILE NOW:** stale needs ALL of no container with its prefix,
  `Get-Process -Id <the WINDOWS pid>` empty, and the clock well past its expected end, then THAT
  session's `state`, `isRunning` and `lastActivityAt`.
- **Queue:** a long job writes a ticket to `C:/Users/Admin/AppData/Local/DockingProBuild/suite.queue/`
  named `<unix-seconds>-<session>` (your APP SESSION ID: `get_session self`, first 8 hex), with a
  duration you correct in place. Others check it before `mkdir` and wait a cycle if an older ticket
  under 3 hours exists; wait on the epoch prefix, never the filename. A ticket may declare itself
  **not yet ready**: **anchor that test, and never write the sentinel in prose:**
  `grep -qiE '^READY:[[:space:]]*NOT YET'`.
- **Killing a runner does not kill its container or release its lock:** stop its containers by
  name, then remove your own lock; first check your waiter has not already acquired: `[ -s "$OUT" ]`.
- **`(unhealthy)` on a suite container is a probe that CANNOT PASS** (it hits `:8000/health`; a
  pytest container serves nothing), never a signal about the leg. **Read the probe, not the
  status:** `docker inspect --format '{{json .Config.Healthcheck}}' <image>`.
- **Never edit a script a shell is still running:** kill, edit, restart.

## Running the suite

- **Mount the tree at `/app`:** `-v <tree>:/app -w /app`; elsewhere splits the code from root files.
- **Baselines differ by location:** container main is clean (0 failed); host runs carry **154**
  known failing names. Never compare one to the other.
- **A HOST LEG CANNOT SEE THE API LAYER AT ALL:** 120 of the 154 fail on `import fcntl` at
  `src/docking_pro/api/job_store.py`. **A PR touching `server.py`,
  `job_store.py`, SCIM, desktop-auth or station-access cannot be turned red by a host run.**
  Re-check: `python -c "import fcntl"` raises here (control: `json` imports).
- **Place a host failure before calling it a finding:** `grep -n '<test name>'` over
  `BASELINE_AUDIT.md` in the user-level tools folder, then **read the traceback, not the
  summary line**.
- From Git Bash, `docker exec -e VAR=/path` is mangled unless **both** `MSYS_NO_PATHCONV=1` and
  `MSYS2_ARG_CONV_EXCL='*'` are set; that stops all conversion, so convert the host side of a
  `docker cp` or `-v` with `cygpath -w`.
- Serialize runs; give each leg a private `TMPDIR`/`TEMP`/`TMP`. **A targeted leg's pass count is
  evidence only about files you can PROVE were collected:** pair it with `--collect-only` or a
  per-file count.

## Merging

- **NOTHING MERGES UNTIL `bash scripts/merge-check.sh --session <id>` PRINTS PASS.** One command:
  tests, web, the customer image and its release gate, then the professor's first hour. Its suite,
  image and first-hour steps take the suite lock themselves; **`--only rules` and `--only web` take
  NO lock and are heavy anyway.** `--quick` and `--only` print *PARTIAL RUN*, never a pass; a stub
  run exits 3. **Merging on a FAIL means saying in the PR body which step failed and why it does
  not apply.**
- **WHO MERGES: THE CHAT THAT BUILT IT**, once PASS. Run `gh pr list --state open` first:
  **another chat's open PR is not yours to merge**, and yours does not wait behind it; whoever
  merges second re-verifies on the main the first one made.
- **Verify several of your own open PRs as ONE tree before merging any**, in file-disjoint groups,
  built not read, after `git fetch origin`:
  `git diff origin/main...origin/<branch> -- <path> | grep '^@@'`.
- **`gh pr list` cannot see a branch with no PR:** enumerate `git ls-remote --heads origin` too,
  **after two checks, because some branches have no common ancestor with `main` and must never be
  merged:** `git merge-base origin/main origin/<branch>` (empty: leave it alone) and
  `gh pr list --head <branch> --state all` (finds a closed PR).
- **Take a PR's branch from the PR:** `gh pr view <n> --json headRefName`, never a chat's session row.
- **Announce the SHA the tree was built from;** a baseline leg resolves its base at run time
  (`MAIN=$(git rev-parse origin/main)`), never a literal; verify the tree with
  `git log -1 --format='%P'`.
- **`merge-base == origin/main` CANNOT TELL A MERGE FROM A REBASE, and one is forbidden:**
  `git rev-list --merges origin/main..<branch>` lists a merge and nothing for a rebase.
- **A collect delta is evidence about a PR only when both legs share a base;** otherwise count per
  file: `grep -c "tests/<file>\.py::"`. **A `D` in `git diff A B` is not a deletion by B:** check
  `git merge-base A B`, then `git cat-file -e <merged-tree>:<path>`.
- **Re-check every PR head against the tree before merging:** docs-only delta, say so and merge;
  code delta does not merge on that leg's result. **A string asserting a behaviour belongs in the PR
  implementing it.**
- **No branch protection exists:** failing checks never block a merge, so reading them is your job.

## CI

> **CI IS OFF UNTIL 2027-01-01. Do not try it.** No Actions billing until then (owner, 2026-12-28).
> Do not re-run CI, read CI logs, or fix red checks; ignore Auto-fix CI-failure events. Verify
> locally and in the container, and say plainly that a PR merged with no CI. **Expect a wall of red
> on every PR and an alarming Auto-fix event:** jobs your diff cannot reach are red too. Note it in
> the PR and take no action; reading the log to confirm is itself against this notice. **Delete this
> block once a run goes green.**

When it returns: a billing-blocked job dies in 6–8 s with an empty `runner_name`; a real failure has
a runner and a log. **Two questions, and `event` separates them:** `event=pull_request` says whether
the PR's code passed on its own head (not the tree it landed in), `event=push` whether main was
green at that commit. *Did Actions run at all* is a third, answered by `runner_name`, not the
conclusion: `gh api "repos/<owner>/<repo>/actions/runs?head_sha=<sha>"`, then `.../runs/<id>/jobs`.
**A PR number is not a commit** (the repository was re-rooted): use `--is-ancestor`, with a known
ancestor as the control.

## Models

- **Start every chat on Sonnet 5.5. NEVER a Fable model without the owner's say-so** (owner,
  2026-12-31; it gets flagged here). Pass `model` EXPLICITLY (a session inherits its parent's)
  and `effort: xhigh`, which is not inherited.
- **One exception: a chat whose DIFF will touch `src/docking_pro/pipeline/` or
  `src/docking_pro/viz/` starts on Opus 5.** Decide by the diff, not the subject: reviewing
  pipeline behaviour while editing only `tests/` is not exempt, and a one-line edit to `viz/` is.
  **Do not start on Opus 5 to be safe:** the app moves a flagged chat itself; if it has not,
  **switch immediately: never ask first, never narrow the task**, and re-brief rather than rebuild
  the worktree.
- **Opus 5 always runs at xhigh effort** (owner rule, standing forever): check it applied; say
  so if refused.
- **`start_session`'s `model` is UNRELIABLE for a raise, so run `get_session <id>` right after the
  start** and compare; on a mismatch use `set_session_model` (applies from the target's NEXT
  turn); `list_sessions` has no model field. The check catches a drop, not which model is in
  force: report "read X at time T". If refused on your OWN session, the owner's model menu is the
  only path: say so.

## Guards: how to not be wrong

**Nearly every wrong statement this project has recorded was confidence from an artefact that
RESEMBLES the thing, instead of the thing.**

- **VERIFY, DO NOT RELAY** (your own prior claim included). **RUN IT, DO NOT REASON IT.**
- **Read AND RUN from `origin/main`:** `git show origin/main:<path>` before reporting any rule or
  code fact, and run from a detached worktree of it; for a past run, read the code AT THAT COMMIT.
- **A probe must be shown able to fail AND able to pass.** Guessed names return empty for the wrong
  reason: run a control that can find something, and `ls` before calling a file absent. Wrapped
  Markdown defeats a fixed-string grep (`tr -d '\r' | tr '\n' ' '` first); a length bound or required
  terminator needs a control that is long and unterminated. A mutation must change a VALUE, not
  an order; assert the EXACT SET flagged.
- **An empty `.py` parses.** Pair a compile sweep with a size floor and no pathspec (the pathspec
  is part of the instrument):
  `git ls-tree -r --long <ref> | awk '$5 ~ /\.py$/ && $4+0 < 40 {print $4, $5}'` (control: it
  prints the `__init__.py` markers). **`open(path, "w")` truncates before it validates its
  arguments:** write a temp file, then `os.replace`.
- **ANY LINE-ENDING CLAIM IS A CLAIM ABOUT BYTES:** `core.autocrlf` is `true`, so `git hash-object`
  on a working copy hashes CRLF and LF **identically**. Compare `git cat-file -p <ref>:<path>` with
  `cmp`, or `git cat-file -s` with `wc -c`; count CRs with `tr -cd '\r' | wc -c`, not `grep -c $'\r'`.
- **A MISSING REF OR PATH FAILS TOWARDS AN ANSWER:** `git rev-parse <ref>:<path>` on an absent path
  prints its argument. Ask `git cat-file -e <ref>:<path>`, and run `git rev-parse --verify <ref>`
  before `--is-ancestor`.
- **CAPTURE `rc=$?` ON ITS OWN LINE, BEFORE ANYTHING ELSE RUNS:** a pipe or a command substitution
  on the same line replaces the status (`runner.sh | tail` reports tail's; use `${PIPESTATUS[0]}`).
- **Quote a phrase, never cite a line number.**
- **A CALL-SITE LIST BELONGS TO THE SYMBOL IT WAS BUILT FOR:** run
  `git grep -n '\bthe_exact_symbol\b' origin/main -- 'src/**/*.py'` for the symbol you changed.
- **A peer's in-flight state, or a commit message, is not a fact about the tree:** re-derive on
  `origin/main` or attribute it ("per X"), and carry the attribution into any document you write.
  **A transcript grep is not a second source:** grep the CALL RECORD (`"name":"<tool>","input":`).
- **A CORRECTION THAT REACHES THE MESSAGE AND NOT THE MERGED COPY HAS NOT LANDED.** Sweep the
  tracked tree: `git grep -liE 'word1|word2' origin/main -- '*.md' '*.txt' '*.py'`, flatten each
  candidate (`tr -d '\r' | tr '\n' ' ' | sed 's/> / /g' | tr -s ' '`), `grep -o '<phrase>'` it,
  counting occurrences not files, with a control in the same loop. **The pass condition is NOT
  zero hits: ACCOUNT FOR EACH HIT** (never exclude `docs/reviews/`); do not narrow it to the file
  you are fixing; then diff your description of the fix against the committed text.
- **BEFORE ANY CLAIM ABOUT A TREE, AN IMAGE OR A BUILD, RUN `bash scripts/tree-stamp.sh --require-current` AND QUOTE ITS `TREE-STAMP` LINE.** It fetches `origin/main` itself and prints `behind=?` rather than a count it did not just check; exit 3 means the tree is behind or cannot say (4 with `--require-clean` when dirty). Add `--image <tag>` for an image: `older_than_head=yes` is all it can prove, and `revision=NONE` until the Dockerfiles carry a label. `scripts/merge-check.sh` stamps the tree first and refuses a full run on a stale tree (exit 76) or a dirty one (77), `nothing was run`; `--allow-behind` and `--allow-dirty` run anyway and the verdict says `(ALLOWED)`. A claim without a stamp is a claim about a stand-in: agents reported on worktrees behind `origin/main` and on images that were not the tree under review.

## How to report

- Lead with the result; cut the narration; **never cut the caveats.** One decision per closing
  question. **Report a finding with its negative result.** Retiring a test requires the reasoning
  stated.
- **Every published success rate carries an exact Clopper-Pearson 95% interval, estimator named.**
- **A demonstrated finding's reproduction belongs beside its note**, not in a scratchpad.
- **PR verification tooling is in the USER-level projects folder**, at
  `C:/Users/Admin/.claude/projects/C--Users-Admin-AppData-Local-DockingProBuild-repo/tools/`,
  never the repo's `.claude`.
