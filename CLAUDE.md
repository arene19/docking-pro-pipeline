# docking-pro-pipeline — working rules

Standing rules, not suggestions. Set by the owner across nine chats.

**How to read this file.** A rule here is either a **constraint** (never do X) or a
**guard** (do X *this* way, because the other way fails silently). Guards carry the command
that makes them mechanical. The incident behind each one is a clause, not a story: retracted
wordings and full accounts are in `docs/reviews/CLAUDE-MD-SHORTENING-2026-12-29.md`, the
backlog note and the PR bodies, which cost nothing per turn. **If you are adding to this
file: a guard that is not a command, a script or a check that fails loudly has not earned a
line.** Prose asking the next chat to remember something has, repeatedly, not worked;
several rules here were broken by their own author hours after merging them.

## The goal

**One professor installs the Academic pack and gets a believable docking result without help**
(owner, 2026-12-29). A pass runs from a clean install to an exported report, through the app's
own screens, with no workaround. `docs/reviews/A5-FIRST-HOUR-2026-12-29.md` is the walk to
repeat. After that comes selling to small labs.

- **Until it has passed twice, work only on what stops it.** Not now: new features, new review
  sweeps, or edits to this file other than corrections and deletions.
- **Spare usage is not a reason to start work.** Asked to "find more to do", answer with the
  next step towards the goal. The owner naming a specific task overrides this section.

## Who decides

**Owner decision, 2026-12-29: there is no master chat.** Six of them cost about 30 % of
the project's usage with roughly half of that load-bearing, and the coordination layer is
where most of the wrong claims in `docs/reviews/` were first written down. What makes
retiring it safe is that `scripts/merge-check.sh` now does mechanically what a master
checked by hand — so read *Merging* before deciding something here is missing.
**This section names no session id, and neither may its replacement:** an archived session
cannot receive messages, so an id written here as an address outlives the chat and sends
every later one to a dead address. Name the role, never the session.

- **One chat builds, and merges its own verified work** once the one command prints PASS.
  It owns its task, its branch, its PR, its sequencing and its own continuation. No chat
  approves another's merge, and none waits for one to.
- **At most one other chat reviews**, started fresh, and only where the change touches the
  science, the licence or anything a lab sees. **It reviews and merges nothing.** More
  chats cost more than they find and start writing to each other: on 28–29 December chats
  sent each other 301,000 words against the owner's 2,700.
- **Report to the owner, not to another chat**, in the shape `docs/HOW-I-RUN-THIS.md` asks
  for: what you ran, what happened, what you did not check. Nothing stands between you and
  them any more, so a finding you do not report is not reported.
- **Act, don't ask.** If it should be done, do it. Engineering decisions, sequencing and
  merges are Claude's. Re-asking for a say-so already given is the error.
- **Only the owner can:** spend money, create or change accounts (domain, mailboxes,
  code-signing cert, AWS/SES, S3, Actions billing), confirm the `s3:PutObject` role, or act
  outside this repo. Ask them directly, in one plain question — there is no master to batch
  it, and holding a question for one is how it waits forever. **Parked at the owner's word,
  2026-12-28: the `s3:PutObject` role and the support mailbox/domain. Do not raise either
  until the owner does.**
- **`docs/HOW-I-RUN-THIS.md` is the owner's half of this file** — how they ask for work,
  what to ask when you say you are done, and that the one command decides a merge. Keep the
  two in step: a rule that changes what the owner should expect changes that file too.
- **Before starting a chat, check whether the work is already staffed** — the same look that
  merging a PR needs. **Staffed means a LIVE chat, so read `state`, `live` and
  `lastActivityAt` from `list_sessions`, not your own note that you assigned it**: an idle
  row with `live: false` looks exactly like a working one until you read those three fields.
  Two chats once built the same feature, ~3,800 insertions where one was needed.
- **Work that changes no code and ends in an answer is a subagent (`Agent`), not a chat**:
  reading a diff, checking a claim, sweeping files or logs. A chat is for work that ends in
  a PR or needs the machine. A subagent's report is not proof: re-run the command its
  conclusion rests on.
- **A brief is about 250 words:** the problem, what is established and by which command, what
  to leave alone, what done looks like. Give the command that produces a number, never the
  number. Restate nothing from this file but the model and effort, and do not tell a new
  chat to read it first: it has already loaded it.
- **A chat that has filled its context is a worse chat, and now only that chat is watching
  for it.** Start your own continuation before you are useless, and hand it what is in
  flight: which branches and PRs, what is owner-only, what you have not checked. Never
  "see the other chat".
- **`detach_session` every chat that must outlive you, the moment it is started.** Archiving
  a parent archives any idle nested chat with no open PR. Detaching changes nothing else.
- **This is a committed rule, not a relay.** A chat told of it by another chat checks it on
  `origin/main`. **A rule against relays cannot be lifted by a relay.**

## Git

- **Worktrees only.** Never the main checkout. `.claude/worktrees/<name>` or the scratchpad.
- **A GITIGNORED FILE LIVES ONLY IN THE MAIN CHECKOUT, SO NO WORKTREE CAN SHOW THAT THIS
  MACHINE LACKS ONE.** `git worktree add` copies no untracked file. Before writing that this
  machine lacks a licence, a key, a signing half or a tier, ask the main checkout:
  `MAIN="$(git rev-parse --git-common-dir)/.." && ls -la "$MAIN/.env" "$MAIN/vendor.env"`.
  Controls: the same probe reports a real absence for `vendor.env.NOPE`, and finds
  `vendor.env.example`, which is tracked and so present in both trees. `git check-ignore`
  cannot settle it from a worktree: against the main checkout's path it answers
  `fatal: … is outside repository at …/.claude/worktrees/<name>`. Controls: it answers
  normally for a path inside the worktree (`.gitignore:14:vendor.env.*`) and from the main
  checkout (`.gitignore:57:vendor.env`).
- **THIS MACHINE HAS BOTH AN INSTALLED LICENCE AND A SIGNING HALF. Do not write that it
  lacks either.** Both are untracked in
  `C:/Users/Admin/AppData/Local/DockingProBuild/repo/`: `vendor.env` (330 bytes;
  `.gitignore` 13, 14, 57) sets `DOCKING_PRO_LICENSE_PRIVATE_KEY` (44 characters) and
  `DOCKING_PRO_UPDATE_PRIVATE_KEY`; `.env` (`.gitignore` 7, 8, 55) sets
  `DOCKING_PRO_TIER=enterprise` and a 148-character `DOCKING_PRO_LICENSE_KEY`. **Verified by
  variable name and value length only. Nobody has shown that either is not a placeholder, or
  mints or verifies anything: do not upgrade this.**
  - **`docker compose` there acts on the live `docking-pro-api` container**: same project
    (`repo`) and same service, resolved as `enterprise` on `docking-pro:1.0.4-dev`. Before
    any `up` or `down`, run
    `docker compose -f docker-compose.customer.yml config | grep '^name:'` and stop on
    `name: repo` (control: a worktree prints its own folder name). Never print the whole
    config: it contains the licence key.
- **RELEASES ARE NOT CUT ON THE WINDOWS BOX. STOP RE-DERIVING IT** — but do not restate that
  as "nothing paid-tier has ever been built here", which is false. Owner decision 2026-12-27,
  reaffirmed 2026-12-29: the Windows box is not the release box. (It went uncommitted for a
  time and four chats re-derived it: **an owner decision that is not in the tracked tree is
  not one the next chat can read.**)
  - `docs/validation/2026-12-28/install_update_e2e.md` (#134) records a **Pro** pack installed
    and docked on here, a second built by `update-customer.sh 1.0.5 --tier=pro` **on WSL, from a
    worktree**, and an update manifest signed with the real vendor key. **WSL is the Linux side
    of this box, so that is where the decision points**, not a breach of it.
  - **Not established, and do not upgrade it:** whether that 1.0.5 pack carried a vendor-signed
    paid-tier *licence key*. The record does not say, and `assert-customer-pack` is not shown to
    check: it passed that pack with no Windows exe and with Linux bins named 1.0.4.
  - A run against a key a real customer holds has still not happened. The two-tier render is
    a different thing and is covered: #237 arms an in-process Ed25519 issuer in `conftest` and
    takes the tier away with `DOCKING_PRO_FORCE_DOWNGRADE=1`, no key needed.
  - **Do not patch the key lookup: won't-fix here.** `scripts/update-customer.sh:216`,
    `scripts/release.sh:147` and `scripts/generate-customer-license.sh:64` each run
    `cd "$(dirname "$0")/.."` and then `source vendor.env` only if `[[ -f vendor.env ]]`, so
    the name resolves against **the script's own tree root**. A worktree's copy skips it in
    silence and fails later with *"set `DOCKING_PRO_LICENSE_PRIVATE_KEY` in vendor.env to
    sign <tier> keys"*. The cause is **which copy of the script ran**, not a missing key,
    not an owner block and not an unanchored path; adding
    `SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"` is a no-op.
  - **Do not ask the owner for the signing key, the private half, or an exception to work in
    the main checkout**, and do not copy a private signing key into a worktree:
    `scripts/check_release_secrets.py` exists to keep that value out of packs.
  - **An Academic pack builds from a worktree today, with nothing from the owner**, and
    Academic is what the professor beta ships: `if [[ "${tier}" == "academic" ]]` writes
    `.env` with no `DOCKING_PRO_LICENSE_KEY`, and `--maintenance-end` is required only under
    `[[ "${ALL_TIERS}" -eq 1 || "${CUSTOMER_TIER}" != "academic" ]]`.
- **Never `git stash`.** The stack is shared across every worktree.
- **Merge commits only:** `gh pr merge --merge`. Never squash, never rebase.
- **Never force-push. Never `--delete-branch`. Never delete a branch.**
- **Keep `docs/local-backup-2026-12-25/` out of the tree**: it is a gitignored backup
  holding a second copy of `docs/UPGRADE_IMAGE_PIN_PROMPT.md`. **Do not stage that file
  either: the hook refuses it.** It has nonetheless been tracked since `99c1d9e`, so leave
  the tracked copy in place and do not `git rm --cached` it.
- Remove a worktree: `rm -rf PATH && git worktree remove --force PATH`.
- **Standing authorization (owner, 2026-12-27, widened 2026-12-28):** commit, push, open
  PRs and merge without asking, once verified. Never ask the owner about a merge in any
  form: verify, merge, report.
- Scratchpad worktrees under `AppData/Local/Temp/claude/s/*/scratchpad/` are live work,
  not leftovers. Do not discard them.
- `.claude/hooks/git_guard.py` is a PreToolUse hook that blocks the above mechanically in
  both the Bash and PowerShell tools; it is quote- and heredoc-aware. The matcher in
  `.claude/settings.json` and the tool check in the script must agree. After changing either
  run `python -I .claude/hooks/test_git_guard.py`, which tests dispatch as well as the
  parser. **It is a backstop, not the rule.**

## Sharing the machine

One heavy run at a time across every chat. **Heavy means anything that loads the box** —
a container run, a host pytest leg, `docker build`, `docker export`, an image save. Not
reading files.

- **Lock:** `C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock`, taken with `mkdir`,
  which fails if held. **Take the lock first, then check `docker ps`** — the other order
  starts you in the gap between another chat's containers.
- **Take the lock and start your first container in one process.** The gap is where a
  third chat cuts in.
- **Write the owner file with the helper, never by hand.** `LOCK_DIR` is required and has no
  default:
  `LOCK_DIR=C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock bash C:/Users/Admin/AppData/Local/DockingProBuild/write-lock-owner.sh "<job>" "<local_… id>" <minutes> "<container-prefix->"`
  - From a subshell pass `$$`, your own **MSYS** pid, as arg 5, and let the helper translate
    it. Never pass an already-resolved Windows pid: it is recovered with a note on stderr,
    unless it happens to equal a live MSYS pid, when the file is written confidently wrong
    and nothing reports it.
  - **To try it, use `DRY_RUN=1`**: it prints what it would write and touches nothing.
  - Exits are deliberate, not a broken helper: 0 on success; **2** if `LOCK_DIR` is unset;
    **3** if an `owner` file is already there (replacing one, your own included, needs
    `FORCE=1`; read it first, because the text you destroy may be a live holder's only
    identification); **4** if arg 5 translates to no live process in either namespace. **On
    a 4 you still hold the lock**: fix the call and re-run, or release it; do not proceed
    with no owner file.
  - `scripts/write-lock-owner.sh` is the tracked copy, and callers invoke the live one
    above. Two copies drift, so check (verified able to pass and to fail):
    `diff <(git show origin/main:scripts/write-lock-owner.sh) C:/Users/Admin/AppData/Local/DockingProBuild/write-lock-owner.sh`
- **Name every container `<job>-<session tag>`.** Without `--name`, Docker invents
  `elated_montalcini`, which ties to no lock and no chat, and the third staleness
  condition becomes decorative.
- **Never clear a lock you did not take.** Tell the holder, whom the owner file names. A lock
  released and retaken looks identical to one long hold, and an overrunning window looks
  exactly like a dead one.
- **BEFORE JUDGING A LOCK STALE, READ THE OWNER FILE NOW, not from an earlier read.**
  `[ -d "$LOCK" ]` says only that SOMEBODY holds it, and a cached pid may belong to a holder
  who has gone. Stale needs ALL of the file's three conditions (no container with its
  prefix, `Get-Process -Id <the WINDOWS pid>` empty, the clock well past its expected end)
  and then THAT session's `state`, `isRunning` and `lastActivityAt`. Telling the holder is
  still the only action.
- **Release in a trap on EXIT/INT/TERM, guarded by a flag set only on your own successful
  `mkdir`** — so a dying run neither strands the lock nor releases someone else's.
  **`TaskStop` does not run the trap** (confirmed empirically), so a trap is not a guarantee.
- **Queue:** the lock is a race and the longest job starves — one chat polled 90 minutes and
  never won. A long job writes a ticket to
  `C:/Users/Admin/AppData/Local/DockingProBuild/suite.queue/` named `<unix-seconds>-<session>`;
  others check it before `mkdir` and wait a cycle if an older ticket under 3 hours exists.
  - **Gate your acquire on the queue.** A waiter that only loops `mkdir` honours nothing.
  - **Wait on the epoch prefix, never the filename.** Identity in a name is how three
    waiters mis-read a re-tag.
  - **Tag with your APP SESSION ID** (`get_session self`, first 8 hex) — never a
    scratchpad, transcript or worktree id. All three were in use once and resolved to nothing.
  - **Carry a duration and correct it in place.** A 45-minute estimate on a 13-minute job
    sent the master chasing a phantom failure.
  - A ticket may declare itself **not yet ready**, holding a place without starving anyone.
  - Re-tag only by stopping the waiter, removing the ticket and restarting on the new path,
    in one step.
  - **THE TICKET GATE RUNS BEFORE THE LOCK TEST, so a deferring waiter never learns the lock
    is free.** A holder that releases while you are deferring costs you **up to a full
    cycle**, during which anyone who tests the lock wins. Re-read the tickets AND the lock
    in the same cycle, and treat a vanished blocker as immediately actionable rather than
    waiting out the sleep.
  - **Ticket age DOES decide the order, provided every waiter reads the tickets correctly.**
    Standing off does not lose you the window, and `ORDER-from-master.txt` is not merely
    advisory against a racing waiter; what loses it is a misread ticket, next.
  - **Anchor the readiness test, and never write the sentinel in prose.** Use
    `grep -qiE '^READY:[[:space:]]*NOT YET'`, never `grep -qi "READY: NOT YET"`, which
    matches a ticket that merely *discusses* the sentinel, so a ready waiter is skipped.
    Controls, both verified: a file whose only line is `READY: NOT YET` reads 1 unanchored /
    1 anchored, and `I removed the READY: NOT YET string from my prose` reads **1 unanchored
    / 0 anchored**. **Keep the literal string out of your ticket's prose too**: that
    protects every waiter that still has the bug.
- **Killing a runner does not kill its container or release its lock.** `docker run`
  outlives the shell that started it, and a `kill -9` runs no trap. After killing your own
  runner: stop its containers by name and remove your own lock, in that order. **Check
  whether your waiter has already acquired before you kill it** — `[ -s "$OUT" ]` answers
  it.
- **`(unhealthy)` on a suite container is a probe that CANNOT PASS, never a signal about the
  leg.** Every image this project builds probes `http://127.0.0.1:8000/health`, and a
  container running `python -m pytest` serves nothing, so it fails by construction;
  `docking-pro-api` beside it at `healthy` is what makes it look diagnostic. **Read the
  probe, not the status** (the tell is the port):
  `for i in $(docker images --format '{{.Repository}}:{{.Tag}}' | grep '^docking-pro'); do docker inspect --format "$i {{json .Config.Healthcheck}}" "$i"; done`
- **Never edit a script a shell is still running.** Bash reads lazily by byte offset and
  will resume at a stale one, executing garbage with plausible output. Kill, edit, restart.
- Label every timing run with whether it ran alone. A run overlapping a foreign container
  is not a measurement.

## Running the suite

- **Mount the tree at `/app`:** `-v <tree>:/app -w /app`. Anywhere else splits the code from
  the project-root files, and `tests/conftest.py` refuses to start when that makes the suite
  a customer production deployment.
- Under pytest, `docking_pro` resolves to the copied tree, not the image's `/app/src`;
  conftest shadows it.
- **Baselines differ by location:** container main is clean (0 failed); host runs carry
  **154** known failing names. Never compare one to the other.
- **A HOST LEG CANNOT SEE THE API LAYER AT ALL, on either side of a comparison.** **120 of
  the 154 (78 %) are every API-layer test**, failing on `import fcntl` at
  `src/docking_pro/api/job_store.py:5`, which `api/server.py` imports. **So a PR touching
  `server.py`, `job_store.py`, SCIM, desktop-auth or station-access cannot be turned red by
  a host run.** Re-check the cause: `python -c "import fcntl"` raises here (control: `json`
  imports).
- **Place a host failure before calling it a finding**: `grep -n '<test name>'` over
  `BASELINE_AUDIT.md` in the user-level tools folder, which names all 154 with their cause
  as of `85cd075`; a name in it is a candidate cause, not a certainty. **Then read the
  traceback, not the summary line:** that one import is a collection `ERROR` at module level
  and a `1 failed` inside a test body, so `1 failed, 600 passed` reads exactly like a real
  assertion failure. "Identical on both branches" is what an unrunnable import predicts.
- From Git Bash, `docker exec -e VAR=/path` is mangled unless **both** `MSYS_NO_PATHCONV=1`
  and `MSYS2_ARG_CONV_EXCL='*'` are set. **They then suppress conversion for every
  argument**, so the host side of a `docker cp` or `-v` must convert itself with
  `cygpath -w`.
- Serialize runs; give each leg a private `TMPDIR`/`TEMP`/`TMP`.
- **A targeted leg's pass count is evidence only about files you can PROVE were collected.**
  A file that imports but collects nothing contributes zero silently and the aggregate is
  identical. If the question is "did my thing run" rather than "did anything break", pair
  it with `--collect-only` or a per-file count.
- **A fixture modelling one of two real layouts tests the fixture.** 23 green tests missed a
  gate that would have refused every honest Windows pack built here.

## Merging

- **NOTHING MERGES UNTIL `bash scripts/merge-check.sh --session <id>` PRINTS PASS.** One
  command: tests, web, the customer image and its release gate, then the professor's first
  hour against the shipped image. 15–25 minutes. Its suite, image and first-hour steps take
  the suite lock themselves and refuse to run while another chat holds it; **`--only rules`
  and `--only web` take NO lock and are heavy anyway** — a host pytest leg and
  `npm ci && npm run build`. `--quick` and `--only` are for mid-work and print
  *PARTIAL RUN*, never a pass; a stub run exits 3. It is tested both ways by
  `tests/test_merge_check.py` (26 tests, no machine needed), because a gate nobody tested
  is a rumour. **Merging on a FAIL means saying in the PR body which step failed and why it
  does not apply** — the thing #172 would have needed, which nothing asked for over 15 hours
  and 72 merges.
- **WHO MERGES: THE CHAT THAT BUILT IT, once the one command above prints PASS.** There is
  no master to hand it to and none to wait for. Run `gh pr list --state open` first anyway:
  **another chat's open PR is not yours to merge**, and yours does not wait behind it. Where
  two open PRs touch the same files, the two chats settle it between themselves — whoever
  merges second re-verifies on the main the first one made.
- **More than one of your own open at once: verify them as ONE tree before merging any**,
  batched by file-disjoint groups, for the reason the next rule gives. That is the part of
  the master's job that was real, and it moved to you, not away.
- **Verify a batch merged together, before merging any of them** — only the first merge
  lands on the main each was verified against. Batch by file-disjoint groups.
- **Check disjointness by building the tree, not by reading**, after `git fetch origin`
  immediately beforehand. A brief says which files a chat was *given*; the diff is what it
  changed. `git diff origin/main...origin/<branch> -- <path> | grep '^@@'` settles it in
  seconds. Hunks reported ~350 lines apart were four lines apart inside one if/elif.
- **`gh pr list` cannot see a branch with no PR**, so no tree built from it can either.
  Enumerate `git ls-remote --heads origin` too and merge unpublished branches explicitly,
  **after two checks, because some of them have no common ancestor with `main` and must
  never be merged**: `git merge-base origin/main origin/<branch>` — empty means pre-re-root,
  leave it alone (control: a live branch returns a sha) — and
  `gh pr list --head <branch> --state all`, which finds a closed PR that `--state open`
  hides. Known pair: `fix/plip-typed-contact-figures` (#3, `80ce35d`) and
  `fix/pc-science-handoff-sync` (#2, `431168c`), both CLOSED.
- **Take a PR's branch from the PR:** `gh pr view <n> --json headRefName`, never a chat's
  displayed session row. `gh pr list --head <branch> --state all` returning nothing is a
  cheap check that a branch is not merge-bound at all.
- **Announce the SHA the tree was built from.** Re-fetching catches a branch that moved
  before the check; nothing catches one that moves during it.
- **Register the base commit beside any pre-registered count.** A count that matches its
  prediction feels like confirmation: one leg matched 3989/61/0 exactly and was unusable,
  sixteen PRs having landed during its queue wait.
- **A baseline leg resolves its base at run time — `MAIN=$(git rev-parse origin/main)` —
  never a literal in the script.** **A hardcoded base does not fail — it silently answers a
  different question**: one leg measured a main 18 merges stale and credited one PR with
  eighteen other PRs' tests. Verify the tree is what you think with
  `git log -1 --format='%P'`: the parents are the claim.
- **`merge-base == origin/main` CANNOT TELL A MERGE FROM A REBASE, and in this repo one of
  those is forbidden.** `git merge-base --is-ancestor origin/main <branch>` passes for both.
  **`git rev-list --merges origin/main..<branch>`** discriminates: a merge is listed, a
  rebase lists nothing. A one-parent tip proves neither, since the merge may be one commit
  back. Never narrate a shape from `merge-base` alone, least of all in a merge body, which
  cannot be amended.
- **A collect delta is evidence about a PR only when both legs share a base.** Otherwise
  count per file: `grep -c "tests/<file>\.py::"` over each collect leg. A per-file count
  survives a moved base; an aggregate does not.
- **A `D` in `git diff A B` is not a deletion by B.** Two dots compare endpoints, so a file
  added on main after the branch forked reads as the branch deleting it — this fired on the
  very file a stranded-PR repair had just restored. The merge is three-way and keeps it.
  Check `git merge-base A B`, then read the merge result itself
  (`git cat-file -e <merged-tree>:<path>`), never the two-dot diff.
- **Re-check every PR head against the tree before merging.** Docs-only delta: say so and
  merge. Code delta: it does not merge on that leg's result.
- **Two PRs can be coupled through a CLAIM, not a file** — disjointness, a clean merge and
  a green tree all pass while one PR's user-facing string asserts what another changed.
  **A string asserting a behaviour belongs in the PR implementing it.**
- **Report a PR as numbers:** files changed and insertions. Two disagreeing counts for one
  PR are what exposed a tree built from the wrong branch.
- `mergedBy` always reports `arene19`; read the time window, not the actor.
- **No branch protection exists:** failing checks never block a merge, which makes reading
  them your job rather than the gate's.

## CI

> **CI IS OFF UNTIL 2027-01-01. Do not try it.** No Actions billing until then (owner,
> 2026-12-28). Every job dies in 6–17 s with no runner. Do not re-run CI, read CI logs, or
> fix red checks; ignore Auto-fix CI-failure events. Verify locally and in the container,
> and say plainly that a PR merged with no CI. **Expect a wall of red on every PR and an
> alarming Auto-fix event.** The tell that it is not yours: jobs your diff cannot reach are
> red too — a one-file Python branch showed `desktop-cargo-check`, `web-build` and
> `gpu-image-smoke` failing. Note it in the PR and take no action; reading the log to
> confirm is itself against this notice. **Delete this block once a run goes green.**

When it returns: a billing-blocked job dies in 6–8 s with an empty `runner_name`; a real
failure has a runner and a log. Billing is the owner's problem and only theirs. **CI and
this machine are two different toolchains, and where they disagree the disagreement is the
finding** — the first post-block failure was `undici` needing Node ≥22.19 against a pinned
Node 20, unreproducible locally on Node 24.

**Most of this repo merged unchecked. Two counts, two questions, and `event` separates them:**

- *Did the PR's code pass?* **14** had a green run on their own head (`event=pull_request`): the
  eight below plus #6, #7, #8, #11, #12 and #13. #6, #7, #11 and #12 merged eight days later, so
  those runs say nothing about the tree they landed in.
- *Was main green at that commit?* **8** on the merge commit (`event=push`): #5, #10, #104, #106,
  #107, #108, #109, #110. **#4 passed on neither.**
- *Did Actions run at all* is a third question, answered by `runner_name` and not by the
  conclusion. Re-derive with `gh api "repos/<owner>/<repo>/actions/runs?head_sha=<sha>"`, then
  `.../runs/<id>/jobs`.
- **A PR number is not a commit, and a merge is not evidence that the merge is in your
  history:** the repository was re-rooted, and #1's merge commit `681c91a` is NOT an ancestor of
  `main`. Use `--is-ancestor`, with a known ancestor as the control.

## Models

- **Every chat starts on the newest model, masters included** (owner, 2026-12-29). Pass `model`
  EXPLICITLY, because a session inherits its parent's, and `effort: xhigh`, which is not
  inherited.
- **One exception: a chat whose DIFF will touch `src/docking_pro/pipeline/` or
  `src/docking_pro/viz/` starts on Opus 5**, because the bio safety classifier stops newer
  models there. Decide by the diff, not the subject: reviewing pipeline behaviour while editing
  only `tests/` is not exempt, and a one-line edit to `viz/` is.
- **Do not start on Opus 5 to be safe.** Flags have also hit chats that touched neither folder,
  so they cannot be predicted, and the app moves a flagged chat to Opus 5 itself. If it has
  not, **switch immediately: never ask first, never narrow the task**, and re-brief rather than
  rebuild the worktree.
- **Opus 5 always runs at extra high effort** (owner rule, standing forever). Check it applied;
  say so if refused. Every handover prompt restates this.
- **`start_session`'s `model` is UNRELIABLE for a raise, so run `get_session <id>` right after
  the start** and compare. On a mismatch use `set_session_model`, which applies from the
  target's NEXT turn. Not `list_sessions`: it carries no model field, so that check cannot fail.
- **That check catches a drop; it does not prove which model is in force.** `get_session` has
  given two answers for one session whose every call was to `claude-opus-5-6`. Report "read X at
  time T". No mechanism is established, and none may be written here without evidence.
- **`set_session_model` on your OWN session may be refused.** The owner's model menu is then the
  only path: say so.

## Guards: how to not be wrong

**The single cause behind nearly every wrong statement this project has recorded is
confidence from an artefact that RESEMBLES the thing, instead of the thing.** A worktree
resembles `origin/main`; a diff header resembles the function; a green suite resembles the
hunks; a script at `HEAD` resembles the script that ran three weeks ago. Each stand-in is
faithful enough to answer, so nothing feels wrong. Everything below is a special case.

- **VERIFY, DO NOT RELAY.** A session's own report is not evidence — your own prior claim
  included. Nearly every error the outgoing master made came from trusting its own earlier
  statements as it would never trust a worker's.
- **RUN IT, DO NOT REASON IT.** Never conclude a test passes by reading it.
- **Read AND RUN from `origin/main`.** The harness loads `CLAUDE.md` from whatever tree a
  chat sits in. `git show origin/main:<path>` before reporting any rule or code fact, and
  run from a detached worktree of `origin/main` — reading the right file while running the
  wrong one feels like compliance.
- **To claim anything about a past run, read the code AT THAT COMMIT.** `--fresh` landed an
  hour *after* the run whose reproducibility it was cited to prove.
- **Probes.** A probe must be verified **able to fail AND able to pass**; one that cannot
  fail prints a false green, one that cannot pass argues against a correct change.
  - Built from **guessed key, field or file names**, it returns empty for the wrong reason.
    Run the control proving it can find something before reporting that it found nothing:
    `grep -cE 'REPO_ROOT|SCRIPT_DIR|BASH_SOURCE'` returned 0 over three licence scripts that
    all anchor, spelled differently, where the control `grep -cE 'dirname'` returns **3** in
    each.
  - **`ls` the directory before concluding a named file is absent** — `cat` of a guessed
    path is silent for a wrong name and a real absence alike.
  - A **fixed-string grep over wrapped Markdown** cannot match; `tr '\n' ' '` first. **On a
    file on disk, `tr -d '\r'` before that:** `core.autocrlf` leaves CR bytes in a working
    copy, so a phrase crossing a line break carries a stray `\r` and misses. `git show`
    output is normalised and needs no `tr -d '\r'`. Control: a phrase proved to span a wrap
    reads **0** on the working copy without `tr -d '\r'` and **1** with it; one that does
    not cross a break reads 1 every way and tests nothing.
  - **A PROBE WITH A LENGTH BOUND OR A REQUIRED TERMINATOR NEEDS A CONTROL THAT IS LONG AND
    UNTERMINATED**, because a string that is ABSENT and one the window CANNOT REACH both
    return 0. Three triggers, over flattened text:
    - trailing bound: `grep -o '169[^.]\{0,120\}\.'` reads **0** over `CLAUDE.md` at
      `0d5d03b`, where `grep -c '169 candidates of 577 blobs'` reads **1**; the bound flips
      it, 0 at `\{0,143\}` and **1** at `\{0,144\}`.
    - leading bound: `grep -o '.\{40\}docking-pro-pipeline'` over `CLAUDE.md` at `bea5608`
      reads **0** where the bare phrase reads **1**.
    - terminator alone: over `A sentence that never terminates with a full stop`,
      `[^.]*never[^.]*\.` reads **0** and `never[^.]*` reads **1**.
    - Prefer `grep -o 'phrase[^.]*'` or a plain fixed string; if you must bound the window,
      bound it generously and control it with something that overruns. **Pin a documented
      example to a ref**: committed into the file it searches, it changes its own answer.
  - **"Absent" is a fact about the run, not a gap in the record.** When a probe reports a
    tool missing, say what runs *in its place* before calling it a reporting gap — a host
    `ImportError` branch silently protonates with OpenBabel and rebuilds no residues, so a
    host run is a different pipeline. *"Incomplete, or recording something I did not
    expect?" — identical in the output, opposite in meaning.*
  - **`Path("")` resolves to `.`**, so an existence check on a possibly-empty path always
    passes.
  - A probe built from **tools the image lacks** prints success for something that never
    happened — a stop step "stopped" a running API because the image had no `procps`.
  - **A MUTATION test is only as good as its mutation.** `dict(reversed(list(d.items())))`
    reorders a dict's items and leaves every value untouched, so it mutates nothing; the
    pass that follows reads as the assertion being weak when the control was the no-op.
    Mutate the VALUES, and re-run the derivation, before believing a guard is soft.
  - **Assert the EXACT SET a probe should flag, not membership.** Membership answers "can
    the instrument see anything"; the exact set answers "does it see only what I think is
    there", and only the second finds the case you did not know about: a sweep for empty
    `.py` files, asserted to flag exactly one planted path, flagged a real 0-byte file
    nobody had noticed.
- **A syntax check cannot tell a valid module from NO module — an empty file parses.**
  `py_compile.compile` on a 0-byte `.py` passes. Pair a compile sweep with a size floor, and
  **give it no pathspec — the pathspec is part of the instrument**:
  `git ls-tree -r --long <ref> | awk '$5 ~ /\.py$/ && $4+0 < 40 {print $4, $5}'` (on main
  that prints three `__init__.py` markers, one of them genuinely 0 bytes, and nothing else,
  which is also the control). Read a tracked tree, never the working tree, which can hold a
  file truncated thirty seconds ago.
- **`open(path, "w")` TRUNCATES before it validates its own arguments.** An illegal
  `newline=` raises `ValueError` — after the file is already 0 bytes, which then parses.
  Write through a temp file and `os.replace`, never by opening the target for writing.
- **FOUR WAYS A CHECK WITH A PASSING CONTROL IS STILL WRONG. Say which you have ruled out.**
  - **Wrong quantity.** A control catches a broken instrument; only naming the UNITS catches
    a working one aimed at the wrong thing. A bash `$$` is an MSYS pid, not a Windows pid:
    two chats read opposite answers off one lock file, and the one who was right was right
    by luck.
  - **Sound, and narrower than the sentence it supports.** **A pathspec is part of the
    instrument, and `-- src tests` is the nastiest form because it reads as diligence**: it
    covered 540 of 577 `.py` blobs (2026-12-28; 556 of 597 at `0d5d03b`, so never reuse it
    as a denominator) and excluded the only 0-byte one. Say out loud what the sentence
    claims and what the command covered; if the command names a path, a tag or an image, the
    sentence may not omit it.
  - **A control drawn from the only inputs the instrument can see.** Four documented
    commands were filed as naming flags their script does not accept; all four work, because
    the scripts are pass-through wrappers and `"$@"` forwards what they do not consume,
    while both controls (`--screening`, `--host`) were the only two flags that wrapper
    consumes itself. Pick the control from an input of the kind the claim is about. For a
    wrapper, search it plus what it invokes: `python -m <module>` against `src/`, and any
    `scripts/*.py` it names.
  - **A sample with no signal in it.** A mode-only change is blob-identical, so a content
    comparison on it can never report a move: 28 of #225's 30 paths. Name-based disjointness
    is the safe side and misses nothing; the hazard is using such a file as a CONTROL. Check
    first:
    `for f in $(git diff --name-only A B); do git cat-file -e "A:$f" 2>/dev/null && [ "$(git rev-parse A:$f)" = "$(git rev-parse B:$f)" ] && echo "DUD $f"; done`.
    A control goes stale: `scripts/release.sh` was a dud at `5a88384` and is live after
    #227.
- **ANY LINE-ENDING CLAIM IS A CLAIM ABOUT BYTES.** `core.autocrlf` is `true` here, so
  `git hash-object` on a working copy answers about normalised content: a CRLF file and its
  LF blob hash **identically**, which is **no evidence at all** that the bytes match
  (`docs/UPGRADE_IMAGE_PIN_PROMPT.md`: blob 14,185 bytes with 0 CRs, working copy **14,434**
  with **249**, both `006db99c`). Compare bytes: `git cat-file -p <ref>:<path>` into a file
  and `cmp`, or `git cat-file -s` against `wc -c`. Count CR bytes with
  `tr -cd '\r' | wc -c`, not `grep -c $'\r'`, which degenerated here into a plain line count
  and reported 249 for a blob containing **zero**.
- **A MISSING REF OR PATH FAILS TOWARDS AN ANSWER.** `git rev-parse <ref>:<path>` on a path
  not in that commit PRINTS THE ARGUMENT TO STDOUT and exits 128; captured through
  `$(... 2>/dev/null)` it reads as a blob hash whose first seven characters are the ref you
  asked about, so an added file reads as a *changed* one. Ask about existence with
  `git cat-file -e <ref>:<path>` (rc 0 present, non-zero absent; control:
  `scripts/release.sh` returns 0 at the same ref). And run `git rev-parse --verify <ref>`
  before `--is-ancestor`, or `|| echo "not merged in"` prints a confident false answer.
- **CAPTURE `rc=$?` ON ITS OWN LINE, BEFORE ANYTHING ELSE RUNS.** A pipe replaces the exit
  status: `runner.sh | tail` reports tail's, so use `${PIPESTATUS[0]}` or do not pipe. A
  command substitution in the same line replaces it too:
  `( false; echo "[$(date)] exit: $?" )` prints **0**; controls:
  `( false; rc=$?; echo "$rc" )` prints **1** and `( false; echo "exit: $?" )` prints **1**.
  **The hazard is the ORDER, not the presence of a substitution:** `RC=$?` on the line after
  the command, then `echo "... $(date) ... rc=$RC"`, is correct, so do not "fix" it.
- **Quote a phrase, never cite a line number.** A stale line number does not fail; it
  resolves to something that looks like an answer.
- **Read a function's first five lines before endorsing it as a read-only check** — that is
  where the writes hide (`init_team_db()` atop `list_users`). The suite never exercises
  those paths, so "run it" catches none of them.
- **Read the declaring class's docstring, not the file name.** `prep_policy.py` declares both
  the request and the record; a module named for one concept routinely holds the other.
- **A CALL-SITE LIST BELONGS TO THE SYMBOL IT WAS BUILT FOR.** Run
  `git grep -n '\bthe_exact_symbol\b' origin/main -- 'src/**/*.py'` for the symbol you
  actually changed, every time; a list you already have is the thing most likely to be the
  wrong one. `is_production_deploy()` appears in **8 files**, `enforce_production_deploy()`
  has **3** call sites and none in `admin_routes.py`; carrying the first list to the second
  warned about an API path that does not exist.
- **A PEER'S IN-FLIGHT STATE, OR A COMMIT MESSAGE, IS NOT A FACT ABOUT THE TREE.** Re-derive
  against `origin/main`, or attribute it ("per X", not "X is"). A past-tense claim in a
  commit message ("had only ever", "used to", "previously") is about a tree you have not
  named: find the ref it was true of before you act. `bold-greider`'s message describes an
  alarming `MAX_SCREENING_WORKERS` defect in a symbol that does not exist in `src/` on
  `main`.
- **Agreement between two readings of the same wrong artefact is not corroboration.** Ask
  what *source* each rests on: two implementations over one source are one measurement, and
  **a number appearing twice is not a second reading** until you know which **quantity**
  each instance measured.
- **A retraction tells you a claim is wrong, not WHICH claim.** Three rounds of correction
  once went to a premise none of the three had tested.
- **A CORRECT CONCLUSION WITH A FABRICATED MECHANISM is harder to catch than a wrong one,
  because what it predicts is true.** Every check of the finding confirms it, so having been
  right is not evidence that you were right for the stated reason. When you explain someone
  else's result, read their artefact, not yours; where two parties are involved, read both;
  when you accept a diagnosis of your own error, re-derive the mechanism before writing it
  down.
- **A TRANSCRIPT GREP IS NOT A SECOND SOURCE.** Quoted evidence is delivered into the corpus
  you search and your own checking adds to it: one count went from 4 to **7** in four
  minutes. Never answer "did session X hit Y" with a count of Y's text. Grep the CALL RECORD
  — `"name":"<tool>","input":{...}` — which says what that session actually invoked and on
  what.
- **Writing a claim into a document launders it.** The "per X" that made it checkable is the
  first thing lost. Re-derive it, or carry the attribution in with it.
- **A CORRECTION THAT REACHES THE MESSAGE AND NOT THE MERGED COPY HAS NOT LANDED**, and the
  merged copy is the one the next chat reads. When any claim is corrected, yours or a
  peer's, sweep the tracked tree for it before calling it closed. **A bare `git grep` cannot
  do that sweep:** it misses every wrapped phrase, and its empty result is the pass
  condition. Pre-filter on single words, which a wrap cannot split
  (`git grep -liE 'word1|word2'`), then flatten and count only the candidates:
  `for f in $(git grep -liE 'vendor|silence|relative' origin/main -- '*.md' '*.txt' '*.py' | sed 's|^origin/main:||' | sort -u); do git show "origin/main:$f" | tr -d '\r' | tr '\n' ' ' | sed 's/> / /g' | tr -s ' ' | grep -oE '<phrase1>|<phrase2>' | sort | uniq -c | sed "s|^|$f |"; done`
  - Pick the filter words from the claim's own vocabulary, and **run the control inside the
    same loop**: a phrase known present must come back. The `sed` strips blockquote markers;
    `tr` alone still misses a phrase wrapped inside a quote.
  - **Do not narrow it to the file you are fixing.** A sweep scoped to that file cannot find
    the copy you forgot, which is what it is for.
  - **The pass condition is NOT zero hits: ACCOUNT FOR EACH HIT.** A retraction block
    legitimately quotes the wording it retracts, and a conformance test quotes the name it
    forbids on purpose; a live claim is the failure. **Do not exclude `docs/reviews/` to
    make the count clean, and do not mutilate a historical review record to suit a grep.**
  - **Count occurrences, not files**, or one match in a file you have already edited reads
    as the one you fixed:
    `git show <ref>:<path> | tr '\n' ' ' | tr -s ' ' | grep -o '<phrase>' | wc -l`, then
    read each one and say what it is.
  - With no distinctive word to filter on, sweep every `.md` (about 42 s on an idle machine;
    it reports files, not occurrences):
    `for f in $(git ls-tree -r --name-only origin/main | grep -E '\.md$'); do git show "origin/main:$f" | tr '\n' ' ' | sed 's/> / /g' | tr -s ' ' | grep -q '<phrase>' && echo "MATCH: $f"; done`
  - A control written as a SEPARATE `grep -q` loop exits 1 when its last file does not
    match: read the output, not the status.
  - **Then diff your own description of the fix against the committed text.** The
    file-and-message pair is what has a discrepancy in it; that pairing, not a better
    reader, is what has caught these.
- **MANGLED OUTPUT IS A FINDING ABOUT THE TOOL, even when the field you came for is
  legible.** Report it: an anomaly set aside because it falls outside your question is how a
  defect survives a session that was looking straight at it.
- **A tool that encodes a rule concentrates that rule's failures into one place instead of
  spreading them — better only if somebody tests the tool**, and tests that what it wrote is
  TRUE, not merely that it wrote.
- **A fix is checked for what it makes REACHABLE, not only what it changes.** Making
  `is_production_deploy()` return True newly reached a caller that would have raised in the
  exact situation it exists to explain.

## How to report

- Lead with the result; cut the narration; **never cut the caveats**. Speak at results and
  decisions, not at every inbound message — the engineering detail belongs in the backlog
  note and the PR body, which are durable and cost nothing per turn.
- **One decision per closing question.** Sequencing and implementation path are Claude's.
  Do not re-ask for a say-so already given.
- **Report a finding with its negative result.** A finding that stops at "it reproduces"
  costs a fix chat a day. Whoever fixes it must not claim it closed a live defect.
- **A passing conformance suite proves nothing about whether a claim is TRUE.** 297 tests
  pass with all nine sweep findings present, because nothing asserts that the sentence
  beside a column is true. This is why review sweeps are not replaceable by CI.
- **Retiring a test requires the reasoning stated**, not just the deletion. A test can
  outlive its mechanism and still pin behaviour that matters.
- **Every published success rate carries an exact Clopper-Pearson 95% interval, estimator
  named.** "Roughly 56–93 %" for 15/19 mixed Wilson's lower bound with Clopper-Pearson's
  upper and belonged to neither; exact is 54.4–93.9 %. A lab may put that in a paper.
- **A demonstrated finding's reproduction belongs beside its note**, not in a scratchpad —
  scratchpads are cleared on reboot.
- **PR verification tooling is in the USER-level projects folder**, at
  `C:/Users/Admin/.claude/projects/C--Users-Admin-AppData-Local-DockingProBuild-repo/tools/`,
  never the repo's `.claude` (which holds only `launch.json`, `settings*.json`, `hooks/`,
  `worktrees/`). Three chats have concluded it was lost. Those scripts are host-era: never
  compare a container leg to a baseline in `work/`.
