# Shortening `CLAUDE.md`: what was cut, and why

Written as a plan in #250 and #251. This version lands with the shortened `CLAUDE.md`, so
"the draft" below means the file as it now is, and "now" means the file as it was.

## Result

Every figure was measured against `main` at **`344cc9f`**. `CLAUDE.md` there is the same file as
at `544960e` (blob `a8018612`), so line ranges quoted at `544960e` still hold.

| | Now | After the cuts | After the one addition |
|---|---|---|---|
| Lines | 1,184 | 579 | **585 (−51 %)** |
| Bytes | 98,544 | 43,904 | **44,330 (−55 %)** |
| Lines with no backtick | 755 (64 %) | 352 (61 %) | 353 (60 %) |
| Lines carrying a runnable command | 108 (9.1 %) | 82 (14.2 %) | 84 (14.4 %) |
| Bytes inside runnable commands | 3,782 (3.8 %) | 3,220 (7.3 %) | 3,302 (7.4 %) |
| Rules with at least one runnable command | 44 of 151 (29 %) | 46 of 146 (32 %) | 47 of 147 (32 %) |

The cuts take out 54,640 bytes. The addition puts back 426, for a net change of −54,214.

**These are measured on a complete draft, not extrapolated from samples.** The draft and the
scripts that produced every figure are in the shared notes folder, under
`claude-md-shortening/`; the draft is `CLAUDE-MD-DRAFT.md`, sha256 beginning `1a53d246`, and it
includes the addition. It is outside the repo because the task asked for a plan, not a second
rulebook.

- 76 of 151 rules (15,654 bytes) are byte-identical in the draft. The other 75 hold 82,593
  bytes, and every byte of the saving comes from them.
- 87 of the 103 distinct runnable commands survive verbatim. The 16 that do not are listed
  below with a reason each. None is an instruction to run something that has no replacement.
- **The honest limit:** even after this, about two thirds of the rules carry no command. Some
  should become checks (*Rules that should become checks*, below); the rest are constraints or
  judgement. This halves the file; it does not turn it into a checklist. Claude Code's own
  documentation suggests under 200 lines per `CLAUDE.md`, and no trim that keeps every
  command verbatim gets there.

"Runnable" here means a code span that begins with a command name and has an argument. The
brief counted 66 lines by a different rule, so compare these columns with each other, not
with that figure.

## Two corrections to the brief

- **The file grew far more on 2026-12-29 than +271 / −20.** That is the change since
  `61b04cd`, committed at 11:29 that morning. Over the whole local day it is **+881 / −12**:
  `git diff --numstat 90f7c05 544960e -- CLAUDE.md`. Roughly three quarters of the file is
  one day old.
- The other figures hold: 1,184 lines, 98,544 bytes, 755 lines without a backtick.

## Where the history goes

Cutting a retraction can revive the false version, so the history has to stay findable
without being loaded into every chat. **Appendix A of this file is that place**: the
34 retracted or superseded claims I found, quoted word for word, with what replaces each. The
draft's opening paragraph points here.

Three alternatives, and why not:

- **HTML comments beside each rule.** Claude Code's documentation says they are stripped
  before loading, so they would cost no context (not tested here). But this project tells
  every chat to read rules with `git show origin/main:<path>`, which shows comments in full.
- **`.claude/rules/` files with `paths:`.** They load only when a matching file is read. Taking
  the lock or merging a PR reads no such file, so the rule would be silently missing exactly
  when needed.
- **`@path` imports.** They load in full alongside the file and save nothing.

## By section

| Section | Now: lines / bytes | Proposed: lines / bytes | Bytes |
|---|---|---|---|
| Opening | 13 / 751 | 13 / 815 | +64 (pointer to Appendix A) |
| Who decides | 48 / 3,667 | 43 / 3,203 | −13 % |
| Two masters, two lines | 63 / 4,869 | 0 / 0 | −100 % |
| Git | 164 / 14,151 | 65 / 4,986 (71 / 5,412 with the addition) | −65 % (−62 %) |
| Sharing the machine | 158 / 13,334 | 87 / 6,629 | −50 % |
| Running the suite | 49 / 3,824 | 33 / 2,313 | −40 % |
| Merging | 88 / 7,198 | 59 / 4,488 | −38 % |
| CI | 30 / 2,199 | 24 / 1,642 | −25 % |
| Models | 102 / 7,972 | 34 / 2,434 | −69 % |
| Guards | 445 / 38,800 | 197 / 15,615 | −60 % |
| How to report | 24 / 1,779 | 24 / 1,779 | none |

## Treatment, rule by rule

Every rule not named here is **keep verbatim**. Sizes are current bytes at `544960e`.

**Who decides**

| Rule | Bytes | Treatment |
|---|---|---|
| "There is ONE master chat" | 1,044 | Compress. Drop the chain of six handovers; keep the three retired ids, because `AGENDA-2026-12-29.md` names those masters as owners and routes. Name the *WHO MERGES* exception. |
| "check whether the work is already staffed" | 703 | Compress. Absorbs "one chat owns each task" from the closed section. |
| *Two masters, two lines*, whole section | 4,869 | **Delete now**, in the same commit as the Models rewrite, since Models is the only thing that cites it. Its three live points already have homes: staffing (above), base movement (Merging), explicit `model` (Models). |

**Git**

| Rule | Bytes | Treatment |
|---|---|---|
| Untracked file lives only in the main checkout; the main checkout is a provisioned install; the paid-tier mint; paid-tier packs are not built here (and its four sub-points) | 11,834 | Merge eight into three rules plus four sub-points. Worked example 1. |
| "Keep `docs/local-backup-2026-12-25/` out" | 1,365 | Compress to the rule as enforced: the hook refuses to stage that file, and the tracked copy stays where it is. |
| "`.claude/hooks/git_guard.py` is a PreToolUse hook" | 227 | Update for #252: both shells, and a suite that tests dispatch. |

**Sharing the machine**

| Rule | Bytes | Treatment |
|---|---|---|
| "Write the owner file with the helper" | 4,260 | Compress. Worked example 2. |
| "RE-READ THE OWNER FILE" and "Before judging a lock stale" | 1,529 | Merge. |
| "THE TICKET GATE RUNS BEFORE THE LOCK TEST" | 720 | Compress. |
| "Ticket age DOES decide the order" | 1,430 | Compress. **Must keep** the clause that standing off does not lose the window, or the retracted version comes back. |
| "Anchor the readiness test" | 983 | Compress. Both patterns and both controls stay. |
| "Killing a runner", "`(unhealthy)`" | 1,853 | Compress. |

**Running the suite**

| Rule | Bytes | Treatment |
|---|---|---|
| "Mount the tree at `/app`" | 177 | Correct, not shorten: it says the suite "silently" misbehaves, but `tests/conftest.py` now refuses to start. Adds the mount flags. |
| "Baselines differ by location" and "A HOST LEG CANNOT SEE THE API LAYER" | 2,694 | Split into three short rules. The first still says "~150" where the second establishes 154. |

**Merging**

| Rule | Bytes | Treatment |
|---|---|---|
| "WHO MERGES" | 1,196 | Compress. |
| "`gh pr list` cannot see a branch with no PR" | 1,681 | Compress. Both discriminators and both named branches stay. |
| "A baseline leg resolves its base at run time" | 665 | Compress. |
| "`merge-base == origin/main` CANNOT TELL" | 1,115 | Compress. |

**CI**

| Rule | Bytes | Treatment |
|---|---|---|
| "CI IS OFF UNTIL 2027-01-01" | 708 | **Keep now.** Scheduled deletion, below. |
| "Most of this repo merged unchecked" | 1,071 | Compress. Drops the total of 187 merged PRs, which is stale: `gh pr list --state merged` now returns 246. |

**Models**

| Rule | Bytes | Treatment |
|---|---|---|
| Everything from "Everything else runs on the newest model" to the end | 7,368 | Compress to five rules. Worked example 3. |

**Guards**

| Rule | Bytes | Treatment |
|---|---|---|
| Guessed names; wrapped Markdown; "FLATTENING IS NOT ENOUGH" | 1,452 | Merge the last two. The licence-script probe moves in from Git as the example of the first. |
| "A PROBE WITH A LENGTH BOUND" | 3,707 | Compress. Worked example 4. |
| "Assert the EXACT SET", "A syntax check", "`open(path, "w")`" | 2,224 | Compress. |
| Units; "SOUND AND NARROWER"; "A CONTROL DRAWN FROM"; "A FOURTH WAY" | 6,616 | Merge into one rule with four parts. Worked example 5. |
| "`git hash-object`" and "COUNT CR BYTES" | 2,268 | Merge. The "number appearing twice" point joins the corroboration rule. |
| "`git rev-parse <ref>:<path>`" and "`git rev-parse --verify`" | 2,079 | Merge: both are a missing thing failing towards an answer. |
| "A pipe replaces the exit status" and "A COMMAND SUBSTITUTION" | 1,726 | Merge. All three controls stay. |
| "A CALL-SITE LIST" | 1,515 | Compress. |
| Peer's in-flight state and "A COMMIT MESSAGE" | 1,333 | Merge. |
| Agreement; retraction; fabricated mechanism; transcript grep | 2,746 | Compress. |
| "A CORRECTION THAT REACHES THE MESSAGE" | 8,502 | Compress. Worked example 6. |
| "MANGLED OUTPUT", "A tool that encodes a rule" | 1,070 | Compress. |

## Worked before and after

To see any "before": `git show 544960e:CLAUDE.md | sed -n 'A,Bp'` with the range given. The
"after" is the real replacement text.

### 1. The licence and paid-tier cluster: 11,834 → 3,534 bytes

Before: lines 128–259, from "AN UNTRACKED, GITIGNORED FILE". Four layers, the last of which
says the other three "describe a constraint with no task behind it".

After:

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
> - **THIS MACHINE HAS BOTH AN INSTALLED LICENCE AND A SIGNING HALF. Do not write that it
>   lacks either.** Both are untracked in
>   `C:/Users/Admin/AppData/Local/DockingProBuild/repo/`: `vendor.env` (330 bytes;
>   `.gitignore` 13, 14, 57) sets `DOCKING_PRO_LICENSE_PRIVATE_KEY` (44 characters) and
>   `DOCKING_PRO_UPDATE_PRIVATE_KEY`; `.env` (`.gitignore` 7, 8, 55) sets
>   `DOCKING_PRO_TIER=enterprise` and a 148-character `DOCKING_PRO_LICENSE_KEY`. **Verified by
>   variable name and value length only. Nobody has shown that either is not a placeholder, or
>   mints or verifies anything: do not upgrade this.**
> - **PAID-TIER PACKS ARE NOT BUILT OR VERIFIED ON THIS MACHINE. STOP RE-DERIVING IT.** Owner
>   decision 2026-12-27, reaffirmed 2026-12-29 and extended to paid-tier pack verification:
>   the Windows box is not the release box. (That decision went uncommitted for a time and
>   four chats re-derived the question: **an owner decision that is not in the tracked tree is
>   not one the next chat can read.**)
>   - *"No pack has been assembled here with a vendor-signed paid-tier key"* is **expected and
>     correct**, not a defect, not a gap in coverage, and not something to file; the same goes
>     for a run against a key a real customer holds. The two-tier render is a different thing
>     and is covered: #237 arms an in-process Ed25519 issuer in `conftest` and takes the tier
>     away with `DOCKING_PRO_FORCE_DOWNGRADE=1`, no key needed.
>   - **Do not patch the key lookup: won't-fix here.** `scripts/update-customer.sh:216`,
>     `scripts/release.sh:147` and `scripts/generate-customer-license.sh:64` each run
>     `cd "$(dirname "$0")/.."` and then `source vendor.env` only if `[[ -f vendor.env ]]`, so
>     the name resolves against **the script's own tree root**. A worktree's copy skips it in
>     silence and fails later with *"set `DOCKING_PRO_LICENSE_PRIVATE_KEY` in vendor.env to
>     sign <tier> keys"*. The cause is **which copy of the script ran**, not a missing key,
>     not an owner block and not an unanchored path; adding
>     `SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"` is a no-op.
>   - **Do not ask the owner for the signing key, the private half, or an exception to work in
>     the main checkout**, and do not copy a private signing key into a worktree:
>     `scripts/check_release_secrets.py` exists to keep that value out of packs.
>   - **An Academic pack builds from a worktree today, with nothing from the owner**, and
>     Academic is what the professor beta ships: `if [[ "${tier}" == "academic" ]]` writes
>     `.env` with no `DOCKING_PRO_LICENSE_KEY`, and `--maintenance-end` is required only under
>     `[[ "${ALL_TIERS}" -eq 1 || "${CUSTOMER_TIER}" != "academic" ]]`.

Gone: who ran which probe and who corrected whom; the two-tree reproduction; the closed
`VENDOR_ENV` design question. Kept because cutting it revives something: "this machine HAS
both", "which copy of the script ran", and "is a no-op".

### 2. The lock helper: 4,260 → 1,451 bytes

Before: lines 300–347. The pid translation code and the account of each defect are already
in the comments of `scripts/write-lock-owner.sh`, which is tracked.

After:

> - **Write the owner file with the helper, never by hand.** `LOCK_DIR` is required and has no
>   default:
>   `LOCK_DIR=C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock bash C:/Users/Admin/AppData/Local/DockingProBuild/write-lock-owner.sh "<job>" "<local_… id>" <minutes> "<container-prefix->"`
>   - From a subshell pass `$$`, your own **MSYS** pid, as arg 5, and let the helper translate
>     it. Never pass an already-resolved Windows pid: it is recovered with a note on stderr,
>     unless it happens to equal a live MSYS pid, when the file is written confidently wrong
>     and nothing reports it.
>   - **To try it, use `DRY_RUN=1`**: it prints what it would write and touches nothing.
>   - Exits are deliberate, not a broken helper: 0 on success; **2** if `LOCK_DIR` is unset;
>     **3** if an `owner` file is already there (replacing one, your own included, needs
>     `FORCE=1`; read it first, because the text you destroy may be a live holder's only
>     identification); **4** if arg 5 translates to no live process in either namespace. **On
>     a 4 you still hold the lock**: fix the call and re-run, or release it; do not proceed
>     with no owner file.
>   - `scripts/write-lock-owner.sh` is the tracked copy, and callers invoke the live one
>     above. Two copies drift, so check (verified able to pass and to fail):
>     `diff <(git show origin/main:scripts/write-lock-owner.sh) C:/Users/Admin/AppData/Local/DockingProBuild/write-lock-owner.sh`

### 3. The `model` parameter: 7,368 → 1,835 bytes

Before: lines 624–714. Four retractions deep, and it now contradicts itself (see *Errors
found*, 4).

After:

> - **Everything else runs on the newest model, and you must pass `model` EXPLICITLY, because
>   a session inherits its parent's.** The rule above is a narrow exemption for `pipeline/`
>   and `viz/`, **not a default**, and it cuts both ways: a `pipeline/` chat started from a
>   newer-model parent inherits exactly the model the classifier stops. Decide by the DIFF,
>   not the subject: a chat reviewing pipeline behaviour but editing only `tests/` is not
>   exempt, and a one-line edit to `viz/` is. `effort` is NOT inherited, so pass it too.
> - **`start_session`'s `model` is UNRELIABLE for a raise, so check it every time:
>   `get_session <id>` right after the start, and compare `model` to what you passed.** On a
>   mismatch use `set_session_model`, which applies from the target's NEXT turn. Confirm with
>   `get_session`, NOT `list_sessions`: a list entry carries no model field at all, so that
>   check cannot fail.
> - **THAT CHECK CATCHES A DROP; IT DOES NOT PROVE WHICH MODEL IS IN FORCE.** `get_session`
>   has given two answers for one session whose every model call was to `claude-opus-5-6`
>   (`claude-opus-5-6` at 23:39Z, `claude-opus-5` at 00:25Z and 00:44Z), and `claude-opus-5`
>   for one the owner had switched to 5.6 by hand. Report "read X at time T", never "the
>   session is on X".
> - **No mechanism is established, and none may be written here without evidence.** Already
>   committed and retracted: that the parameter cannot raise a session above its parent, and
>   that a raise was seen to be honoured. "It never works" is not established either.
> - **`set_session_model` on your OWN session may be refused** (*"Refusing to change this
>   session's own model or effort; ask the user to pick it in the model menu."*). The source
>   of the refusal is not established. When it fires, the owner's model menu is the only path:
>   say so.

### 4. Length-bounded probes: 3,707 → 1,028 bytes

Before: lines 754–792. I re-ran all of these today and every reading matches.

After:

> - **A PROBE WITH A LENGTH BOUND OR A REQUIRED TERMINATOR NEEDS A CONTROL THAT IS LONG AND
>   UNTERMINATED**, because a string that is ABSENT and one the window CANNOT REACH both
>   return 0. Three triggers, over flattened text:
>   - trailing bound: `grep -o '169[^.]\{0,120\}\.'` reads **0** over `CLAUDE.md` at
>     `0d5d03b`, where `grep -c '169 candidates of 577 blobs'` reads **1**; the bound flips
>     it, 0 at `\{0,143\}` and **1** at `\{0,144\}`.
>   - leading bound: `grep -o '.\{40\}docking-pro-pipeline'` over `CLAUDE.md` at `bea5608`
>     reads **0** where the bare phrase reads **1**.
>   - terminator alone: over `A sentence that never terminates with a full stop`,
>     `[^.]*never[^.]*\.` reads **0** and `never[^.]*` reads **1**.
>   - Prefer `grep -o 'phrase[^.]*'` or a plain fixed string; if you must bound the window,
>     bound it generously and control it with something that overruns. **Pin a documented
>     example to a ref**: committed into the file it searches, it changes its own answer.

### 5. Four guards about controls become one: 6,616 → 1,971 bytes

Before: lines 832–836 and 863–934.

After:

> - **FOUR WAYS A CHECK WITH A PASSING CONTROL IS STILL WRONG. Say which you have ruled out.**
>   - **Wrong quantity.** A control catches a broken instrument; only naming the UNITS catches
>     a working one aimed at the wrong thing. A bash `$$` is an MSYS pid, not a Windows pid:
>     two chats read opposite answers off one lock file, and the one who was right was right
>     by luck.
>   - **Sound, and narrower than the sentence it supports.** **A pathspec is part of the
>     instrument, and `-- src tests` is the nastiest form because it reads as diligence**: it
>     covered 540 of 577 `.py` blobs (2026-12-28; 556 of 597 at `0d5d03b`, so never reuse it
>     as a denominator) and excluded the only 0-byte one. Say out loud what the sentence
>     claims and what the command covered; if the command names a path, a tag or an image, the
>     sentence may not omit it.
>   - **A control drawn from the only inputs the instrument can see.** Four documented
>     commands were filed as naming flags their script does not accept; all four work, because
>     the scripts are pass-through wrappers and `"$@"` forwards what they do not consume,
>     while both controls (`--screening`, `--host`) were the only two flags that wrapper
>     consumes itself. Pick the control from an input of the kind the claim is about. For a
>     wrapper, search it plus what it invokes: `python -m <module>` against `src/`, and any
>     `scripts/*.py` it names.
>   - **A sample with no signal in it.** A mode-only change is blob-identical, so a content
>     comparison on it can never report a move: 28 of #225's 30 paths. Name-based disjointness
>     is the safe side and misses nothing; the hazard is using such a file as a CONTROL. Check
>     first:
>     `for f in $(git diff --name-only A B); do git cat-file -e "A:$f" 2>/dev/null && [ "$(git rev-parse A:$f)" = "$(git rev-parse B:$f)" ] && echo "DUD $f"; done`.
>     A control goes stale: `scripts/release.sh` was a dud at `5a88384` and is live after
>     #227.

### 6. The correction sweep: 8,502 → 2,444 bytes

Before: lines 1051–1143, the longest rule in the file.

After:

> - **A CORRECTION THAT REACHES THE MESSAGE AND NOT THE MERGED COPY HAS NOT LANDED**, and the
>   merged copy is the one the next chat reads. When any claim is corrected, yours or a
>   peer's, sweep the tracked tree for it before calling it closed. **A bare `git grep` cannot
>   do that sweep:** it misses every wrapped phrase, and its empty result is the pass
>   condition. Pre-filter on single words, which a wrap cannot split
>   (`git grep -liE 'word1|word2'`), then flatten and count only the candidates:
>   `for f in $(git grep -liE 'vendor|silence|relative' origin/main -- '*.md' '*.txt' '*.py' | sed 's|^origin/main:||' | sort -u); do git show "origin/main:$f" | tr -d '\r' | tr '\n' ' ' | sed 's/> / /g' | tr -s ' ' | grep -oE '<phrase1>|<phrase2>' | sort | uniq -c | sed "s|^|$f |"; done`
>   - Pick the filter words from the claim's own vocabulary, and **run the control inside the
>     same loop**: a phrase known present must come back. The `sed` strips blockquote markers;
>     `tr` alone still misses a phrase wrapped inside a quote.
>   - **Do not narrow it to the file you are fixing.** A sweep scoped to that file cannot find
>     the copy you forgot, which is what it is for.
>   - **The pass condition is NOT zero hits: ACCOUNT FOR EACH HIT.** A retraction block
>     legitimately quotes the wording it retracts, and a conformance test quotes the name it
>     forbids on purpose; a live claim is the failure. **Do not exclude `docs/reviews/` to
>     make the count clean, and do not mutilate a historical review record to suit a grep.**
>   - **Count occurrences, not files**, or one match in a file you have already edited reads
>     as the one you fixed:
>     `git show <ref>:<path> | tr '\n' ' ' | tr -s ' ' | grep -o '<phrase>' | wc -l`, then
>     read each one and say what it is.
>   - With no distinctive word to filter on, sweep every `.md` (about 42 s on an idle machine;
>     it reports files, not occurrences):
>     `for f in $(git ls-tree -r --name-only origin/main | grep -E '\.md$'); do git show "origin/main:$f" | tr '\n' ' ' | sed 's/> / /g' | tr -s ' ' | grep -q '<phrase>' && echo "MATCH: $f"; done`
>   - A control written as a SEPARATE `grep -q` loop exits 1 when its last file does not
>     match: read the output, not the status.
>   - **Then diff your own description of the fix against the committed text.** The
>     file-and-message pair is what has a discrepancy in it; that pairing, not a better
>     reader, is what has caught these.

## Do not touch

| What | Why |
|---|---|
| The opening standard ("a guard that is not a command…") | It is the test every future line is judged by. |
| Parked items: `s3:PutObject` and the support mailbox/domain | Owner's word. Without it a chat raises them again. |
| "Never `git stash`", "Merge commits only", "Never force-push" | Three short lines. The hook is a backstop, not the rule. |
| Lock path, "take the lock first, then `docker ps`", "one process", the EXIT trap, "`TaskStop` does not run the trap" | Protocol steps. Order is the content. |
| All queue rules except the three compressed above | Each is one or two lines, and each marks a separate way a waiter fails. |
| The Git Bash path-conversion rule | A mangled path fails far from its cause, and nothing in the output says why. |
| The CI block | Live until a run goes green. |
| "Opus 5 for `pipeline/` and `viz/`" and "always extra high" | Owner rules. |
| Both controls on every probe | The control is the half that shows the probe could have failed. |
| The Clopper-Pearson rule | Customer-facing, and it contains the numbers it checks. |
| "nobody has shown either mints or verifies anything" | Reads like padding. It is the only thing stopping an upgrade of an untested claim. |

## Duplicates found

| Rule | Where it appears now |
|---|---|
| Wrapped Markdown defeats a fixed-string grep | Two probe rules and the correction sweep |
| "The pathspec is part of the instrument" | Five places |
| A pid has two namespaces | Lock helper, stale-lock rule, units rule |
| Is the work staffed by a live chat? | *Who decides* and the closed section |
| A session inherits its parent's model | Closed section and twice in Models |
| Agreement is not corroboration | Its own rule and inside "COUNT CR BYTES" |
| A fabricated mechanism | Its own rule, plus four retellings |
| The repository was re-rooted | Merging and CI |
| `gh pr list --head <branch> --state all` | Twice, three rules apart. Kept: the two uses differ. |
| Do not re-ask for a say-so already given | *Who decides*, Git, *How to report*. Kept: one line each. |

## Errors found while testing the commands

These are matters of content, not length, so they are yours to decide. Items 1 and 2 need
fixing outside `CLAUDE.md`. Where the draft had to pick wording, the item says what it did.

1. **The git guard does not run for the PowerShell tool.** `.claude/settings.json` matches
   `Bash` only, and the hook returns early for any other tool. Fed `git stash` and
   `git push --force` as `Bash` it exits 2; as `PowerShell`, 0. The file says it blocks these
   "mechanically". So no Git rule was cut on the strength of the hook. **Fixed in #252**, which
   also found that the hook's own tests never exercised the tool check.
2. **A retracted claim is still enforced.** The hook refuses `git add` or `git commit` of
   `docs/UPGRADE_IMAGE_PIN_PROMPT.md`, "which must stay untracked", and a comment in
   `tests/test_documented_flags_exist.py` says it is "Untracked on purpose". It is tracked.
   Three old handover files say it too; those are historical and should stay. **Left as it is:**
   the owner has not authorised loosening the hook, so the new text states the rule as enforced
   and notes that the file is tracked.
3. **`git show origin/main:<path>` fails from Git Bash when the path starts with a dot.**
   `origin/main:.gitignore` is rewritten to `origin\main;.gitignore`. `git show` fails loudly,
   but `git cat-file -e origin/main:.gitignore` just returns 128, which our own rule reads as
   "absent". A commit id instead of `origin/main` works, and so does `MSYS_NO_PATHCONV=1`.
4. **The Models section contradicts itself.** It says `set_session_model` "does work", after
   recording three such calls followed by the old model. It also says "the argument sometimes
   takes effect" after "there is now NO surviving case". The draft drops the second and keeps
   `set_session_model` as the remedy without claiming it works.
5. **`--verify` does help on a missing path.** The file says it "does not save you here". It
   exits 128 and prints nothing to stdout, so the false hash never appears. The draft drops
   the sentence.
6. **The helper has five exits, not four.** It also exits 1, when the lock directory does not
   exist or an argument is missing. The draft drops the word "four" and does not add the fifth.
7. **The sweep "must carry no pathspec", and the command given has one** (`*.md`, `*.txt`,
   `*.py`), so it cannot see `.sh`, `.ps1`, `.yml` or `web/`. The 169-of-810 figure beside it
   included `.sh`. The draft keeps the command and says only "do not narrow it to the file you
   are fixing".
8. **"Every merge" is the master's, and a worker may merge a lone PR.** Two sections, both in
   force. The draft names the exception where the claim is made.
9. **CI coverage reads two ways.** "Exactly one" PR merged with Actions working, and
   "#100–~#111 fell in the clear window". I did not settle this, because reading CI history is
   off limits. The draft keeps both.
   **SETTLED 2026-12-29, and declining to settle it was right: the committed figure was
   false.** Eight PRs merged with a fully green run on their exact merged head (#5, #10, #104,
   #106, #107, #108, #109, #110) and #4 is not one of them. The clear-window half holds.
   `CLAUDE.md` carries the correction.

10. **One rule has already become a check, and its prose did not notice.** "Mount the tree at
    `/app`" says a wrong mount "silently" runs as a customer deployment. `tests/conftest.py`
    has a session-start guard that refuses and names the fix. The draft says so.

## Proposed addition: one rule the file still needs

Cost: **426 bytes, 6 lines**. It goes under "THIS MACHINE HAS BOTH", because it is the same
`.env` doing the damage.

> - **`docker compose` there acts on the live `docking-pro-api` container**: same project
>   (`repo`) and same service, resolved as `enterprise` on `docking-pro:1.0.4-dev`. Before
>   any `up` or `down`, run
>   `docker compose -f docker-compose.customer.yml config | grep '^name:'` and stop on
>   `name: repo` (control: a worktree prints its own folder name). Never print the whole
>   config: it contains the licence key.

Found by the A5 chat. Re-checked here, read-only, from both trees:

| | Main checkout | This worktree |
|---|---|---|
| `name:` | `repo` | `suspicious-golick-fa678e` |
| Tier | `enterprise` | `academic` |
| Licence key | 148 characters | empty |
| Image | `docking-pro:1.0.4-dev` | `docking-pro:1.0.4` |

The running `docking-pro-api` container carries compose project `repo` and service
`docking-pro-api`, which is what makes an `up` or `down` there reach it. I did not run either.

**The command differs from the one suggested.** A bare `docker compose config` prints the
licence key in full, so running it would copy the key into a chat transcript. The `grep` is
part of the rule.

## Rules that should become checks

A comment in `scripts/smoke-test-image.sh` says its tests "read nothing from the repo root".
The master reports that tests added on 12-28 and 12-29 made that false, unnoticed. An invariant
held only by prose is worth more as a check than as shorter prose.

**So these are not simply trims.** Where the draft shortens one, the invariant and its command
stay. Build the check first, then cut the rule down to a pointer. None of these is built or
tested here. One that was on this list, the Git prohibitions in PowerShell, landed in #252.

| Invariant held by prose today | What would hold it | In the draft |
|---|---|---|
| The lock and queue protocol: 13 rules, and every chat writes its own waiter. Two live waiters had the same bug. | One tracked waiter script beside `write-lock-owner.sh`: ticket, anchored readiness test, epoch order, `mkdir`, trap. **The largest gain here.** | Three shortened, ten verbatim |
| No `docker compose up` or `down` from the main checkout | The same hook, which can already tell the main checkout from a worktree | The addition above |
| Every container is started with `--name` | The same hook, on `docker run` | Verbatim |
| `model` and `effort` are passed on every `start_session` | A hook on that tool that refuses the call when either is missing. The file records a hook error from a sibling tool, so hooks may reach it; not tested. | Shortened |
| The live lock helper matches the tracked one | The helper compares itself on each run and warns | Shortened |
| No `.py` file is empty except the one known marker | A test asserting the exact set of three small files | Shortened |
| The PR head has not moved since it was checked | `gh pr merge --merge --match-head-commit <sha>`: an existing flag that refuses a moved head | Verbatim; swap it in |
| A host run cannot test the API layer | A line in the pytest header when `fcntl` is missing | Shortened |

The rule on published success rates needs nothing: `tests/test_validation_figures_and_caveats.py`
already checks today's published figures for the exact interval and a named estimator. A rate
published in a new file would not be covered.

**These cannot be made mechanical, and are worth their prose:**

- "VERIFY, DO NOT RELAY" and "Agreement … is not corroboration"
- "A CORRECT CONCLUSION WITH A FABRICATED MECHANISM"
- "A retraction tells you a claim is wrong, not WHICH claim"
- "FOUR WAYS A CHECK WITH A PASSING CONTROL IS STILL WRONG": whether a sentence claims more
  than its command covered is a judgement
- "Two PRs can be coupled through a CLAIM" and "A fix is checked for what it makes REACHABLE"
- "Report a finding with its negative result"
- What only the owner can do, and what is parked

## Scheduled deletions

| What | Trigger |
|---|---|
| *Two masters, two lines* | Now, with the Models rewrite |
| "CI IS OFF UNTIL 2027-01-01" | The first green run. Not the date. |
| Any rule in *Rules that should become checks* | Its check is merged and has been shown to fail |
| "Most of this repo merged unchecked" | A full green run on `main` |
| Paid-tier rules | The owner moves the release box, or a pack is verified with a vendor-signed key |
| The unproven-model rule | A session is shown, by something other than `get_session`, to run the model it was given |
| "`gh pr merge`… Never squash" and the other hook-covered lines | Not scheduled. Revisit only if the hook covers every shell tool. |

## Code spans dropped

All 16 runnable spans in the current file that are not in the draft:

| Span | Why |
|---|---|
| `test -f vendor.env` | The flawed probe being described, not one to run |
| `… && ls -la "$MAIN/vendor.env"` | Covered by the kept form, which lists `.env` and `vendor.env` |
| `[[ -f ]]` | Shorthand for the kept `[[ -f vendor.env ]]` |
| `WINPID=$(ps -p "$MSYSPID" … )` | The helper's own code, in the tracked script |
| `ps -p` | Same |
| `ps \| awk '$4==n{print $1}'` | Same |
| `Get-Process -Id UNRESOLVED` | Output of a defect fixed in #212 |
| `Get-Process -Id 22756` | One incident's pid; the general form is kept |
| `sleep 60; continue` | Quoted from another chat's waiter |
| `git merge-base origin/main <branch>` | Same check as the kept `origin/<branch>` form |
| `git diff origin/main...<branch>` | A second symptom of what `merge-base` already shows |
| `git worktree add --detach "$MAIN" 06006ba` | The bug being described |
| `git diff --summary` | Explained where a wrong count of 29 came from |
| `git grep -nil 'being repaired …' origin/main` | One failed search; the rule it proves is kept |
| `grep -q … && echo "MATCH: $f"` | A fragment of a command kept in full |
| `grep -n 'three lines above'` | One failed search, as above |

A further 97 spans that are not commands (commit ids, function names, old session ids,
quoted output) also go. The notes-folder script `miss.py` lists them.

**One dead command I kept anyway**, because the brief said verbatim: the 42-second sweep over
every `.md`. The filtered sweep replaces it and reports occurrences rather than files. Cutting
it saves about 330 bytes.

## Appendix A: retracted claims

Each quotation is verbatim from `CLAUDE.md` at `544960e`, checked by script. It is either the
dead claim itself or the file's own sentence about it. **Do not act on the first column.** It is
here so that a search for the old wording lands on its correction.

| Dead wording | What is true | What stops it returning in the draft |
|---|---|---|
| "no paid-tier pack can be assembled here at all, by anyone, until the owner puts the private signing half in place" | The main checkout holds a value for both the licence and the signing half; neither is shown to work. Paid packs are not built here by owner decision, not for want of a key. | "THIS MACHINE HAS BOTH" |
| "there is no licence key installed on this machine" | Same. | Same |
| "there is no repo-root idiom in them to have been forgotten" | All three licence scripts anchor with `cd "$(dirname "$0")/.."`. | "not an unanchored path" |
| "Three records state the cause as a missing key or an owner block" | The cause is which copy of the script ran. | "which copy of the script ran" |
| "Never commit `docs/UPGRADE_IMAGE_PIN_PROMPT.md`. It stays untracked" | Tracked since `99c1d9e`. Only the backup directory stays out. | "leave the tracked copy in place" |
| "The standing advice to resolve the Windows pid" | Pass the MSYS pid as argument 5. The helper translates it. | "Never pass an already-resolved Windows pid" |
| "judged it healthy because `list_sessions` showed `c2683702` still working" | The lock had changed hands. The pid tested belonged to the previous holder. | "READ THE OWNER FILE NOW" |
| "a waiter which stands off cannot beat one that races" | Ticket age decides. The window was lost to an unanchored grep in the other waiter. | "Standing off does not lose you the window" |
| "`ORDER-from-master.txt` is therefore advisory against any racing waiter" | Same. | "is not merely advisory" |
| "dies at collection" | True of 2 of the 54 in that audit category. The rest report `1 failed`. | "read the traceback, not the summary line" |
| "~150 known failing names" | 154, audited by name. | "154 known failing names" |
| "sat linearly on top of current main" | The branch had merged `main` one commit earlier. The sentence is permanent in #155's merge body. | "A one-parent tip proves neither" |
| "#1 and #4" | Only #4. #1's merge commit is not in `main`. | "`681c91a` is NOT an ancestor" |
| "CANNOT RAISE a session above its parent, and is dropped in silence when you try" | Unreliable. No mechanism is known. | "Already committed and retracted" |
| "read `claude-opus-5-6` then and reads **`claude-opus-5`** now" | The one "honoured" raise did not survive a second reading. | "Already committed and retracted" |
| "the argument sometimes takes effect" | No surviving case shows it. | "It never works" is not established either |
| "MASTER 4 is `claude-opus-5-6`" | Every reading of that session says `claude-opus-5`. | Section deleted; "IT DOES NOT PROVE WHICH MODEL IS IN FORCE" |
| "withdrew the hook attribution" | The model-change refusal does not come from this project's hook. Its source is unknown. | "The source of the refusal is not established" |
| "filed four documented commands as naming flags their script does not accept" | All four work. The scripts forward unknown flags. Do not remove `--config` from `CLI_QUICKSTART.md`. | "all four work" |
| "29 duds, exactly one fires" | 28 identical, 1 changed, 1 added. 29 was the count of mode changes. | "28 of #225's 30 paths" |
| "the one 0-byte file" | There are two: a `.py` and a `.gitkeep`. | "the only 0-byte one", said of `.py` files |
| "reported those sites as the callers of `enforce_production_deploy()`" | They call `is_production_deploy()`. #207 left no caveat on the admin routes. | "none in `admin_routes.py`" |
| "had only ever capped the automatic path; an override of 1024 would have spawned 1024 interpreters" | True only on the `bold-greider` branch. Nothing to fix on `main`. | "does not exist in `src/` on `main`" |
| "its own `0 < s < 40` filter" | The peer's filter was `< 40`, which includes zero. | "read their artefact, not yours" |
| "a second session independently hitting it" | The text was there because a message had quoted it. | "Grep the CALL RECORD" |
| "exceeds 120 s and was killed twice" | About 42 s. The killed sweeps covered more file types. | "about 42 s on an idle machine" |
| "**not "of 577"**" | 169 of 810 files. 577 is a count of `.py` files only. | "never reuse it as a denominator" |
| "the author is the worst reader of their own work" | Authorship did not matter. Comparing the message with the file did. | "not a better reader" |
| "in both places I wrote it" | There were three. | "Count occurrences, not files" |
| "accounted for, not a live claim" | It was live in `A3-METHODS-PARAGRAPH-2026-12-29.md`. | "Do not narrow it to the file you are fixing" |
| "This file credited the two-path probe to MASTER 4" | It was MASTER 5's. | Not needed: the draft names neither |
| "neither master re-staffs, re-briefs, re-models, stops or archives the other's chats" | One master, who may do all of these. | "whichever master started it" |
| "a chat takes instruction only from the master that started it" | Same. | "are relieved" |
| "`--verify` does not save you here" | It prints nothing to stdout and exits 128, so the false hash never appears. Found in this review. | Not claimed |

## Not done

- The draft was checked for lost commands by script, and proofread by me alone. **Nobody has
  tested whether a chat follows the short version as well as the long one.**
- I did not re-run anything needing a container, the lock, the suite or CI. The probe
  controls, script line numbers, ref checks, call-site counts and helper exits were re-run.
- Token cost is not measured. Bytes are.
- None of the checks proposed above has been built.
