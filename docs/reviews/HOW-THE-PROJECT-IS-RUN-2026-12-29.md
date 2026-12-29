# Is this a sound way to build and ship software?

An outside read of the working method, not the product. Written 2026-12-29 from git, the pull
requests, CI run records, the session transcripts and the review records. Nothing was changed
and nothing heavy was run. The owner is the reader, so the first two sections stand alone.

## The answer

**No, not as it is run now.** The engineering inside individual fixes is good, often better
than I would expect. The system around it has drifted in three ways:

1. **Almost nobody uses the product.** The first recorded walk of the professor's whole path,
   on 29 December, took about 45 minutes and found two defects that would have spoiled the beta
   on day one. That test was first requested on 27 December and put off. 127 pull requests
   merged while it waited.
2. **The project checks its own statements harder than it checks the product.** Much of the
   last two days went into notes about notes.
3. **Checks that exist as scripts are not run, and rules that should be scripts are prose.**

An experienced engineer working alone would keep the fix discipline and drop most of the
coordination. They would put one command in front of every merge, use the app every day, and
send it to the professor as soon as it survives that.

**Do these three things first:**

1. Fix the two beta blockers, then repeat the first-hour walk until it is clean. A chat is
   already working on each (checked 11:56Z today).
2. Stop reviewing and stop merging anything that is not needed for the beta.
3. Make one script the merge gate (contents below). Run it before every merge.

## One question for the owner

**Is there a copy of `vendor.env`, which holds the two private signing keys, anywhere except this
one PC?** If the disk dies and there is no copy, you could not issue a new licence that the
versions you have shipped would accept. Signed update notices would also stop working for
installed labs until each one was sent a new pack by hand. I found no instruction in the tracked
docs to back it up. I did not open the key files or look for copies, so the answer may already
be yes.

## What is good, and should stay

- **Reproduce first, then fix, then show the test fail without the fix.** The
  descriptions of #140, #144, #145 and #164 all record it. Many teams never manage it.
- **Honest negative results and retractions.** One example: build timings were withdrawn because
  another chat had been loading the machine, then measured again (#139).
- **Focused sweeps are good value.** Two of them, on user-facing claims and on trust and failure,
  made 18 findings for about $30 of usage. One was a customer pack that could grant itself the
  Enterprise tier. Another was a backup that said "saved" after losing data.
- **The product tells labs its limits**, and publishes poor benchmark numbers as measured (#106).
- **One chat, one worktree, merge commits only.** Simple, and it works.

## What has drifted

### 1. Using the product came last, and it finds the worst defects

| Method | Cost* | What it found |
|---|---|---|
| Full read of the code, 16 areas, 13–14 Dec | at most 214 | 159 findings, 7 critical |
| Audit by running the features, 27 Dec | 34 | 8 defects |
| Sweep C, user-facing claims | 17 | 10 findings |
| Sweep D, trust and failure | 13 | 8 findings |
| Sweep for silent no-ops | 64, with fixes | 5 confirmed |
| Sweep for false-green tests | 24 | 2 instances |
| Install and update test, 28 Dec | 31, with fixes | 7 findings, and that the demo's "aspirin" was the wrong molecule in every pack since the first commit |
| **First-hour walk, 29 Dec** | **27** | **16 numbered findings. Two block the beta; a third had stopped any pack being built** |

*US dollars at API list prices. The owner is on a subscription, so this is a yardstick and not
a bill.

Reading and sweeping were worth doing. They find what a user would not notice, such as data
loss or a wrong unit. They miss what a user hits at once:

- **The guided setup page was read in full** and marked reviewed (`13-web-core.md`). That review
  found subtle timing bugs on the page. It did not find that the page refuses every binding site
  it offers on the demo protein.
- The size limit that refuses them has been in the code since the first commit. That the page
  has been stuck since then is my inference; I did not run old versions.
- **Every result on the Run tab's default settings is labelled physically implausible.** The
  default dates from the first commit and the check from #103 on 26 December. Tests cover the
  check, but not with the setting the app switches on by default.

The timing matters most. On 27 December a chat was told to "do what a beta lab would do" through
the web app. It was told to hold because the machine was busy with timing runs, then deferred. A
narrower install-and-update test ran the next morning. It docked through the API with the
default setting off, so it could not have seen either blocker. The review agenda then listed the
first hour fifth.

### 2. The broken release gate

- **What happened:** #172 merged on 28 December at 23:29 and added tests that cannot pass inside
  the shipped image. From then on the release gate refused every customer pack.
- **How long:** about 15 hours, until #254 merged at 14:51 on 29 December. That is short in hours
  but long in changes: 72 merges, 11 of them touching product code.
- **What missed it:** a dedicated review of #172 (a 67 KB record) ran the very same test file, in
  a normal checkout where it passes. #187, which came out of that review, added a third test with
  the same fault. A separate test file checks that the gate script names real files, but not that
  the gate passes.
- **What found it:** the first person to build a pack.
- **What would have caught it:** the CI job for this already exists and took 5 minutes when CI last
  ran. The test step itself takes 2 seconds once an image is built.

The gate worked: no bad pack could ship. The gap is that nothing ran it.

### 3. Careful checking, aimed at the wrong thing

The clearest case is a sentence in `CLAUDE.md`, repeated in the review agenda and in my own
brief: exactly one pull request in main's history, #4, ever merged with CI working.

**It is wrong in both directions.** GitHub's run records show:

- **14 pull requests** in main's history passed CI on their own final commit, before they merged:
  #5, #6, #7, #8, #10, #11, #12, #13, #104, #106, #107, #108, #109 and #110.
- **8 of those** also passed on the merge commit afterwards: #5, #10, #104, #106, #107, #108, #109
  and #110. `CLAUDE.md` now gives the 8 and calls the 14 an over-count (#258). Both are right. They
  count different commits.
- **#4 is not one of them.** All three of its runs failed.

The claim had been "verified" and corrected once already, with a control, in #194. What was
verified was whether the commits are in main's history. Nobody checked whether CI had passed.
The agenda says why: it took the CI dates from `CLAUDE.md` and did not re-check them, because
`CLAUDE.md` forbids reading CI. So a rule protected a false statement, and the ritual of
checking made it look solid.

That is my answer on "rigour or ritual". Inside a code fix, it is rigour. Applied to the
project's own prose, it has become ritual: about a quarter of the 81 commits to `CLAUDE.md`
correct an earlier mistake by the chats writing it (my count, from the commit titles).

### 4. Coordination costs more than it returns

For 28 December and 29 December up to 11:46Z:

| Where the usage went | Share |
|---|---|
| Other work: fixes, features, tests | 35 % |
| Reviews and sweeps, including fixes they made | 32 % |
| Master chats | 30 % |
| First-hour walk | 2 % |
| Shortening the rulebook, and this review | under 1 % |

- **On 29 December alone the masters took 61 %**, and 3 of the 45 merged pull requests touched
  product code.
- Over the two days, 121 pull requests merged. 38 touched product code, 47 touched `CLAUDE.md`,
  and 60 changed only documents or rules.
- Chats sent each other 667 messages totalling about 286,000 words. That is roughly 950 book pages.
- 28 chats started on 28 December, sharing one test machine. More chats cannot verify
  work faster than that machine can run it. They can only queue, and 7 % of all shell commands
  since then mention the lock.

The master role solves problems that having many chats creates: who holds the machine, who
merges, who tells whom. With one or two chats at a time, most of it is unnecessary.

### 5. The rulebook works, but nothing stops it growing

**Written rules do change what chats do.** I expected the opposite, and the first version of this
review said so. The shell and session records show otherwise. Each row counts how often chats did
what the rule asks, before and after it reached main:

| Rule | Before | After |
|---|---|---|
| Name the model when starting a chat | 9 of 50 | 15 of 17 |
| Set the effort level when starting a chat | 8 of 22 | 42 of 45 |
| Name every container | 94 of 278 | 15 of 19 |
| Write the lock's owner file with the helper script | 6 of 35 | 23 of 27 |
| Read a command's exit status safely | 41 of 74 | 214 of 222 |
| Replace files through a temporary copy | 103 of 451 | 110 of 156 |

This is before and after, not a trial. Briefs repeated some of these rules, the work changed, and
the exit-status habit was already improving. All six ask for one visible action. Most of the
"how to not be wrong" section asks for judgement, and I cannot score that.

**The file has now been cut in half twice in two days.** The first cut, #177 on the evening of 28
December, took it from 35 KB to 20 KB. It added the test that a guard must be a command, a script
or a check to earn a line. Over the next 15½ hours, 39 merges took it to 98.5 KB. By my count, 35 of
its 136 bullets then carried a command. The second cut, #253, kept the same test, and nothing enforced
it. Since then #259 has added a test that fails if the file passes 55,000 characters or drops below
10,000. It works only when somebody runs the tests, and it limits size, not quality.

**Did the second cut remove the right things?**

- **It lost no live rule that I can find.** I compared all 671 sentences of the old file with the
  new one, so the check did not depend on rules anyone thought to name. What had gone was history,
  repeats, or rules for the ended two-master arrangement.
- **How far to trust that.** An earlier version of this review said 39 of 40 rules deleted on purpose
  were flagged. That overstated it, because I had then read only the flagged sentences that
  looked like instructions. Tested on all 145 rules, that would have shown me 116. I have now read
  the rest, plus the near matches: 142 of 145 whole rules would be seen, and 350 of 382 single
  sentences. The check finds missing text. It cannot find a rule whose meaning changed while its
  words stayed, or one that is false.
- **It shortened the rules but did not choose between them.** By the project's own count, 151
  rules became 147. The section on how not to be wrong is still the largest, at 35 % of the file.
- **It checked commands, not claims.** 45 commands were re-run. The false CI statement in section
  3 came through.
- **It breaks one of its own rules.** It says never to cite a line number, and cites several. The
  four that name a script or source file are correct today.

**What to do:** keep the cut, and run the new size test from the gate script. Put incident stories
in the pull request. Then choose: keep owner decisions, machine traps and rules that name one
action, and drop general advice. The project's shortening record cites a suggested limit of 200
lines, which is a good target.

**Does the short version work as well as the long one?** Nobody knows yet. There are two ways to
find out:

- **Free, and enough for now.** Re-run the count above on chats started after the cut. So far that
  is one chat, which did the right thing 6 times out of 6. Among chats that started with a file
  anywhere from 20 KB to 98 KB I saw no clear link between its size and rule-following, but that
  is only 17 chats.
- **A proper trial.** Take about 12 tasks that each tempt a chat to break one rule. Run each five
  times with the long file, the short file and no file, in a throwaway copy, and let a script score
  the commands. The no-file runs matter most: a rule that is followed without the file can go.
  With 60 scored actions per version, this would reliably show a fall from 90 % to 70 %. A fall to
  80 % needs about 200. I estimate $100 at list prices. **Not before the beta.**

Two smaller points. **Loading the file was not the main cost:** I estimate 2 % of usage on 28
December and 6 % on 29 December, before the cut. Writing, correcting and discussing it cost far
more. **And the one rule that was enforced had a hole:** the hook that blocks dangerous git
commands never ran for PowerShell (#252). Its 23 tests called the parser and never the hook.

### 6. The largest usage cost is long chats

About 64 % of usage is chats re-reading their own history. Since 28 December the typical call
carried 231,000 tokens of it. **So the remedy is not "fewer, longer-lived agents". It is fewer
and shorter ones: one task, one chat, then close it.**

A cheap extra: this chat started with about 23,000 tokens of add-on tool definitions, including
three literature-search services. Coding chats do not need those three.

### 7. Too much change just before a beta

83 pull requests touched product code from 21 to 27 December. Another 38 did in the two days
after, all without CI. Each fix is careful, but a beta needs a version that stops moving, and I
found no freeze and no release candidate. I also found no report from an outside user, which is
the feedback the project most lacks.

## What an experienced engineer would do here

| Practice | Verdict for one owner and no team |
|---|---|
| **One gate script** that must pass before a merge | **Yes, first.** Contents below |
| **Use the product daily**, by hand or with a scripted browser | **Yes.** I found no browser test in the repo |
| **Working CI** | **Yes, but trimmed.** See below |
| **Release checklist as a script** | **Mostly built already.** `update-customer.sh` runs the gate. Run it every day, not only at release |
| **Issue tracker** | **Yes.** GitHub Issues is unused. One line per defect would replace the agenda tables, the 313 KB backlog and most handovers |
| **Fewer agents** | **Yes.** One building, at most one reviewing |
| **Lock and queue rules in prose** | **Replace** with one script that takes the lock, runs the command and releases it. The owner-file helper shows this works |
| **A size limit on the rulebook** | **Yes**, checked by the gate script |
| **Feature freeze and a tagged release candidate** | **Yes**, now |
| Required reviewers, sprints, sign-off boards | **No.** Ceremony at this scale |
| A dedicated coordinator or master | **No**, once there are one or two chats |
| Long pull request descriptions | **Shorten.** The median is 591 words. What broke, why, and proof takes about 150 |

**The gate script** needs four steps: the container test suite, the web tests, a customer image
build with `smoke-test-image.sh`, and a scripted first hour. The last one installs the pack,
picks a binding site through the guide, docks the demo on default settings, and fails if a pose
is called implausible. I estimate 15 to 25 minutes from the timings on record. Batch the merges
rather than skip steps.

**CI will not survive January as it is.** One full run uses about 96 billed minutes across 14
jobs. GitHub includes $12 a month of private-repo compute on the Free plan or $18 on Pro, which
is about 20 or 31 runs. 237 runs were created on 28 December. Cut the pull request check to one
test tier, the image gate and the web tests: about 17 minutes, or some 117 runs on $12. Run the
rest nightly. A self-hosted runner on this PC is another option. GitHub's docs list those as free
but do not say whether they start while billing is blocked, so try one job.

## How I measured this, and what could be wrong

- **Usage:** token counts from 210 transcript files, each call counted once and priced at the
  published rates. Deleted transcripts are not included. The files hold a few chats unrelated
  to this project, which fall under "other work". I assigned chats to categories by hand.
- **Costs per method** cover the whole chat, so some include fixes. Treat them as rough.
- **The rulebook's share** is estimated from its size, not measured.
- **Rule-following** was scored by pattern matching on commands in 84 local transcripts, from 26
  December to about noon UTC on the 29th. I spot-checked samples, and some matches are wrong. A few
  chats supply most of the actions, so treat the counts as a direction and not as rates.
- **CI:** I read run records (result, duration, commit) and job durations. I opened no logs and
  re-ran nothing. The 14 green runs prove CI passed on those commits, not that main was green
  after each merge: #6, #7, #11 and #12 merged eight days after their runs.
- **Billed minutes** assume each job rounds up to a whole minute at $0.006.
- **The first-hour findings** are from #254's record. I checked the code history behind them but
  did not reproduce them.
- **I am not fully outside.** I am the same kind of model as the chats I reviewed, and their
  rulebook was loaded into mine.
- **Pull request counts** were taken at 11:46Z, before #253 and #254 merged, using UTC dates.
  "Product code" means `src/`, `web/`, `desktop/` and `sdk/`.

**What I would have run with the machine free:** the default docking run on the commit before
#103 and on the first commit, to date both blockers properly; and the release gate on the commit
before #172, to confirm it passed there. The last recorded pass is the 1.0.5 test pack on the
morning of 28 December.
