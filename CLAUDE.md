# docking-pro-pipeline — working rules

Standing rules, not suggestions. Set by the owner across nine chats.

**How to read this file.** A rule here is either a **constraint** (never do X) or a
**guard** (do X *this* way, because the other way fails silently). Guards carry the
command that makes them mechanical. The incident behind each one is a clause, not a
story — the full accounts are in the backlog note and the PR bodies, which cost nothing
per turn. **If you are adding to this file: a guard that is not a command, a script or a
check that fails loudly has not earned a line.** Prose asking the next chat to remember
something has, repeatedly, not worked — several rules here were broken by their own
author hours after merging them.

## Who decides: the master chat

**Owner rule, 2026-12-28, standing.** The owner does not supervise chats one by one.

- **There is ONE master chat: MASTER 6 — Docking Pro, both lines**, session
  `local_66b04548-96f4-4595-bbf3-6fbe55228d9b`, Opus 5 at extra high. It owns the work
  queue, sequencing, which chats exist, who uses the machine, and every merge, on both the
  review line and the licence/compliance line. **The owner merged the two lines back into
  one on 2026-12-29**, relieving MASTER 5 (`local_4cb83369`, review) and MASTER 4
  (`local_71d82c69`, licence and compliance) in the same instruction; the subsection below
  is kept as a closed record of that split and no longer describes how the role works.
  The role has moved six times in three days, each time because a chat's context filled or
  the owner re-cut the lines: `local_56c59cf9` → `local_b80dfa3c` (MASTER 2) →
  `local_35a16041` (MASTER 3) → MASTER 5 + MASTER 4 (split, 2026-12-29) → MASTER 6
  (merged, 2026-12-29). **An archived session cannot receive messages, so a session id here
  that is not in `list_sessions` is a dead address: check before you write to one.**
- **Every other chat reports to the master, not the owner.** Finished, blocked, found a
  defect, needs the machine: `SendMessage` the master. Never put a question to the owner
  that the master can answer.
- **Act, don't ask.** If it should be done, do it; if it is not yours, send it to the
  master. Engineering decisions, sequencing and merges are Claude's. Re-asking for a
  say-so already given is the error.
- **Only the owner can:** spend money, create or change accounts (domain, mailboxes,
  code-signing cert, AWS/SES, S3, Actions billing), confirm the `s3:PutObject` role, or
  act outside this repo. The master batches these into one plain question; no other chat
  asks. **Parked at the owner's word, 2026-12-28: the `s3:PutObject` role and the support
  mailbox/domain. Do not raise either until the owner does.**
- **Before starting a chat, check whether the work is already staffed** — the same look
  that merging a PR needs. Two chats once built the same feature, ~3,800 insertions where
  one was needed. **Staffed means a LIVE chat, so read `state`, `live` and `lastActivityAt`
  from `list_sessions`, not your own note that you assigned it.** "I assigned it" is not
  "someone is doing it", and an idle row with `live: false` looks exactly like a working one
  until you read those three fields. The master came one message from standing a live
  reviewer down off a stale assignment whose owner had been dead for half an hour — which
  would have left the work staffed by nobody while reading as staffed.
- A chat that has filled its context is a worse chat, and only the master is watching for
  it. The master starts continuations, its own included, and judges when it is worth it.
  A continuation brief stands alone: task, what is verified and by which commands, what is
  in flight, which branches and PRs, what is owner-only. Never "see the other chat".
- **Handing the master role on:** PR the session id in this section, merge it, tell every
  live chat, then archive the old master — only once it is idle, because an archived
  session cannot receive messages.
- **`detach_session` every chat that must outlive you, the moment it is started.**
  Archiving a parent archives any idle nested chat with no open PR — including a new
  master started by the outgoing one. Detaching changes nothing else.
- **This is a committed rule, not a relay.** A chat told of it by another chat checks it
  on `origin/main`. **A rule against relays cannot be lifted by a relay.**

### Two masters, two lines (2026-12-29) — ENDED the same day

**CLOSED RECORD. The owner merged the lines back into one on 2026-12-29; MASTER 6 above is
the single master.** Nothing in this subsection is a live rule about who merges or who
staffs what. It is kept for three things that outlived the split and that the Models section
cites by name: the observed model of MASTER 4, the duplicate-build hazard, and the fact that
a second merger is a second source of base movement. **A rule here that begins "neither
master" or "each master" describes an arrangement that no longer exists — do not follow it,
and do not let it stop you merging.**

The work had split into two lines that did not share files, so there were two masters.

- **MASTER 5 — the review line.** Session `local_4cb83369-2c37-4d74-ba25-de03708e9ec6`,
  Opus 5 at extra high. Took the role on 2026-12-29 from `local_35a16041` (MASTER 3),
  which archived itself once its context filled. The review agenda
  (`docs/reviews/AGENDA-2026-12-29.md`, items A1–A11), PR #201, the CI-deferral and
  empty-file sweeps, and every future review or sweep chat. Owns `CLAUDE.md`.
- **MASTER 4 — the licence and compliance line.** Session
  `local_71d82c69-e4c4-495c-adb2-a8b735b5d562`, **`claude-opus-5` at extra high — observed,
  not the `claude-opus-5-6` this line claimed until 2026-12-29.** `get_session` on it at
  23:42Z reports `"model": "claude-opus-5"`. The intent was 5.6, because the compliance and
  licensing layers have never tripped the bio classifier; that intent is not in force. Only
  MASTER 4 may change its own model — neither master re-models the other's chats, so this
  line records the fact and nothing was done to it. PRs #188 and #189, the IQ/OQ tier
  reporting, the 2099 maintenance window, the compliance pack and the
  `is_production_deploy()` predicate finding.
- **Each master enumerates the OTHER's open PRs before it merges.** Two masters landing into
  one `main` is a second source of base movement, invisible in your own queue: "only the
  first merge lands on the main each was verified against" now has a cause you did not
  create. Re-check your head against `main` immediately before merging, as ever.
- A chat reported to the master that started it, and cross-line sequencing went master to
  master. **SUPERSEDED: with one master there is one address.** Every live chat reports to
  MASTER 6, whichever master started it, and MASTER 6 may instruct, re-brief, re-model, stop
  or archive any of them. A chat told by a peer that its old master is gone checks
  `origin/main` rather than taking the relay — but it does not keep reporting to an id that
  `list_sessions` no longer shows.
- **Owner-only items are unchanged and belong to whichever master the owner addresses.** The
  parked pair — the `s3:PutObject` role and the support mailbox/domain — stays parked for
  both.
- **Each master staffs its own line.** It starts that line's chats, writes their briefs,
  answers their questions and judges when one needs a continuation. **Check staffing across
  BOTH lines before starting anything** — `list_sessions` and its `state`, `live` and
  `lastActivityAt`, never your own note that you assigned it. The other master's chats do
  not appear in your notes at all, so the duplicate-build hazard this file already records
  is strictly worse with two masters than it was with one.
- **SUPERSEDED, and this is the bullet most likely to strand you: it said neither master
  re-staffs, re-briefs, re-models, stops or archives the other's chats, and that a chat takes
  instruction only from the master that started it.** With a single master that rule would
  leave every inherited chat unmanageable and every inherited worker taking orders from a
  dead address. MASTER 6 owns them all. The part worth keeping is narrower and still true:
  **do not hand a task directly to a chat somebody else is briefing** — one chat owns each
  task, so route it through whoever is briefing that worker, and where that is nobody, take
  it over explicitly rather than messaging around them.
- **A worker that finds work on the other line reports it to its OWN master**, which passes
  it master-to-master. A master does not hand a task directly to the other master's worker.
  One hop, always, so that every task has exactly one chat that owns it.
- **Pass `model` explicitly on every chat you start** — see the Models section. A chat
  inherits its parent, so the two lines would otherwise default differently for no reason
  but which master happened to start them: MASTER 3 is Opus 5, so its children default to
  Opus 5; MASTER 4 is `claude-opus-5-6`, so **a `pipeline/` or `viz/` chat started from
  MASTER 4 would inherit exactly the model the bio classifier stops there.** The exemption
  is decided by the diff, not by which master is staffing it.

## Git

- **Worktrees only.** Never the main checkout. `.claude/worktrees/<name>` or the scratchpad.
- **AN UNTRACKED, GITIGNORED FILE LIVES ONLY IN THE MAIN CHECKOUT, AND EVERY CHAT WORKS IN A
  WORKTREE — SO "IT IS ABSENT ON THIS MACHINE" IS A CONCLUSION NO WORKTREE CAN SUPPORT.**
  `git worktree add` copies no untracked file, so a gitignored path is missing from your tree
  **correctly** while the machine still has it. **And the worktrees-only mandate above is what
  GUARANTEES that wrong answer:** the rule that keeps this project safe puts every chat in
  precisely the one tree a gitignored file cannot be in, so this is a guard producing a false
  negative in every session that obeys it, not a chat being careless — the same shape as the
  queue-ticket and relay bullets, where an instruction in this file points you at the wrong
  thing. *MASTER 4's framing, and the sharpest statement of it anyone reached.* On 2026-12-29
  two masters concluded `vendor.env` was absent here, and **the probes were weaker than this
  file first said** — each self-reported, and the two accounts agree, which makes them two
  sources rather than two readings of one. MASTER 4's was a **single bare `test -f vendor.env`
  with its own worktree as the working directory**, from which it wrote *"no paid-tier pack can
  be assembled here at all, by anyone, until the owner puts the private signing half in place"*
  — one directory of instrument behind a sentence claiming a machine, which is
  *the pathspec is part of the instrument* in its plainest form, with no thoroughness about it
  to redeem. MASTER 5's checked **two** paths, both inside or beside its own worktree and
  neither the main checkout, which is what made a wrong answer read as thorough. *This file
  credited the two-path probe to MASTER 4 until MASTER 4 corrected it and asked for the version
  that reads worse for it; MASTER 5 independently confirmed the probe was its own.* The file is
  at `C:/Users/Admin/AppData/Local/DockingProBuild/repo/vendor.env`, 330 bytes, untracked,
  `.gitignore` 13/14/57, and it sets `DOCKING_PRO_LICENSE_PRIVATE_KEY` to a non-empty 44-character
  value beside `DOCKING_PRO_UPDATE_PRIVATE_KEY`. **Verified by variable name and value *length*
  only, and nobody has shown that key mints a valid licence — do not upgrade this to "paid-tier
  packs build here".** Ask the main checkout, never only your own tree:
  `MAIN="$(git rev-parse --git-common-dir)/.." && ls -la "$MAIN/vendor.env"`. Controls, both
  run: the same probe reports a real absence for `vendor.env.NOPE`, and `vendor.env.example` —
  tracked, so present in both trees — proves a worktree probe can find a file at all, which is
  what makes the `vendor.env` absence a fact about the tree rather than a broken instrument.
  **And `git check-ignore` cannot rescue you either, because it is unavailable from where the
  rule puts you:** run from a worktree against the main checkout's path it answers
  `fatal: … is outside repository at …/.claude/worktrees/<name>`, so even the ignore-status
  check is out of reach. Controls, both run: the same command answers normally for a path
  *inside* the worktree (`.gitignore:14:vendor.env.*`) and from the main checkout
  (`.gitignore:57:vendor.env`), so the `fatal` is the worktree boundary and not a broken
  invocation. *MASTER 4's discriminator; verified here.*
- **AND IT IS NOT ONE FILE: THE MAIN CHECKOUT IS A PROVISIONED ENTERPRISE INSTALL, INVISIBLE
  FROM EVERY WORKTREE.** The bullet above was written about `vendor.env` and was itself too
  narrow — the same `.gitignore` hides the installed licence too. It names `vendor.env` at
  **13, 14 and 57** (15 is `!vendor.env.example`) and `.env` at **7, 8 and 55** (9 is
  `!.env.example`), so **both** live only in
  `C:/Users/Admin/AppData/Local/DockingProBuild/repo/` and neither reaches a worktree. That
  `.env` sets `DOCKING_PRO_TIER=enterprise` with a **non-empty 148-character**
  `DOCKING_PRO_LICENSE_KEY` — read as a length, never as a value. **So "there is no licence key
  installed on this machine" is false as well**, and that sentence has now been written into
  the record by three chats and then *defended* by a fourth, each of them looking from a
  worktree and each of them right about the tree they were in. The distinction that defence
  rested on is sound and worth keeping — an installed customer licence and the vendor signing
  half are different things — it simply turns out **both are present**. Before writing that this
  machine lacks a licence, a key, a signing half or a tier, ask the main checkout:
  `MAIN="$(git rev-parse --git-common-dir)/.." && ls -la "$MAIN/.env" "$MAIN/vendor.env"`.
  **Still not established, and nobody may upgrade it:** that neither value is a placeholder, and
  that either one mints or verifies anything. *`.gitignore` line numbers from `local_fa8568ad`,
  which had all three where this file had said only 57; the enterprise install found here.*
- **AND THE ONE PLACE THE PAID-TIER MINT WORKS IS THE ONE PLACE THE RULE ABOVE FORBIDS — THOUGH
  NOT FOR THE REASON THIS LINE GAVE UNTIL 2026-12-29.** All three licence scripts source
  `vendor.env` by bare relative name, so this is the pattern and not one script's quirk:
  `scripts/update-customer.sh:216`, `scripts/release.sh:147` and
  `scripts/generate-customer-license.sh:64` each test `[[ -f vendor.env ]]` and `source
  vendor.env` with no prefix. *`release.sh` spotted by MASTER 5.*
  **THEY ARE NEVERTHELESS ANCHORED, AND THIS LINE SAID THEY WERE NOT.** It read *"`grep -cE
  'REPO_ROOT|SCRIPT_DIR|BASH_SOURCE'` returns 0 — there is no repo-root idiom in them to have
  been forgotten"*: a probe **built from guessed token names**, its empty result read as absence
  — this file's own bullet, fired against a claim committed in this file one PR earlier. All
  three anchor as their first real statement, spelled differently: `cd "$(dirname "$0")/.."` at
  `update-customer.sh:8`, `release.sh:17` and `generate-customer-license.sh:5`, and it is the
  only `cd` in `update-customer.sh`. The control the guessed probe lacked, and which this file
  prescribes: `grep -cE 'dirname'` returns **3** in each of the three, so the instrument could
  have found an anchoring idiom and reported none. *Caught by MASTER 4; verified here.*
  **So the bare name does not resolve against your shell's directory — it resolves against the
  SCRIPT'S OWN TREE ROOT, deterministically.** Reproduced rather than reasoned, the `cd` and the
  `[[ -f ]]`/`source` alone in a two-tree layout with the file in one tree only, both copies
  invoked by absolute path **from a third directory that is neither tree**: the main tree's copy
  lands in the main tree and sources it, the worktree's copy lands in the worktree and skips it
  in silence. **The discriminator is WHICH COPY OF THE SCRIPT YOU INVOKE, not where you stand.**
  Nothing observable from inside a worktree separates the two mechanisms — both predict the
  identical symptom there — so this is *a correct conclusion with a fabricated mechanism*, with
  the conclusion still correct.
  The symptom is unchanged and still the trap: from a worktree the `-f` test is false, the source
  is skipped, and the `-z` guard two blocks later fails with *"set
  `DOCKING_PRO_LICENSE_PRIVATE_KEY` in vendor.env to sign <tier> keys"* — an error that names the
  variable, so it reads as *your vendor.env is incomplete* when the truth is *this script's tree
  has no vendor.env*. **Three records state the cause as a missing key or an owner block, and
  this line then said it was a `cd`. It is none of those: it is which copy ran** — different
  blockers with different fixes, and one of them sends the owner a request for something they
  have already supplied. **And the cheap-looking patch is a no-op:**
  `SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"` resolves to the directory the `cd`
  has already put you in, so "fixing the unanchored path" changes nothing — and tested from the
  main checkout every version passes. **The anchor is per-tree and the secret is per-machine;
  that is the defect.** Where a per-machine vendor secret should be looked up so any tree finds
  it — an absolute path, or a `VENDOR_ENV` variable falling back to the bare name — is an open
  design decision on the licence line, named here and deliberately not answered, so the no-op
  gets written by nobody. *MASTER 4's framing throughout.*
  **And the question those records were raised against
  did not need the key at all:** #237 closed A3's two-tier render by arming an in-process
  Ed25519 issuer in `conftest` and taking the tier away again with
  `DOCKING_PRO_FORCE_DOWNGRADE=1`, both renderings going through the real `TierManager` and the
  production verifier — so *"no licence key on this machine"* had been blocking a test that
  never required one. **State the unit, because all three of those records got it wrong in a
  different place:** what remains unperformed is a pack assembled with a **vendor-signed**
  paid-tier key, and a run against a key a real customer holds. Neither is the two-tier render,
  and neither is blocked by the key being absent, because it is not. **Do not solve it by copying a private signing key into a worktree:**
  `scripts/check_release_secrets.py` exists to keep that value out of packs, and spreading it is
  the owner's call, not a convenience. The academic path needs no key at all — the tier branch
  is `if [[ "${tier}" == "academic" ]]`, writing `.env` with no `DOCKING_PRO_LICENSE_KEY`, and
  the `--maintenance-end` requirement is gated on
  `[[ "${ALL_TIERS}" -eq 1 || "${CUSTOMER_TIER}" != "academic" ]]` — so **an Academic pack
  builds from a worktree today, with nothing from the owner.** *Academic path found by MASTER 4
  and re-derived by MASTER 5; the file's presence, the relative-path sourcing and the silent
  skip were derived here.*
- **AND THE ANSWER TO ALL OF THAT IS: PAID-TIER PACKS ARE NOT BUILT OR VERIFIED ON THIS MACHINE.
  STOP RE-DERIVING IT.** Owner decision 2026-12-27 that the Windows box is not the release box,
  **reaffirmed 2026-12-29 and extended to paid-tier pack verification specifically**, when the
  owner was given the alternative of making the key lookup location-independent and chose the
  release box instead. **So the three bullets above describe a constraint with no task behind it.**
  Concretely, and each of these has cost a chat at least once:
  - *"No pack has been assembled here with a vendor-signed paid-tier key"* is **expected and
    correct**, not a defect, not a gap in coverage, and not something to file. Say it that way.
  - **Do not patch the relative-path lookup.** The `VENDOR_ENV`-or-absolute-path design question
    the bullet above parks is **closed as won't-fix for this machine** — it exists to let a
    worktree mint, and no worktree needs to.
  - **Do not ask the owner for the signing key, the private half, or an exception to work in the
    main checkout.** All three have been raised; the key was never the blocker, and the owner has
    now answered the question those requests were really asking.
  - The **Academic** path still builds from a worktree with nothing from the owner, and Academic
    is what the professor beta ships, so this closes nothing the beta needs.
  **The reason this bullet exists at all is that the 2026-12-27 decision was never committed.**
  It lived in one chat's memory and in no tracked file — verified absent from `origin/main` with a
  control that found 26 other WSL mentions — and in the eleven days since, four chats reasoned
  about the signing key from scratch and two of them concluded this machine had no licence key.
  **An owner decision that is not in the tracked tree is not a decision the next chat can read**,
  which is this file's whole premise applied to the owner rather than to a peer.
- **Never `git stash`.** The stack is shared across every worktree.
- **Merge commits only:** `gh pr merge --merge`. Never squash, never rebase.
- **Never force-push. Never `--delete-branch`. Never delete a branch.**
- **Keep `docs/local-backup-2026-12-25/` out of the tree** — it is a backup and holds a
  second copy of `docs/UPGRADE_IMAGE_PIN_PROMPT.md`. Now in `.gitignore`, so a blanket `add`
  cannot stage it; it was untracked only by nobody having added it.
  **This line until 2026-12-29 read "Never commit `docs/UPGRADE_IMAGE_PIN_PROMPT.md`. It
  stays untracked", and that sentence was never true at any commit since it was written.**
  That file was committed on 2026-12-14 in `99c1d9e` ("Docs: add the two outstanding handoff
  prompts"); the rule arrived twelve days later in `e9eb0c9`, into a tree where the file was
  **already tracked with the identical blob**, and nothing has touched the path since. So
  **nobody ever violated it** — the framing that sent anyone looking for a violator was
  wrong, and the original wording was the stronger "it **must stay untracked**". The intent
  is recoverable from `e9eb0c9`'s own message, which gives the second copy as the reason the
  *backup directory* is left untracked: the concern was that directory, and the rule named
  the wrong path. Ordering found by `local_5734b7cf`, verified here from both ends with
  controls; the tracked copy is **deliberately left in place**, because `git rm --cached` on
  14 KB of handoff prose to satisfy a sentence that was mistaken when written is a tidy-up
  nobody asked for.
- Remove a worktree: `rm -rf PATH && git worktree remove --force PATH`.
- **Standing authorization (owner, 2026-12-27, widened 2026-12-28):** commit, push, open
  PRs and merge without asking, once verified. Never ask the owner about a merge in any
  form: verify, merge, report.
- Scratchpad worktrees under `AppData/Local/Temp/claude/s/*/scratchpad/` are live work,
  not leftovers. Do not discard them.
- `.claude/hooks/git_guard.py` is a PreToolUse hook that blocks the above mechanically;
  it is quote- and heredoc-aware. After changing it run
  `python -I .claude/hooks/test_git_guard.py`. **It is a backstop, not the rule.**

## Sharing the machine

One heavy run at a time across every chat. **Heavy means anything that loads the box** —
a container run, a host pytest leg, `docker build`, `docker export`, an image save. Not
reading files.

- **Lock:** `C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock`, taken with `mkdir`,
  which fails if held. **Take the lock first, then check `docker ps`** — the other order
  starts you in the gap between another chat's containers.
- **Take the lock and start your first container in one process.** The gap is where a
  third chat cuts in.
- **Write the owner file with the helper, never by hand.** `LOCK_DIR` is required and has
  no default — the command below without it exits 2, which is deliberate:
  `LOCK_DIR=C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock bash C:/Users/Admin/AppData/Local/DockingProBuild/write-lock-owner.sh "<job>" "<local_… id>" <minutes> "<container-prefix->"`
  It emits both PID namespaces, the container prefix, both clock zones, an expected end,
  and a staleness test needing ALL THREE conditions before it says *tell the holder — do
  not remove*. **Pass your own MSYS pid (`$$`) as arg 5 from a
  subshell, and let the helper translate it.** Its own code is `MSYSPID="${5:-$PPID}"`
  followed by `WINPID=$(ps -p "$MSYSPID" ... awk 'NR==2{print $4}')`, so **arg 5 is the MSYS
  pid and the helper does the resolution**. Resolve the Windows pid yourself only for what
  you PRINT, never for what you PASS: an already-resolved Windows pid matches no MSYS
  process, the `|| WINPID="UNRESOLVED"` fallback fires, and the file is written
  `pid: MSYS <windows-pid> / WINDOWS UNRESOLVED` — after which its own
  `^ test the WINDOWS one: Get-Process -Id` line reads `Get-Process -Id UNRESOLVED`, and one
  of the three conditions under `STALE only if ALL hold:` becomes a test on a string.
  **The number in front of the reader was the right one all along, and the file tells them
  to test a word.** Found by `local_5734b7cf` on its own hold, which repaired its file in
  place with `FORCE=1` after reading it; re-derived here from the script. The standing advice
  to resolve the Windows pid and the helper's argument do not compose, and the failure is
  silent in the direction of a useless owner file — so this is the one place the namespace
  gets named. (Phrases, not line numbers: this script is itself being repaired.)
  **To try it, use `DRY_RUN=1`** — it prints what it would write and touches nothing.
  **Four** exits, all deliberate: **2** if `LOCK_DIR` is unset, **3** if an `owner` file is
  already there, **4** (new, 2026-12-29) if arg 5 translates to no live process in either
  namespace, and 0 on success. **On a 4 you still hold the lock** — fix the call and re-run,
  or release it; do not proceed with no owner file, because a held lock nobody can trace is
  worse than a wrong pid line. An arg 5 that is an already-resolved *Windows* pid is
  **recovered with a note on stderr, not refused**: refusing it would convert a mislabelled
  owner file into a hard refusal to take the lock for every caller that followed the old
  advice. The forward `ps -p` is empty for both of those conditions and cannot tell them
  apart, so the script reverse-looks-up `ps | awk '$4==n{print $1}'` — WINPID is column 4,
  PID is column 1 — which is non-empty only for a live Windows pid. *Hole stated in the
  script and not closable there: a Windows pid that happens to equal a live MSYS pid
  resolves forward and writes a confidently wrong WINPID. Pass `$$` and it cannot arise.*
  A dry run no longer prints `wrote …/owner`: that status went to stdout, where it shared
  offsets with `/dev/stdout` and **clobbered the job, session and pid lines of the very
  output a dry run exists to show** whenever stdout was a file, while claiming a write that
  never happened. Status is on stderr now.
  **The script is tracked from 2026-12-29:** `scripts/write-lock-owner.sh` is the committed
  copy, and the live one callers invoke is still
  `C:/Users/Admin/AppData/Local/DockingProBuild/write-lock-owner.sh`. Two copies drift, so
  check instead of trusting — verified able to pass, and able to fail with one line appended
  to the live file:
  `diff <(git show origin/main:scripts/write-lock-owner.sh) C:/Users/Admin/AppData/Local/DockingProBuild/write-lock-owner.sh` The refusal is not advisory — overwriting an existing
  owner file, *including replacing your own mid-hold*, needs `FORCE=1`. Read the file
  before you pass it: the text you destroy may be a live holder's only identification.
  All three guards exist because on 2026-12-28 the script had a `LOCK_DIR` default, a
  self-test set the wrong variable name, and it destroyed a running holder's owner file.
  An exit 2 or 3 here is the guard working, not a broken helper.
- **Name every container `<job>-<session tag>`.** Without `--name`, Docker invents
  `elated_montalcini`, which ties to no lock and no chat, and the third staleness
  condition becomes decorative.
- **Never clear a lock you did not take.** Tell the master. A lock released and retaken
  looks identical to one long hold, and an overrunning window looks exactly like a dead one.
- **RE-READ THE OWNER FILE AT THE MOMENT YOU TEST IT. A pid from an earlier read belongs to
  a holder who may already be gone.** On 2026-12-28 the master checked a held lock at
  21:16:58Z, found no `leg155-*` container and `Get-Process -Id 22756` empty with the control
  passing, and judged it healthy because `list_sessions` showed `c2683702` still working.
  Every observation was true and the conclusion was right. **The mechanism was invented.**
  `c2683702`'s trap had released at 21:16:16Z and `d02d6d80` had taken the lock in the gap;
  pid 22756 was dead because that leg had genuinely finished, and the session was "working"
  on its write-up, not on the lock. The master had applied a three-condition test about the
  CURRENT holder to a pid cached from a read 25 minutes earlier, across two different
  holders, and was right by luck — the owner file names the holder precisely so that it is
  read when tested, and `[ -d "$LOCK" ]` answers only whether SOMEBODY holds it. This is the
  "released and retaken looks identical to one long hold" hazard above, realised, by the
  chat that had committed the fabricated-mechanism guard twenty minutes earlier.
- **Before judging a lock stale, read the owner file now and check THAT session's `state`,
  `isRunning` and `lastActivityAt`** — the same three fields that separate a staffed task
  from a stale assignment. Telling the holder is still the only action; this stops you
  testing the previous holder's pid and believing you learned something about this one.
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
    is free.** Verified by reading the waiter itself, not its log: in `waiter188.sh` the
    blocker check is `blocker=$(older_ready_ticket)`, and a non-empty blocker does
    `sleep 60; continue` — the `[ -d "$LOCK" ]` test three lines below is only ever reached
    on a cycle with no blocker. So a holder that releases while you are deferring costs you
    **up to a full cycle**, during which the lock sits free and anyone who tests it wins.
    Re-read the tickets AND the lock in the same cycle, and treat a vanished blocker as
    immediately actionable rather than waiting out the sleep you had already committed to.
  - **Ticket age DOES decide the order — provided every waiter reads the tickets correctly.**
    The thing worth guarding is the reading, which the next bullet covers.
    **RETRACTED 2026-12-29, and it was committed before it was checked.** This pair of
    bullets said instead that a waiter which stands off cannot beat one that races, that
    "the politeness is what lost it", and that `ORDER-from-master.txt` is therefore advisory
    against any racing waiter. All three were wrong: `343bea34`'s waiter **also** stands off
    a full cycle, so the stand-off was not the differentiator. The reporter lost its window
    to the 60-second deferral lag above, and `343bea34` took the lock out of turn because of
    the unanchored grep alone — without it, it would have seen the older ticket and waited,
    whatever the timing. **The master merged the fabricated mechanism into this file
    twenty minutes after merging the rule against fabricated mechanisms**, and the
    retraction arrived afterwards, so the false rule was live on `main` in between. Both
    waiter scripts were readable on disk the whole time and the master had read neither:
    **when a peer reports a mechanism about two parties, read the other party's artefact
    before you commit it.** Same shape as the rest of this section — the reporter was right
    that it lost the window and wrong about why, and every check of *that* confirmed it.
  - **Anchor the readiness test, and never write the sentinel in prose.**
    `grep -qi "READY: NOT YET"` over a whole ticket matches a ticket that merely *discusses*
    the sentinel, so a ready waiter reads as not-ready and is skipped. Use
    `grep -qiE '^READY:[[:space:]]*NOT YET'`. Controls, both verified: a file whose only line
    is `READY: NOT YET` reads 1 unanchored / 1 anchored, and a file reading `I removed the
    READY: NOT YET string from my prose` reads **1 unanchored / 0 anchored** — that gap is
    the bug, and the second line is the control proving the anchor can still miss. Two live
    waiters carried the unanchored form; one never fired only because the ticket it tested
    had been rewritten in place, so nothing was there to mis-match. **A ticket must also keep
    the literal string out of its prose**, since that protects every waiter that still has
    the bug rather than only the one you patched — and you do not know which others have it.
- **Killing a runner does not kill its container or release its lock.** `docker run` outlives the
  shell that started it, and a `kill -9` runs no trap — so you are left with an orphaned container
  holding the machine and a lock whose owner pid is dead, which is the genuinely-stranded case the
  staleness test exists for. After killing your own runner: stop its containers by name and remove
  your own lock, in that order. The master did exactly this to itself on 2026-12-28, having killed
  a waiter it believed was still queued; it had taken the lock 90 seconds earlier. **Check whether
  your waiter has already acquired before you kill it** — `[ -s "$OUT" ]` answers it.
- **`(unhealthy)` on a suite container is a probe that CANNOT PASS, never a signal about the
  leg.** The image carries `CMD-SHELL python -c "...urlopen('http://127.0.0.1:8000/health')"`,
  so a container running `python -m pytest` serves nothing and fails the probe by
  construction — ConnectionRefused, with a FailingStreak that climbs all run. **Every image
  this project builds carries the identical probe** — `docking-pro:1.0.4-dev`,
  `docking-pro:1.0.4` and `docking-pro-gpu:1.0.4`, verified byte-identical — so this is not
  a fact about the dev image and a GPU or non-dev leg is not exempt. `docking-pro-api`
  sitting beside it at `healthy` is what makes it look diagnostic. **Read the probe, not the
  status**, over every image rather than the one you happen to be running, which also
  survives a version bump:
  `for i in $(docker images --format '{{.Repository}}:{{.Tag}}' | grep '^docking-pro'); do docker inspect --format "$i {{json .Config.Healthcheck}}" "$i"; done`
  — the tell is the port. This is the Guards section's probe rule inverted: one that cannot fail prints
  a false green, and this one cannot pass, so it prints a false alarm.
- **Never edit a script a shell is still running.** Bash reads lazily by byte offset and
  will resume at a stale one, executing garbage with plausible output. Kill, edit, restart.
- Label every timing run with whether it ran alone. A run overlapping a foreign container
  is not a measurement.

## Running the suite

- **Mount the tree at `/app`.** Anywhere else splits the code from the project-root files
  and the suite silently runs as a customer production deployment, inventing failures.
- Under pytest, `docking_pro` resolves to the copied tree, not the image's `/app/src`;
  conftest shadows it.
- **Baselines differ by location:** container main is clean (0 failed); host runs carry
  ~150 known failing names. Never compare one to the other.
- **A HOST LEG CANNOT SEE THE API LAYER AT ALL, on either side of a comparison.** The host
  baseline is not a vague "~150 names": it is **154**, audited name-by-name against its
  traceback in `BASELINE_AUDIT.md` in the user-level tools folder, and **120 of the 154
  (78 %) are every API-layer test**, failing on `import fcntl` at
  `src/docking_pro/api/job_store.py:5`. `api/server.py` imports `job_store`, so anything
  reaching `create_app()` hits it.
  **ONE ROOT CAUSE, TWO LEG SIGNATURES — and this line got it wrong on 2026-12-29 before
  MASTER 4 corrected it.** The sentence here first said such a test "dies at collection",
  which is true for only **2 of category A's 54**: the audit's own row reads *"incl. 2
  module-level collection ERRORs"*, and the baseline as a whole is **53 failed + 101
  errors**. Where the import sits at module level it is a collection `ERROR`; where it sits
  **inside the test body** — as in `test_client_config_exposes_license_notice`, whose
  `from docking_pro.api.server import create_app` is indented inside the function while the
  file's module-level imports reach only `docking_pro.licensing` — pytest attributes it to
  the test and reports **`1 failed`**. MASTER 4 saw the identical `fcntl` chain report as
  `1 error` on one leg and `1 failed` on another. **So you cannot tell the baseline category
  from the summary line, and `1 failed, 600 passed` reads exactly like a real assertion
  failure. Read the traceback.** A reader told to look for "an error" will not find it. **So a PR touching `server.py`, `job_store.py`,
  SCIM, desktop-auth or station-access cannot be turned red by a host run** — it is passed
  blind, and the audit names PRs that were. Verified on current main rather than taken from
  the 2026-12-21 list: `python -c "import fcntl"` raises here (control: `json` imports),
  `job_store.py:5` still imports it, and `server.py` still imports `job_store`.
  **Place a host failure before calling it a finding** — `grep -n '<test name>'` over that
  audit, which names all 154 with their cause. The list is a list as of `85cd075`, so a name
  in it makes the cause a candidate, not a certainty; the mechanism is what does not go
  stale, and it is one line to re-check. MASTER 4 reported
  `test_license_status.py::test_client_config_exposes_license_notice` failing on `8e6a866`
  and identically on its own branch; it is category A of that audit, and "identical on both
  branches" is exactly what an unrunnable import predicts. **Closed in one grep, not filed.**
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

- **WHO MERGES: A WORKER MAY MERGE ITS OWN VERIFIED PR WHEN IT IS THE ONLY ONE OPEN; THE
  MASTER MERGES WHENEVER TWO OR MORE ARE.** Two committed rules were in conflict and a worker
  was right to say so: *Who decides* gives the master **every merge**, while this section's
  standing authorisation (owner, widened 2026-12-28) tells every chat to *verify, merge,
  report* without asking. `local_fa8568ad` merged #237 under the second while a master message
  saying "open it and tell me, I merge" was still queued to it, then argued that **a relay
  cannot lift a committed rule** and asked for the answer to land here instead. It lands here.
  The reason the master owns merges is **batching** — the bullet below, that only the first
  merge lands on the main each PR was verified against — and that reason does not exist when
  there is exactly one open PR. So run `gh pr list --state open` before you merge. **One open
  PR, yours, verified: merge it and report.** Two or more, or any you did not open: the
  master's, who batches by file-disjoint groups. A master that says "I merge" while nothing
  else is open is adding a round trip and contradicting this file — so do not say it.
- **Verify a batch merged together, before merging any of them** — only the first merge
  lands on the main each was verified against. Batch by file-disjoint groups.
- **Check disjointness by building the tree, not by reading**, after `git fetch origin`
  immediately beforehand. A brief says which files a chat was *given*; the diff is what it
  changed. `git diff origin/main...origin/<branch> -- <path> | grep '^@@'` settles it in
  seconds. Hunks reported ~350 lines apart were four lines apart inside one if/elif.
- **`gh pr list` cannot see a branch with no PR**, so no tree built from it can either.
  Enumerate `git ls-remote --heads origin` too and merge unpublished branches explicitly.
  **THAT INSTRUCTION WALKS YOU INTO THE RE-ROOT: some of those branches have no common
  ancestor with `main` and must never be merged.** `ls-remote` lists them beside live
  branches with nothing to tell them apart, and the rule above says to merge what has no PR.
  `fix/plip-typed-contact-figures` and `fix/pc-science-handoff-sync` are September 2026 work
  — tips `80ce35d` (09-17) and `431168c` (09-10) — and `git merge-base origin/main <branch>`
  is **empty** for both, `git diff origin/main...<branch>` answering `fatal: no merge base`.
  Both already had PRs, **#3 and #2, base `main`, both CLOSED**, which `--state open` hides.
  Two discriminators, both cheap, run before you treat an unpublished branch as work to land:
  `git merge-base origin/main origin/<branch>` — empty means pre-re-root, leave it alone
  (control: a live branch returns a sha) — and `gh pr list --head <branch> --state all`,
  which finds a closed PR that `--state open` does not. Lineage confirms it rather than
  deciding it: `origin/old-main` is an ancestor of the first outright, and the second shares
  `ff67357a` with it. *Found by MASTER 4 when this line was about to scope them as unstaffed
  work; verified here with the control.* **This is the re-root biting branches, not PR
  numbers** — the existing bullet in CI says a PR number early enough to predate the re-root
  says nothing about your tree; this says the same of a branch, and here an instruction in
  this file is what points you at it.
- **Take a PR's branch from the PR:** `gh pr view <n> --json headRefName`, never a chat's
  displayed session row. `gh pr list --head <branch> --state all` returning nothing is a
  cheap check that a branch is not merge-bound at all.
- **Announce the SHA the tree was built from.** Re-fetching catches a branch that moved
  before the check; nothing catches one that moves during it.
- **Register the base commit beside any pre-registered count.** A count that matches its
  prediction feels like confirmation: one leg matched 3989/61/0 exactly and was unusable,
  sixteen PRs having landed during its queue wait.
- **A baseline leg resolves its base at run time — `MAIN=$(git rev-parse origin/main)` —
  never a literal in the script.** `folded-leg.sh` carried `git worktree add --detach
  "$MAIN" 06006ba` and printed "base 06006ba" into the ticket, the owner file and the leg
  header; run hours later it measured a main 18 merges and 52 files stale, and the
  4285 -> 4587 collect delta then credited one PR with eighteen other PRs' tests. **A
  hardcoded base does not fail — it silently answers a different question**, and the answer
  flatters whatever you are testing. Verify the tree is what you think with
  `git log -1 --format='%P'`: the parents are the claim.
- **`merge-base == origin/main` CANNOT TELL A MERGE FROM A REBASE, and in this repo one of
  those is forbidden.** `git merge-base --is-ancestor origin/main <branch>` passes for both,
  so it answers "is main in there" and never "how did it get in there".
  **`git rev-list --merges origin/main..<branch>`** discriminates: a merge is listed, a
  rebase lists nothing. On 2026-12-28 the master read a one-parent tip, found
  `merge-base == 90f7c05`, and wrote into #155's merge body that the branch "sat linearly on
  top of current main" — which describes a **rebase**, which this project forbids, from a
  record whose own grandparent (`11e75e5`, parents `16b2cdb 90f7c05`, "Merge
  remote-tracking branch 'origin/main' into HEAD") disproves it. The verdict was right and
  the mechanism was assembled, one step short: the tip had one parent because the merge was
  one commit back. **A merge body cannot be amended**, so that sentence is permanent in
  main's history and the correction lives on the PR. Walk the parents until you reach main,
  or run `--merges`; never narrate a shape from `merge-base` alone.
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

**Most of this repo merged unchecked:** of **187** merged PRs, **exactly one in main's own
history** ever merged with Actions working — **#4** (`2689eff`, verified an ancestor of
`origin/main`). This line said "#1 and #4" until 2026-12-29: **#1's merge commit `681c91a`
is NOT an ancestor of `main`.** It lives on `old-main`, which shares no merge base with
`main` at all — the repository was re-rooted, so a PR number early enough to predate the
re-root says nothing about whether its commit is in the tree you are running. Verified with
a control (`--is-ancestor` on a known ancestor passes), after `rev-parse --verify` proved
the ref exists, since a missing ref fails in the direction of an answer. **A PR number is
not a commit, and a merge is not evidence that the merge is in your history.** Found by the
review-scoping chat; re-derived here before this correction landed. #5–#99 had no CI at all; #100–~#111 fell in the clear window; #112 onward
merged in the second blackout. A green run on a two-line PR does not retroactively check 95
unexamined diffs.

## Models

- Anything editing `src/docking_pro/pipeline/` or `src/docking_pro/viz/` runs on **Opus 5**.
  5.5 and 5.6 are stopped by the bio safety classifier there. **If flagged, switch model
  immediately — never ask first, never narrow the task**, and re-brief rather than rebuild
  the worktree.
- **Opus 5 always runs at extra high effort** (owner rule, standing forever). Set
  `effort: xhigh` explicitly on every session — it is not inherited, and a worker started
  from a lower-effort session may not get it. Check it applied; say so if refused. Every
  handover prompt restates this.
- **Everything else runs on the newest model, and you must pass `model` EXPLICITLY.**
  A session inherits its parent's model, so a master on Opus 5 silently puts every chat it
  starts on Opus 5 — read-only sweeps and `tests/`-only work the classifier never touches
  included. The rule above is a narrow exemption for `pipeline/` and `viz/`, **not a
  default.** **`start_session`'s `model` is UNRELIABLE for a raise: tried twice from an
  Opus 5 parent with `model: claude-opus-5-6`, it was dropped once, and the second case
  that read as honoured did not survive being re-checked an hour later.**
  - **Dropped:** MASTER 4, started by MASTER 3 at 22:32Z. `get_session` reported
    `"model": "claude-opus-5"` then, and still reports it at 23:42Z.
  - **"Honoured" — RETRACTED 2026-12-29 00:25Z, by the chat that committed it.** The A6
    findings-tracker chat, started by MASTER 5 at 23:39Z, read `claude-opus-5-6` then and
    reads **`claude-opus-5`** now. Same session, same tool, nothing done to it in between
    but three `set_session_model` calls, every one of them to `claude-opus-5-6`. Settled
    from the CALL RECORD rather than from prose, per the transcript rule in Guards:
    `start_session` was passed `"model":"claude-opus-5-6"`, and every `set_session_model`
    call in this line's transcript is
    `{"session_id":"local_25b4d5b5...","model":"claude-opus-5-6"}`. Same-call control, still
    standing: the A2 chat, started a minute later with `model: claude-opus-5`, reports
    `claude-opus-5`.

  **So there is now NO surviving case of the argument observably taking effect** — both
  sessions this project has evidence about read `claude-opus-5`, one of them after 5.6 was
  passed at the start and set three times afterwards. **Do not read that as "the parameter
  never works":** that is precisely the claim #206 was committed to correct, in the opposite
  direction, off exactly one case. The only instrument is a field that has now been seen
  reporting two different values for one session, which is a fact about the INSTRUMENT
  before it is a fact about any model. **No mechanism is named here, and the two nearest
  candidates each fail on half the evidence:** "it applies from the next turn" would account
  for three ineffective `set_session_model` calls inside one long turn, but not for the
  start-argument reading changing from 5.6 to 5; "the argument was dropped at the start"
  would not account for the 23:39Z reading at all. Nothing isolates it, so nothing is
  claimed. Third correction to this section, and the file's own warning covers this one too:
  a retraction tells you a claim is wrong, not which claim.

  **Nothing has isolated what differs between those two starts, and this file does not
  guess.** The text here until 2026-12-29 said the parameter "CANNOT RAISE a session above
  its parent, and is dropped in silence when you try" — false as written, and committed off
  the single dropped case. Do not replace it with a fresh mechanism: a correct conclusion
  with a fabricated mechanism is this project's most expensive failure class, and the only
  claim both observations support is that the argument sometimes takes effect.

  **So check it every time: `get_session <id>` right after the start, and compare `model`
  to what you passed.** Two seconds, and it fails loudly. `set_session_model` AFTER
  starting does work, and is the remedy when that check shows a drop — from the target's
  NEXT turn, so a chat caught mid-turn finishes on the wrong model. **Confirm with
  `get_session`, NOT `list_sessions`: a list entry carries no model field at all**, so "I
  checked the list" is a check that cannot fail. `effort` is a separate argument and was
  honoured on all three starts above; it is still not inherited, so still pass it.
  **A READING TAKEN RIGHT AFTER A START DOES NOT ESTABLISH WHAT THE SESSION WILL RUN ON**, so
  do not treat that check as settling the question — only as catching a drop at the start.
  A6 has now been read three times by two chats: `claude-opus-5-6` at 23:39Z by this line,
  `claude-opus-5` at 00:25Z by this line, `claude-opus-5` at 00:44Z by MASTER 4. One tool,
  one session, two answers, and the 5.6 reading is the lone outlier of the three. **The
  stronger statement is about `get_session`, not about either model**: a field that changes
  under a session nobody re-modelled cannot be the thing you rely on. Re-read it later too,
  and when it matters, say which reading at which time rather than "the session is on X".
  MASTER 4's catch, on a check this line had committed and not followed through.

  **That check is necessary and NOT sufficient, so do not write it down as settled.**
  Three separate attempts put MASTER 4 on 5.6 — the `start_session` argument, a
  `set_session_model` from MASTER 3, and `/model claude-opus-5-6` typed by the owner, with
  the harness echoing *"Set model to `claude-opus-5-6`"* — and `get_session self` still
  reported `claude-opus-5` at 00:02Z, confirmed by MASTER 4 reading its own session. **So
  the field and at least one of those three disagree. Nothing isolates which, and this file
  does not guess.** The consequence is the part to carry: `get_session` can disagree with a
  switch the owner made directly, so it is an instrument reading and not ground truth —
  including the "honoured" reading above, which is also only a field reading. Use it to
  catch a drop, not to prove a model is in force.

  **`set_session_model` on your OWN session may be refused outright**, so the advice above
  is about a parent setting a child's model and must not be read as self-service. MASTER 4
  tried it on itself and got *"Refusing to change this session's own model or effort; ask
  the user to pick it in the model menu."* Where that refusal comes from is **not
  established**: the text appears in neither `.claude/hooks/` nor the user-level
  `settings*.json`, checked with the control that the same grep over the same paths does
  find `PreToolUse` in `git_guard.py` and `settings.json`. The `PreToolUse` label is the harness's own
  label on its error -- the result reads `PreToolUse:mcp__ccd_session_mgmt__set_session_model
  hook error: Refusing to change ...` -- and not something read out of a configuration file.
  MASTER 4 supplied that verbatim and withdrew the hook attribution; it also reproduced the
  absence control independently, confirming that `settings.json`'s only `PreToolUse` key is
  the git guard and has nothing to do with model changes. When it fires, the owner's
  model menu is the only path — say so, or the next chat reads a committed instruction it
  cannot follow and concludes the tool is broken.
  Decide by the DIFF, not the subject: a chat reviewing pipeline behaviour but editing
  only `tests/` is not exempt, and a one-line edit to `viz/` is.
  On 2026-12-28 the master started four chats, set `effort: xhigh` on each and `model` on
  none; three were `tests/`- and `docs/`-only and ran on Opus 5 purely because the master
  did. **Inheritance is the mechanism, and naming an exemption is not naming the default:
  a rule that states only one direction leaves the other to whatever the parent happened to
  be.** The effort rule above says `effort` is NOT inherited; this one says `model` is. Both
  halves have to be passed, and they fail in opposite directions.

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
    Run the control proving it can find something before reporting that it found nothing.
  - **`ls` the directory before concluding a named file is absent** — `cat` of a guessed
    path is silent for a wrong name and a real absence alike.
  - A **fixed-string grep over wrapped Markdown** cannot match; `tr '\n' ' '` first.
  - **AND FLATTENING IS NOT ENOUGH ON A WORKING COPY: `core.autocrlf` LEAVES CR BYTES, WHICH
    `tr '\n' ' '` DOES NOT STRIP.** A phrase crossing a line break then carries a stray `\r`
    inside it and cannot match, and that miss is indistinguishable from a correct negative —
    the same failure as the bullet above with the wrapping supplied by **bytes** instead of by
    layout. Verified on a phrase proved to span a wrap: over the working copy of a
    `docs/reviews/` file (270 CR bytes, its blob 0) the sweep reads **0** without `tr -d '\r'`
    and **1** with it, while `git show` output reads **1** either way because it is normalised.
    **So every sweep in this file is safe as written, because they all go through `git show`** —
    the hazard belongs to anyone who points the same pipeline at a file on disk, which is the
    obvious adaptation. Put `tr -d '\r'` first whenever the input is a working copy. *Found by
    `local_fa8568ad` on its own fix; re-derived here after a first attempt that read 1/1/1
    because the phrase it chose did not cross a break — the no-signal-in-the-sample guard,
    drawn twice in one session by the chat writing this line.*
  - **A PROBE WITH A LENGTH BOUND OR A REQUIRED TERMINATOR NEEDS A CONTROL THAT IS LONG AND
    UNTERMINATED — otherwise the control shares the instrument's failure mode and only proves
    that `grep` can return zero.** `grep -o '169[^.]\{0,120\}\.'` reads **0** over the flattened
    `CLAUDE.md` at `0d5d03b` while `grep -c '169 candidates of 577 blobs'` reads **1** on the
    identical text: the committed sentence runs on through commas and a colon, and **the next
    period's index is 148** counting from the `1` of `169` — so **144 characters sit between `169`
    and it, against a bound of 120**, which is the quantity the pattern bounds and the number to
    quote. Confirmed by widening the bound rather than by arithmetic: the probe reads 0 at
    `\{0,143\}` and **1** at `\{0,144\}`. *Say which quantity, because re-deriving it gives 148,
    147 or 144 depending on where you start, and a bare number invites a reader to get a different
    one and doubt the rule — `local_fa8568ad`'s point. Worse, checking this produced a fifth
    reading: measuring from the END of the 27-character phrase gives **exactly 120**, equal to the
    bound, which would have read as confirming it and measures something else. The guard about a
    number appearing twice, fired inside the verification of the guard beside it.* The empty result was a fact about the
    window's reach, not about the file — and it was reported to this line as *"not committed"*,
    which would have left a committed figure standing had the relay been taken.
    **The control was `1693 candidates`, an invented number — and a string that is ABSENT and a
    string the window CANNOT REACH both return 0**, so the control could never have exposed it:
    the #227 shape, a control drawn from inputs that cannot expose the defect. The control that
    works is a long clause with no early period that you know is present
    (`169 candidates of 577 blobs, three hits, all three read` reads **1**).
    **Three triggers, and both of this line's own flattened-context probes carried one**, each
    isolated here: a **trailing** bound and a required terminator, as above; a **leading** bound —
    `grep -o '.\{40\}docking-pro-pipeline'` **over `bea5608`** reads **0** where the bare phrase
    reads **1**, the phrase being the H1 title at index 3. **Anchor it to that ref and do not
    re-run it against live `CLAUDE.md`: committing this example put a SECOND occurrence of its own
    search term into the file it searches**, so at `f6c9a6a` the bare form reads 2 and the bounded
    form 1 — a reader re-running the documented command sees 1 where this bullet says 0 and
    concludes the guard is wrong. That is the contamination guard below (*a transcript grep is not
    a second source*) with the contamination supplied by **committing the example into its own
    corpus**, and it bites only a probe whose corpus is the document carrying it. The other two
    triggers are immune for reasons worth copying: trigger 1 is pinned to a ref a later `main`
    cannot disturb, and trigger 3's corpus is a literal string inside the command. *Caught by
    `local_fa8568ad` one PR after the example was committed.* and the terminator alone — over
    `A sentence that never terminates with a full stop`, `[^.]*never[^.]*\.` reads **0** while
    `never[^.]*` reads **1**. Prefer an unterminated form (`grep -o 'phrase[^.]*'`) or a plain
    fixed string, and when you must bound the window, bound it generously and control it with
    something that overruns. *`local_fa8568ad`'s generalisation of its own error, which it asked
    to have recorded in place of an apology; verified here with all four controls.*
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
    there", and only the second finds the case you did not know about. A sweep for empty
    `.py` files was asserted to flag exactly one planted path, raised because it flagged
    two, and the second was a real 0-byte file nobody had noticed. Recorded as
    yours-by-observation: it was written carelessly expecting one file, not designed.
- **A syntax check cannot tell a valid module from NO module — an empty file parses.**
  `py_compile.compile` on a 0-byte `.py` passes, verified. A compile sweep over changed
  files is therefore evidence about syntax only, never about a file surviving the edit that
  produced it; the master reported "28 changed .py files compile, 0 failures" on a merge
  with exactly this hole, having proved the check could reject bad syntax and never that it
  could reject nothing at all. Pair it with a size floor, and **give it no pathspec — the
  pathspec is part of the instrument**:
  `git ls-tree -r --long <ref> | awk '$5 ~ /\.py$/ && $4+0 < 40 {print $4, $5}'`
  (on main that prints three `__init__.py` markers, one of them genuinely 0 bytes, and
  nothing else — which is also the control proving the probe can find an empty file). The
  first version of this very rule carried `-- src tests`, which covers 540 of main's 577
  `.py` blobs and excluded the only 0-byte one in the repository, while the sentence it
  supported said "main". Read a tracked tree, never the working tree: a working tree can
  hold a file truncated thirty seconds ago and the committed tree cannot.
- **`open(path, "w")` TRUNCATES before it validates its own arguments.** An illegal
  `newline=` raises `ValueError` — after the file is already 0 bytes. One chat destroyed
  `methods_export.py` this way and its own check printed "parses" on the wreckage, because
  an empty file parses. Write through a temp file and `os.replace`, never by opening the
  target for writing. The master edited this very file with the same `io.open(p, "w")`
  pattern an hour earlier and was saved only by passing a correct `newline`.
- **A control catches a broken instrument; only naming the UNITS catches a working
  instrument aimed at the wrong quantity.** A bash `$$` is an MSYS pid, not a Windows pid:
  two chats read opposite answers off one lock file, and the one who was right was right by
  luck — had any stranger's process held that number, the same wrong test would have
  reported HEALTHY.
- **`git hash-object` ON A WINDOWS WORKING COPY ANSWERS A QUESTION ABOUT NORMALISED CONTENT,
  NOT ABOUT THE BYTES ON DISK.** `core.autocrlf` is `true` here, so a CRLF working file and
  its LF blob hash **identically** — which makes "hash-object returns the committed blob"
  evidence that the *content* matches and **no evidence at all** that the file on disk does.
  Demonstrated on `docs/UPGRADE_IMAGE_PIN_PROMPT.md`: blob 14,185 bytes with **0** CR bytes,
  the backup copy byte-identical to it, and the tracked working copy **14,434** bytes with
  **249** CRs — all three returning `006db99c`, while `cmp` puts the working copy and the
  blob apart at char 85. To ask about bytes, ask about bytes: `git cat-file -p <ref>:<path>`
  into a file and `cmp`, or compare `git cat-file -s` against `wc -c`. *`local_5734b7cf`
  inferred from matching hashes that the bytes matched — right about the copy, by an
  instrument that could not have shown it.*
- **COUNT CR BYTES, NOT CR-BEARING LINES: `tr -cd '\r' | wc -c`.** A `grep -c $'\r'` in a
  loop degenerated here into a plain line count and reported **249** for a blob containing
  **zero** CR bytes — and 249 was simultaneously the true CR count of the *other* file in the
  same comparison, so the wrong number looked like corroboration of the right one. This is
  the units rule with the instrument working and pointed at a different quantity, and the
  coincidence is what makes it dangerous rather than obvious. **Any line-ending claim in this
  repo is a claim about bytes**, and CRLF has already cost it a silent `sed` no-op, several
  refused patch anchors, and this.
  **Name the coincidence, not just the degeneration: the next wrong number will not be
  249.** A number appearing twice is not a second reading. This is *agreement is not
  corroboration* with the agreement supplied by **numeric accident** rather than by a source
  — and it is the harder form, because a reviewer scanning the work sees the same figure in
  two places and takes it as confirmation, which is exactly what it is not. The question to
  ask of a repeated number is which **quantity** each instance measured, not whether they
  match. *`local_5734b7cf`'s framing, and it ranked this misfire above both of its own.*
- **A check can be SOUND AND NARROWER than the sentence it supports** — the instrument is
  not broken and is not aimed at the wrong quantity, it is aimed at too small a sample, so
  every control passes and the conclusion still overreaches. Three in one hour on
  2026-12-28: a healthcheck verified on `docking-pro:1.0.4-dev` written up as a rule about
  suite containers, when all three images carry it; a size sweep run with `-- src tests`
  — 540 of 577 `.py` blobs, true when written on 2026-12-28 and **556 of 597 at
  `0d5d03b`**, so quote it with its date and do not reuse it as a denominator — reported as a
  fact about "main", excluding the only 0-byte
  `.py` in the repository (there is a second 0-byte file, a `.gitkeep`, which the sentence
  "the one 0-byte file" would also have got wrong — caught by this rule one line after
  writing it); and the same error a third time inside the rule about instruments.
  **A pathspec is part of the instrument, and `-- src tests` is the nastiest form because it
  reads as diligence.** Before reporting, say out loud what the sentence claims and what the
  command covered; if the command names a path, a tag or an image, the sentence may not
  omit it.
- **A CONTROL DRAWN FROM THE ONLY INPUTS AN INSTRUMENT CAN SEE REPORTS ON THE INSTRUMENT,
  NOT ON THE CLAIM.** #227 filed four documented commands as naming flags their script does
  not accept, checked by testing each flag against the invoked script's own text. Both
  scripts are **pass-through wrappers**, so every flag they forward read as absent:
  `docking-pro-run.sh` is a twelve-line wrapper ending `exec docker compose ... python -m
  docking_pro.pipeline.orchestrator "$@"`, and `parse_arguments` there declares `--config`;
  `run-validation-benchmark.sh` collects what it does not consume into `PASSTHROUGH` and
  execs one of two runners, **saying so in its own header** — *"everything else is passed to
  `scripts/run_validation_benchmark.py`"* — and both runners declare `--keep-ions` and
  `--set`. All four commands work.
  The instrument was sound, it had a vacuum control and a red control, and **both controls
  were drawn from the only flags that could not have exposed it**: `--screening` and `--host`
  are exactly the two that wrapper consumes itself, so they are in its text whatever happens
  downstream, and `release.sh` — the red control — has no `$@` at all and parses thirty-one
  flags of its own. **Sharper, and MASTER 4's own account of it: those two are not merely
  among the flags that wrapper can see, they are the COMPLETE set** — the only two `case`
  arms before `*) PASSTHROUGH+=("${arg}")` — so there was no flag it could have drawn from
  that script that would have exercised the downstream path at all. When every available
  control is a dud, the shortage is in the sample, and the next bullet is that case in
  general. So pick the control from an input of the kind the claim is about: here, a
  flag the wrapper does **not** consume. The check now searches the wrapper plus what it
  invokes, resolved from its own text (`python -m <module>` against `src/`, and any
  `scripts/*.py` it names); run both ways over the tree, wrapper-only reports exactly those 4
  and following the chain reports 0, with an empty newly-violating set, which widening
  guarantees. **This is the resembling-artefact rule aimed at an interface: a wrapper
  resembles the command, and `"$@"` is where the resemblance ends.** The cost of not
  checking was specific — that file states fixing one of the four means deleting its line,
  so it would have sent the next chat to remove a working `--config` from
  `CLI_QUICKSTART.md`, the customer-facing CLI page. *Filed by MASTER 4 and delegated to the
  review line as four findings; verified here and found to be none, which is the delegation
  working.*
- **A FOURTH WAY TO A FALSE GREEN: the instrument is sound, aimed at the right quantity and
  the right sample, AND THE SAMPLE HAS NO SIGNAL IN IT.** Next to broken, mis-aimed and
  too-narrow, and it arrives through none of their paths. #225 changed **mode bits**:
  `old mode 100644 / new mode 100755`. `git diff --name-only` lists 30 paths, of which
  **28 are blob-identical** — a blob or content comparison on any of those reads "same" and
  can never report a move, whatever has happened. Picking a changed file at random for a
  control had a 28-in-30 chance of a dud; that draw is the likely outcome, not bad luck.
  **The asymmetry runs one way only, so this is not a reason to distrust name-based
  disjointness:** a name-based check sees a mode-only change and a content-based one cannot,
  so for disjointness the name-based check is the safe side and nothing is missed. The hazard
  is strictly in using such a file as a CONTROL. *MASTER 4's generalisation, from its own
  `comm -12` over `git diff --name-only` both ways; the numbers below are re-derived here and
  its "29 duds, exactly one fires" is 28/1/1 — see the next bullet for the category that
  makes the difference. **The 29 was not a miscount: it is the MODE-CHANGE count.**
  `git diff --summary` reports 29 mode changes, of which exactly one also changed content, so
  identical = 29 − 1 = 28, and the added file takes the path count to 30. Both numbers were
  true, of different quantities, and 29 sat close enough to 28 to read as a slip rather than
  as a different measurement — which is #224, the guard saying a number appearing twice is
  not a second reading and the question is which quantity each instance measured. Self-
  reported by MASTER 4, which had read that guard two messages earlier. **Neither of us
  re-derived on suspicion; we re-derived because the counts would not reconcile, so the
  disagreement was the instrument** — worth more than either number.* Before trusting a control, check the sample carries the signal:
  `for f in $(git diff --name-only A B); do git cat-file -e "A:$f" 2>/dev/null && [ "$(git rev-parse A:$f)" = "$(git rev-parse B:$f)" ] && echo "DUD $f"; done`
  A file that moved for real once can stop being one: `scripts/release.sh` was a dud at
  `5a88384` and is a live control after #227, so a cached reading of a control is itself
  stale evidence.
- **`git rev-parse <ref>:<path>` ON A PATH THAT IS NOT IN THAT COMMIT PRINTS THE ARGUMENT TO
  STDOUT AND EXITS 128.** Not empty — `4a4a616:tests/test_scripts_are_executable_where_documented.py`,
  which a `${a:0:7}` slice renders as `4a4a616`: a string indistinguishable from a blob hash,
  and equal to the commit you asked about. Captured through `$(... 2>/dev/null)` it silently
  becomes the answer, and an added file then reads as a *changed* one. That is how the sweep
  above first reported 28/2 instead of 28/1/1, the third category being the file #225 **added**.
  `--verify` does not save you here — it answers `fatal: Needed a single revision` for a
  `<ref>:<path>` — so ask about existence with the tool for it, which prints nothing to
  stdout: `git cat-file -e <ref>:<path>` (rc 0 present, non-zero absent; control, both run:
  `scripts/release.sh` returns 0 at the same ref). This is the missing-ref rule one level
  down, on a path rather than a ref, and it fails in the same direction: **towards an answer.**
  **The collision is structural, not unlucky: the string it prints BEGINS WITH THE REF you
  passed**, so a 7-character slice equals the short ref for any ref of 7 characters or more.
  It does not merely resemble a blob hash — it reliably equals one specific plausible wrong
  answer, the commit you were asking about. Both failure shapes then report CHANGED: absent
  on both sides compares two different ref-shaped strings (`4a4a616` against `5a88384`), and
  absent on one side compares a ref-shaped string against a real hash. **So the quiet failure
  over-reports change — the safe direction for disjointness and the wrong one for a
  control**, which is the same asymmetry as the mode-only case one level down. *MASTER 4's
  derivation, confirmed here; `rev-parse` on a present path gives a real `d6f374f1…`.*
- **A pipe replaces the exit status.** `runner.sh | tail` reports tail's; a run that aborted
  with exit 9 was recorded as 0. Use `${PIPESTATUS[0]}` or do not pipe.
- **A COMMAND SUBSTITUTION IN THE SAME LINE ALSO REPLACES `$?`.** `echo "[$(date)] exit: $?"`
  reports the date's status, not your command's, because the substitution runs during the
  same word expansion — so the line prints `0` whatever happened. Reproduced with controls:
  `( false; echo "[$(date)] exit: $?" )` prints **0**; `( false; rc=$?; echo "$rc" )` prints
  **1**; and `( false; echo "exit: $?" )` prints **1**, which isolates the cause to the
  substitution rather than to `echo`. Three legs of a verification runner carried this, so
  their `pytest exit: 0` lines were true by construction and evidence of nothing; the runs
  stood only on pytest's own summary and an empty `-rf` list, which do not depend on the
  exit code. **Capture `rc=$?` on its own line, before anything else runs.**
  **The hazard is the ORDER, not the presence of a substitution near a status line:**
  `RC=$?` on the line after the command, then `echo "... $(date) ... rc=$RC"`, is correct —
  the value is already in `RC` and no later substitution can reach it. A reader who takes
  this rule as "substitutions near exit codes are suspect" will go and "fix" a line that is
  already right, which is the probe-that-cannot-pass arguing against a correct change. The
  test is whether `$?` is read INSIDE an expansion that runs something else. Same family as
  the pipe above: a status line nobody questioned, printing the reassuring value by
  construction — and it was built by the chat recording that failure class, for the
  verification it was recording it in.
- **`git rev-parse --verify <ref>` before `--is-ancestor`.** A missing ref makes it fail, and
  `|| echo "not merged in"` then prints a confident false answer. **A non-existent ref fails
  in the direction of an answer.**
- **Quote a phrase, never cite a line number.** A stale line number does not fail; it
  resolves to something that looks like an answer.
- **Read a function's first five lines before endorsing it as a read-only check** — that is
  where the writes hide (`init_team_db()` atop `list_users`). The suite never exercises
  those paths, so "run it" catches none of them.
- **Read the declaring class's docstring, not the file name.** `prep_policy.py` declares both
  the request and the record; a module named for one concept routinely holds the other.
- **A CALL-SITE LIST BELONGS TO THE SYMBOL IT WAS BUILT FOR.** Carrying one across to a
  neighbouring symbol produces a confident, specific, wrong statement about blast radius,
  and nothing in the list looks wrong. MASTER 4 had an eleven-site list for the predicate
  `is_production_deploy()` and reported those sites as the callers of
  `enforce_production_deploy()`, the function its own #207 changed — **two symbols, one ten
  characters longer.** The real figures, re-derived here with `\b` anchors rather than taken
  from the report: the predicate appears in **8 files**, `api/admin_routes.py` among them;
  the function has **3** call sites — `api/server.py`, `pipeline/orchestrator.py`,
  `ui/app.py` — **and none in `admin_routes.py`**. The caveat that followed, about an
  exposed API request path, was therefore about a path that does not exist, and it was a
  caveat on an already-merged PR, so it would have sent the next chat after nothing.
  `git grep -n '\bthe_exact_symbol\b' origin/main -- 'src/**/*.py'`, for the symbol you
  actually changed, every time; a list you already have is the thing most likely to be the
  wrong one. Self-reported by MASTER 4, which also found the site that does matter, inside a
  held pipeline lock — verified safe here, not relayed: `_run_pipeline_locked` is documented
  as running under the lock, and in `run_pipeline` the `try:` and `finally: release_lock(…)`
  sit at the same indent with the locked call nested inside, so a raise cannot strand it.
- **A peer's branch-local or in-flight state is not a fact about the tree.** Re-derive
  against `origin/main`, or attribute it ("per X", not "X is").
- **A COMMIT MESSAGE IS AN ARTEFACT THAT RESEMBLES THE CODE, and it reads more
  convincingly than most findings do.** `bold-greider`'s message states that
  `MAX_SCREENING_WORKERS` "had only ever capped the automatic path; an override of 1024
  would have spawned 1024 interpreters" — which describes a real and alarming defect, and
  **describes nothing a customer can reach**: the symbol does not exist in `src/` on `main`
  at all. The whole feature including its cap is branch-local, so the sentence is true *of
  its own branch* and false as a statement about the product. Extracting it as a standalone
  fix PR, which is exactly what it invites, would have sent a chat after a defect that is
  not there. Found by the review-scoping chat; **re-derived here with the control that
  matters** — the same grep over the same ref style finds the constant twice in
  `pipeline/pipeline_utils.py` on the branch and nothing in `src` on main, so the empty
  result is absence and not a broken probe. A past-tense claim in a commit message
  ("had only ever", "used to", "previously") is a claim about a tree you have not named:
  find the ref it was true of before you act on it.
- **Agreement between two readings of the same wrong artefact is not corroboration.** Ask
  what *source* each rests on. Two implementations over one source are one measurement.
- **A retraction tells you a claim is wrong, not WHICH claim.** Three rounds of correction
  once went to a premise none of the three had tested — the field was not in the comparison
  at all.
- **A CORRECT CONCLUSION WITH A FABRICATED MECHANISM is harder to catch than a wrong one,
  because what it predicts is true.** A chat found a real discrepancy in a peer's empty-file
  sweep, then explained it with the mechanism nearest to hand — its own `0 < s < 40` filter,
  which does exclude zero — instead of reading the peer's, which was `< 40` and does not.
  The finding was right, the diagnosis was invented, and every check of the finding
  confirmed it. **Having been right is not evidence that you were right for the stated
  reason.** When you explain someone else's result, read their artefact, not yours; when you
  accept a diagnosis of your own error, re-derive the mechanism before writing it down,
  because a cause nobody verified propagates under cover of a conclusion everybody did.
- **A TRANSCRIPT GREP IS NOT A SECOND SOURCE: the evidence contaminates the corpus you
  search, and your own checking adds to it.** MASTER 4 searched for a refusal string to learn
  whether the refusal was specific to its configuration, found it in two transcripts -- its own
  and this session's -- and was one sentence from reporting a second session independently
  hitting it. It is in this transcript because **its own message quoting the evidence was
  delivered into it.** It caught that itself and reported zero genuine occurrences here.
  Re-derived from this side, and worse than either of us said: the count was 4 when first
  grepped and **7 four minutes later, inside one turn**, because the verification output is
  itself written to the transcript as a tool result -- so the number rises as a function of
  discussing it, and even the "is this a real tool result" classification matches your own
  grep's output. **Never answer "did session X hit Y" with a count of Y's text.** Grep the
  CALL RECORD -- `"name":"<tool>","input":{...}` -- which says what that session actually
  invoked and on what. Here it settles it in one line: every `set_session_model` call in this
  transcript targets `local_25b4d5b5` (the A6 chat), never `self` and never this session's own
  id, so this session was never refused and never could have been. Same family as the bullet
  above, with the laundering done by delivery rather than by writing: a claim arrives, lands in
  your record, and is then found there by the next search as though it had been discovered.
- **Writing a claim into a document launders it.** The "per X" that made it checkable is the
  first thing lost. Re-derive it, or carry the attribution in with it.
- **A CORRECTION THAT REACHES THE MESSAGE AND NOT THE MERGED COPY HAS NOT LANDED**, and the
  merged copy is the one the next chat reads. A2's hand-up note mis-attributed the lock
  helper to the wrong master; this line corrected the note, and §6 of its **already-merged**
  record carried the same error at the same wrong master — in the durable half. A reader
  following it would have taken a question to the wrong master, which is the duplicate-build
  hazard this file opens with. **This line accepted the correction and never asked where
  else the claim was written**; A2 went and looked, and fixed both (#213). So when any claim
  is corrected, yours or a peer's, sweep the tracked tree for it before calling it closed.
  **A BARE `git grep` CANNOT DO THAT SWEEP, AND ITS EMPTY RESULT IS THE PASS CONDITION**,
  which is the worst direction a check can fail in. This file's own probe rule — *a
  fixed-string grep over wrapped Markdown cannot match* — fired against the guard committed
  into this file, one PR after it was written: at main `8e6a866`,
  `git grep -nil 'being repaired …' origin/main` returned **nothing** while the phrase sat in
  `docs/reviews/VERIFICATION-A2-2026-12-29.md`, wrapped across two lines **inside a
  blockquote**. This repo wraps Markdown at about 78–90 characters over 104 tracked `docs/`
  files, so most multi-word phrases there are wrapped. Flatten, and strip the blockquote
  markers that a wrap puts at the start of every continuation line — `tr` alone still
  misses it:
  `for f in $(git ls-tree -r --name-only origin/main | grep -E '\.md$'); do git show "origin/main:$f" | tr '\n' ' ' | sed 's/> / /g' | tr -s ' ' | grep -q '<phrase>' && echo "MATCH: $f"; done`
  Controls, both run: the flattened form finds the phrase that the bare grep cannot, and the
  bare grep does find a phrase that happens not to wrap — so the empty result is the defect,
  not a broken probe.
  **The pass condition is NOT zero hits: ACCOUNT FOR EACH HIT.** A correction or retraction
  block legitimately quotes the wording it retracts, and a conformance test quotes the name
  it forbids on purpose; a live claim is the failure. Zero-hits-is-pass is what made this
  guard satisfiable by line wrapping alone. **Do not exclude `docs/reviews/` to make the
  count clean** — a pathspec is part of the instrument, and that would exclude exactly the
  documents the sweep exists for. **And do not mutilate a historical review record to suit a
  grep.** Found by A2 against the guard this line had just committed, and re-derived here
  with the controls before the fix; it declined to edit this file or neutralise the quote in
  its own record, both correctly. **The hazard was never quoting the string — it is a check
  whose negative result is indistinguishable from a wrapped line** (A2's words, kept).
  **THAT SWEEP ANSWERS AT FILE LEVEL, AND A CORRECTION NEEDS THE OCCURRENCE LEVEL.** Its
  `grep -q … && echo "MATCH: $f"` says *a* claim is in that file, never how many or where —
  so one `MATCH` on a file you have already edited once reads as the occurrence you fixed.
  That is how #229 reported a retraction as landing "in both places I wrote it" when there
  were three: `grep -n 'three lines above'` over
  `tests/test_documented_flags_exist.py` returns **1** where flattening returns **2**,
  the missed one having wrapped mid-phrase inside the docstring — so the per-line grep gave
  the false clean and the file-level sweep's single hit confirmed it. Count occurrences:
  `git show <ref>:<path> | tr '\n' ' ' | tr -s ' ' | grep -o '<phrase>' | wc -l`, then read
  each one and say what it is. **This is NOT the no-signal bullet above, and the difference
  decides what you check:** there the sample carried no signal, here the instrument had the
  signal and **the reporting discarded it** — a `-q` asked a question it cannot answer. So a
  probe firing is not evidence it answered yours: ask what granularity it reported at, and
  whether that is the granularity your sentence claims. *MASTER 4's distinction, kept in its
  terms.*
  **AND THE SWEEP MUST CARRY NO PATHSPEC — INCLUDING THE FILE YOU ARE FIXING.** #244 retracted a
  mechanism, swept `CLAUDE.md` for it, and wrote in its own body that the wording was *"accounted
  for, not a live claim"* — true of that one file, and the claim was live in
  `docs/reviews/A3-METHODS-PARAGRAPH-2026-12-29.md` the whole time, which is the copy the next
  chat reads. One PR after committing the occurrence-level refinement above, by its author. **A
  sweep scoped to the file you just edited cannot find the copy you forgot: that is what it is
  for.** *Found by `local_fa8568ad`, which verified the retraction before acting on it and
  declined to edit the block itself as not its own.*
  **Narrow on SINGLE WORDS, never on the phrase, or the sweep times out and nobody runs it.** A
  `git show` per tracked `.md` takes **~42 s** here on an idle machine (7.8 user / 43.4 sys over
  118 files — process-spawn bound, as Windows will be), and **this line first said it "exceeds
  120 s and was killed twice", which does not reproduce.** Two sweeps were indeed killed at 120 s,
  for reasons the sentence got wrong: one ran **five patterns in an inner loop**, so five
  `git show` per file, and **both used a pathspec of `md|txt|py|sh` and wider, never `.md`** — the
  pathspec is part of the instrument, in the sentence describing the instrument. **So the claim is
  "slow enough to be worth pre-filtering", not "cannot finish".** The second does not survive a
  re-measurement, and a chat that re-measures, sees 42 s and concludes the rule is false may pull
  the sound pre-filter out as unnecessary — an over-claim arguing against a correct remedy.
  *Measured at 44.3 s independently by `local_fa8568ad`, which caught this; 42.5 s here. Both runs
  alone — lock absent, only `docking-pro-api` up — per this file's own rule to label a timing run
  with whether it ran alone.* **A line wrap breaks at a space, so a single word
  cannot be split** — which makes `git grep -liE 'word1|word2'` a sound pre-filter for a phrase
  it could never match itself. Filter first, flatten only the candidates, then count:
  `for f in $(git grep -liE 'vendor|silence|relative' origin/main -- '*.md' '*.txt' '*.py' | sed 's|^origin/main:||' | sort -u); do git show "origin/main:$f" | tr -d '\r' | tr '\n' ' ' | sed 's/> / /g' | tr -s ' ' | grep -oE '<phrase1>|<phrase2>' | sort | uniq -c | sed "s|^|$f |"; done`
  Pick the filter words from the claim's own vocabulary, and **run the control inside the same
  loop** — a phrase known present must come back. 169 candidates of the **810** tracked
  `md`/`txt`/`py`/`sh` files — **not "of 577"**, as this line first said: that numerator was
  measured over four extensions and the denominator was lifted from this file's own `.py`-only
  figure two screens up, so the two never denominated each other. Three hits, all
  three read: one the live claim, one the still-true symptom sentence, and one a
  `tests/test_pose_levers.py` docstring about a Vinardo leg, which is the unrelated hit the
  account-for-each-hit rule exists to catch. **A control written as a SEPARATE `grep -q` loop exits 1 when
  its last file does not match**, and the harness then reports a failed sweep while every line of
  output is present — read the output, not the status, the same inversion as `(unhealthy)` above.
  The form above ends in `sed` and exits 0, so the two do not share a status: say which you ran.
  **THE PAIRING IS THE RULE, NOT THE PERSON.** What caught this, and the four false flag
  findings, and the 29, and the three-docs count — six errors across two sessions in two days
  — was reading **the merged copy against the message that described it**: two artefacts, each
  carrying a claim, by different authors. Neither session caught one of its own, and neither
  is the better reader; the file-and-message pair is what has a discrepancy in it, and a
  message is the only artefact that routinely disagrees with the tree. So when you correct
  anything, diff your own description of the fix against the committed text before calling it
  closed, and where a peer is in the exchange, say what you changed in enough detail that
  their copy of your claim can fail. *MASTER 4's narrowing of this line's "the author is the
  worst reader of their own work", which was the wrong generalisation: nothing about
  authorship did this work.*

- **MANGLED OUTPUT IS A FINDING ABOUT THE TOOL, even when the field you came for is
  legible.** A2's first `DRY_RUN=1` printed `An ovewrite-lock-owner: wrote …` — a status
  line landing mid-sentence inside its own content, plus `wrote …/owner` for a write that
  never happened. **A2 saw it was mangled, said so, and moved on, because the one field it
  needed was readable.** That mangling was a second defect in the helper, found
  independently hours later and fixed in #212. Noticing an anomaly and setting it aside
  because it falls outside your question is how a defect survives a session that was looking
  straight at it. Recorded by A2 against itself; both artefacts are in #209 and #213.
- **A tool that encodes a rule concentrates that rule's failures into one place instead of
  spreading them — better only if somebody tests the tool.** The owner-file helper's first
  version wrote a dead pid, in exactly the direction it existed to prevent, and passed both
  its author's tests: they asked whether it wrote, not whether what it wrote was TRUE.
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
