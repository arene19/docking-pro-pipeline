# CLAUDE.md shortened, 2026-12-31: what was cut, and where it went

The owner asked on 2026-12-31 for `CLAUDE.md` to be shortened ("waaaay too much"). This note is
the lossless half of that edit. **Every passage that was removed or materially condensed is
quoted verbatim below**, so the words cost nothing per turn and nothing is gone. Compare
`docs/reviews/CLAUDE-MD-SHORTENING-2026-12-29.md`, which did the same for the 2026-12-29 cut.

- **Old:** `git show ae3fa02d36b3:CLAUDE.md`, 47,179 characters (47,279 bytes, newline-normalised),
  split into 173 units (each heading, paragraph, blockquote, bullet and nested bullet). The
  brief's "47,279 characters" is the byte count.
- **New:** `CLAUDE.md`, 19109 characters (19117 bytes), measured the way
  `tests/test_rulebook_stays_small.py` measures: `len(read_text(encoding="utf-8"))`, universal
  newlines. `MAX_CHARS` is ratcheted from 55,000 to 20,000 (+4.7 % over the measured size,
  never up).
- **Dispositions:** 16 units `kept` verbatim, 123 `condensed` (the operative rule is
  in the new file in fewer words), 34 `moved` (nothing of the unit is in the new file;
  verbatim here). 160 command-like tokens of the old file are absent from the new one, each
  justified in the last section.
- **Policy, taken from the file's own rule** ("a guard that is not a command, a script or a check
  that fails loudly has not earned a line"): every **constraint** and every **guard that names a
  command, script or check** stayed; the goal section, who-decides and the owner-only list
  (both parked items), the git rules and the standing authorization, the suite-lock commands and
  the never-clear-a-lock family, the models rule, the CI-off notice **with its delete-me trigger**,
  and the merge-check PASS rule stayed. What was cut: incident narratives and their figures
  (percentages, word counts, PR counts, shas), line-number citations (the file's own rule forbids
  them), worked examples and their controls where the rule survives in one clause, and bullets
  that are prose asking the next chat to remember something with no command behind it.
- **All ten `##` headings are unchanged** (`The goal`, `Who decides`, `Git`, `Sharing the machine`,
  `Running the suite`, `Merging`, `CI`, `Models`, `Guards: how to not be wrong`, `How to report`):
  `.claude/hooks/git_guard.py` says "See CLAUDE.md > Git" and `.claude/skills/verify-change/SKILL.md`
  cites `"Sharing the machine"` and `"CI"`.
- `docs/HOW-I-RUN-THIS.md` is **unchanged**: every owner-facing expectation it states (the one
  command decides a merge, one builder and at most one reviewer, report in the three-part shape,
  the owner-only list) is still in the new file.

## Judgement calls the overseer should challenge

Each is a place where the cut is a judgement, not a mechanical consequence of the policy. All of
the removed text is verbatim in the passage section.

1. **U139** (a sample with no signal): cut whole, loop command and the principle ("a mode-only
   change is blob-identical, so it is no control"). The principle was kept in the first
   commit and cut in the second, on the overseer's naming it as prose to pay for four restored
   rules.
2. **U157 and U158** (count occurrences with `wc -l`; the sweep-every-`.md` loop): cut; the
   correction-sweep bullet keeps the pre-filter, the flatten pipeline and `grep -o`.
3. **U84** keeps `git ls-remote`, the empty-`git merge-base` check and `--state all`; the two
   named closed branches (and their shas) are cut because the two checks reproduce the finding.
4. **U87, U94, U95** (register the base commit beside a pre-registered count; report a PR as
   files and insertions; `mergedBy` is always the same account) are cut whole: each is a
   convention or a fact about a field, not a guard with a command that fails loudly. (**U85**,
   take a PR's branch from `gh pr view <n> --json headRefName`, was cut in the first commit and
   restored on review.)
5. **U60, U61, U62** (re-tag a waiter; re-read tickets and lock in one cycle; ticket age and a
   misread ticket) are cut whole; the queue bullet keeps the ticket path and name, the duration,
   the 3-hour rule, the epoch-prefix rule and the anchored sentinel test.
6. **U29** (the two-tier render and `DOCKING_PRO_FORCE_DOWNGRADE=1`) is a status note, cut whole.
7. **U100, U101, U102** (the two PR-count questions): restored on review as one sentence, "Two
   questions, and `event` separates them", with `event=pull_request` and `event=push`; the counts
   (14, 8), the PR numbers and "#4 passed on neither" are cut.
8. **Lessons with no command**: U144, U145, U148, U149, U150, U161, U162, U163 and U168 are cut
   whole; U128, U129, U130, U136, U138 likewise. Under the file's own rule they have not earned a
   line; a reader who disagrees can restore any of them from here.
9. **U124 to U127** (three worked examples of bounded probes and "prefer `grep -o`") are cut; the
   rule survives as one clause ("a length bound or required terminator needs a control that is
   long and unterminated").
10. **U154, U159** (pick filter words from the claim's vocabulary; a control written as a
    separate loop) are cut. The new correction bullet keeps "with a control in the same loop".
    **U155** ("do not narrow it to the file you are fixing") was cut in the first commit and
    restored on review.
11. **The hook bullet was made precise, not just shorter.** The old text said the hook "blocks the
    above mechanically in both the Bash and PowerShell tools; it is quote- and heredoc-aware".
    The new text lists what `.claude/hooks/git_guard.py` blocks, read from the file:
    `git stash`, force-push, branch deletion, squash/rebase merges and `git commit` in the main
    checkout (it also refuses `git add`/`git commit` of `docs/UPGRADE_IMAGE_PIN_PROMPT.md`, which
    is still a constraint in the Git section). It does **not** block a plain `git rebase`.
12. **Citations dropped on principle:** the old text cited `scripts/update-customer.sh:216`,
    `scripts/release.sh:147`, `scripts/generate-customer-license.sh:64` and
    `src/docking_pro/api/job_store.py:5` while also saying "never cite a line number"; the new
    file names the files only.
13. **Restored on the overseer's review, and what paid for it** (the later bullet needs about
    850 characters of room, so the file had to stay at or under about 19,150): restored are the
    `gh pr view` branch rule (U85), "Restate nothing from this file but the model and effort, and
    do not tell a new chat to read it first" (U17), "do not narrow it to the file you are fixing"
    (U155) and the `event` distinction (U100 to U102). Cut to pay, all prose and none a rule,
    command or constraint, each verbatim in its passage below: "(that import is a collection
    `ERROR` and a `1 failed`)" (U73), "Every handover prompt restates this." (U109), "which cost
    nothing per turn" (U2), "A mode-only change is blob-identical, so it is no control." (U139),
    "Not reading files." (U42), "Telling the holder is still the only action." (U52, the same
    bullet already says tell the holder), "(cleared on reboot)" (U171), "a stale one resolves
    instead of failing" (U143), "an archived session cannot receive messages" (U8, the reason
    for the no-session-id constraint: **a reason, not the constraint, and the overseer may
    prefer it back**), ", which `api/server.py` imports" (U72), "Every job dies in 6-17 s with no
    runner." (U98; the billing tell is in the paragraph below it), and the single-cause
    paragraph's opening, reworded shorter.
14. **Rewording that changes no rule but is not verbatim:** the opening paragraph (the old U1
    "Standing rules, not suggestions. Set by the owner across nine chats." is cut), the
    `(unhealthy)` bullet (the `docker inspect` loop over every image became the same command for
    one `<image>`), the queue bullet (four old bullets, one new), and the Models bullets
    (rewrapped).

## What reads `CLAUDE.md`, and whether the cut can turn it red

Found with `git grep -n 'CLAUDE.md' -- tests scripts .claude/hooks .claude/skills .gitignore docs/HOW-I-RUN-THIS.md`
(plus a read of each hit). **None of these was run for this change** (the box is shared; the
caller runs them).

| reader | what it needs from the file | can this cut turn it red? |
|---|---|---|
| `tests/test_rulebook_stays_small.py` (run by `merge-check.sh --only rules`) | `10_000 <= len <= MAX_CHARS` | The floor is 10,000 and the file is 19109: no. The ceiling was 55,000 and is now 20,000: 19109 fits, and a later addition of up to about 900 characters fits too; more turns it red on purpose. |
| `tests/test_documented_flags_exist.py` (same step) | scans every tracked `*.md` outside `docs/reviews/`, `.claude/` and a few more for the pattern `./scripts/<name>.sh <args>` and checks the flags exist | No: neither the old nor the new file contains a `./scripts/<name>.sh` string (probe in the evidence section, with a control that does match). A future bullet must not write one. |
| `tests/test_scripts_are_executable_where_documented.py` | scans non-test files outside `docs/reviews/` for `./<path>.sh` that resolves to a real file | No, for the same reason. |
| `.claude/hooks/test_git_guard.py` (`python -I`, run by `--only rules`) | exercises the hook's parser and dispatch; reads no part of `CLAUDE.md`. The hook's stderr says "See CLAUDE.md > Git" | No. The heading `## Git` is kept so the pointer stays true. |
| `.claude/hooks/rulebook_guard.py` and `test_rulebook_guard.py` | compares `CLAUDE.md` with `origin/main` (CRLF-tolerant); the test plants its own `REAL` and `STALE` strings | No: it never reads the content for a phrase. |
| `.claude/skills/verify-change/SKILL.md` | cites the headings `"Sharing the machine"` and `"CI"` | No: both headings are kept verbatim. |
| `.gitignore` comment "(see CLAUDE.md > Git)" and `docs/HOW-I-RUN-THIS.md` ("their own rules in `CLAUDE.md`") | prose pointers | No. |
| comments in `tests/test_documented_flags_exist.py` and `tests/test_pack_gate_unknown_tier.py` | prose only ("fixed the copy in `CLAUDE.md`"; "per CLAUDE.md, already cost this ...") | No: no assertion reads the file. |

## How to check that nothing was lost

```
python -I docs/reviews/claude-md-shortening-2026-12-31/no_loss_check.py
python -I docs/reviews/claude-md-shortening-2026-12-31/no_loss_check.py --selftest
```

The first reads the old file from `git show ae3fa02d36b3:CLAUDE.md`, the new one from the tree,
and this note. It fails (exit 1, every problem printed) unless (1) the old units re-assemble to
the old file, (2) the table has one row per unit with the right first words, (3) every `kept`
unit is verbatim in the new file, (4) every `condensed` and `moved` unit is quoted here and the
quotation equals the old text, (5) every `kept`/`condensed` row names a section the new file
has, and (6) **every backticked span, `--flag`, ALL_CAPS identifier, path-like token and
ALL-CAPS lead-in of the old file that is absent from the new one is justified in the last
section**. The second damages in-memory copies (a span deleted from the new file, a kept unit
edited, a table row deleted, a quotation altered, a justification removed, the new file emptied)
and requires each damage to be caught, then requires the undamaged pair to pass: the check is
shown able to fail and able to pass.

A limit of that check: it compares what the old file *contained*, not what a reader would *take
from it*. A rule rewritten in a way that reverses it passes if its tokens survive; that is what
the overseer's bullet-by-bullet read is for.

## Evidence

**Run by the author of this change on 2026-12-31, after the overseer's review, against the tree this note ships in.** The box is shared, so no pytest, docker or npm was run; everything below is a pure-Python probe or `git`.

**1. Measurement** (same quantity as `tests/test_rulebook_stays_small.py`):

```
old: 47179 characters, 47279 bytes
new: 19109 characters, 19117 bytes
room under MAX_CHARS = 20_000: 891 characters
a later bullet of 830 characters + 1 newline fits: True; a wrapped, 2-space-indented one of 846 + 1: True
probe for ./scripts/<name>.sh (test_documented_flags_exist INVOKE) and ./<path>.sh
  control string matches: True True
  old file matches: 0 0   new file matches: 0 0
```

**2. The no-loss check on the real files** (`python -I docs/reviews/claude-md-shortening-2026-12-31/no_loss_check.py`):

```
old units: 173 (kept 16, condensed 123, moved 34); tokens absent from the new file: 160, unjustified: 0
new file: 19109 characters
NO-LOSS CHECK: PASS
```

**3. The same check shown able to fail** (`--selftest` damages in-memory copies; each line must say `caught`):

```
self-test: damage in memory, each damage must be caught
  caught  delete the span `docs/reviews/CLAUDE-MD-SHORTENING-2026-12-29.md` from the new file: 2 problem(s), e.g. TOKENS: absent and unjustified [span] docs/reviews/CLAUDE-MD-SHORTENING-2026-12-29.md
  caught  corrupt one letter of kept unit U4: 1 problem(s), e.g. KEPT: U4 is marked kept but is not verbatim in the new file: '**One professor installs the Academic pack and g
  caught  delete the table row of U2: 4 problem(s), e.g. TABLE: unit U2 ('**How to read this file.** A rule here') has no row
  caught  alter one word of the quotation of U2: 1 problem(s), e.g. VERBATIM: U2 quotation differs from the old text: '**How to read this file.** A rule here is eiTHEr a **constr
  caught  remove the justification of `live: false`: 1 problem(s), e.g. TOKENS: absent and unjustified [span] live: false
  caught  delete the CI notice's delete-me trigger: 1 problem(s), e.g. PINNED: 'Delete this block once a run goes green' was in the old file and is missing from the new one
  caught  empty the new file: 442 problem(s), e.g. KEPT: U0 is marked kept but is not verbatim in the new file: '# docking-pro-pipeline — working rules'
self-test: every damage caught, and the undamaged inputs pass
```

**4. Deliberately damaged copies on disk** (scratch, not committed): `new_no_stash.md` is `CLAUDE.md` with the stash / merge-commits / force-push bullet deleted, `new_no_helper.md` with the lock-owner helper command deleted, `new_no_prview.md` with the restored `gh pr view` branch bullet deleted, `new_no_event.md` with the restored `event` sentence deleted, `review_no_u60.md` is this note with the quotation of U60 deleted.

```
python -I no_loss_check.py --new new_no_stash.md
old units: 173 (kept 16, condensed 123, moved 34); tokens absent from the new file: 164, unjustified: 4
new file: 18896 characters
  KEPT: U35 is marked kept but is not verbatim in the new file: '**Never force-push. Never `--delete-branch`. Never delete a branch.**'
  TOKENS: absent and unjustified [span] git stash
  TOKENS: absent and unjustified [span] gh pr merge --merge
  TOKENS: absent and unjustified [span] --delete-branch
  TOKENS: absent and unjustified [flag] --delete-branch
  PINNED: 'Never `git stash`' was in the old file and is missing from the new one
  PINNED: 'Merge commits only' was in the old file and is missing from the new one
  PINNED: 'Never force-push' was in the old file and is missing from the new one
  PINNED: 'Never `--delete-branch`' was in the old file and is missing from the new one
  PINNED: 'Never delete a branch' was in the old file and is missing from the new one
exit status: 1
```

```
python -I no_loss_check.py --new new_no_helper.md
old units: 173 (kept 16, condensed 123, moved 34); tokens absent from the new file: 161, unjustified: 1
new file: 18915 characters
  TOKENS: absent and unjustified [span] LOCK_DIR=C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock bash C:/Users/Admin/AppData/Local/DockingProBuild/write-lock-owne
NO-LOSS CHECK: FAIL (1 problem(s))
exit status: 1
```

```
python -I no_loss_check.py --new new_no_prview.md
old units: 173 (kept 16, condensed 123, moved 34); tokens absent from the new file: 162, unjustified: 2
new file: 19006 characters
  TOKENS: absent and unjustified [span] gh pr view <n> --json headRefName
  TOKENS: absent and unjustified [flag] --json
  PINNED: "Take a PR's branch from the PR:" was in the old file and is missing from the new one
NO-LOSS CHECK: FAIL (3 problem(s))
exit status: 1
```

```
python -I no_loss_check.py --new new_no_event.md
old units: 173 (kept 16, condensed 123, moved 34); tokens absent from the new file: 163, unjustified: 3
new file: 18910 characters
  TOKENS: absent and unjustified [span] event
  TOKENS: absent and unjustified [span] event=pull_request
  TOKENS: absent and unjustified [span] event=push
  PINNED: '`event` separates them' was in the old file and is missing from the new one
  PINNED: '`event=pull_request`' was in the old file and is missing from the new one
  PINNED: '`event=push`' was in the old file and is missing from the new one
NO-LOSS CHECK: FAIL (6 problem(s))
exit status: 1
```

```
python -I no_loss_check.py --review review_no_u60.md
old units: 173 (kept 16, condensed 123, moved 34); tokens absent from the new file: 160, unjustified: 0
new file: 19109 characters
  VERBATIM: U60 (moved) has no `#### U60` quotation in the review document
NO-LOSS CHECK: FAIL (1 problem(s))
exit status: 1
```

**5. What this does not prove.** It proves no listed token and no pinned phrase was lost and that every cut word is quoted below. It does not prove the new wording means what the old one meant; and the pinned list (`PINNED` in the script) is the author's list of what must survive, so a missing entry is a gap in the list.


## Disposition table

| U | old heading or bullet, first words | disposition | where |
|---|---|---|---|
| 0 | # docking-pro-pipeline — working rules | kept | CLAUDE.md > header; verbatim |
| 1 | Standing rules, not suggestions. Set by the owner | moved | this note, passage U1; opener sentence with no rule; the constraint/guard definition is kept in the new opening paragraph |
| 2 | **How to read this file.** A rule here | condensed | CLAUDE.md > header; kept: the constraint/guard definition, the 'adding to this file' rule, pointers to this note and the 12-29 note; dropped: 'which cost nothing per turn', 'prose asking the next chat to remember has not worked', 'several rules here were broken by their own author' |
| 3 | ## The goal | kept | CLAUDE.md > The goal; verbatim |
| 4 | **One professor installs the Academic pack and gets | kept | CLAUDE.md > The goal; verbatim |
| 5 | **Until it has passed twice, work only on | kept | CLAUDE.md > The goal; verbatim |
| 6 | **Spare usage is not a reason to start | condensed | CLAUDE.md > The goal; same rule, reworded (colon for full stop) |
| 7 | ## Who decides | kept | CLAUDE.md > Who decides; verbatim |
| 8 | **Owner decision, 2026-12-29: there is no master chat.** | condensed | CLAUDE.md > Who decides; kept: no master chat, merge-check does it mechanically, this section names no session id, name the role; dropped: the 30 percent usage figure, 'most wrong claims were first written there', and the reason 'an archived session cannot receive messages' |
| 9 | **One chat builds, and merges its own verified | condensed | CLAUDE.md > Who decides; same rule, wording tightened |
| 10 | **At most one other chat reviews**, started fresh, | condensed | CLAUDE.md > Who decides; kept: at most one reviewer, started fresh, only for science/licence/lab-facing change, reviews and merges nothing; dropped: 301,000 words against 2,700 |
| 11 | **Report to the owner, not to another chat**, | condensed | CLAUDE.md > Who decides; kept: report to the owner in HOW-I-RUN-THIS's shape; dropped: 'nothing stands between you and them any more' |
| 12 | **Act, don't ask.** If it should be done, | condensed | CLAUDE.md > Who decides; kept: act, don't ask (merged into the report bullet); dropped: 'If it should be done, do it' and the re-asking sentence |
| 13 | **Only the owner can:** spend money, create or | condensed | CLAUDE.md > Who decides; kept: the owner-only list, ask in one plain question, both parked items; dropped: 'there is no master to batch it...' |
| 14 | **`docs/HOW-I-RUN-THIS.md` is the owner's half of this file** | condensed | CLAUDE.md > Who decides; merged into the report bullet: HOW-I-RUN-THIS.md is the owner's half, keep the two in step |
| 15 | **Before starting a chat, check whether the work | condensed | CLAUDE.md > Who decides; kept: read state, live and lastActivityAt from list_sessions, not your own note; dropped: the 'idle row looks like a working one' gloss and the 3,800-insertions anecdote |
| 16 | **Work that changes no code and ends in | condensed | CLAUDE.md > Who decides; kept: no-code answer work is a subagent, its report is not proof, re-run the command; dropped: the examples |
| 17 | **A brief is about 250 words:** the problem, | condensed | CLAUDE.md > Who decides; kept: about 250 words, the command that produces a number never the number, 'restate nothing from this file but the model and effort', 'do not tell a new chat to read it first' (restored on review); dropped: the four-part list |
| 18 | **A chat that has filled its context is | condensed | CLAUDE.md > Who decides; kept: start your own continuation, hand over what is in flight and unchecked; dropped: 'a worse chat', 'never see the other chat' |
| 19 | **`detach_session` every chat that must outlive you, the | condensed | CLAUDE.md > Who decides; kept: detach_session at once; dropped: the archiving explanation |
| 20 | **This is a committed rule, not a relay.** | condensed | CLAUDE.md > Who decides; kept: a rule against relays cannot be lifted by a relay, check it on origin/main |
| 21 | ## Git | kept | CLAUDE.md > Git; verbatim |
| 22 | **Worktrees only.** Never the main checkout. `.claude/worktrees/<name>` or | condensed | CLAUDE.md > Git; kept: worktrees only, scratchpad worktrees are live work, the removal command (merged with U37 and U39) |
| 23 | **A GITIGNORED FILE LIVES ONLY IN THE MAIN | condensed | CLAUDE.md > Git; kept: the main-checkout probe command, one control, the check-ignore warning; dropped: the git worktree add explanation, the second control, the .gitignore line numbers, the fatal-message text |
| 24 | **THIS MACHINE HAS BOTH AN INSTALLED LICENCE AND | condensed | CLAUDE.md > Git; kept: both halves exist, the variable names, name-and-length-only, do not upgrade; dropped: byte and character counts, .gitignore line numbers, the absolute path (now 'the main checkout') |
| 25 | **`docker compose` there acts on the live `docking-pro-api` | condensed | CLAUDE.md > Git; kept: compose acts on the live container, the config probe, stop on name: repo, the control, never print the config; dropped: 'resolved as enterprise on docking-pro:1.0.4-dev' |
| 26 | **RELEASES ARE NOT CUT ON THE WINDOWS BOX. | condensed | CLAUDE.md > Git; kept: not cut on the Windows box, stop re-deriving it, never write 'nothing paid-tier built here'; dropped: 'it went uncommitted for a time and four chats re-derived it' |
| 27 | `docs/validation/2026-12-28/install_update_e2e.md` (#134) records a **Pro** pack installed | condensed | CLAUDE.md > Git; kept: the e2e record and a Pro pack built on WSL, the Linux side; dropped: #134, the installed-and-docked detail, the manifest signature, the update-customer command line |
| 28 | **Not established, and do not upgrade it:** whether | condensed | CLAUDE.md > Git; kept: not established, do not upgrade it; dropped: the assert-customer-pack detail |
| 29 | A run against a key a real customer | moved | this note, passage U29; status note on the two-tier render (#237, DOCKING_PRO_FORCE_DOWNGRADE=1); no command a chat must run |
| 30 | **Do not patch the key lookup: won't-fix here.** | condensed | CLAUDE.md > Git; kept: do not patch the key lookup, the three scripts, the silent skip, the error text, 'which copy ran'; dropped: line numbers, the cd/source mechanics, the SCRIPT_DIR no-op |
| 31 | **Do not ask the owner for the signing | condensed | CLAUDE.md > Git; kept: do not ask the owner for the key or a main-checkout exception, no private key in a worktree, check_release_secrets.py |
| 32 | **An Academic pack builds from a worktree today, | condensed | CLAUDE.md > Git; kept: an Academic pack builds from a worktree with nothing from the owner, Academic is the beta; dropped: the shell conditions and the --maintenance-end rule |
| 33 | **Never `git stash`.** The stack is shared across | condensed | CLAUDE.md > Git; same rule |
| 34 | **Merge commits only:** `gh pr merge --merge`. Never | condensed | CLAUDE.md > Git; same rule |
| 35 | **Never force-push. Never `--delete-branch`. Never delete a branch.** | kept | CLAUDE.md > Git; verbatim |
| 36 | **Keep `docs/local-backup-2026-12-25/` out of the tree**: it is | condensed | CLAUDE.md > Git; kept: keep the backup out, do not stage the pin prompt, leave the tracked copy, no git rm --cached; dropped: 'the hook refuses it' and the sha |
| 37 | Remove a worktree: `rm -rf PATH && git | condensed | CLAUDE.md > Git; merged into the worktrees bullet |
| 38 | **Standing authorization (owner, 2026-12-27, widened 2026-12-28):** commit, push, | condensed | CLAUDE.md > Git; kept: standing authorization and its dates; dropped: the closing 'Never ask the owner about a merge in any form: verify, merge, report' |
| 39 | Scratchpad worktrees under `AppData/Local/Temp/claude/s/*/scratchpad/` are live work, | condensed | CLAUDE.md > Git; merged into the worktrees bullet |
| 40 | `.claude/hooks/git_guard.py` is a PreToolUse hook that blocks the | condensed | CLAUDE.md > Git; kept: git_guard.py, matcher and tool check must agree, the test command, 'a backstop, not the rule'; wording made precise: 'blocks the above' is replaced by what violations() in the hook actually blocks |
| 41 | ## Sharing the machine | kept | CLAUDE.md > Sharing the machine; verbatim |
| 42 | One heavy run at a time across every | condensed | CLAUDE.md > Sharing the machine; kept: one heavy run at a time, the definition of heavy; dropped: 'Not reading files.' |
| 43 | **Lock:** `C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock`, taken with `mkdir`, | condensed | CLAUDE.md > Sharing the machine; kept: lock path, taken with mkdir, lock before docker ps |
| 44 | **Take the lock and start your first container | condensed | CLAUDE.md > Sharing the machine; merged into the lock bullet |
| 45 | **Write the owner file with the helper, never | condensed | CLAUDE.md > Sharing the machine; kept: the helper command line verbatim, LOCK_DIR required |
| 46 | From a subshell pass `$$`, your own **MSYS** | condensed | CLAUDE.md > Sharing the machine; kept: pass $$ as arg 5, never a resolved Windows pid; dropped: the recovery-note detail |
| 47 | **To try it, use `DRY_RUN=1`**: it prints what | condensed | CLAUDE.md > Sharing the machine; kept: DRY_RUN=1 touches nothing |
| 48 | Exits are deliberate, not a broken helper: 0 | condensed | CLAUDE.md > Sharing the machine; kept: exits 2, 3 (FORCE=1 after reading), 4 (you still hold the lock); dropped: exit 0 and the live-holder's-only-identification reason |
| 49 | `scripts/write-lock-owner.sh` is the tracked copy, and callers invoke | condensed | CLAUDE.md > Sharing the machine; kept: the tracked copy and the diff command; dropped: '(verified able to pass and to fail)' |
| 50 | **Name every container `<job>-<session tag>`.** Without `--name`, Docker | condensed | CLAUDE.md > Sharing the machine; kept: name every container job-session tag; dropped: the elated_montalcini example and the third-staleness-condition reasoning |
| 51 | **Never clear a lock you did not take.** | condensed | CLAUDE.md > Sharing the machine; kept: never clear a lock you did not take, tell the holder; dropped: 'looks identical to one long hold' |
| 52 | **BEFORE JUDGING A LOCK STALE, READ THE OWNER | condensed | CLAUDE.md > Sharing the machine; kept: read the owner file now, the three staleness conditions, the Get-Process command, then the session's fields; dropped: the [ -d $LOCK ] remark and 'Telling the holder is still the only action' (the bullet's first sentence already says tell the holder) |
| 53 | **Release in a trap on EXIT/INT/TERM, guarded by | condensed | CLAUDE.md > Sharing the machine; merged into the lock bullet; dropped: 'confirmed empirically' |
| 54 | **Queue:** the lock is a race and the | condensed | CLAUDE.md > Sharing the machine; kept: ticket directory, name, check before mkdir, older ticket under 3 hours; dropped: the 90-minute anecdote |
| 55 | **Gate your acquire on the queue.** A waiter | condensed | CLAUDE.md > Sharing the machine; folded into the queue bullet ('others check it before mkdir') |
| 56 | **Wait on the epoch prefix, never the filename.** | condensed | CLAUDE.md > Sharing the machine; kept: wait on the epoch prefix, never the filename; dropped: 'three waiters mis-read a re-tag' |
| 57 | **Tag with your APP SESSION ID** (`get_session self`, | condensed | CLAUDE.md > Sharing the machine; kept: tag with the APP SESSION ID (get_session self, first 8 hex); dropped: 'never a scratchpad, transcript or worktree id' |
| 58 | **Carry a duration and correct it in place.** | condensed | CLAUDE.md > Sharing the machine; kept: carry a duration and correct it in place; dropped: the 45-versus-13-minute anecdote |
| 59 | A ticket may declare itself **not yet ready**, | condensed | CLAUDE.md > Sharing the machine; kept: a ticket may declare itself not yet ready; dropped: 'holding a place without starving anyone' |
| 60 | Re-tag only by stopping the waiter, removing the | moved | this note, passage U60; re-tag procedure; no command, low frequency |
| 61 | **THE TICKET GATE RUNS BEFORE THE LOCK TEST, | moved | this note, passage U61; waiter-loop timing detail (re-read tickets AND lock in one cycle); no command; merge-check takes the lock itself |
| 62 | **Ticket age DOES decide the order, provided every | moved | this note, passage U62; ticket-age and ORDER-from-master.txt discussion; an anecdote about a misread ticket; the anchored test (U63) is kept |
| 63 | **Anchor the readiness test, and never write the | condensed | CLAUDE.md > Sharing the machine; kept: anchor the readiness test, never write the sentinel in prose, the anchored grep; dropped: the unanchored grep and both controls |
| 64 | **Killing a runner does not kill its container | condensed | CLAUDE.md > Sharing the machine; kept: killing a runner leaves its container and lock, stop containers by name then remove own lock, [ -s $OUT ]; dropped: the docker run and kill -9 detail |
| 65 | **`(unhealthy)` on a suite container is a probe | condensed | CLAUDE.md > Sharing the machine; kept: (unhealthy) is a probe that cannot pass, read the probe not the status; the command shortened to one image; dropped: the loop over images, 'docking-pro-api healthy makes it look diagnostic' |
| 66 | **Never edit a script a shell is still | condensed | CLAUDE.md > Sharing the machine; kept: never edit a script a shell is running, kill edit restart; dropped: the byte-offset explanation |
| 67 | Label every timing run with whether it ran | moved | this note, passage U67; timing-run labelling; no command |
| 68 | ## Running the suite | kept | CLAUDE.md > Running the suite; verbatim |
| 69 | **Mount the tree at `/app`:** `-v <tree>:/app -w | condensed | CLAUDE.md > Running the suite; kept: mount at /app with the -v form; dropped: the conftest-refusal sentence |
| 70 | Under pytest, `docking_pro` resolves to the copied tree, | moved | this note, passage U70; explanation of conftest shadowing; no command or check |
| 71 | **Baselines differ by location:** container main is clean | kept | CLAUDE.md > Running the suite; verbatim |
| 72 | **A HOST LEG CANNOT SEE THE API LAYER | condensed | CLAUDE.md > Running the suite; kept: 120 of 154 fail on import fcntl, an API-layer PR cannot go red on a host run, the re-check and its control; dropped: line :5, '78 %', 'on either side of a comparison', 'which api/server.py imports' |
| 73 | **Place a host failure before calling it a | condensed | CLAUDE.md > Running the suite; kept: grep BASELINE_AUDIT.md, read the traceback not the summary line; dropped: '(it names all 154 with their cause)', '(that import is a collection ERROR and a 1 failed)', the 85cd075 sha, 'a candidate cause, not a certainty', the 1 failed, 600 passed example |
| 74 | From Git Bash, `docker exec -e VAR=/path` is | condensed | CLAUDE.md > Running the suite; kept: both env vars and cygpath -w; wording tightened |
| 75 | Serialize runs; give each leg a private `TMPDIR`/`TEMP`/`TMP`. | kept | CLAUDE.md > Running the suite; verbatim |
| 76 | **A targeted leg's pass count is evidence only | condensed | CLAUDE.md > Running the suite; kept: a pass count is evidence only about files proven collected, --collect-only or a per-file count; dropped: the 'imports but collects nothing' gloss |
| 77 | **A fixture modelling one of two real layouts | moved | this note, passage U77; fixture-modelling-one-layout lesson; no command |
| 78 | ## Merging | kept | CLAUDE.md > Merging; verbatim |
| 79 | **NOTHING MERGES UNTIL `bash scripts/merge-check.sh --session <id>` PRINTS | condensed | CLAUDE.md > Merging; kept: the PASS rule, what the command covers, lock behaviour, --only rules and --only web take no lock, PARTIAL RUN, stub exits 3, merging on a FAIL; dropped: 15-25 minutes, 'refuse to run while another chat holds it', the npm command, 'tested both ways by tests/test_merge_check.py (26 tests)', the #172 story |
| 80 | **WHO MERGES: THE CHAT THAT BUILT IT, once | condensed | CLAUDE.md > Merging; kept: the builder merges, gh pr list --state open first, not another chat's PR, whoever merges second re-verifies; dropped: 'no master to hand it to' |
| 81 | **More than one of your own open at | condensed | CLAUDE.md > Merging; kept: verify several own PRs as ONE tree in file-disjoint groups; dropped: 'the part of the master's job that was real' |
| 82 | **Verify a batch merged together, before merging any | condensed | CLAUDE.md > Merging; merged into the previous bullet; the 'only the first merge lands on the main each was verified against' reason was dropped |
| 83 | **Check disjointness by building the tree, not by | condensed | CLAUDE.md > Merging; kept: build the tree, do not read, git fetch first, the git diff command; dropped: the four-lines-apart anecdote |
| 84 | **`gh pr list` cannot see a branch with | condensed | CLAUDE.md > Merging; kept: gh pr list cannot see a branch with no PR, ls-remote, the two checks and their commands; dropped: the two known closed branches with shas and PR numbers (the two checks reproduce the finding) |
| 85 | **Take a PR's branch from the PR:** `gh | condensed | CLAUDE.md > Merging; kept (restored on review): take a PR's branch from the PR with gh pr view <n> --json headRefName, never a chat's session row; dropped: 'displayed' |
| 86 | **Announce the SHA the tree was built from.** | condensed | CLAUDE.md > Merging; kept: announce the SHA the tree was built from; dropped: 'nothing catches one that moves during it' |
| 87 | **Register the base commit beside any pre-registered count.** | moved | this note, passage U87; register the base commit beside any pre-registered count; the 3989/61/0 anecdote |
| 88 | **A baseline leg resolves its base at run | condensed | CLAUDE.md > Merging; kept: resolve the base at run time (MAIN=$(git rev-parse origin/main)), never a literal; verify with git log -1 --format=%P; dropped: the 18-merges-stale story |
| 89 | **`merge-base == origin/main` CANNOT TELL A MERGE FROM | condensed | CLAUDE.md > Merging; kept: merge-base cannot tell a merge from a rebase, git rev-list --merges; dropped: the is-ancestor line, 'a one-parent tip proves neither', 'never narrate a shape' |
| 90 | **A collect delta is evidence about a PR | condensed | CLAUDE.md > Merging; kept: a collect delta needs a shared base, per-file grep -c; dropped: the aggregate-does-not-survive gloss |
| 91 | **A `D` in `git diff A B` is | condensed | CLAUDE.md > Merging; kept: a D in git diff A B is not a deletion, merge-base and cat-file -e; dropped: the stranded-PR anecdote |
| 92 | **Re-check every PR head against the tree before | condensed | CLAUDE.md > Merging; kept: re-check every PR head, docs-only delta says so and merges, code delta does not merge on that leg |
| 93 | **Two PRs can be coupled through a CLAIM, | condensed | CLAUDE.md > Merging; kept: 'a string asserting a behaviour belongs in the PR implementing it'; dropped: the coupled-through-a-claim explanation |
| 94 | **Report a PR as numbers:** files changed and | moved | this note, passage U94; 'report a PR as numbers: files changed and insertions'; a reporting convention |
| 95 | `mergedBy` always reports `arene19`; read the time window, | moved | this note, passage U95; mergedBy always reports arene19; a fact about a GitHub field, not a rule |
| 96 | **No branch protection exists:** failing checks never block | condensed | CLAUDE.md > Merging; kept: no branch protection, reading failing checks is your job |
| 97 | ## CI | kept | CLAUDE.md > CI; verbatim |
| 98 | **CI IS OFF UNTIL 2027-01-01. Do not try | condensed | CLAUDE.md > CI; kept: the CI-off notice, every instruction in it and the delete-me trigger; dropped: 'Every job dies in 6-17 s with no runner' (the billing tell is in the next paragraph), the one-file-branch example, 'the tell that it is not yours' |
| 99 | When it returns: a billing-blocked job dies in | condensed | CLAUDE.md > CI; kept: the billing tell (6-8 s, empty runner_name), a real failure has a runner and a log; dropped: 'billing is the owner's problem' (it is in the owner-only list), the two-toolchains sentence, the undici/Node example |
| 100 | **Most of this repo merged unchecked. Two counts, | condensed | CLAUDE.md > CI; kept (restored on review): two questions, and `event` separates them; dropped: 'Most of this repo merged unchecked' and 'Two counts' |
| 101 | *Did the PR's code pass?* **14** had a | condensed | CLAUDE.md > CI; kept (restored on review): `event=pull_request` says the PR's code passed on its own head, not the tree it landed in; dropped: the 14 count, the PR numbers, 'merged eight days later' |
| 102 | *Was main green at that commit?* **8** on | condensed | CLAUDE.md > CI; kept (restored on review): `event=push` says main was green at that commit; dropped: the 8 count, the PR numbers, '#4 passed on neither' |
| 103 | *Did Actions run at all* is a third | condensed | CLAUDE.md > CI; kept: whether Actions ran at all is answered by runner_name, not the conclusion, and the gh api commands; dropped: 'a third question' |
| 104 | **A PR number is not a commit, and | condensed | CLAUDE.md > CI; kept: a PR number is not a commit, the repository was re-rooted, --is-ancestor with a known ancestor as the control; dropped: the #1/681c91a example |
| 105 | ## Models | kept | CLAUDE.md > Models; verbatim |
| 106 | **Every chat starts on the newest model, masters | condensed | CLAUDE.md > Models; kept: newest model, pass model explicitly, effort xhigh is not inherited; dropped: 'masters included' |
| 107 | **One exception: a chat whose DIFF will touch | condensed | CLAUDE.md > Models; kept: the pipeline/viz exception, decide by the diff, both examples; dropped: the reason clause about the bio safety classifier |
| 108 | **Do not start on Opus 5 to be | condensed | CLAUDE.md > Models; kept: do not start on Opus 5 to be safe, switch immediately, never ask first, never narrow, re-brief; dropped: 'flags have also hit chats that touched neither folder' |
| 109 | **Opus 5 always runs at extra high effort** | condensed | CLAUDE.md > Models; kept: Opus 5 at extra high effort, check it applied, say so if refused; dropped: 'Every handover prompt restates this.' |
| 110 | **`start_session`'s `model` is UNRELIABLE for a raise, so | condensed | CLAUDE.md > Models; kept: start_session's model is unreliable, get_session right after, set_session_model from the target's NEXT turn, not list_sessions |
| 111 | **That check catches a drop; it does not | condensed | CLAUDE.md > Models; kept: the check catches a drop, not which model is in force, report 'read X at time T'; dropped: the claude-opus-5-6 example and 'no mechanism is established, and none may be written here without evidence' |
| 112 | **`set_session_model` on your OWN session may be refused.** | condensed | CLAUDE.md > Models; kept: refused on your OWN session means the owner's menu, say so |
| 113 | ## Guards: how to not be wrong | kept | CLAUDE.md > Guards: how to not be wrong; verbatim |
| 114 | **The single cause behind nearly every wrong statement | condensed | CLAUDE.md > Guards: how to not be wrong; kept: the single cause (a stand-in resembles the thing), reworded 'Nearly every wrong statement this project has recorded was confidence from an artefact that RESEMBLES the thing'; dropped: the worktree/diff header/green suite/HEAD-script examples and 'faithful enough to answer' |
| 115 | **VERIFY, DO NOT RELAY.** A session's own report | condensed | CLAUDE.md > Guards: how to not be wrong; kept: verify, do not relay, your own prior claim included; dropped: the 'outgoing master' anecdote |
| 116 | **RUN IT, DO NOT REASON IT.** Never conclude | condensed | CLAUDE.md > Guards: how to not be wrong; kept: run it, do not reason it; dropped: 'Never conclude a test passes by reading it' |
| 117 | **Read AND RUN from `origin/main`.** The harness loads | condensed | CLAUDE.md > Guards: how to not be wrong; kept: read and run from origin/main, git show origin/main:path, a detached worktree; dropped: 'the harness loads CLAUDE.md from whatever tree a chat sits in', 'feels like compliance' |
| 118 | **To claim anything about a past run, read | condensed | CLAUDE.md > Guards: how to not be wrong; kept: for a past run read the code at that commit; dropped: the --fresh example |
| 119 | **Probes.** A probe must be verified **able to | condensed | CLAUDE.md > Guards: how to not be wrong; kept: a probe must be shown able to fail and able to pass; dropped: the false-green/false-red gloss |
| 120 | Built from **guessed key, field or file names**, | condensed | CLAUDE.md > Guards: how to not be wrong; kept: guessed names return empty for the wrong reason, run a control that can find something; dropped: the REPO_ROOT/SCRIPT_DIR/BASH_SOURCE example and its control |
| 121 | **`ls` the directory before concluding a named file | condensed | CLAUDE.md > Guards: how to not be wrong; kept: ls before calling a file absent; dropped: the cat remark |
| 122 | A **fixed-string grep over wrapped Markdown** cannot match; | condensed | CLAUDE.md > Guards: how to not be wrong; kept: tr -d '\r' then tr '\n' ' ' before a fixed-string grep over wrapped Markdown; dropped: the autocrlf explanation and the 0-versus-1 control |
| 123 | **A PROBE WITH A LENGTH BOUND OR A | condensed | CLAUDE.md > Guards: how to not be wrong; kept: a length bound or required terminator needs a control that is long and unterminated; dropped: the three triggers' wording |
| 124 | trailing bound: `grep -o '169[^.]\{0,120\}\.'` reads **0** over | moved | this note, passage U124; trailing-bound worked example with its control numbers |
| 125 | leading bound: `grep -o '.\{40\}docking-pro-pipeline'` over `CLAUDE.md` at | moved | this note, passage U125; leading-bound worked example with its control numbers |
| 126 | terminator alone: over `A sentence that never terminates | moved | this note, passage U126; terminator-alone worked example with its control |
| 127 | Prefer `grep -o 'phrase[^.]*'` or a plain fixed | moved | this note, passage U127; 'prefer grep -o phrase[^.]*' and 'pin a documented example to a ref' |
| 128 | **"Absent" is a fact about the run, not | moved | this note, passage U128; 'absent is a fact about the run' (the host ImportError protonation example); no command |
| 129 | **`Path("")` resolves to `.`**, so an existence check | moved | this note, passage U129; Path('') resolves to '.'; a one-line gotcha with no command |
| 130 | A probe built from **tools the image lacks** | moved | this note, passage U130; a probe built from tools the image lacks (procps); no command |
| 131 | **A MUTATION test is only as good as | condensed | CLAUDE.md > Guards: how to not be wrong; kept: a mutation must change a VALUE, not an order; dropped: the dict(reversed(...)) example and 'before believing a guard is soft' |
| 132 | **Assert the EXACT SET a probe should flag, | condensed | CLAUDE.md > Guards: how to not be wrong; kept: assert the EXACT SET flagged; dropped: the sweep-for-empty-.py example |
| 133 | **A syntax check cannot tell a valid module | condensed | CLAUDE.md > Guards: how to not be wrong; kept: an empty .py parses, a size floor and no pathspec, the ls-tree awk command and its control; dropped: py_compile.compile, 'on main that prints three __init__.py markers', 'a file truncated thirty seconds ago' |
| 134 | **`open(path, "w")` TRUNCATES before it validates its own | condensed | CLAUDE.md > Guards: how to not be wrong; kept: open(path, 'w') truncates before it validates, write a temp file then os.replace; dropped: the newline= / ValueError example |
| 135 | **FOUR WAYS A CHECK WITH A PASSING CONTROL | moved | this note, passage U135; heading bullet of the four-ways list |
| 136 | **Wrong quantity.** A control catches a broken instrument; | moved | this note, passage U136; 'wrong quantity' ($$ is an MSYS pid); the $$ rule itself is kept in the lock-helper bullet |
| 137 | **Sound, and narrower than the sentence it supports.** | condensed | CLAUDE.md > Guards: how to not be wrong; kept: a pathspec is part of the instrument (in the empty-.py bullet); dropped: '-- src tests', 540 of 577, 556 of 597 at 0d5d03b |
| 138 | **A control drawn from the only inputs the | moved | this note, passage U138; 'a control drawn from the only inputs the instrument can see' (the --screening/--host wrapper case); no command |
| 139 | **A sample with no signal in it.** A | moved | this note, passage U139; 'a mode-only change is blob-identical, so it is no control' (cut on review to pay for restored rules; it was a guard with no command beyond the DUD loop); the DUD loop command and the 28-of-30 figure |
| 140 | **ANY LINE-ENDING CLAIM IS A CLAIM ABOUT BYTES.** | condensed | CLAUDE.md > Guards: how to not be wrong; kept: a line-ending claim is a claim about bytes, autocrlf true, hash-object hashes CRLF and LF identically, the cat-file/cmp and cat-file -s/wc -c comparisons, tr -cd; dropped: the UPGRADE_IMAGE_PIN_PROMPT byte counts |
| 141 | **A MISSING REF OR PATH FAILS TOWARDS AN | condensed | CLAUDE.md > Guards: how to not be wrong; kept: a missing ref or path fails towards an answer, git cat-file -e, git rev-parse --verify before --is-ancestor; dropped: the 'first seven characters are the ref' gloss and the release.sh control |
| 142 | **CAPTURE `rc=$?` ON ITS OWN LINE, BEFORE ANYTHING | condensed | CLAUDE.md > Guards: how to not be wrong; kept: capture rc on its own line, a pipe or command substitution replaces the status, PIPESTATUS; dropped: the three sub-shell controls and the RC=$? ordering note |
| 143 | **Quote a phrase, never cite a line number.** | condensed | CLAUDE.md > Guards: how to not be wrong; kept: quote a phrase, never cite a line number; dropped: 'a stale one resolves instead of failing' |
| 144 | **Read a function's first five lines before endorsing | moved | this note, passage U144; read a function's first five lines before endorsing it as read-only (init_team_db atop list_users); no command |
| 145 | **Read the declaring class's docstring, not the file | moved | this note, passage U145; read the declaring class's docstring, not the file name (prep_policy.py); no command |
| 146 | **A CALL-SITE LIST BELONGS TO THE SYMBOL IT | condensed | CLAUDE.md > Guards: how to not be wrong; kept: a call-site list belongs to its symbol, the git grep command; dropped: is_production_deploy in 8 files, enforce_production_deploy 3 call sites |
| 147 | **A PEER'S IN-FLIGHT STATE, OR A COMMIT MESSAGE, | condensed | CLAUDE.md > Guards: how to not be wrong; kept: a peer's in-flight state or a commit message is not a fact about the tree, re-derive or attribute 'per X'; dropped: the bold-greider / MAX_SCREENING_WORKERS example and the past-tense-claim sentence |
| 148 | **Agreement between two readings of the same wrong | moved | this note, passage U148; agreement between two readings of one artefact is not corroboration; no command |
| 149 | **A retraction tells you a claim is wrong, | moved | this note, passage U149; a retraction tells you a claim is wrong, not which; no command |
| 150 | **A CORRECT CONCLUSION WITH A FABRICATED MECHANISM is | moved | this note, passage U150; a correct conclusion with a fabricated mechanism; no command |
| 151 | **A TRANSCRIPT GREP IS NOT A SECOND SOURCE.** | condensed | CLAUDE.md > Guards: how to not be wrong; kept: a transcript grep is not a second source, grep the CALL RECORD; dropped: the 4-to-7 count anecdote |
| 152 | **Writing a claim into a document launders it.** | condensed | CLAUDE.md > Guards: how to not be wrong; kept: carry the 'per X' attribution into any document (merged into the peer's-state bullet) |
| 153 | **A CORRECTION THAT REACHES THE MESSAGE AND NOT | condensed | CLAUDE.md > Guards: how to not be wrong; kept: a correction that reaches the message and not the merged copy has not landed, the sweep recipe (git grep -liE, flatten, grep -o); dropped: the full for-loop and 'a bare git grep cannot do that sweep' |
| 154 | Pick the filter words from the claim's own | moved | this note, passage U154; pick filter words from the claim's own vocabulary and run the control inside the same loop |
| 155 | **Do not narrow it to the file you | condensed | CLAUDE.md > Guards: how to not be wrong; kept (restored on review): do not narrow it to the file you are fixing, in the correction-sweep bullet; dropped: 'a sweep scoped to that file cannot find the copy you forgot' |
| 156 | **The pass condition is NOT zero hits: ACCOUNT | condensed | CLAUDE.md > Guards: how to not be wrong; kept: the pass condition is not zero hits, account for each hit, never exclude docs/reviews/; dropped: the retraction-block and conformance-test examples, 'do not mutilate a historical review record' |
| 157 | **Count occurrences, not files**, or one match in | condensed | CLAUDE.md > Guards: how to not be wrong; kept: count occurrences, not files (in the correction bullet); dropped: the git show / tr / grep -o / wc -l command |
| 158 | With no distinctive word to filter on, sweep | moved | this note, passage U158; the sweep-every-.md loop (about 42 s); the alternative to the filter-word form |
| 159 | A control written as a SEPARATE `grep -q` | moved | this note, passage U159; a control written as a separate grep -q loop exits 1; no command |
| 160 | **Then diff your own description of the fix | condensed | CLAUDE.md > Guards: how to not be wrong; kept: diff your description of the fix against the committed text; dropped: 'that pairing, not a better reader, is what has caught these' |
| 161 | **MANGLED OUTPUT IS A FINDING ABOUT THE TOOL, | moved | this note, passage U161; mangled output is a finding about the tool; no command |
| 162 | **A tool that encodes a rule concentrates that | moved | this note, passage U162; a tool that encodes a rule concentrates its failures; no command |
| 163 | **A fix is checked for what it makes | moved | this note, passage U163; a fix is checked for what it makes reachable; no command |
| 164 | ## How to report | kept | CLAUDE.md > How to report; verbatim |
| 165 | Lead with the result; cut the narration; **never | condensed | CLAUDE.md > How to report; kept: lead with the result, cut the narration, never cut the caveats; dropped: 'speak at results and decisions' and the backlog-note pointer |
| 166 | **One decision per closing question.** Sequencing and implementation | condensed | CLAUDE.md > How to report; kept: one decision per closing question; dropped: 'sequencing and implementation path are Claude's' (it is in Who decides) |
| 167 | **Report a finding with its negative result.** A | condensed | CLAUDE.md > How to report; kept: report a finding with its negative result; dropped: 'costs a fix chat a day' and 'must not claim it closed a live defect' |
| 168 | **A passing conformance suite proves nothing about whether | moved | this note, passage U168; a passing conformance suite proves nothing about whether a claim is true (297 tests, nine findings) |
| 169 | **Retiring a test requires the reasoning stated**, not | condensed | CLAUDE.md > How to report; kept: retiring a test requires the reasoning stated; dropped: 'a test can outlive its mechanism' |
| 170 | **Every published success rate carries an exact Clopper-Pearson | condensed | CLAUDE.md > How to report; kept: exact Clopper-Pearson 95 percent interval, estimator named; dropped: the 15/19 example |
| 171 | **A demonstrated finding's reproduction belongs beside its note**, | condensed | CLAUDE.md > How to report; kept: a demonstrated finding's reproduction belongs beside its note, not in a scratchpad; dropped: 'cleared on reboot' |
| 172 | **PR verification tooling is in the USER-level projects | condensed | CLAUDE.md > How to report; kept: the tools folder path, never the repo's .claude; dropped: what .claude holds, 'three chats concluded it was lost', and 'never compare a container leg to a baseline in work/' (the baselines rule is kept in Running the suite) |

## The old text, passage by passage

Every `condensed` or `moved` unit of `git show ae3fa02d36b3:CLAUDE.md`, verbatim, each line prefixed with `> `. `kept` units are verbatim in `CLAUDE.md` itself and are not repeated.

#### U1 (moved; old section: header)

> Standing rules, not suggestions. Set by the owner across nine chats.

#### U2 (condensed; old section: header)

> **How to read this file.** A rule here is either a **constraint** (never do X) or a
> **guard** (do X *this* way, because the other way fails silently). Guards carry the command
> that makes them mechanical. The incident behind each one is a clause, not a story: retracted
> wordings and full accounts are in `docs/reviews/CLAUDE-MD-SHORTENING-2026-12-29.md`, the
> backlog note and the PR bodies, which cost nothing per turn. **If you are adding to this
> file: a guard that is not a command, a script or a check that fails loudly has not earned a
> line.** Prose asking the next chat to remember something has, repeatedly, not worked;
> several rules here were broken by their own author hours after merging them.

#### U6 (condensed; old section: The goal)

> - **Spare usage is not a reason to start work.** Asked to "find more to do", answer with the
>   next step towards the goal. The owner naming a specific task overrides this section.

#### U8 (condensed; old section: Who decides)

> **Owner decision, 2026-12-29: there is no master chat.** Six of them cost about 30 % of
> the project's usage with roughly half of that load-bearing, and the coordination layer is
> where most of the wrong claims in `docs/reviews/` were first written down. What makes
> retiring it safe is that `scripts/merge-check.sh` now does mechanically what a master
> checked by hand — so read *Merging* before deciding something here is missing.
> **This section names no session id, and neither may its replacement:** an archived session
> cannot receive messages, so an id written here as an address outlives the chat and sends
> every later one to a dead address. Name the role, never the session.

#### U9 (condensed; old section: Who decides)

> - **One chat builds, and merges its own verified work** once the one command prints PASS.
>   It owns its task, its branch, its PR, its sequencing and its own continuation. No chat
>   approves another's merge, and none waits for one to.

#### U10 (condensed; old section: Who decides)

> - **At most one other chat reviews**, started fresh, and only where the change touches the
>   science, the licence or anything a lab sees. **It reviews and merges nothing.** More
>   chats cost more than they find and start writing to each other: on 28–29 December chats
>   sent each other 301,000 words against the owner's 2,700.

#### U11 (condensed; old section: Who decides)

> - **Report to the owner, not to another chat**, in the shape `docs/HOW-I-RUN-THIS.md` asks
>   for: what you ran, what happened, what you did not check. Nothing stands between you and
>   them any more, so a finding you do not report is not reported.

#### U12 (condensed; old section: Who decides)

> - **Act, don't ask.** If it should be done, do it. Engineering decisions, sequencing and
>   merges are Claude's. Re-asking for a say-so already given is the error.

#### U13 (condensed; old section: Who decides)

> - **Only the owner can:** spend money, create or change accounts (domain, mailboxes,
>   code-signing cert, AWS/SES, S3, Actions billing), confirm the `s3:PutObject` role, or act
>   outside this repo. Ask them directly, in one plain question — there is no master to batch
>   it, and holding a question for one is how it waits forever. **Parked at the owner's word,
>   2026-12-28: the `s3:PutObject` role and the support mailbox/domain. Do not raise either
>   until the owner does.**

#### U14 (condensed; old section: Who decides)

> - **`docs/HOW-I-RUN-THIS.md` is the owner's half of this file** — how they ask for work,
>   what to ask when you say you are done, and that the one command decides a merge. Keep the
>   two in step: a rule that changes what the owner should expect changes that file too.

#### U15 (condensed; old section: Who decides)

> - **Before starting a chat, check whether the work is already staffed** — the same look that
>   merging a PR needs. **Staffed means a LIVE chat, so read `state`, `live` and
>   `lastActivityAt` from `list_sessions`, not your own note that you assigned it**: an idle
>   row with `live: false` looks exactly like a working one until you read those three fields.
>   Two chats once built the same feature, ~3,800 insertions where one was needed.

#### U16 (condensed; old section: Who decides)

> - **Work that changes no code and ends in an answer is a subagent (`Agent`), not a chat**:
>   reading a diff, checking a claim, sweeping files or logs. A chat is for work that ends in
>   a PR or needs the machine. A subagent's report is not proof: re-run the command its
>   conclusion rests on.

#### U17 (condensed; old section: Who decides)

> - **A brief is about 250 words:** the problem, what is established and by which command, what
>   to leave alone, what done looks like. Give the command that produces a number, never the
>   number. Restate nothing from this file but the model and effort, and do not tell a new
>   chat to read it first: it has already loaded it.

#### U18 (condensed; old section: Who decides)

> - **A chat that has filled its context is a worse chat, and now only that chat is watching
>   for it.** Start your own continuation before you are useless, and hand it what is in
>   flight: which branches and PRs, what is owner-only, what you have not checked. Never
>   "see the other chat".

#### U19 (condensed; old section: Who decides)

> - **`detach_session` every chat that must outlive you, the moment it is started.** Archiving
>   a parent archives any idle nested chat with no open PR. Detaching changes nothing else.

#### U20 (condensed; old section: Who decides)

> - **This is a committed rule, not a relay.** A chat told of it by another chat checks it on
>   `origin/main`. **A rule against relays cannot be lifted by a relay.**

#### U22 (condensed; old section: Git)

> - **Worktrees only.** Never the main checkout. `.claude/worktrees/<name>` or the scratchpad.

#### U23 (condensed; old section: Git)

> - **A GITIGNORED FILE LIVES ONLY IN THE MAIN CHECKOUT, SO NO WORKTREE CAN SHOW THAT THIS
>   MACHINE LACKS ONE.** `git worktree add` copies no untracked file. Before writing that this
>   machine lacks a licence, a key, a signing half or a tier, ask the main checkout:
>   `MAIN="$(git rev-parse --git-common-dir)/.." && ls -la "$MAIN/.env" "$MAIN/vendor.env"`.
>   Controls: the same probe reports a real absence for `vendor.env.NOPE`, and finds
>   `vendor.env.example`, which is tracked and so present in both trees. `git check-ignore`
>   cannot settle it from a worktree: against the main checkout's path it answers
>   `fatal: … is outside repository at …/.claude/worktrees/<name>`. Controls: it answers
>   normally for a path inside the worktree (`.gitignore:14:vendor.env.*`) and from the main
>   checkout (`.gitignore:57:vendor.env`).

#### U24 (condensed; old section: Git)

> - **THIS MACHINE HAS BOTH AN INSTALLED LICENCE AND A SIGNING HALF. Do not write that it
>   lacks either.** Both are untracked in
>   `C:/Users/Admin/AppData/Local/DockingProBuild/repo/`: `vendor.env` (330 bytes;
>   `.gitignore` 13, 14, 57) sets `DOCKING_PRO_LICENSE_PRIVATE_KEY` (44 characters) and
>   `DOCKING_PRO_UPDATE_PRIVATE_KEY`; `.env` (`.gitignore` 7, 8, 55) sets
>   `DOCKING_PRO_TIER=enterprise` and a 148-character `DOCKING_PRO_LICENSE_KEY`. **Verified by
>   variable name and value length only. Nobody has shown that either is not a placeholder, or
>   mints or verifies anything: do not upgrade this.**

#### U25 (condensed; old section: Git)

>   - **`docker compose` there acts on the live `docking-pro-api` container**: same project
>     (`repo`) and same service, resolved as `enterprise` on `docking-pro:1.0.4-dev`. Before
>     any `up` or `down`, run
>     `docker compose -f docker-compose.customer.yml config | grep '^name:'` and stop on
>     `name: repo` (control: a worktree prints its own folder name). Never print the whole
>     config: it contains the licence key.

#### U26 (condensed; old section: Git)

> - **RELEASES ARE NOT CUT ON THE WINDOWS BOX. STOP RE-DERIVING IT** — but do not restate that
>   as "nothing paid-tier has ever been built here", which is false. Owner decision 2026-12-27,
>   reaffirmed 2026-12-29: the Windows box is not the release box. (It went uncommitted for a
>   time and four chats re-derived it: **an owner decision that is not in the tracked tree is
>   not one the next chat can read.**)

#### U27 (condensed; old section: Git)

>   - `docs/validation/2026-12-28/install_update_e2e.md` (#134) records a **Pro** pack installed
>     and docked on here, a second built by `update-customer.sh 1.0.5 --tier=pro` **on WSL, from a
>     worktree**, and an update manifest signed with the real vendor key. **WSL is the Linux side
>     of this box, so that is where the decision points**, not a breach of it.

#### U28 (condensed; old section: Git)

>   - **Not established, and do not upgrade it:** whether that 1.0.5 pack carried a vendor-signed
>     paid-tier *licence key*. The record does not say, and `assert-customer-pack` is not shown to
>     check: it passed that pack with no Windows exe and with Linux bins named 1.0.4.

#### U29 (moved; old section: Git)

>   - A run against a key a real customer holds has still not happened. The two-tier render is
>     a different thing and is covered: #237 arms an in-process Ed25519 issuer in `conftest` and
>     takes the tier away with `DOCKING_PRO_FORCE_DOWNGRADE=1`, no key needed.

#### U30 (condensed; old section: Git)

>   - **Do not patch the key lookup: won't-fix here.** `scripts/update-customer.sh:216`,
>     `scripts/release.sh:147` and `scripts/generate-customer-license.sh:64` each run
>     `cd "$(dirname "$0")/.."` and then `source vendor.env` only if `[[ -f vendor.env ]]`, so
>     the name resolves against **the script's own tree root**. A worktree's copy skips it in
>     silence and fails later with *"set `DOCKING_PRO_LICENSE_PRIVATE_KEY` in vendor.env to
>     sign <tier> keys"*. The cause is **which copy of the script ran**, not a missing key,
>     not an owner block and not an unanchored path; adding
>     `SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"` is a no-op.

#### U31 (condensed; old section: Git)

>   - **Do not ask the owner for the signing key, the private half, or an exception to work in
>     the main checkout**, and do not copy a private signing key into a worktree:
>     `scripts/check_release_secrets.py` exists to keep that value out of packs.

#### U32 (condensed; old section: Git)

>   - **An Academic pack builds from a worktree today, with nothing from the owner**, and
>     Academic is what the professor beta ships: `if [[ "${tier}" == "academic" ]]` writes
>     `.env` with no `DOCKING_PRO_LICENSE_KEY`, and `--maintenance-end` is required only under
>     `[[ "${ALL_TIERS}" -eq 1 || "${CUSTOMER_TIER}" != "academic" ]]`.

#### U33 (condensed; old section: Git)

> - **Never `git stash`.** The stack is shared across every worktree.

#### U34 (condensed; old section: Git)

> - **Merge commits only:** `gh pr merge --merge`. Never squash, never rebase.

#### U36 (condensed; old section: Git)

> - **Keep `docs/local-backup-2026-12-25/` out of the tree**: it is a gitignored backup
>   holding a second copy of `docs/UPGRADE_IMAGE_PIN_PROMPT.md`. **Do not stage that file
>   either: the hook refuses it.** It has nonetheless been tracked since `99c1d9e`, so leave
>   the tracked copy in place and do not `git rm --cached` it.

#### U37 (condensed; old section: Git)

> - Remove a worktree: `rm -rf PATH && git worktree remove --force PATH`.

#### U38 (condensed; old section: Git)

> - **Standing authorization (owner, 2026-12-27, widened 2026-12-28):** commit, push, open
>   PRs and merge without asking, once verified. Never ask the owner about a merge in any
>   form: verify, merge, report.

#### U39 (condensed; old section: Git)

> - Scratchpad worktrees under `AppData/Local/Temp/claude/s/*/scratchpad/` are live work,
>   not leftovers. Do not discard them.

#### U40 (condensed; old section: Git)

> - `.claude/hooks/git_guard.py` is a PreToolUse hook that blocks the above mechanically in
>   both the Bash and PowerShell tools; it is quote- and heredoc-aware. The matcher in
>   `.claude/settings.json` and the tool check in the script must agree. After changing either
>   run `python -I .claude/hooks/test_git_guard.py`, which tests dispatch as well as the
>   parser. **It is a backstop, not the rule.**

#### U42 (condensed; old section: Sharing the machine)

> One heavy run at a time across every chat. **Heavy means anything that loads the box** —
> a container run, a host pytest leg, `docker build`, `docker export`, an image save. Not
> reading files.

#### U43 (condensed; old section: Sharing the machine)

> - **Lock:** `C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock`, taken with `mkdir`,
>   which fails if held. **Take the lock first, then check `docker ps`** — the other order
>   starts you in the gap between another chat's containers.

#### U44 (condensed; old section: Sharing the machine)

> - **Take the lock and start your first container in one process.** The gap is where a
>   third chat cuts in.

#### U45 (condensed; old section: Sharing the machine)

> - **Write the owner file with the helper, never by hand.** `LOCK_DIR` is required and has no
>   default:
>   `LOCK_DIR=C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock bash C:/Users/Admin/AppData/Local/DockingProBuild/write-lock-owner.sh "<job>" "<local_… id>" <minutes> "<container-prefix->"`

#### U46 (condensed; old section: Sharing the machine)

>   - From a subshell pass `$$`, your own **MSYS** pid, as arg 5, and let the helper translate
>     it. Never pass an already-resolved Windows pid: it is recovered with a note on stderr,
>     unless it happens to equal a live MSYS pid, when the file is written confidently wrong
>     and nothing reports it.

#### U47 (condensed; old section: Sharing the machine)

>   - **To try it, use `DRY_RUN=1`**: it prints what it would write and touches nothing.

#### U48 (condensed; old section: Sharing the machine)

>   - Exits are deliberate, not a broken helper: 0 on success; **2** if `LOCK_DIR` is unset;
>     **3** if an `owner` file is already there (replacing one, your own included, needs
>     `FORCE=1`; read it first, because the text you destroy may be a live holder's only
>     identification); **4** if arg 5 translates to no live process in either namespace. **On
>     a 4 you still hold the lock**: fix the call and re-run, or release it; do not proceed
>     with no owner file.

#### U49 (condensed; old section: Sharing the machine)

>   - `scripts/write-lock-owner.sh` is the tracked copy, and callers invoke the live one
>     above. Two copies drift, so check (verified able to pass and to fail):
>     `diff <(git show origin/main:scripts/write-lock-owner.sh) C:/Users/Admin/AppData/Local/DockingProBuild/write-lock-owner.sh`

#### U50 (condensed; old section: Sharing the machine)

> - **Name every container `<job>-<session tag>`.** Without `--name`, Docker invents
>   `elated_montalcini`, which ties to no lock and no chat, and the third staleness
>   condition becomes decorative.

#### U51 (condensed; old section: Sharing the machine)

> - **Never clear a lock you did not take.** Tell the holder, whom the owner file names. A lock
>   released and retaken looks identical to one long hold, and an overrunning window looks
>   exactly like a dead one.

#### U52 (condensed; old section: Sharing the machine)

> - **BEFORE JUDGING A LOCK STALE, READ THE OWNER FILE NOW, not from an earlier read.**
>   `[ -d "$LOCK" ]` says only that SOMEBODY holds it, and a cached pid may belong to a holder
>   who has gone. Stale needs ALL of the file's three conditions (no container with its
>   prefix, `Get-Process -Id <the WINDOWS pid>` empty, the clock well past its expected end)
>   and then THAT session's `state`, `isRunning` and `lastActivityAt`. Telling the holder is
>   still the only action.

#### U53 (condensed; old section: Sharing the machine)

> - **Release in a trap on EXIT/INT/TERM, guarded by a flag set only on your own successful
>   `mkdir`** — so a dying run neither strands the lock nor releases someone else's.
>   **`TaskStop` does not run the trap** (confirmed empirically), so a trap is not a guarantee.

#### U54 (condensed; old section: Sharing the machine)

> - **Queue:** the lock is a race and the longest job starves — one chat polled 90 minutes and
>   never won. A long job writes a ticket to
>   `C:/Users/Admin/AppData/Local/DockingProBuild/suite.queue/` named `<unix-seconds>-<session>`;
>   others check it before `mkdir` and wait a cycle if an older ticket under 3 hours exists.

#### U55 (condensed; old section: Sharing the machine)

>   - **Gate your acquire on the queue.** A waiter that only loops `mkdir` honours nothing.

#### U56 (condensed; old section: Sharing the machine)

>   - **Wait on the epoch prefix, never the filename.** Identity in a name is how three
>     waiters mis-read a re-tag.

#### U57 (condensed; old section: Sharing the machine)

>   - **Tag with your APP SESSION ID** (`get_session self`, first 8 hex) — never a
>     scratchpad, transcript or worktree id. All three were in use once and resolved to nothing.

#### U58 (condensed; old section: Sharing the machine)

>   - **Carry a duration and correct it in place.** A 45-minute estimate on a 13-minute job
>     sent the master chasing a phantom failure.

#### U59 (condensed; old section: Sharing the machine)

>   - A ticket may declare itself **not yet ready**, holding a place without starving anyone.

#### U60 (moved; old section: Sharing the machine)

>   - Re-tag only by stopping the waiter, removing the ticket and restarting on the new path,
>     in one step.

#### U61 (moved; old section: Sharing the machine)

>   - **THE TICKET GATE RUNS BEFORE THE LOCK TEST, so a deferring waiter never learns the lock
>     is free.** A holder that releases while you are deferring costs you **up to a full
>     cycle**, during which anyone who tests the lock wins. Re-read the tickets AND the lock
>     in the same cycle, and treat a vanished blocker as immediately actionable rather than
>     waiting out the sleep.

#### U62 (moved; old section: Sharing the machine)

>   - **Ticket age DOES decide the order, provided every waiter reads the tickets correctly.**
>     Standing off does not lose you the window, and `ORDER-from-master.txt` is not merely
>     advisory against a racing waiter; what loses it is a misread ticket, next.

#### U63 (condensed; old section: Sharing the machine)

>   - **Anchor the readiness test, and never write the sentinel in prose.** Use
>     `grep -qiE '^READY:[[:space:]]*NOT YET'`, never `grep -qi "READY: NOT YET"`, which
>     matches a ticket that merely *discusses* the sentinel, so a ready waiter is skipped.
>     Controls, both verified: a file whose only line is `READY: NOT YET` reads 1 unanchored /
>     1 anchored, and `I removed the READY: NOT YET string from my prose` reads **1 unanchored
>     / 0 anchored**. **Keep the literal string out of your ticket's prose too**: that
>     protects every waiter that still has the bug.

#### U64 (condensed; old section: Sharing the machine)

> - **Killing a runner does not kill its container or release its lock.** `docker run`
>   outlives the shell that started it, and a `kill -9` runs no trap. After killing your own
>   runner: stop its containers by name and remove your own lock, in that order. **Check
>   whether your waiter has already acquired before you kill it** — `[ -s "$OUT" ]` answers
>   it.

#### U65 (condensed; old section: Sharing the machine)

> - **`(unhealthy)` on a suite container is a probe that CANNOT PASS, never a signal about the
>   leg.** Every image this project builds probes `http://127.0.0.1:8000/health`, and a
>   container running `python -m pytest` serves nothing, so it fails by construction;
>   `docking-pro-api` beside it at `healthy` is what makes it look diagnostic. **Read the
>   probe, not the status** (the tell is the port):
>   `for i in $(docker images --format '{{.Repository}}:{{.Tag}}' | grep '^docking-pro'); do docker inspect --format "$i {{json .Config.Healthcheck}}" "$i"; done`

#### U66 (condensed; old section: Sharing the machine)

> - **Never edit a script a shell is still running.** Bash reads lazily by byte offset and
>   will resume at a stale one, executing garbage with plausible output. Kill, edit, restart.

#### U67 (moved; old section: Sharing the machine)

> - Label every timing run with whether it ran alone. A run overlapping a foreign container
>   is not a measurement.

#### U69 (condensed; old section: Running the suite)

> - **Mount the tree at `/app`:** `-v <tree>:/app -w /app`. Anywhere else splits the code from
>   the project-root files, and `tests/conftest.py` refuses to start when that makes the suite
>   a customer production deployment.

#### U70 (moved; old section: Running the suite)

> - Under pytest, `docking_pro` resolves to the copied tree, not the image's `/app/src`;
>   conftest shadows it.

#### U72 (condensed; old section: Running the suite)

> - **A HOST LEG CANNOT SEE THE API LAYER AT ALL, on either side of a comparison.** **120 of
>   the 154 (78 %) are every API-layer test**, failing on `import fcntl` at
>   `src/docking_pro/api/job_store.py:5`, which `api/server.py` imports. **So a PR touching
>   `server.py`, `job_store.py`, SCIM, desktop-auth or station-access cannot be turned red by
>   a host run.** Re-check the cause: `python -c "import fcntl"` raises here (control: `json`
>   imports).

#### U73 (condensed; old section: Running the suite)

> - **Place a host failure before calling it a finding**: `grep -n '<test name>'` over
>   `BASELINE_AUDIT.md` in the user-level tools folder, which names all 154 with their cause
>   as of `85cd075`; a name in it is a candidate cause, not a certainty. **Then read the
>   traceback, not the summary line:** that one import is a collection `ERROR` at module level
>   and a `1 failed` inside a test body, so `1 failed, 600 passed` reads exactly like a real
>   assertion failure. "Identical on both branches" is what an unrunnable import predicts.

#### U74 (condensed; old section: Running the suite)

> - From Git Bash, `docker exec -e VAR=/path` is mangled unless **both** `MSYS_NO_PATHCONV=1`
>   and `MSYS2_ARG_CONV_EXCL='*'` are set. **They then suppress conversion for every
>   argument**, so the host side of a `docker cp` or `-v` must convert itself with
>   `cygpath -w`.

#### U76 (condensed; old section: Running the suite)

> - **A targeted leg's pass count is evidence only about files you can PROVE were collected.**
>   A file that imports but collects nothing contributes zero silently and the aggregate is
>   identical. If the question is "did my thing run" rather than "did anything break", pair
>   it with `--collect-only` or a per-file count.

#### U77 (moved; old section: Running the suite)

> - **A fixture modelling one of two real layouts tests the fixture.** 23 green tests missed a
>   gate that would have refused every honest Windows pack built here.

#### U79 (condensed; old section: Merging)

> - **NOTHING MERGES UNTIL `bash scripts/merge-check.sh --session <id>` PRINTS PASS.** One
>   command: tests, web, the customer image and its release gate, then the professor's first
>   hour against the shipped image. 15–25 minutes. Its suite, image and first-hour steps take
>   the suite lock themselves and refuse to run while another chat holds it; **`--only rules`
>   and `--only web` take NO lock and are heavy anyway** — a host pytest leg and
>   `npm ci && npm run build`. `--quick` and `--only` are for mid-work and print
>   *PARTIAL RUN*, never a pass; a stub run exits 3. It is tested both ways by
>   `tests/test_merge_check.py` (26 tests, no machine needed), because a gate nobody tested
>   is a rumour. **Merging on a FAIL means saying in the PR body which step failed and why it
>   does not apply** — the thing #172 would have needed, which nothing asked for over 15 hours
>   and 72 merges.

#### U80 (condensed; old section: Merging)

> - **WHO MERGES: THE CHAT THAT BUILT IT, once the one command above prints PASS.** There is
>   no master to hand it to and none to wait for. Run `gh pr list --state open` first anyway:
>   **another chat's open PR is not yours to merge**, and yours does not wait behind it. Where
>   two open PRs touch the same files, the two chats settle it between themselves — whoever
>   merges second re-verifies on the main the first one made.

#### U81 (condensed; old section: Merging)

> - **More than one of your own open at once: verify them as ONE tree before merging any**,
>   batched by file-disjoint groups, for the reason the next rule gives. That is the part of
>   the master's job that was real, and it moved to you, not away.

#### U82 (condensed; old section: Merging)

> - **Verify a batch merged together, before merging any of them** — only the first merge
>   lands on the main each was verified against. Batch by file-disjoint groups.

#### U83 (condensed; old section: Merging)

> - **Check disjointness by building the tree, not by reading**, after `git fetch origin`
>   immediately beforehand. A brief says which files a chat was *given*; the diff is what it
>   changed. `git diff origin/main...origin/<branch> -- <path> | grep '^@@'` settles it in
>   seconds. Hunks reported ~350 lines apart were four lines apart inside one if/elif.

#### U84 (condensed; old section: Merging)

> - **`gh pr list` cannot see a branch with no PR**, so no tree built from it can either.
>   Enumerate `git ls-remote --heads origin` too and merge unpublished branches explicitly,
>   **after two checks, because some of them have no common ancestor with `main` and must
>   never be merged**: `git merge-base origin/main origin/<branch>` — empty means pre-re-root,
>   leave it alone (control: a live branch returns a sha) — and
>   `gh pr list --head <branch> --state all`, which finds a closed PR that `--state open`
>   hides. Known pair: `fix/plip-typed-contact-figures` (#3, `80ce35d`) and
>   `fix/pc-science-handoff-sync` (#2, `431168c`), both CLOSED.

#### U85 (condensed; old section: Merging)

> - **Take a PR's branch from the PR:** `gh pr view <n> --json headRefName`, never a chat's
>   displayed session row. `gh pr list --head <branch> --state all` returning nothing is a
>   cheap check that a branch is not merge-bound at all.

#### U86 (condensed; old section: Merging)

> - **Announce the SHA the tree was built from.** Re-fetching catches a branch that moved
>   before the check; nothing catches one that moves during it.

#### U87 (moved; old section: Merging)

> - **Register the base commit beside any pre-registered count.** A count that matches its
>   prediction feels like confirmation: one leg matched 3989/61/0 exactly and was unusable,
>   sixteen PRs having landed during its queue wait.

#### U88 (condensed; old section: Merging)

> - **A baseline leg resolves its base at run time — `MAIN=$(git rev-parse origin/main)` —
>   never a literal in the script.** **A hardcoded base does not fail — it silently answers a
>   different question**: one leg measured a main 18 merges stale and credited one PR with
>   eighteen other PRs' tests. Verify the tree is what you think with
>   `git log -1 --format='%P'`: the parents are the claim.

#### U89 (condensed; old section: Merging)

> - **`merge-base == origin/main` CANNOT TELL A MERGE FROM A REBASE, and in this repo one of
>   those is forbidden.** `git merge-base --is-ancestor origin/main <branch>` passes for both.
>   **`git rev-list --merges origin/main..<branch>`** discriminates: a merge is listed, a
>   rebase lists nothing. A one-parent tip proves neither, since the merge may be one commit
>   back. Never narrate a shape from `merge-base` alone, least of all in a merge body, which
>   cannot be amended.

#### U90 (condensed; old section: Merging)

> - **A collect delta is evidence about a PR only when both legs share a base.** Otherwise
>   count per file: `grep -c "tests/<file>\.py::"` over each collect leg. A per-file count
>   survives a moved base; an aggregate does not.

#### U91 (condensed; old section: Merging)

> - **A `D` in `git diff A B` is not a deletion by B.** Two dots compare endpoints, so a file
>   added on main after the branch forked reads as the branch deleting it — this fired on the
>   very file a stranded-PR repair had just restored. The merge is three-way and keeps it.
>   Check `git merge-base A B`, then read the merge result itself
>   (`git cat-file -e <merged-tree>:<path>`), never the two-dot diff.

#### U92 (condensed; old section: Merging)

> - **Re-check every PR head against the tree before merging.** Docs-only delta: say so and
>   merge. Code delta: it does not merge on that leg's result.

#### U93 (condensed; old section: Merging)

> - **Two PRs can be coupled through a CLAIM, not a file** — disjointness, a clean merge and
>   a green tree all pass while one PR's user-facing string asserts what another changed.
>   **A string asserting a behaviour belongs in the PR implementing it.**

#### U94 (moved; old section: Merging)

> - **Report a PR as numbers:** files changed and insertions. Two disagreeing counts for one
>   PR are what exposed a tree built from the wrong branch.

#### U95 (moved; old section: Merging)

> - `mergedBy` always reports `arene19`; read the time window, not the actor.

#### U96 (condensed; old section: Merging)

> - **No branch protection exists:** failing checks never block a merge, which makes reading
>   them your job rather than the gate's.

#### U98 (condensed; old section: CI)

> > **CI IS OFF UNTIL 2027-01-01. Do not try it.** No Actions billing until then (owner,
> > 2026-12-28). Every job dies in 6–17 s with no runner. Do not re-run CI, read CI logs, or
> > fix red checks; ignore Auto-fix CI-failure events. Verify locally and in the container,
> > and say plainly that a PR merged with no CI. **Expect a wall of red on every PR and an
> > alarming Auto-fix event.** The tell that it is not yours: jobs your diff cannot reach are
> > red too — a one-file Python branch showed `desktop-cargo-check`, `web-build` and
> > `gpu-image-smoke` failing. Note it in the PR and take no action; reading the log to
> > confirm is itself against this notice. **Delete this block once a run goes green.**

#### U99 (condensed; old section: CI)

> When it returns: a billing-blocked job dies in 6–8 s with an empty `runner_name`; a real
> failure has a runner and a log. Billing is the owner's problem and only theirs. **CI and
> this machine are two different toolchains, and where they disagree the disagreement is the
> finding** — the first post-block failure was `undici` needing Node ≥22.19 against a pinned
> Node 20, unreproducible locally on Node 24.

#### U100 (condensed; old section: CI)

> **Most of this repo merged unchecked. Two counts, two questions, and `event` separates them:**

#### U101 (condensed; old section: CI)

> - *Did the PR's code pass?* **14** had a green run on their own head (`event=pull_request`): the
>   eight below plus #6, #7, #8, #11, #12 and #13. #6, #7, #11 and #12 merged eight days later, so
>   those runs say nothing about the tree they landed in.

#### U102 (condensed; old section: CI)

> - *Was main green at that commit?* **8** on the merge commit (`event=push`): #5, #10, #104, #106,
>   #107, #108, #109, #110. **#4 passed on neither.**

#### U103 (condensed; old section: CI)

> - *Did Actions run at all* is a third question, answered by `runner_name` and not by the
>   conclusion. Re-derive with `gh api "repos/<owner>/<repo>/actions/runs?head_sha=<sha>"`, then
>   `.../runs/<id>/jobs`.

#### U104 (condensed; old section: CI)

> - **A PR number is not a commit, and a merge is not evidence that the merge is in your
>   history:** the repository was re-rooted, and #1's merge commit `681c91a` is NOT an ancestor of
>   `main`. Use `--is-ancestor`, with a known ancestor as the control.

#### U106 (condensed; old section: Models)

> - **Every chat starts on the newest model, masters included** (owner, 2026-12-29). Pass `model`
>   EXPLICITLY, because a session inherits its parent's, and `effort: xhigh`, which is not
>   inherited.

#### U107 (condensed; old section: Models)

> - **One exception: a chat whose DIFF will touch `src/docking_pro/pipeline/` or
>   `src/docking_pro/viz/` starts on Opus 5**, because the bio safety classifier stops newer
>   models there. Decide by the diff, not the subject: reviewing pipeline behaviour while editing
>   only `tests/` is not exempt, and a one-line edit to `viz/` is.

#### U108 (condensed; old section: Models)

> - **Do not start on Opus 5 to be safe.** Flags have also hit chats that touched neither folder,
>   so they cannot be predicted, and the app moves a flagged chat to Opus 5 itself. If it has
>   not, **switch immediately: never ask first, never narrow the task**, and re-brief rather than
>   rebuild the worktree.

#### U109 (condensed; old section: Models)

> - **Opus 5 always runs at extra high effort** (owner rule, standing forever). Check it applied;
>   say so if refused. Every handover prompt restates this.

#### U110 (condensed; old section: Models)

> - **`start_session`'s `model` is UNRELIABLE for a raise, so run `get_session <id>` right after
>   the start** and compare. On a mismatch use `set_session_model`, which applies from the
>   target's NEXT turn. Not `list_sessions`: it carries no model field, so that check cannot fail.

#### U111 (condensed; old section: Models)

> - **That check catches a drop; it does not prove which model is in force.** `get_session` has
>   given two answers for one session whose every call was to `claude-opus-5-6`. Report "read X at
>   time T". No mechanism is established, and none may be written here without evidence.

#### U112 (condensed; old section: Models)

> - **`set_session_model` on your OWN session may be refused.** The owner's model menu is then the
>   only path: say so.

#### U114 (condensed; old section: Guards: how to not be wrong)

> **The single cause behind nearly every wrong statement this project has recorded is
> confidence from an artefact that RESEMBLES the thing, instead of the thing.** A worktree
> resembles `origin/main`; a diff header resembles the function; a green suite resembles the
> hunks; a script at `HEAD` resembles the script that ran three weeks ago. Each stand-in is
> faithful enough to answer, so nothing feels wrong. Everything below is a special case.

#### U115 (condensed; old section: Guards: how to not be wrong)

> - **VERIFY, DO NOT RELAY.** A session's own report is not evidence — your own prior claim
>   included. Nearly every error the outgoing master made came from trusting its own earlier
>   statements as it would never trust a worker's.

#### U116 (condensed; old section: Guards: how to not be wrong)

> - **RUN IT, DO NOT REASON IT.** Never conclude a test passes by reading it.

#### U117 (condensed; old section: Guards: how to not be wrong)

> - **Read AND RUN from `origin/main`.** The harness loads `CLAUDE.md` from whatever tree a
>   chat sits in. `git show origin/main:<path>` before reporting any rule or code fact, and
>   run from a detached worktree of `origin/main` — reading the right file while running the
>   wrong one feels like compliance.

#### U118 (condensed; old section: Guards: how to not be wrong)

> - **To claim anything about a past run, read the code AT THAT COMMIT.** `--fresh` landed an
>   hour *after* the run whose reproducibility it was cited to prove.

#### U119 (condensed; old section: Guards: how to not be wrong)

> - **Probes.** A probe must be verified **able to fail AND able to pass**; one that cannot
>   fail prints a false green, one that cannot pass argues against a correct change.

#### U120 (condensed; old section: Guards: how to not be wrong)

>   - Built from **guessed key, field or file names**, it returns empty for the wrong reason.
>     Run the control proving it can find something before reporting that it found nothing:
>     `grep -cE 'REPO_ROOT|SCRIPT_DIR|BASH_SOURCE'` returned 0 over three licence scripts that
>     all anchor, spelled differently, where the control `grep -cE 'dirname'` returns **3** in
>     each.

#### U121 (condensed; old section: Guards: how to not be wrong)

>   - **`ls` the directory before concluding a named file is absent** — `cat` of a guessed
>     path is silent for a wrong name and a real absence alike.

#### U122 (condensed; old section: Guards: how to not be wrong)

>   - A **fixed-string grep over wrapped Markdown** cannot match; `tr '\n' ' '` first. **On a
>     file on disk, `tr -d '\r'` before that:** `core.autocrlf` leaves CR bytes in a working
>     copy, so a phrase crossing a line break carries a stray `\r` and misses. `git show`
>     output is normalised and needs no `tr -d '\r'`. Control: a phrase proved to span a wrap
>     reads **0** on the working copy without `tr -d '\r'` and **1** with it; one that does
>     not cross a break reads 1 every way and tests nothing.

#### U123 (condensed; old section: Guards: how to not be wrong)

>   - **A PROBE WITH A LENGTH BOUND OR A REQUIRED TERMINATOR NEEDS A CONTROL THAT IS LONG AND
>     UNTERMINATED**, because a string that is ABSENT and one the window CANNOT REACH both
>     return 0. Three triggers, over flattened text:

#### U124 (moved; old section: Guards: how to not be wrong)

>     - trailing bound: `grep -o '169[^.]\{0,120\}\.'` reads **0** over `CLAUDE.md` at
>       `0d5d03b`, where `grep -c '169 candidates of 577 blobs'` reads **1**; the bound flips
>       it, 0 at `\{0,143\}` and **1** at `\{0,144\}`.

#### U125 (moved; old section: Guards: how to not be wrong)

>     - leading bound: `grep -o '.\{40\}docking-pro-pipeline'` over `CLAUDE.md` at `bea5608`
>       reads **0** where the bare phrase reads **1**.

#### U126 (moved; old section: Guards: how to not be wrong)

>     - terminator alone: over `A sentence that never terminates with a full stop`,
>       `[^.]*never[^.]*\.` reads **0** and `never[^.]*` reads **1**.

#### U127 (moved; old section: Guards: how to not be wrong)

>     - Prefer `grep -o 'phrase[^.]*'` or a plain fixed string; if you must bound the window,
>       bound it generously and control it with something that overruns. **Pin a documented
>       example to a ref**: committed into the file it searches, it changes its own answer.

#### U128 (moved; old section: Guards: how to not be wrong)

>   - **"Absent" is a fact about the run, not a gap in the record.** When a probe reports a
>     tool missing, say what runs *in its place* before calling it a reporting gap — a host
>     `ImportError` branch silently protonates with OpenBabel and rebuilds no residues, so a
>     host run is a different pipeline. *"Incomplete, or recording something I did not
>     expect?" — identical in the output, opposite in meaning.*

#### U129 (moved; old section: Guards: how to not be wrong)

>   - **`Path("")` resolves to `.`**, so an existence check on a possibly-empty path always
>     passes.

#### U130 (moved; old section: Guards: how to not be wrong)

>   - A probe built from **tools the image lacks** prints success for something that never
>     happened — a stop step "stopped" a running API because the image had no `procps`.

#### U131 (condensed; old section: Guards: how to not be wrong)

>   - **A MUTATION test is only as good as its mutation.** `dict(reversed(list(d.items())))`
>     reorders a dict's items and leaves every value untouched, so it mutates nothing; the
>     pass that follows reads as the assertion being weak when the control was the no-op.
>     Mutate the VALUES, and re-run the derivation, before believing a guard is soft.

#### U132 (condensed; old section: Guards: how to not be wrong)

>   - **Assert the EXACT SET a probe should flag, not membership.** Membership answers "can
>     the instrument see anything"; the exact set answers "does it see only what I think is
>     there", and only the second finds the case you did not know about: a sweep for empty
>     `.py` files, asserted to flag exactly one planted path, flagged a real 0-byte file
>     nobody had noticed.

#### U133 (condensed; old section: Guards: how to not be wrong)

> - **A syntax check cannot tell a valid module from NO module — an empty file parses.**
>   `py_compile.compile` on a 0-byte `.py` passes. Pair a compile sweep with a size floor, and
>   **give it no pathspec — the pathspec is part of the instrument**:
>   `git ls-tree -r --long <ref> | awk '$5 ~ /\.py$/ && $4+0 < 40 {print $4, $5}'` (on main
>   that prints three `__init__.py` markers, one of them genuinely 0 bytes, and nothing else,
>   which is also the control). Read a tracked tree, never the working tree, which can hold a
>   file truncated thirty seconds ago.

#### U134 (condensed; old section: Guards: how to not be wrong)

> - **`open(path, "w")` TRUNCATES before it validates its own arguments.** An illegal
>   `newline=` raises `ValueError` — after the file is already 0 bytes, which then parses.
>   Write through a temp file and `os.replace`, never by opening the target for writing.

#### U135 (moved; old section: Guards: how to not be wrong)

> - **FOUR WAYS A CHECK WITH A PASSING CONTROL IS STILL WRONG. Say which you have ruled out.**

#### U136 (moved; old section: Guards: how to not be wrong)

>   - **Wrong quantity.** A control catches a broken instrument; only naming the UNITS catches
>     a working one aimed at the wrong thing. A bash `$$` is an MSYS pid, not a Windows pid:
>     two chats read opposite answers off one lock file, and the one who was right was right
>     by luck.

#### U137 (condensed; old section: Guards: how to not be wrong)

>   - **Sound, and narrower than the sentence it supports.** **A pathspec is part of the
>     instrument, and `-- src tests` is the nastiest form because it reads as diligence**: it
>     covered 540 of 577 `.py` blobs (2026-12-28; 556 of 597 at `0d5d03b`, so never reuse it
>     as a denominator) and excluded the only 0-byte one. Say out loud what the sentence
>     claims and what the command covered; if the command names a path, a tag or an image, the
>     sentence may not omit it.

#### U138 (moved; old section: Guards: how to not be wrong)

>   - **A control drawn from the only inputs the instrument can see.** Four documented
>     commands were filed as naming flags their script does not accept; all four work, because
>     the scripts are pass-through wrappers and `"$@"` forwards what they do not consume,
>     while both controls (`--screening`, `--host`) were the only two flags that wrapper
>     consumes itself. Pick the control from an input of the kind the claim is about. For a
>     wrapper, search it plus what it invokes: `python -m <module>` against `src/`, and any
>     `scripts/*.py` it names.

#### U139 (moved; old section: Guards: how to not be wrong)

>   - **A sample with no signal in it.** A mode-only change is blob-identical, so a content
>     comparison on it can never report a move: 28 of #225's 30 paths. Name-based disjointness
>     is the safe side and misses nothing; the hazard is using such a file as a CONTROL. Check
>     first:
>     `for f in $(git diff --name-only A B); do git cat-file -e "A:$f" 2>/dev/null && [ "$(git rev-parse A:$f)" = "$(git rev-parse B:$f)" ] && echo "DUD $f"; done`.
>     A control goes stale: `scripts/release.sh` was a dud at `5a88384` and is live after
>     #227.

#### U140 (condensed; old section: Guards: how to not be wrong)

> - **ANY LINE-ENDING CLAIM IS A CLAIM ABOUT BYTES.** `core.autocrlf` is `true` here, so
>   `git hash-object` on a working copy answers about normalised content: a CRLF file and its
>   LF blob hash **identically**, which is **no evidence at all** that the bytes match
>   (`docs/UPGRADE_IMAGE_PIN_PROMPT.md`: blob 14,185 bytes with 0 CRs, working copy **14,434**
>   with **249**, both `006db99c`). Compare bytes: `git cat-file -p <ref>:<path>` into a file
>   and `cmp`, or `git cat-file -s` against `wc -c`. Count CR bytes with
>   `tr -cd '\r' | wc -c`, not `grep -c $'\r'`, which degenerated here into a plain line count
>   and reported 249 for a blob containing **zero**.

#### U141 (condensed; old section: Guards: how to not be wrong)

> - **A MISSING REF OR PATH FAILS TOWARDS AN ANSWER.** `git rev-parse <ref>:<path>` on a path
>   not in that commit PRINTS THE ARGUMENT TO STDOUT and exits 128; captured through
>   `$(... 2>/dev/null)` it reads as a blob hash whose first seven characters are the ref you
>   asked about, so an added file reads as a *changed* one. Ask about existence with
>   `git cat-file -e <ref>:<path>` (rc 0 present, non-zero absent; control:
>   `scripts/release.sh` returns 0 at the same ref). And run `git rev-parse --verify <ref>`
>   before `--is-ancestor`, or `|| echo "not merged in"` prints a confident false answer.

#### U142 (condensed; old section: Guards: how to not be wrong)

> - **CAPTURE `rc=$?` ON ITS OWN LINE, BEFORE ANYTHING ELSE RUNS.** A pipe replaces the exit
>   status: `runner.sh | tail` reports tail's, so use `${PIPESTATUS[0]}` or do not pipe. A
>   command substitution in the same line replaces it too:
>   `( false; echo "[$(date)] exit: $?" )` prints **0**; controls:
>   `( false; rc=$?; echo "$rc" )` prints **1** and `( false; echo "exit: $?" )` prints **1**.
>   **The hazard is the ORDER, not the presence of a substitution:** `RC=$?` on the line after
>   the command, then `echo "... $(date) ... rc=$RC"`, is correct, so do not "fix" it.

#### U143 (condensed; old section: Guards: how to not be wrong)

> - **Quote a phrase, never cite a line number.** A stale line number does not fail; it
>   resolves to something that looks like an answer.

#### U144 (moved; old section: Guards: how to not be wrong)

> - **Read a function's first five lines before endorsing it as a read-only check** — that is
>   where the writes hide (`init_team_db()` atop `list_users`). The suite never exercises
>   those paths, so "run it" catches none of them.

#### U145 (moved; old section: Guards: how to not be wrong)

> - **Read the declaring class's docstring, not the file name.** `prep_policy.py` declares both
>   the request and the record; a module named for one concept routinely holds the other.

#### U146 (condensed; old section: Guards: how to not be wrong)

> - **A CALL-SITE LIST BELONGS TO THE SYMBOL IT WAS BUILT FOR.** Run
>   `git grep -n '\bthe_exact_symbol\b' origin/main -- 'src/**/*.py'` for the symbol you
>   actually changed, every time; a list you already have is the thing most likely to be the
>   wrong one. `is_production_deploy()` appears in **8 files**, `enforce_production_deploy()`
>   has **3** call sites and none in `admin_routes.py`; carrying the first list to the second
>   warned about an API path that does not exist.

#### U147 (condensed; old section: Guards: how to not be wrong)

> - **A PEER'S IN-FLIGHT STATE, OR A COMMIT MESSAGE, IS NOT A FACT ABOUT THE TREE.** Re-derive
>   against `origin/main`, or attribute it ("per X", not "X is"). A past-tense claim in a
>   commit message ("had only ever", "used to", "previously") is about a tree you have not
>   named: find the ref it was true of before you act. `bold-greider`'s message describes an
>   alarming `MAX_SCREENING_WORKERS` defect in a symbol that does not exist in `src/` on
>   `main`.

#### U148 (moved; old section: Guards: how to not be wrong)

> - **Agreement between two readings of the same wrong artefact is not corroboration.** Ask
>   what *source* each rests on: two implementations over one source are one measurement, and
>   **a number appearing twice is not a second reading** until you know which **quantity**
>   each instance measured.

#### U149 (moved; old section: Guards: how to not be wrong)

> - **A retraction tells you a claim is wrong, not WHICH claim.** Three rounds of correction
>   once went to a premise none of the three had tested.

#### U150 (moved; old section: Guards: how to not be wrong)

> - **A CORRECT CONCLUSION WITH A FABRICATED MECHANISM is harder to catch than a wrong one,
>   because what it predicts is true.** Every check of the finding confirms it, so having been
>   right is not evidence that you were right for the stated reason. When you explain someone
>   else's result, read their artefact, not yours; where two parties are involved, read both;
>   when you accept a diagnosis of your own error, re-derive the mechanism before writing it
>   down.

#### U151 (condensed; old section: Guards: how to not be wrong)

> - **A TRANSCRIPT GREP IS NOT A SECOND SOURCE.** Quoted evidence is delivered into the corpus
>   you search and your own checking adds to it: one count went from 4 to **7** in four
>   minutes. Never answer "did session X hit Y" with a count of Y's text. Grep the CALL RECORD
>   — `"name":"<tool>","input":{...}` — which says what that session actually invoked and on
>   what.

#### U152 (condensed; old section: Guards: how to not be wrong)

> - **Writing a claim into a document launders it.** The "per X" that made it checkable is the
>   first thing lost. Re-derive it, or carry the attribution in with it.

#### U153 (condensed; old section: Guards: how to not be wrong)

> - **A CORRECTION THAT REACHES THE MESSAGE AND NOT THE MERGED COPY HAS NOT LANDED**, and the
>   merged copy is the one the next chat reads. When any claim is corrected, yours or a
>   peer's, sweep the tracked tree for it before calling it closed. **A bare `git grep` cannot
>   do that sweep:** it misses every wrapped phrase, and its empty result is the pass
>   condition. Pre-filter on single words, which a wrap cannot split
>   (`git grep -liE 'word1|word2'`), then flatten and count only the candidates:
>   `for f in $(git grep -liE 'vendor|silence|relative' origin/main -- '*.md' '*.txt' '*.py' | sed 's|^origin/main:||' | sort -u); do git show "origin/main:$f" | tr -d '\r' | tr '\n' ' ' | sed 's/> / /g' | tr -s ' ' | grep -oE '<phrase1>|<phrase2>' | sort | uniq -c | sed "s|^|$f |"; done`

#### U154 (moved; old section: Guards: how to not be wrong)

>   - Pick the filter words from the claim's own vocabulary, and **run the control inside the
>     same loop**: a phrase known present must come back. The `sed` strips blockquote markers;
>     `tr` alone still misses a phrase wrapped inside a quote.

#### U155 (condensed; old section: Guards: how to not be wrong)

>   - **Do not narrow it to the file you are fixing.** A sweep scoped to that file cannot find
>     the copy you forgot, which is what it is for.

#### U156 (condensed; old section: Guards: how to not be wrong)

>   - **The pass condition is NOT zero hits: ACCOUNT FOR EACH HIT.** A retraction block
>     legitimately quotes the wording it retracts, and a conformance test quotes the name it
>     forbids on purpose; a live claim is the failure. **Do not exclude `docs/reviews/` to
>     make the count clean, and do not mutilate a historical review record to suit a grep.**

#### U157 (condensed; old section: Guards: how to not be wrong)

>   - **Count occurrences, not files**, or one match in a file you have already edited reads
>     as the one you fixed:
>     `git show <ref>:<path> | tr '\n' ' ' | tr -s ' ' | grep -o '<phrase>' | wc -l`, then
>     read each one and say what it is.

#### U158 (moved; old section: Guards: how to not be wrong)

>   - With no distinctive word to filter on, sweep every `.md` (about 42 s on an idle machine;
>     it reports files, not occurrences):
>     `for f in $(git ls-tree -r --name-only origin/main | grep -E '\.md$'); do git show "origin/main:$f" | tr '\n' ' ' | sed 's/> / /g' | tr -s ' ' | grep -q '<phrase>' && echo "MATCH: $f"; done`

#### U159 (moved; old section: Guards: how to not be wrong)

>   - A control written as a SEPARATE `grep -q` loop exits 1 when its last file does not
>     match: read the output, not the status.

#### U160 (condensed; old section: Guards: how to not be wrong)

>   - **Then diff your own description of the fix against the committed text.** The
>     file-and-message pair is what has a discrepancy in it; that pairing, not a better
>     reader, is what has caught these.

#### U161 (moved; old section: Guards: how to not be wrong)

> - **MANGLED OUTPUT IS A FINDING ABOUT THE TOOL, even when the field you came for is
>   legible.** Report it: an anomaly set aside because it falls outside your question is how a
>   defect survives a session that was looking straight at it.

#### U162 (moved; old section: Guards: how to not be wrong)

> - **A tool that encodes a rule concentrates that rule's failures into one place instead of
>   spreading them — better only if somebody tests the tool**, and tests that what it wrote is
>   TRUE, not merely that it wrote.

#### U163 (moved; old section: Guards: how to not be wrong)

> - **A fix is checked for what it makes REACHABLE, not only what it changes.** Making
>   `is_production_deploy()` return True newly reached a caller that would have raised in the
>   exact situation it exists to explain.

#### U165 (condensed; old section: How to report)

> - Lead with the result; cut the narration; **never cut the caveats**. Speak at results and
>   decisions, not at every inbound message — the engineering detail belongs in the backlog
>   note and the PR body, which are durable and cost nothing per turn.

#### U166 (condensed; old section: How to report)

> - **One decision per closing question.** Sequencing and implementation path are Claude's.
>   Do not re-ask for a say-so already given.

#### U167 (condensed; old section: How to report)

> - **Report a finding with its negative result.** A finding that stops at "it reproduces"
>   costs a fix chat a day. Whoever fixes it must not claim it closed a live defect.

#### U168 (moved; old section: How to report)

> - **A passing conformance suite proves nothing about whether a claim is TRUE.** 297 tests
>   pass with all nine sweep findings present, because nothing asserts that the sentence
>   beside a column is true. This is why review sweeps are not replaceable by CI.

#### U169 (condensed; old section: How to report)

> - **Retiring a test requires the reasoning stated**, not just the deletion. A test can
>   outlive its mechanism and still pin behaviour that matters.

#### U170 (condensed; old section: How to report)

> - **Every published success rate carries an exact Clopper-Pearson 95% interval, estimator
>   named.** "Roughly 56–93 %" for 15/19 mixed Wilson's lower bound with Clopper-Pearson's
>   upper and belonged to neither; exact is 54.4–93.9 %. A lab may put that in a paper.

#### U171 (condensed; old section: How to report)

> - **A demonstrated finding's reproduction belongs beside its note**, not in a scratchpad —
>   scratchpads are cleared on reboot.

#### U172 (condensed; old section: How to report)

> - **PR verification tooling is in the USER-level projects folder**, at
>   `C:/Users/Admin/.claude/projects/C--Users-Admin-AppData-Local-DockingProBuild-repo/tools/`,
>   never the repo's `.claude` (which holds only `launch.json`, `settings*.json`, `hooks/`,
>   `worktrees/`). Three chats have concluded it was lost. Those scripts are host-era: never
>   compare a container leg to a baseline in `work/`.


## Tokens absent from the new file

Every backticked span, `--flag`, ALL_CAPS identifier, path-like token and ALL-CAPS lead-in of the old file that the new file lacks (computed by `no_loss_check.py`, 160 in all), grouped by the old unit that held it, each with the reason it was let go. A token that is also a fragment of a longer command that survives is a fragment of that command, not a lost one.

### U15: **Before starting a chat, check whether the

- `live: false`
- Why: illustration of the dropped 'idle row' gloss; the three field names are kept (disposition: condensed).

### U23: **A GITIGNORED FILE LIVES ONLY IN THE

- `git worktree add`
- `vendor.env.example`
- `fatal: … is outside repository at …/.claude/worktrees/<name>`
- `.gitignore:14:vendor.env.*`
- `.gitignore:57:vendor.env`
- `…/.claude/worktrees/`
- `gitignore:57:vendor.env`
- Why: explanation and second control of the main-checkout probe; the probe command, its `vendor.env.NOPE` control and the check-ignore warning are kept; the .gitignore entries are line-number citations, which this file's own rule forbids (disposition: condensed).

### U24: **THIS MACHINE HAS BOTH AN INSTALLED LICENCE

- `C:/Users/Admin/AppData/Local/DockingProBuild/repo/`
- `.gitignore`
- Why: the absolute path of the main checkout (now 'the main checkout') and a .gitignore reference; the variable names and the do-not-upgrade rule are kept (disposition: condensed).

### U25: **`docker compose` there acts on the live

- `repo`
- `docking-pro:1.0.4-dev`
- Why: the reason for the compose guard ('same project and service, resolved as enterprise on a dev image'); the guard itself (config probe, stop on `name: repo`) is kept (disposition: condensed).

### U27: `docs/validation/2026-12-28/install_update_e2e.md` (#134) records a **Pro** pack installed

- `update-customer.sh 1.0.5 --tier=pro`
- `--tier`
- Why: how the second Pro pack was built; the record `docs/validation/2026-12-28/install_update_e2e.md` is cited and holds the command (disposition: condensed).

### U28: **Not established, and do not upgrade it:**

- `assert-customer-pack`
- Why: a detail of why the licence-key question is open; 'not established, do not upgrade it' is kept (disposition: condensed).

### U29: A run against a key a real

- `conftest`
- `DOCKING_PRO_FORCE_DOWNGRADE=1`
- `DOCKING_PRO_FORCE_DOWNGRADE`
- Why: U29 is moved whole: a status note about the two-tier render, verbatim in its passage below (disposition: moved).

### U30: **Do not patch the key lookup: won't-fix

- `scripts/update-customer.sh:216`
- `scripts/release.sh:147`
- `scripts/generate-customer-license.sh:64`
- `cd "$(dirname "$0")/.."`
- `[[ -f vendor.env ]]`
- `SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"`
- `SCRIPT_DIR`
- `BASH_SOURCE`
- Why: line-number citations (this file's own rule: never cite one), the shell mechanics of the lookup and the no-op patch; 'do not patch the key lookup (won't-fix)' and the cause are kept (disposition: condensed).

### U32: **An Academic pack builds from a worktree

- `if [[ "${tier}" == "academic" ]]`
- `--maintenance-end`
- `[[ "${ALL_TIERS}" -eq 1 || "${CUSTOMER_TIER}" != "academic" ]]`
- `ALL_TIERS`
- `CUSTOMER_TIER`
- Why: the shell conditions that show an Academic pack needs nothing from the owner; the rule is kept (disposition: condensed).

### U36: **Keep `docs/local-backup-2026-12-25/` out of the tree**: it

- `99c1d9e`
- Why: sha of the commit that tracked the file; the instruction to leave the tracked copy is kept (disposition: condensed).

### U50: **Name every container `<job>-<session tag>`.** Without `--name`,

- `--name`
- `elated_montalcini`
- Why: the example of an unnamed container; the rule 'name every container' is kept (disposition: condensed).

### U52: **BEFORE JUDGING A LOCK STALE, READ THE

- `[ -d "$LOCK" ]`
- Why: gloss that the directory test only proves somebody holds the lock; 'read the owner file now' is kept (disposition: condensed).

### U62: **Ticket age DOES decide the order, provided

- `ORDER-from-master.txt`
- Why: U62 is moved whole: ticket-age discussion (disposition: moved).

### U63: **Anchor the readiness test, and never write

- `grep -qi "READY: NOT YET"`
- `READY: NOT YET`
- `I removed the READY: NOT YET string from my prose`
- Why: the unanchored (wrong) form and its two controls; the anchored command is kept, and the sentinel is not written in prose here either (disposition: condensed).

### U64: **Killing a runner does not kill its

- `docker run`
- `kill -9`
- Why: why the container outlives its runner; the consequence (stop containers by name, remove your own lock) is kept (disposition: condensed).

### U65: **`(unhealthy)` on a suite container is a

- `http://127.0.0.1:8000/health`
- `python -m pytest`
- `for i in $(docker images --format '{{.Repository}}:{{.Tag}}' | grep '^docking-pro'); do docker inspect --format "$i {{json .Config.Healthcheck}}" "$i"; done`
- Why: probe detail ('it hits `:8000/health`' is kept in prose) and the loop over every image, shortened to the single-image form of the same `docker inspect` command (disposition: condensed).

### U69: **Mount the tree at `/app`:** `-v <tree>:/app

- `tests/conftest.py`
- Why: the consequence sentence of the /app mount rule; the mount command is kept (disposition: condensed).

### U70: Under pytest, `docking_pro` resolves to the copied

- `/app/src`
- Why: U70 is moved whole: explanation of conftest shadowing (disposition: moved).

### U72: **A HOST LEG CANNOT SEE THE API

- `src/docking_pro/api/job_store.py:5`
- `api/server.py`
- Why: a line-number citation; the file `src/docking_pro/api/job_store.py` is kept (disposition: condensed).

### U73: **Place a host failure before calling it

- `85cd075`
- `ERROR`
- `1 failed`
- `1 failed, 600 passed`
- Why: the sha of the audit baseline and an example summary line; the rule is kept (disposition: condensed).

### U79: **NOTHING MERGES UNTIL `bash scripts/merge-check.sh --session <id>`

- `npm ci && npm run build`
- `tests/test_merge_check.py`
- Why: what `--only web` runs, and the test of the gate; the gate rule is kept (disposition: condensed).

### U84: **`gh pr list` cannot see a branch

- `fix/plip-typed-contact-figures`
- `80ce35d`
- `fix/pc-science-handoff-sync`
- `431168c`
- Why: the two known closed branches: the two checks (`git merge-base`, `gh pr list --head <branch> --state all`) reproduce the finding for any branch (disposition: condensed).

### U89: **`merge-base == origin/main` CANNOT TELL A MERGE

- `git merge-base --is-ancestor origin/main <branch>`
- Why: the command that passes for both a merge and a rebase (the thing NOT to rely on); the discriminating `git rev-list --merges` command is kept (disposition: condensed).

### U95: `mergedBy` always reports `arene19`; read the time

- `mergedBy`
- `arene19`
- Why: U95 is moved whole: a fact about a GitHub field (disposition: moved).

### U98: **CI IS OFF UNTIL 2027-01-01. Do not

- `desktop-cargo-check`
- `web-build`
- `gpu-image-smoke`
- Why: example jobs that showed red on a one-file branch; the rule (jobs the diff cannot reach are red too) is kept (disposition: condensed).

### U99: When it returns: a billing-blocked job dies

- `undici`
- Why: the post-block failure example (Node 22.19 against a pinned 20) (disposition: condensed).

### U104: **A PR number is not a commit,

- `681c91a`
- Why: sha of the example merge commit that is not an ancestor (disposition: condensed).

### U111: **That check catches a drop; it does

- `claude-opus-5-6`
- Why: model id of the example session (disposition: condensed).

### U114: **The single cause behind nearly every wrong

- `HEAD`
- Why: an example stand-in ('a script at HEAD resembles the script that ran three weeks ago') (disposition: condensed).

### U117: **Read AND RUN from `origin/main`.** The harness

- `CLAUDE.md`
- Why: 'the harness loads CLAUDE.md from whatever tree a chat sits in' is the explanation; the rule 'read and run from origin/main' is kept (disposition: condensed).

### U118: **To claim anything about a past run,

- `--fresh`
- Why: the example for 'read the code at that commit' (disposition: condensed).

### U120: Built from **guessed key, field or file

- `grep -cE 'REPO_ROOT|SCRIPT_DIR|BASH_SOURCE'`
- `grep -cE 'dirname'`
- `REPO_ROOT`
- Why: the example and its control; the rule (run a control that can find something) is kept (disposition: condensed).

### U121: **`ls` the directory before concluding a named

- `cat`
- Why: the 'cat of a guessed path is silent' gloss; `ls` before calling a file absent is kept (disposition: condensed).

### U122: A **fixed-string grep over wrapped Markdown** cannot

- `\r`
- Why: a fragment: the full command `tr -d '\r' | tr '\n' ' '` is kept (disposition: condensed).

### U123: **A PROBE WITH A LENGTH BOUND OR

- `A PROBE WITH A LENGTH BOUND OR A REQUIRED TERMINATOR NEEDS A CONTROL THAT IS LONG AND UNTERMINATED`
- Why: lead-in reworded into the probe bullet: 'a length bound or required terminator needs a control that is long and unterminated' (disposition: condensed).

### U124: trailing bound: `grep -o '169[^.]\{0,120\}\.'` reads **0**

- `grep -o '169[^.]\{0,120\}\.'`
- `0d5d03b`
- `grep -c '169 candidates of 577 blobs'`
- `\{0,143\}`
- `\{0,144\}`
- Why: U124 to U127 are moved whole: worked examples of bounded probes and their controls (disposition: moved).

### U125: leading bound: `grep -o '.\{40\}docking-pro-pipeline'` over `CLAUDE.md`

- `grep -o '.\{40\}docking-pro-pipeline'`
- `bea5608`
- Why: U124 to U127 are moved whole: worked examples of bounded probes and their controls (disposition: moved).

### U126: terminator alone: over `A sentence that never

- `A sentence that never terminates with a full stop`
- `[^.]*never[^.]*\.`
- `never[^.]*`
- Why: U124 to U127 are moved whole: worked examples of bounded probes and their controls (disposition: moved).

### U127: Prefer `grep -o 'phrase[^.]*'` or a plain

- `grep -o 'phrase[^.]*'`
- Why: U124 to U127 are moved whole: worked examples of bounded probes and their controls (disposition: moved).

### U128: **"Absent" is a fact about the run,

- `ImportError`
- Why: U128 is moved whole (disposition: moved).

### U129: **`Path("")` resolves to `.`**, so an existence

- `Path("")`
- `.`
- Why: U129 is moved whole (disposition: moved).

### U130: A probe built from **tools the image

- `procps`
- Why: U130 is moved whole (disposition: moved).

### U131: **A MUTATION test is only as good

- `dict(reversed(list(d.items())))`
- Why: the example of a no-op mutation; the rule is kept (disposition: condensed).

### U133: **A syntax check cannot tell a valid

- `py_compile.compile`
- Why: a named tool in the explanation; the size-floor command is kept (disposition: condensed).

### U134: **`open(path, "w")` TRUNCATES before it validates its

- `newline=`
- `ValueError`
- Why: the example of an illegal argument; the rule and the fix (temp file, os.replace) are kept (disposition: condensed).

### U137: **Sound, and narrower than the sentence it

- `-- src tests`
- Why: an example pathspec; 'a pathspec is part of the instrument' is kept in the empty-.py bullet (disposition: condensed).

### U138: **A control drawn from the only inputs

- `"$@"`
- `--screening`
- `--host`
- `python -m <module>`
- `src/`
- `scripts/*.py`
- Why: U138 is moved whole: the wrapper-control case (disposition: moved).

### U139: **A sample with no signal in it.**

- `for f in $(git diff --name-only A B); do git cat-file -e "A:$f" 2>/dev/null && [ "$(git rev-parse A:$f)" = "$(git rev-parse B:$f)" ] && echo "DUD $f"; done`
- `5a88384`
- `--name-only`
- `/dev/null`
- Why: the DUD loop, the stale-control sha and the principle 'a mode-only change is blob-identical, so it is no control' (cut on review to pay for four restored rules; the whole unit is verbatim in U139 below) (disposition: moved).

### U140: **ANY LINE-ENDING CLAIM IS A CLAIM ABOUT

- `006db99c`
- Why: the hash of the example file (disposition: condensed).

### U141: **A MISSING REF OR PATH FAILS TOWARDS

- `$(... 2>/dev/null)`
- `|| echo "not merged in"`
- Why: failure-mode illustrations; the commands `git cat-file -e` and `git rev-parse --verify` are kept (disposition: condensed).

### U142: **CAPTURE `rc=$?` ON ITS OWN LINE, BEFORE

- `( false; echo "[$(date)] exit: $?" )`
- `( false; rc=$?; echo "$rc" )`
- `( false; echo "exit: $?" )`
- `RC=$?`
- `echo "... $(date) ... rc=$RC"`
- Why: the three controls and the ordering note; the rule and `${PIPESTATUS[0]}` are kept (disposition: condensed).

### U144: **Read a function's first five lines before

- `init_team_db()`
- `list_users`
- Why: U144 is moved whole (disposition: moved).

### U145: **Read the declaring class's docstring, not the

- `prep_policy.py`
- Why: U145 is moved whole (disposition: moved).

### U146: **A CALL-SITE LIST BELONGS TO THE SYMBOL

- `is_production_deploy()`
- `enforce_production_deploy()`
- `admin_routes.py`
- Why: the worked example (8 files, 3 call sites); the rule and the git grep command are kept (disposition: condensed).

### U147: **A PEER'S IN-FLIGHT STATE, OR A COMMIT

- `bold-greider`
- `MAX_SCREENING_WORKERS`
- Why: the worked example of a commit message describing a symbol that does not exist (disposition: condensed).

### U151: **A TRANSCRIPT GREP IS NOT A SECOND

- `"name":"<tool>","input":{...}`
- Why: kept in the shorter form `"name":"<tool>","input":` (the trailing placeholder was dropped) (disposition: condensed).

### U153: **A CORRECTION THAT REACHES THE MESSAGE AND

- `for f in $(git grep -liE 'vendor|silence|relative' origin/main -- '*.md' '*.txt' '*.py' | sed 's|^origin/main:||' | sort -u); do git show "origin/main:$f" | tr -d '\r' | tr '\n' ' ' | sed 's/> / /g' | tr -s ' ' | grep -oE '<phrase1>|<phrase2>' | sort | uniq -c | sed "s|^|$f |"; done`
- `^origin/main`
- `origin/main:$f`
- Why: the full sweep loop: the pre-filter `git grep -liE 'word1|word2' ...`, the flatten pipeline and `grep -o '<phrase>'` are kept (disposition: condensed).

### U154: Pick the filter words from the claim's

- `sed`
- `tr`
- Why: fragments of commands kept in full elsewhere (disposition: moved).

### U157: **Count occurrences, not files**, or one match

- `git show <ref>:<path> | tr '\n' ' ' | tr -s ' ' | grep -o '<phrase>' | wc -l`
- Why: the exact occurrence-count pipeline: the new text says 'counting occurrences not files' and keeps `grep -o '<phrase>'`; the `wc -l` form is verbatim in U157 below (flagged for the overseer) (disposition: condensed).

### U158: With no distinctive word to filter on,

- `.md`
- `for f in $(git ls-tree -r --name-only origin/main | grep -E '\.md$'); do git show "origin/main:$f" | tr '\n' ' ' | sed 's/> / /g' | tr -s ' ' | grep -q '<phrase>' && echo "MATCH: $f"; done`
- Why: U158 is moved whole: the sweep-every-.md loop (disposition: moved).

### U172: **PR verification tooling is in the USER-level

- `launch.json`
- `settings*.json`
- `work/`
- Why: what the repo's .claude holds and the work/ baselines reference; the folder path and 'never the repo's .claude' are kept (disposition: condensed).

