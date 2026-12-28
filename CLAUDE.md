# docking-pro-pipeline — working rules

These are standing rules, not suggestions. They were set by the owner across eight
owner chats and previously lived only in `docs/reviews/HANDOVER-*.txt`.

## Who decides: the master chat

**Owner rule, 2026-12-28, standing.** The owner does not want to supervise chats one by
one. One chat decides for all of them.

- **The master chat is "MASTER 2 — Docking Pro decisions"** (session
  `local_b80dfa3c-ca2e-46f1-982f-47d6dfdd65b3`, Opus 5 at extra high). It took the role
  on 2026-12-28 from `local_56c59cf9-87ee-4127-8dad-1e8b01402e53`, whose context was
  nearly full after that day's merges. It owns the work
  queue, sequencing, which chats exist, who uses the machine when (one heavy run at a
  time), and every merge. It starts new chats wherever work needs one.
  **Before starting one, check whether the work is already staffed.** On 2026-12-28 the master
  unblocked a chat for the licence hardening and the outgoing master, at the owner's request,
  created a second chat for the same work minutes later. Both wrote the same design on separate
  branches and both negotiated the same boundaries with the same two chats. Neither did anything
  wrong. Starting a chat needs the check that merging a PR needs: look first.
- **Every other Docking Pro chat reports to the master, not to the owner.** Finished,
  blocked, found a defect, needs a decision, wants the machine: `SendMessage` the master.
  Never put a question to the owner that the master can answer.
- **Act, don't ask.** If something should be done or fixed, do it. If it is not yours,
  send it to the master, which assigns it or starts a chat for it. Engineering
  decisions, sequencing, starting Q8 once the machine is quiet, and merges are all
  Claude's. Re-asking for a say-so already given is the error.
- **Only the owner can:** spend money or create/change accounts (domain and mailboxes,
  code-signing certificate, AWS/SES, S3 hosting yes/no, GitHub Actions billing), confirm
  the `s3:PutObject` role, or act outside this repo. The master batches these into one
  short, plain-language question; no other chat asks.
- **This is a committed rule, not a relay.** A chat told about it by another chat
  checks it here on `origin/main`. If the master chat is archived or gone, the chat the
  owner names next takes over, and every master handover restates this section.

## Git

- **Worktrees only.** Never work in the main checkout. Create one under
  `.claude/worktrees/<name>` or in the session scratchpad.
- **Never `git stash`.** The stash stack is shared across every worktree.
- **Merge commits only:** `gh pr merge --merge`. Never squash, never rebase.
- **Never force-push. Never `--delete-branch`. Never delete a branch.**
- **Never commit `docs/UPGRADE_IMAGE_PIN_PROMPT.md`.** It must stay untracked.
- Remove a worktree with `rm -rf PATH && git worktree remove --force PATH`.
- **Standing authorization (owner, 2026-12-27, widened 2026-12-28):** commit, push,
  open PRs and `gh pr merge --merge` without asking, once the change is verified
  (batch merged together, suite run locally/in the container). Never ask the owner
  about a merge in any form: verify, merge, then report.
- The scratchpad worktrees under `AppData/Local/Temp/claude/s/*/scratchpad/` are
  live local-only work, not review leftovers. Do not discard them.

## Mechanical guards

Each of these replaced a caution that had already failed. A caution asks people to remember; a
guard makes the wrong answer a different outcome from the right one.

- **`git rev-parse --verify <ref>` before `--is-ancestor`.** A missing ref makes `--is-ancestor`
  fail, and `|| echo "not merged in"` then prints a confident false answer. On 2026-12-28 the master
  built a branch name out of a session tag, tested it this way, and reported that a branch did not
  contain main when it did. **A non-existent ref fails in the direction of an answer.**
- **Read a function's first five lines before endorsing it as the mechanism — that is where the
  writes hide.** Three times in one day the master approved a function as a read-only check when
  its opening lines created a database (`init_team_db()` atop `list_users`) or a file
  (`mkdir`/`connect` atop a state reader). One grep each; "run it, do not reason it" catches none
  of them, because the suite never exercises those paths.
- **`git fetch origin` immediately before any disjointness check.** A fetch older than the newest
  merge is not a check. Twice in one hour on 2026-12-28 two chats each reported "no open PR touches
  `run_manager.py`" while the other was already editing it.
- **Quote a phrase, never cite a line number.** A line number is an assertion about a file somebody
  else edits, and a stale one does not fail — it resolves to something that looks like an answer.
  A batch merged that day added 68 lines to `docs/VALIDATION.md` and silently moved every citation
  of it in two other documents.
- **A probe must be verified able to fail AND able to pass.** One that cannot fail prints a false
  green; one that cannot pass argues against a correct change on no evidence. Both happened that
  day. Watch for existence checks in particular: **`Path("")` resolves to `.`, so `Path("").exists()`
  is True** — an existence check on a possibly-empty path always passes. (Stdlib behaviour, not
  Windows-specific.)
- **A peer chat's branch-local or in-flight state is not a fact about the tree.** Recording one as
  shared fact makes it everybody's premise. On 2026-12-28 the master wrote down a stand-down it had
  only asked for — the chat never agreed, and two chats built the same feature, ~3,800 insertions
  where one was needed. Re-derive against `origin/main` with one command, or attribute it ("per X",
  not "X is").
- **A probe's output answers more than the question you asked it; "absent" is a fact about the
  run, not a gap in the record.** On 2026-12-28 a chat's own new probe returned `{"pdbfixer":
  "absent", "openmm": "absent"}` on this host. It read that as the provenance gap it had gone
  looking for and asked nothing further. Another chat asked the next question — *if it is absent,
  what runs instead?* — and found the `ImportError` branch silently protonates with OpenBabel and
  does not rebuild missing residues, so a host run is a different pipeline. **The data was already
  in the first chat's output.** When a probe reports a tool missing, say what runs in its place
  before calling the result a reporting gap. The chat it happened to put it better than the rule
  does: *"incomplete, or recording something I did not expect?" — the two look identical in the
  output and are opposite in meaning.* **The mirror of this is a probe built from GUESSED key or
  field names**, which returns empty for the wrong reason: on the same day the master grepped a
  manifest builder for eight invented key names, got nothing, and almost published "the product
  records no path" — the field is called `artifact_dir`. Empty is indistinguishable from a real
  absence, so run the control that proves the probe can find something before reporting that it
  found nothing.
- **`ls` the directory before concluding that a named file is absent.** A `cat` of a path you
  guessed returns nothing for a wrong filename and for a real absence alike — the same shape as a
  probe built from invented field names, one level up, at the path instead of the key. On 2026-12-28
  the master told a chat its lock carried no `owner` file and was therefore unidentifiable; the file
  was there, named `owner-1f050535.txt`. A second chat independently made the same read, which is
  agreement between two readings of one wrong probe, not corroboration. **This was the seventh
  instance in one day of the same failure**, committed by the chat that had merged the rule against
  it that morning and cited it at four others — which is the argument for these guards being
  mechanical rather than remembered.
- **A pipe REPLACES the exit status, so a failed run is reported as a success.**
  `bash runner.sh | tail -20` reports `tail`'s status, not the runner's. On 2026-12-28 a chat's
  confirm run aborted with exit 9 on lock contention and the harness recorded exit code 0 — the
  false-success direction, found and reported by the chat it happened to. Read `${PIPESTATUS[0]}`,
  or do not pipe a command whose exit code you intend to believe. Verified here:
  `(exit 9) | tail -1` yields `$?=0`, while `(exit 9)` yields 9.
- **A control catches a broken instrument. Nothing but naming the units catches a working
  instrument aimed at the wrong quantity.** This is the limit of every "run a control" rule above,
  and it was found by a chat whose control *passed* while its answer was still wrong. The machine
  lock's owner file records `pid: 46944`. `Get-Process -Id 46944` returned nothing, with a passing
  control (`Get-Process -Id $PID` found its own shell) — so the tool worked. But a bash script's
  `$$` is an **MSYS pid**, not a Windows pid: that process is Windows pid `41972` and was alive the
  whole time. Two chats read opposite answers off one file and neither had asked which namespace the
  number was in. **And the error is not symmetric: nothing happened to hold Windows pid 46944, which
  is luck.** Had any unrelated process held it, the same wrong test would have reported the lock
  HEALTHY on the strength of a stranger's process — and on a busy box a mid-range pid is more likely
  occupied than free, so the dangerous direction is the probable one. Upstream repair: **an owner
  file must record the WINPID, or both, and say which.**
- **A retraction tells you a claim is wrong, not WHICH claim.** Verifying it is how you find out the
  claim was about nothing. On 2026-12-28 the master relayed a narrowing about a field, a chat
  retracted the reason, the master verified the retraction — and only a third chat then asked whether
  the field was in the comparison at all. It was not. Three rounds of careful correction were spent
  on a premise none of the three tested. "Accept the retraction" and "verify the retraction" look
  identical from outside, and only one of them finds the instance never existed.
- **Writing a claim into a document launders it.** A document is where a claim stops being
  attributed and starts being assumed — nobody re-derives a sentence that is already written down,
  and the "per X" that made it checkable is the first thing lost. On 2026-12-28 two chats each put
  a relayed misreading into a document, and both said afterwards that writing it was the step that
  made it worse than saying it. Before a claim of someone else's enters a document, re-derive it or
  carry the attribution into the document with it.
- **Read the declaring class's docstring, not the file name.** `prep_policy.py` declares both
  `ReceptorPrepPolicy` (a frozen request, which has no `protonation_engine` at all) and
  `ReceptorPrepRecord` (*"what receptor preparation actually did to one structure"*, which does).
  Two chats agreed the field was a request because the module is named for policies; one grep
  settled it. A file name is evidence, and much weaker evidence than it feels, because a module
  named for one concept routinely holds the record of the other.
- **Agreement between two readings of the same wrong artefact is not corroboration.** Ask what
  *source* each confirmation rests on, not how many there are. Two implementations over one source
  are one measurement, and the shared source belongs in the claim.

## Merging

- Verify a batch of PRs **merged together, before merging any of them** — only the
  first merge lands on the main each was verified against.
- Review and merge in file-disjoint batches, never one PR per conversation cycle.
- **`gh pr list` cannot see a branch with no PR, so no tree built from it can either.** On
  2026-12-28 a 33-file branch was absent from every verification tree of the day and conflicted
  with the next one in a file an open PR had just rewritten. Enumerate `git ls-remote --heads
  origin` as well, and merge unpublished branches into the tree explicitly.
- **Announce the SHA a verification tree was built from.** Re-fetching catches a branch that moved
  *before* the check; nothing catches one that moves *during* it. Naming the base lets a chat tell
  whether its push landed inside or outside the window, instead of freezing its branch.
- **A pre-registered count is only as good as the BASE IT NAMES, and a long queue wait silently
  invalidates it.** Register the base commit beside the count. On 2026-12-28 a chat pre-registered
  3989/61/0, ran alone with the lock held, and got exactly 3989/61/0 — and the number was unusable,
  because sixteen PRs had landed while its ticket waited three hours. **A count that matches its
  prediction feels like confirmation, which is precisely why the base has to be printed next to it.**
  The same hour, another chat pre-registered 23 and got 35: main had moved 30 commits under it. One
  looked like a match and one looked like a discrepancy; both were the same event. The chat whose
  figure matched declared it a delta on a dead base itself, unprompted, which is the only reason it
  cost nothing.
- **Before merging, re-check that every PR's head is still the head the tree verified.** Twice on
  2026-12-28 PRs moved after their tree was built. Where the delta is docs-only, say so in the merge
  note and merge; where it is code, it does not merge on that leg's result.
- **Two PRs can be coupled through a CLAIM rather than a file.** File-disjointness, a clean merge
  and a green combined tree all pass, and the result compiles, passes every test and tells the
  customer something untrue — one PR's user-facing string asserts a behaviour another PR changes.
  The mechanical form: **a string that asserts a behaviour belongs in the same PR as the code that
  implements it, or it asserts only what it can see.** A message naming what *does* work survives;
  one describing what does *not* work has to be re-edited every time that answer changes.
- **Check file-disjointness by building the combined tree, not by reading.** A brief says
  which files a chat was *given*; the diff is what it actually changed. On 2026-12-28 the
  master told two chats their orchestrator hunks were ~350 lines apart, from the call site
  it had assigned; the real hunks were four lines apart inside one if/elif, and the chat
  that merged the tree found it. `git diff origin/main...origin/<branch> -- <path> | grep
  '^@@'` costs seconds and settles it.
  The test runs are cheap; the per-turn context is what costs.
- **Take a PR's branch from the PR, never from a chat's session row:**
  `gh pr view <n> --json headRefName`. A chat can hold several worktrees, and the branch
  the app displays against it need not be the one its PR points at. `gh pr list --head
  <branch> --state all` returning nothing is a cheap check that a branch is not
  merge-bound at all. On 2026-12-28 a verification tree was built from a session's
  displayed branch and so contained a mechanism that had just been ruled out for merge;
  it cost ten minutes of machine time and was caught only before merging, not after.
- **Report a PR's content as numbers — files changed and insertions.** That same error
  surfaced because two stated counts for the same PR disagreed (6 files/563 vs 3/264).
  Stating the counts is cheaper than re-deriving the tree, and it is what makes a
  mismatch visible at all.
- `mergedBy` always reports `arene19` (gh authenticates as the account), so it can
  never show who merged. Read the time window, not the actor field.
- There is no branch protection on this repo: failing checks never block a merge.
  That makes reading them your job, not the gate's. Since 2026-12-26 CI actually
  runs (see CI below), so a red check is now information, not noise — never merge
  past one without reading the log and saying what it was. **Exception: until
  2027-01-01, CI is off (see CI below). Merge on local and container checks, and
  say the PR had no CI.**

### Fresh chats when context fills, and handing the master role on

**Owner rule, 2026-12-28, standing.** A chat that has filled its context is a worse
chat, and nobody but the master is watching for it.

- The master decides when a chat — a worker's, one it started, or **its own** — has
  grown long enough that quality is suffering, and starts a fresh chat to continue the
  work. **Whether it is worth doing is the master's judgment call**: a long chat one
  step from finishing is not worth replacing.
- A continuation chat gets a brief that stands on its own: the task, what is verified
  and by which commands, what is in flight, which branches and PRs, what is owner-only.
  Never "see the other chat".
- **When the master hands on:** open a PR changing the session id in the section above
  to the new master's, say in the PR body who hands to whom, merge it, tell every live
  chat the new address, and only then archive the old master — and only once it is
  idle. An archived session cannot receive messages: that is the point of archiving it,
  and it is also the trap if it is archived while traffic is still addressed to it.

- **Detach every chat that must outlive you, before archiving anything.** A chat
  started by another chat nests under it, and archiving the parent archives any
  nested chat that is idle with no open PR of its own. So a new master started by
  the outgoing master is, by default, destroyed with it. Detach it to top level
  (`detach_session`) the moment it is started — not at archive time — and detach
  with it every chat still working, holding an open PR, or holding findings nobody
  has written down elsewhere. Detaching only stops the nesting: conversation,
  folder, branch and settings are untouched, and it cannot be undone from the chat
  that did it. **The owner should never have to ask for this.** On 2026-12-28 the
  owner spotted it, not the outgoing master, which had already announced a handover
  to a chat nested under itself.

## CI

> **CI IS OFF UNTIL 2027-01-01. Do not try it.** The owner has no Actions
> billing left until then (owner, 2026-12-28). Since about 21:00 UTC on
> 2026-12-27, every job dies in 6-17 s with no runner, and GitHub says "recent
> account payments have failed". This applies to every chat. Until that date:
> do not re-run CI, read CI logs, or try to fix red checks, and ignore Auto-fix
> CI-failure events. Verify with local and container runs, and say plainly that
> a PR merged with no CI. **Expect every PR opened before that date to show a wall of
> red and to fire an Auto-fix CI-failure event; it is the outage, and it looks alarming.**
> The tell that it is not your branch: jobs that your diff cannot reach are red too. On
> 2026-12-28 a branch whose only change was one Python test file showed seven red checks
> including `desktop-cargo-check`, `web-build` and `gpu-image-smoke`. Note it in the PR and
> take no action — reading the log to confirm is itself against this notice.
> From 2027-01-01 the rest of this section applies again;
> delete this notice once a run goes green.

**CI works. Read it.** The owner cleared the Actions billing block on 2026-12-26;
run 51983938775 went green on all 13 jobs at 17:39. Before that, Actions had
refused every job since 2026-12-14 ("recent account payments have failed or your
spending limit needs to be increased").

**The gap is far wider than #79-#103, which this file used to claim.** Of 130
merged PRs, exactly two ever merged with Actions working: #1 (2026-09-10) and #4
(2026-12-06). Every PR from #5 onward merged on or after 2026-12-14, so **#5 to
#99 merged with no CI at all** - about 95 pull requests, not 25. Only the PRs
merged on 2026-12-26 and on 2026-12-27 before about 21:00 UTC (#100 to roughly
#111) fell inside the window when billing was clear, and #112 onward merged in
the second blackout. #104 was main plus two lines and went green, which shows the
tree built at that moment; it does not retroactively check 95 unexamined diffs,
and this file should never have implied that it did. Counted from
`gh pr list --state merged --json number,mergedAt` on 2026-12-28.

If Actions stops again for billing, that is the owner's problem and **only** the
owner's: say so and carry on, do not debug it, do not work around it. Any other
CI failure is yours to read and act on. The two are told apart by whether a runner
was assigned: a billing-blocked job dies in 6-8 seconds with an empty `runner_name`,
while a real failure has a runner and a log.

A green CI run is not a substitute for the checks under "How to report" below, and
a red one is not automatically your branch's fault. The first failure after the
block was `web-build`, and it was neither: `undici` requires Node >=22.19.0 while
the workflow pinned Node 20. Every local run had used Node 24 and could not
reproduce it. **CI and your machine are two different toolchains, and where they
disagree the disagreement is the finding.** Both `node-version` pins are 24 now.

## Models

Anything editing `src/docking_pro/pipeline/` or `src/docking_pro/viz/` must run on
**Opus 5**. Opus 5.5 and 5.6 are both stopped by the bio safety classifier on those
files. If flagged, switch model — never narrow the task.

**Opus 5 always runs at extra high effort, never high and never medium** (owner rule,
2026-12-28, standing forever; raised from `high`, which held for one day). Every
session started or switched onto Opus 5 — workers, owner/main chats, and any session
a handover creates — gets `effort: xhigh` set explicitly, not inherited. The app's
menu calls that level **Extra**. Every handover or new-chat prompt must restate this.

**If Opus 5.5 (or 5.6) is flagged by the safety classifier in any chat, switch that
chat to Opus 5 at extra high immediately — do not ask first** (owner rule, 2026-12-28).
Re-brief the session rather than rebuilding its worktree, and never narrow the task to
get past a flag.

The app applies an effort level only where it can tell the level is available and not
above the asking session's own, so a worker started from a lower-effort session may not
get `xhigh` at start. Set it explicitly and check; if it is refused, say so rather than
assuming it applied.

## Running the suite

- **Mount the tree at `/app`** in the container. Anywhere else splits the code from
  the project-root files and the whole suite silently runs as a customer production
  deployment, inventing failures.
- Under pytest, `docking_pro` resolves to the copied tree you ran from, not the
  image's `/app/src`. conftest shadows it.
- Baselines differ by location: container main is clean (0 failed); host runs carry
  ~150 known failing names. Never compare one to the other.
- From Git Bash, `docker exec -e VAR=/path` is mangled unless **both**
  `MSYS_NO_PATHCONV=1` and `MSYS2_ARG_CONV_EXCL='*'` are set.
- Serialize suite runs. Never two at once; give each leg a private `TMPDIR`/`TEMP`/`TMP`.
- **A fixture that models one of two real layouts tests the fixture, not the code.**
- **A targeted leg's pass count is evidence only about the files you can PROVE were collected.**
  "0 failed" cannot show that your own file ran: a file that imports cleanly but collects nothing
  contributes zero silently, and the aggregate is identical either way. On 2026-12-28 a chat ran 52
  PLIP files to 689 passed / 0 failed against a pre-registration that held, and then said in its own
  PR that the per-file count was NOT separately confirmed on the merged tree, because the arithmetic
  proving its file contributes 25 came from a pre-merge leg. **If your question is "did my thing
  run" rather than "did anything break", the aggregate is the wrong instrument** — pair it with
  `--collect-only` or a per-file count. Same shape as a green conformance suite over a false
  sentence: the number is true and answers a different question. On
  2026-12-28, 23 green tests missed a release gate that would have refused every honest Windows
  pack built on this machine, because the fixture modelled only the layout that passed.
- **A probe built from tools the image does not have prints success for a thing that never
  happened.** A stop step reported stopping an API that was still running, because the image had
  no `procps` and the probe's check could not fail. Verify the probe can fail before trusting
  that it passed.
- **Sharing the machine.** One heavy run at a time across every chat, held by a lock
  directory outside the repo: `C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock`.
  Take it with `mkdir`, which fails when another chat holds it — retry every 60 s.
  Take the lock **first**, then check `docker ps` shows nothing but `docking-pro-api`;
  checking Docker first lets you start in the gap between another chat's containers
  while it still holds the lock. Release it in a shell trap on EXIT/INT/TERM, guarded
  by a flag set only when your own `mkdir` succeeded, so a dying run can neither strand
  the lock nor release one it did not take. Never remove a lock you did not take — tell
  the master chat. Label every timing run with whether it ran alone: a run that
  overlapped a foreign container is not a measurement.
- **The lock covers every heavy use of this machine, not only containers.** A host
  pytest leg is four to five minutes of full CPU and loads the box exactly as a
  container run does; so do `docker build`, `docker export` and an image save. Read as
  "container runs only" on 2026-12-28, this rule let a host suite overlap a build
  measurement and cost it: the figures had to be retracted and the whole measurement
  re-run. If it loads the machine, take the lock.
- **Write an `owner` file inside the lock the moment your `mkdir` succeeds**, naming what
  you are running, your session and the time. A lock with no owner file cannot be told
  from a stranded one: on 2026-12-28 two chats read an unlabelled lock as abandoned, and
  one of them was the master's own run. Nobody can clear what nobody can identify.
- **Write the owner file with the helper, never by hand:**
  `bash C:/Users/Admin/AppData/Local/DockingProBuild/write-lock-owner.sh "<job>" "<local_... id>"
  <minutes> "<container-prefix->"`, run straight after your `mkdir` succeeds. It emits both pid
  namespaces labelled, the container prefix, both zones, an expected end time, and a staleness test
  that requires ALL THREE conditions and then says tell the holder rather than remove.
  **It is a script and not a rule because the halves of this rule demonstrably do not travel
  together.** On 2026-12-28 a chat adopted the `owner` FILENAME within minutes of it being named,
  and carried both clock zones, and still wrote a bare `pid: 899` — an MSYS pid whose Windows pid
  was 16412. `Get-Process -Id 899` answers "no such process" for a holder that is alive and mid-leg:
  **the false-stranded direction, on a five-minute run, which is exactly the window in which someone
  clears a lock out from under a live job.** `ps` prints PID and WINPID side by side, so nothing
  about this has to be remembered.
  **The first version of that script was wrong in exactly the direction it exists to prevent, and
  the two tests it passed could not see it.** `MSYSPID=$$` inside a script invoked as
  `bash write-lock-owner.sh ...` is the CHILD's pid, and the child exits seconds after writing — so
  every owner file it produced named an already-dead process, satisfying condition two of its own
  staleness test for every lock it would ever write. Found by the chat it had just been recommended
  to, reproduced against a scratch directory rather than the live lock, and fixed to `${5:-$PPID}`
  with an optional explicit pid for callers in a subshell. **The author's tests asked whether it
  wrote, not whether what it wrote was TRUE** — the same gap as a green conformance suite over a
  false sentence. **A tool that encodes a rule concentrates that rule's failures into one place
  instead of spreading them across everyone following it, which is better only if somebody tests
  the tool.** A script cannot be half-adopted, and that is its whole value; it can still be wrong.
- **Name every container `<something>-<your session tag>`.** The staleness test above has three
  conditions and the container one is decorative unless callers do this: a `docker run --rm` with no
  `--name` gets a Docker-generated name like `elated_montalcini`, which ties to no lock and no chat.
  Raised by a chat against its own live run, which it correctly declined to fix mid-leg — editing a
  script a shell is reading by byte offset is the other trap.
- **Stamp the owner file in both zones, local first:** `14:30:52 +03 (= 11:30:52 UTC)`.
  This box is UTC+3 and chats have used both conventions, so a three-minute-old lock has
  read as three hours old — which is how a live hold got reported as stranded.
- **The lock is a race, not a queue, and the longest job starves.** A 60 s poll loses to
  whoever happens to try at the moment of release: on 2026-12-28 one chat polled for 90
  minutes across three other chats' windows and never won a single `mkdir`. So when a
  chat's job is the long one — an image export, a two-leg suite, a build pair — it writes
  a ticket into `C:/Users/Admin/AppData/Local/DockingProBuild/suite.queue/` named
  `<unix-seconds>-<session>`, and every other chat checks that directory before attempting
  `mkdir`: if a ticket older than yours exists and is under 3 hours old, wait another
  cycle instead of grabbing. Remove your ticket when your run ends, in the same trap that
  releases the lock. A ticket is a courtesy with teeth, not a lock: it cannot stop a grab,
  it only makes starving someone a visible choice rather than an accident.
- **Never edit a script a shell is still running.** Bash reads a script lazily by byte
  offset, so inserting lines near the top of a live script can make it resume at a stale
  offset and execute garbage — silently, with plausible output. Kill the process first,
  then edit, then restart. The master did this to its own verification runner on
  2026-12-28 while that runner held the lock; the result was self-consistent and matched
  the predicted count, but it was luck, and a result produced this way is evidence only
  once something independent reproduces it.
- **Take the lock and start your first container in one process.** A gap between the grab
  and the first container is where a third chat cuts in.
- **Never read a lock's age off the directory stamp alone.** A lock released and retaken
  seconds later looks identical to one long hold, and that misreading reached the owner
  as "stranded since 12:57" when the truth was two clean holds in sequence. Read the
  `owner` file; if there is none and `docker ps` is quiet, ask the master chat before
  concluding anything.

- **A ticket carries a duration, and its holder corrects that line in place once it knows
  better.** On 2026-12-28 a 45-minute estimate on a job that took 13 sent the master chasing a
  phantom failure, because a window that closes early looks exactly like a run that died.
- **The owner file carries the holder's PID.** A hard-killed run leaves a lock with no owner
  process to check, and a lock nobody can test is indistinguishable from a live one.
- **`TaskStop` does not run a bash `EXIT` trap.** Confirmed empirically on 2026-12-28, not
  reasoned: a stopped waiter stranded `1798462722-2fa7120a`, which its owner removed by hand. So
  a trap is not a guarantee, and the guard flag matters twice over — set it only on your own
  successful `mkdir`, so a dying run can neither strand the lock nor release someone else's.
- **Tag a ticket with your APP SESSION ID** — `get_session self`, first 8 hex — never a
  scratchpad id, a transcript id or a worktree suffix. All three were in use on 2026-12-28:
  `a4fa2386` was route B's transcript id and resolved to no session the app listed, archived
  included; `2fa7120a` was a scratchpad id; `4aa992` was a worktree suffix in a lock owner file.
  A ticket nobody can resolve to a chat cannot be chased, yielded to, or cleaned up.
- **Re-tag only by stopping the old waiter, removing the old ticket and starting the new waiter
  on the new path, in one step.** On 2026-12-28 the master wrote a fresh timestamp into a file
  still named with the old epoch, and so made it sort half an hour early in the queue's only
  ordering key. If a waiter of yours is live and you cannot restart it, append the mapping to the
  ticket's contents and leave the name alone.
- **Wait on a ticket's epoch prefix, never on its filename.** Three waiters carried this defect on
  2026-12-28, all from identity living in a name: the master's own read route B's re-tag as route
  B leaving the queue, and became eligible to take the lock ahead of it.
- **Gate the acquire on the queue.** A waiter that loops `mkdir` on the lock and never reads the
  queue honours nothing. One chat found exactly that in its own waiter on 2026-12-28 — it would
  have run first, minutes after declining a place in writing to stay behind — and reported it
  against its own interest. Its words: *the queue was advisory, the lock was the mechanism, and
  nothing joined them.* Until it was fixed, every courtesy in that directory was unenforced.
- **A ticket may declare itself not yet ready** — "not ready before 15:30 UTC, do not defer to
  this yet" — so a long job can hold its place without starving anyone while it is still writing
  code. Adopted from the chat that invented it on 2026-12-28.
- **During another chat's run, anything that starts a container or a VM waits. Reading files and
  `/proc` does not.** A two-second `docker run` to check an image is still a container.
- **The host side of a `docker cp` or a `-v` mount must convert itself with `cygpath -w`.**
  `MSYS_NO_PATHCONV=1` and `MSYS2_ARG_CONV_EXCL='*'` are required for `docker exec -e`, and they
  then suppress conversion for *every* argument, the host path included. Two chats lost machine
  windows to this on 2026-12-28, the master among them, an hour after being warned.

## How to report

- **VERIFY, DO NOT RELAY.** Before saying a PR merged, a suite passed, or a row
  exists, check it yourself. A session's own report is not evidence.
- **CONFIDENCE FROM AN ARTEFACT THAT RESEMBLES THE THING, INSTEAD OF THE THING.** This is the
  single cause behind nearly every wrong statement this project has recorded, and the two rules
  below are special cases of it. A worktree resembles `origin/main`; a diff header resembles the
  function; a green suite resembles the hunks; a branch name built from a session tag resembles the
  branch; **a script at `HEAD` resembles the script that ran three weeks ago.** Each stand-in is
  faithful enough to answer the question, so nothing feels wrong. On 2026-12-28 the master
  broadcast that the pipeline was bit-reproducible in December, having read `--fresh` in the
  *current* `run-validation-benchmark.sh`; `--fresh` was added about an hour **after** that run and
  before it the wrapper had no cleaning step at all, so the repeat docked the first run's cached
  receptors. What reproduced was the docking step at a fixed receptor. **To claim anything about
  how a past run behaved, read the code at that commit, not at `HEAD`.**
- **RUN IT, DO NOT REASON IT.** Do not conclude a test passes by reading it.
- **Read AND RUN from `origin/main`, not from your own tree.** The harness
  loads `CLAUDE.md` from whatever tree a chat sits in, so an older worktree shows older
  rules, and the main checkout can be many commits behind `origin`. Before reporting a
  rule or a code fact, re-read it with `git show origin/main:<path>`. Two confident
  wrong statements on 2026-12-27/28 came from exactly this — one about `src/`, one
  about the CI section. **Reading the right file while running the wrong one feels like
  compliance**: on 2026-12-28 a chat read a gate script from `origin/main`, then executed the copy
  in a worktree 29 commits behind, and got a failure for a reason main had already fixed — plus a
  12-failure count that is 1 on current main. It reported this against its own finding. Where a
  check involves running something, run it from a detached worktree of `origin/main`.
- Short messages: lead with the result, cut the narration, **never cut the caveats**.
- Closing questions put exactly one decision to the owner. Engineering sequencing
  and implementation path are Claude's to decide.
- Do not re-ask for a say-so already given; under the owner's own rule, re-asking
  is the error.
- **Trusting your own prior claim is the error that produced most of this project's.** The
  outgoing master's own account on 2026-12-28: nearly every error it made that day came from
  trusting its own earlier statements the way it would never trust a worker's. Re-read the file,
  re-run the command, re-check the branch. A claim of yours from an hour ago is a claim.
- **A fix is checked for what it makes REACHABLE, not only for what it changes.** On 2026-12-28 a
  fix made `is_production_deploy()` return True where it had returned False — which was its whole
  purpose — and thereby made every caller of the True branch newly reachable. One of them was the
  code that explains why it returned True, and it would have raised instead, replacing the
  explanation with a traceback in exactly the situation it exists to explain. Caught by the chat
  that wrote the fix, in the same change.
- **Retiring or rewriting a test requires the reasoning stated, not just the deletion.** A test
  can outlive the mechanism it was written against and still pin behaviour that matters. On
  2026-12-28 the licence hardening set out to remove the legacy HMAC path, which strands #140's
  `test_shadowed_marker_refuses_self_minted_hmac_keys` — with no self-mintable key there is
  nothing for a shadowed marker to refuse. The test is not thereby worthless: what it pins is
  that a shadowed marker refuses a forged credential, and that survives the key class changing.
  Rewrite it against the new path, or remove it and say in the PR why the behaviour no longer
  needs pinning. Flagged by the chat that owned neither side of it.
- **Report a finding with its negative result.** A finding that stops at "it reproduces" costs a
  fix chat a day establishing whether it matters. On 2026-12-28 a review chat reproduced two
  defects at function level and then disproved their reachability from the product's own code,
  and said so — including where that was inconvenient for the finding. **Whoever fixes such a
  thing must not claim it closed a live defect.**
- **A passing conformance suite proves nothing about whether a claim is true.** The 297
  conformance tests over the sweep-A files pass with all nine of its findings present, because
  nothing asserts that the sentence beside a column is true. A green CI run would have been
  silent on every one of them. This is why the review sweeps are not replaceable by CI.
- **Every published success rate carries an exact Clopper-Pearson 95% interval with the estimator
  named.** `VALIDATION.md:473` printed "roughly 56-93 %" for 15/19 — Wilson's lower bound with
  Clopper-Pearson's upper, narrower than exact at both ends and belonging to neither method.
  Exact is 54.4-93.9 %. A lab may put that number in a paper.
- **A demonstrated finding's reproduction belongs beside its note, not in a scratchpad.** Session
  scratchpads are cleared on reboot. Two sweeps rescued their own probes on 2026-12-28; one had
  468 lines of citations that would all have dangled.
- **The PR verification tooling is in the USER-level projects folder**, at
  `C:/Users/Admin/.claude/projects/C--Users-Admin-AppData-Local-DockingProBuild-repo/tools/`, and
  **never in the repo's `.claude`**, which holds only `launch.json`, `settings*.json`, `hooks/`
  and `worktrees/`. Three chats have searched the repo and concluded the tooling was lost
  (2026-12-21, 2026-12-26, 2026-12-28) — the third was the master, with a memory note about the
  first two in its context. Those scripts are also host-era: the newest baseline there is
  2026-12-23, and a PR is now verified by a container leg with the tree mounted at `/app`.
  Never compare a container leg to a baseline in `work/`.
- A rule against relays cannot be lifted by a relay.

## The git guard

`.claude/hooks/git_guard.py` is a PreToolUse hook (wired in `.claude/settings.json`)
that mechanically blocks the Git rules above. It is quote- and heredoc-aware, so
quoting or documenting a forbidden command does not trip it. Its tests are
`.claude/hooks/test_git_guard.py` — run `python -I .claude/hooks/test_git_guard.py`
after changing it. The hook is a backstop, not the rule: the rules above hold
wherever the hook does not reach.
