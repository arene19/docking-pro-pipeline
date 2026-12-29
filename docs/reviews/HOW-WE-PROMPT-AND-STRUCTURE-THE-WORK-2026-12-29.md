# How the work is prompted and structured

A companion to `HOW-THE-PROJECT-IS-RUN-2026-12-29.md`, which covers process, CI, product use and
cost. This one covers how the owner prompts Claude and how the chats prompt each other. Written
2026-12-29 from 268 local transcript files. Nothing was changed, and no test or container was run.

"You" means the owner. Costs are US dollars at API list prices. You are on a subscription, so
they are a yardstick and not a bill. "Since 27 December" means from 18:00 UTC that day, when the
first chat called MASTER started, to about 12:10 UTC on 29 December. That period cost **$1,620**.

## The answer

**Your short prompts are fine. What is missing is the goal, and there is too much machinery between
you and the work.**

1. **The goal does not reach the chats.** You stated it well once, to one chat, on 27 December. The
   600-line rulebook every chat loads never says what the project is trying to achieve. So "find more
   to do" kept beating "get the professor through the first hour".
2. **The master role costs more than it returns.** The six master chats took 30 % of usage. About
   half of that went on turns that merged no code, started no chat and answered no question of yours.
3. **It also delayed the one thing that mattered, twice.** On 27 December you asked whether anyone had
   really tested the whole app. That test was put off for 38 hours. On 29 December you said "Yes, A5
   first" at 09:36, and it started at 11:05, after you had said it again. It then found two defects that
   block the beta.

## What to change this week, in order

| # | Change | Why | Effect |
|---|---|---|---|
| 1 | **Put the goal at the top of `CLAUDE.md`**: three lines, including what not to work on | Chats cannot aim at what they were not told | Fewer wrong tasks. The largest effect, and the hardest to measure |
| 2 | **Build the one-command merge gate** the first review asked for | Change 3 is unsafe without it | Replaces most of what the master checks by hand |
| 3 | **Then retire the master.** One chat builds and merges its own work after the gate passes. At most one other chat reviews | See section 3 | Up to 30 % of usage, and hours of waiting |
| 4 | **Start every chat on the newest model**, and let the app switch if it is flagged | It already switches by itself. Masters are written into the rulebook as Opus 5 | Up to $480 of the $1,620 |
| 5 | **Use a subagent for anything that only reads** | A session starts about twice as heavy, and a master often may not start one | Perhaps $1 to $5 instead of $12 to $26 for a read-only review |
| 6 | **Cut briefs to about 250 words** and stop restating the rulebook | Saying a rule twice bought nothing I could measure | Smaller saving, and fewer stale facts passed on |

Changes 3 and 4 overlap, so do not add them up. **Keep MASTER 6 until the two beta fixes are merged.**
Swapping the arrangement in the middle of those would cost more than it saves.

**Text for the top of `CLAUDE.md`, to edit as you like:**

> **Goal:** one professor installs the Academic pack and gets a believable docking result without
> help. Until that has passed twice from a clean install, work only on what stops it.
> **Not now:** new features, new review sweeps, and edits to this file other than deletions.

## 1. How you prompt

**What you actually send.** Leaving out prompts another chat wrote for you to paste, and text the app
fills in, I count 691 messages from you since 5 December. The median is **6 words**. All of them
together come to about 7,900 words.

| Kind of message | Share of 751, including pasted and app text |
|---|---|
| Approvals, short orders and clicked buttons | 34 % |
| Goals, questions and real instructions | 31 % |
| "Make a new chat", "hand over", "write me a prompt" | 10 % |
| "What is left?", "how long?" | 9 % |
| "Continue", mostly after a limit or a crash | 5 % |
| The rest: pasted prompts, app text, off-project | 12 % |

Since 27 December you wrote about 2,700 words. The chats sent each other about **301,000**. You are
not the source of the volume.

### Two that worked

> "Read docs/reviews/00-summary.md and do PR 5 on a new chat"

You sent this form for PRs 2, 4, 5 and 7 of the fix plan on 14 December. The chats that built PRs 5 to
9 cost **$5 to $11** each and opened their pull requests the same day. All five are merged. It worked
because a file already held the specification, each task was small, and each chat did one thing. The
chat you typed it into added a brief of 760 to 900 words, so a dozen words from you were enough. The
fix batches of 28 December cost $24 to $70 each. That is not like for like: they were larger, and some
of the 14 December pull requests waited eight days and needed a separate chat to merge them.

> "really? we tested every part of the app to see if it works,if the science is good,they work
> together,they dont crash,stuff like that?" (27 December, 20:58)

**This is the best message in the record.** A chat had just told you that what stood between you and
selling was a domain, a certificate and some accounts. You doubted it, and you were right. Within a minute
a chat was running to use the app as a lab would. Then the structure took over. The first master told it
to wait for the machine, then deferred it, and it was archived. A narrower install test ran the next
morning, without the app's screens. The rest reached the review agenda in fifth place. The walk you had
asked for began 38 hours later and found the blockers.

So trust that instinct, and do not let the question go. Asking "has that test run yet?" the next day would
probably have found the blockers a day sooner.

### One that cost you

> "create other chats to look at other stuff,you create a review chat to decide what to look at"
> (28 December, 22:01)

It has no goal, no limit and no finish line. The three chats it started cost **$46**. One of them
wrote a review agenda, now 1,081 lines, that put the professor's first hour fifth. Two more agenda
items ran next, for $43. The first hour started 13 hours after your message. It cost $33 and
found both beta blockers in under an hour.

It was one of a family. Five times between 27 December 20:52 and 28 December 09:46 you said you had
usage to spare and asked what else could be done. 28 December became the most expensive day of the
project, at $1,212 of $3,774. Some of that was well spent: the first review rates two of those sweeps
as good value. But spare usage is not a reason to start work, because each result still has to be
checked, and there is one machine to check it on.

The master shares the blame. A good one would have answered: "Nobody has walked
through the app's screens yet, and you asked for that yesterday. I suggest only that."

**The better version:**

> Goal: a professor can install the Academic pack and get one believable result without my help.
> Use one chat. Build the pack, go through it as the professor would, and fix only what stops them.
> Repeat until one clean run passes. Start nothing else. Tell me when it passes, or if you need
> money or an account.

That is five parts: **goal, how many chats, what counts as done, what not to do, when to come back to
you.** You do not need technical detail. When you do have spare usage, add "do nothing extra".

### What you keep having to repeat

| You said | How often | What would stop it |
|---|---|---|
| Hand over, or make a new chat | 60 messages on 16 days | One task per chat, with the task in a file |
| Use this model, not that one | 21 on 9 days | Change 4 |
| "You decide", "whichever is best" | 17 on 9 days | Keep saying it. Add the goal, so there is something to decide by |
| Explain it simply | 13 on 9 days | Nothing written so far has worked. See below |
| Stop asking me for permission | on 7 days, 14 to 28 December | Mostly solved by a committed rule on 27 December. The last time, the app's own safety check had blocked a merge and a new chat, and no rule can change that |

**An instruction given in a chat dies with that chat.** "Stop asking" had to be repeated for two
weeks, until it was written into the file every chat loads. Say it once, then say "put that in
CLAUDE.md".

**But only some instructions work even there.** Rules that name one visible action are followed. Rules
that ask for restraint are not. Your own reply limit of "under 6 lines" has loaded into every chat
since 26 December. Closing replies to you have a median of **236 words with that rule loaded (124
replies) and 230 without it (535)**. The rulebook line telling chats not to narrate every message did
no better: 386 words with it, 328 without. You noticed: "these replies are so long you keep forgeting
the short reply rule" (28 December, 21:37). For this, try the app's output style setting instead of
another sentence. I have not tested that.

## 2. Briefs and handovers

**Briefs restate the rulebook, and it buys nothing I can measure.** Since the rulebook began, 57 briefs
used 58,000 words, with a median of 992. All 57 restate the git and merge rules, 52 restate
the machine rules, and 49 say who to report to. About 28 % of the words are in sentences on a
rulebook topic. That is my pattern match, not a close reading.

Many briefs also open with "read `CLAUDE.md` from `origin/main` in full". The app has already loaded
it. **46 of 49 new chats began with exactly the version on main at that moment.** Even so, 22 of 36
chats read large parts of it again. The copy does go stale later: about two thirds of model calls ran
on a rulebook at least one version old. The usual gap was one version, so it rarely matters.

### Does saying a rule twice help? A sharper test

The first review counted rule-following before and after each rule reached main, and warned that the
comparison was fragile. The transcripts allow a better one, because **they record the exact rulebook
text each chat had loaded**. So each action can be sorted by whether that chat had the rule in its
rulebook, in a message or brief, in both, or in neither.

| Rule | Neither | Message only | Rulebook only | Both |
|---|---|---|---|---|
| Replace files through a temporary copy | 44/394 (11 %) | 65/71 (92 %) | 101/142 (71 %) | 14/14 |
| Read exit status safely | 45/77 (58 %) | 13/14 (93 %) | 160/170 (94 %) | 51/51 |
| Lock owner file by helper | 4/35 (11 %) | 7/9 (78 %) | 9/9 | 12/12 |
| Name every container | 83/210 (40 %) | 15/73 (21 %) | 12/12 | 8/11 (73 %) |
| Set the effort level | 8/22 (36 %) | 16/18 (89 %) | no cases | 29/30 (97 %) |
| Name the model | 7/47 (15 %) | 2/3 | no cases | 18/20 (90 %) |

- **The rulebook alone does the job.** For the four rules that can be tested, the gap between
  "rulebook only" and "neither" stays above zero when I resample whole chats: at least +19 points in
  every case. This supports the first review's conclusion with better evidence.
- **Having both is not clearly better than having one.** "Both" is higher for two rules, level for one
  and lower for one. Those cells hold one to four chats each, so this is weak evidence.
- **It is still not a trial.** "Neither" is mostly earlier work. I looked for chats with and without a
  rule working in the same hours, which would settle it. There were almost none, because chats
  restart so often. The one usable overlap, exit status, showed no difference: 9 of 9 without the rule,
  105 of 108 with it. So some of the improvement was happening anyway.

### Handovers are cheap. Wrong facts in them are not

I expected to find new masters working everything out again. They do re-check, but it costs only
**$2 to $3 and 3 to 7 minutes** before the first useful act. That is worth keeping, because it catches
errors:

- **MASTER 6's brief listed A1 as open when it was closed, and named the wrong branches for A11.** Ten
  minutes of checking found both (#236).
- **The number of merged pull requests was wrong in three briefs, this review's included.** "187+" was
  in MASTER 6's own brief, when the real figure was 232. MASTER 6 then wrote the right number in five
  drafts, and went back to "187+" and "~190" for the two reviews. The real figure was then 255. One `gh`
  command answers it.
- **Two masters each "verified" that the signing key was not on this machine.** Both looked in the same
  wrong place. It was there.

**What a brief should be.** The best recent one is the guided-wizard fix, whose task part is 521 words:
what is broken, the measurements, the decision to make and the choices, what to leave alone, and what
done looks like. Use that shape, aim for half the length, and leave the rules to the rulebook. Never put a
number in a brief that a command can give. Put the command in.

## 3. The master role, priced

| What the master's turn achieved | Turns | Cost | Share |
|---|---|---|---|
| Only sent messages to other chats | 116 | $127 | 26 % |
| Started or proposed a chat | 32 | $88 | 18 % |
| Merged product code | 29 | $65 | 13 % |
| Merged documents or rules only | 25 | $47 | 10 % |
| Merged tests or scripts only | 10 | $46 | 10 % |
| Answered you | 49 | $43 | 9 % |
| Wrote its own commit or pull request | 19 | $33 | 7 % |
| Nothing visible | 53 | $20 | 4 % |
| Merged something I could not classify | 9 | $12 | 3 % |

Total: **$481 of $1,620**. I would call merging code, starting chats and answering you load-bearing. That
is **about half**. Another 47 % is messages, paperwork and nothing. Some messages carried real
decisions, so half is a low estimate.

**What the masters caught.** This is the best argument for keeping one. I searched their 387 messages to
other chats for a stopped merge and read the matches. The clear cases: #115 would have broken the
release check, two licence branches collided in 14 files, and #155 and #161 had changed after they were
tested. All of that is real. All of it is also something a script can check, so the merge gate has to
cover those three cases before the master goes. I read the matching sentences and not every message, so
there may be more.

**The delay.** From 27 December to the end of the 28th, a worker's pull request waited a median of
**96 minutes** for a master to merge it (52 pull requests). In the five days before that, chats merging
their own work took **17 minutes** (47). Part of the gap is batched testing on one machine, which would
exist without a master.

### Ninety minutes on 29 December

- **09:36** MASTER 4 asks if the professor's first hour should jump the queue. You answer "Yes, A5 first".
- **09:38** MASTER 4 passes it to MASTER 5. You have just told MASTER 5 to hand over to MASTER 6.
- **09:45** MASTER 5 passes it on as "unconfirmed", because a rule forbids trusting relayed instructions.
- **09:47** MASTER 6 drafts the task. The app has just blocked it from starting a different chat, so it
  makes this one **a card that waits for your click**. It makes the same card again at 10:08 and 10:23.
- **09:47 to 11:04** MASTER 6 spends $30. Twelve pull requests merge. Two are real fixes from another
  chat. The other ten change only `CLAUDE.md` and review documents.
- **10:47** You ask for a summary. It opens "**Nothing is wrong with the product**". It adds that no pack
  has ever been built and installed here, which is also wrong: #134 records a clean install from a pack
  the day before. It does tell you to click the card.
- **11:04** You say "Start A5". By 11:52 there are two confirmed beta blockers.

Every chat followed its rules. The structure produced the delay.

**The app is built against this role.** It lets a chat start another only on your own words. A master
mostly wakes because another chat wrote to it, and those starts are refused. Since 27 December, three were
refused for exactly that reason and three more by the permission check. Thirteen became cards that
waited for a click. The rulebook promises "act, don't ask", and here the app does not allow it.

**Verdict: absent, once the merge gate exists.** Holding the queue is a file. Sharing the machine is a
lock script. Checking before a merge is the gate. What remains is asking you about money and accounts,
which the building chat can do. If you want a coordinator at all, make it yourself plus one list.

## 4. Subagents

A subagent is a helper that a chat starts for itself. It reads in its own space and returns only its
conclusion. Your click is not needed, and its reading does not fill the parent chat.

**The project used them once in earnest, and it worked.** On 13 December, 38 subagents did most of the
reading for the 16-area review. They cost **$50**, with a median of $0.88 and one to three minutes of
work each. The whole review came to about $130 by my count, for 159 findings. Since 27 December there
have been **six**, all to look up web pages. The rulebook never mentions them.

| Would have been a good subagent | What it cost as a session |
|---|---|
| Read-only review of #112 to #117 | $12 |
| Deciding what to review next | $26 |
| Rebuilding the findings tracker (A6) | $16 |
| A master reading diffs, logs and long lists before a merge | about $60 of carrying cost |

The first three are my judgement from their call records: mostly reading, one written answer.

**Sessions that earned themselves:** the first-hour walk, licence hardening, the interface redesign you
steered, and the two beta fixes. Each was long, needed the machine or your steering, and ended in its own
pull request.

**Rule of thumb:** if it changes no code and ends in an answer, use a subagent. If it ends in a pull
request, use a session. Do not swap ten sessions for ten subagents. The gain is a clean parent chat,
not more parallel work.

## 5. What fills a chat

Chats run until the app has to summarise them. Since 27 December, 29 of 51 chats hit that point, 58 times
in all. **A master fills its whole window in about 56 minutes of activity**, and a worker in 46. After a
summary, the chat restarts already about a third full.

| Share of the cost of carrying context | Masters | Workers |
|---|---|---|
| Fixed text: app instructions and tool definitions | 33 % | 38 % |
| The chat's own earlier writing and thinking | 26 % | 25 % |
| Command output and file reads, all kinds | about 19 % | about 25 % |
| Kept through a summary, plus the summary | 12 % | 6 % |
| Rulebook and memory files | 7 % | 5 % |
| Messages from other chats | 3 % | 1 % |

- **A third is fixed text you never see**, about 78,000 tokens in a new chat before any work.
- **The first review's tip needs a correction.** It suggested removing three literature-search services
  from the roughly 23,000 tokens of add-on tools. Those three are only listed, not loaded, and I
  estimate they cost about 3,000. The big items in my own chat are the built-in browser and the
  artifact publisher, at 43,000 of 123,000 characters of tool definitions. Turn those off for coding
  chats if the settings allow it. I did not check whether they do.
- **Re-reading history beyond 200,000 tokens cost $216.** Ending a chat when its task ends avoids most
  of that.
- **A master writes a lot that nobody reads.** MASTERS 2 to 6 wrote a median of 313 to 585 words each
  time another chat woke them.
- **Chats re-read files.** Just over half of sizeable file reads touched a file that chat had already
  opened. Often it was a different part, so not all of that is waste.

## 6. The levers, and where they conflict

**These cut tokens and should cost little accuracy:**

1. No master, once the gate covers what the masters caught: up to $481.
2. Newest model by default. At its prices the masters would have cost $257 instead of $481. Other chats
   that never touched `pipeline/` or `viz/` would have saved another $256. This assumes the same number of
   tokens and no flags, so it is an upper limit.
3. Subagents for reading, shorter briefs, one task per chat, fewer tools loaded.

On the model: the current rule sorts by which files change. The records show something else. The safety
filter also stopped a master, a review-planning chat and the first-hour walk, none of which was
editing those folders. So nobody can predict it from the task. The app switches to Opus 5 by itself when
it happens. Start new, and let it.

**These cut mistakes:**

1. Using the product. $33 found 16 problems, two of them blockers.
2. Showing a test fail without the fix.
3. A second reader for pipeline and licence code.
4. A new master re-checking its brief. $2 to $3 is a bargain.

**Where they conflict.** Verification costs tokens, and this project verifies everything equally hard.
That is the mistake, not the verifying. On 29 December, from 10:25 to 11:04, MASTER 6 and one worker
spent **$21** and five merges, mostly on correcting sentences about search commands. Several corrections
needed a correction of their own. Meanwhile "Nothing is wrong with the product" went to you unchecked.

So choose what gets checked:

- **Always check by running it:** anything a lab will see, any number you publish, and anything that
  cannot be undone.
- **Check once, cheaply:** facts in a brief. One command each.
- **Do not check. Delete:** sentences about how the project works. A wrong sentence that is gone cannot
  mislead anyone, and the project's own correction loops keep adding new errors.

**Cuts I would not make:** the failing-test step, the second reader on pipeline and licence code, or high
effort on pipeline work. High effort on document edits is worth trying to lower, but I have no
measurement of what that does to quality.

## 7. How an engineer at Anthropic would run it

**Read this as informed opinion.** I am a Claude model. I cannot see how Anthropic's engineers work day to
day. What follows combines Anthropic's published guidance, linked, with my own judgement, marked.

| | Here | There |
|---|---|---|
| Chats at once | Up to nine working, one coordinating | One building, sometimes a second reviewing. *Judgement.* The docs describe a [writer and reviewer pair](https://code.claude.com/docs/en/best-practices) |
| Coordination | A chat | The engineer, plus an issue list. *Judgement* |
| Checking | Prose rules, a second chat, corrections | [A check Claude can run that passes or fails](https://code.claude.com/docs/en/best-practices) |
| A rule that must never break | A sentence in capitals | [A hook, which runs every time](https://code.claude.com/docs/en/best-practices) |
| Rulebook | 606 lines | [Under 200 lines](https://code.claude.com/docs/en/costs) |
| Wide reading | A new session | [A subagent that returns a summary](https://code.claude.com/docs/en/sub-agents) |
| End of a task | Keep going until the chat is full | [Clear between unrelated tasks](https://code.claude.com/docs/en/costs) |
| Starting point | An agenda of reviews | The user's problem. *Judgement* |

Anthropic's own account of building a [multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system)
says such systems use about 15 times the tokens of a chat. It adds that most coding work suits them less
well than research does, because the parts depend on each other. That describes this project's master and
workers closely.

**Bluntly:** they would find this setup impressive and would not use it. They would look at more than 250 merged
pull requests and nobody outside using the app, and ask why the professor does not have it yet. They would delete most
of the rulebook, keep the reproduce-then-fix habit, write the gate script in an afternoon, and spend
the rest of the week being the professor.

**What they would envy** is the honesty. Retractions are published, negative results are kept, and
tests are shown to fail. Keep that, and point it at the product.

## Where I differ from the first review

I agree with its main conclusions. Four differences:

- **Literature tools:** a small saving, not the main one (section 5).
- **Subagents:** it does not mention that the 13 December review, its best source of findings, ran on them.
- **Rule-following:** it said advice cannot be scored. The two brevity rules can, and they had no visible effect.
- **"Almost nobody uses the product":** true of the app, but one outside request has been served. On 9
  December you had a chat dock molecules for someone else. It worked from the command line and drew the
  charts and figures with scripts of its own. It never opened the app's screens. What that person asked
  for, comparison charts and interaction figures, is real evidence of what a user wants.

## How I measured this, and what could be wrong

- **Your messages** are the ones the app itself marks as human. Clicks on suggested buttons count as
  messages. Categories come from word patterns and I read the results, so expect a few errors.
  The first version of this document missed about 75 messages you typed while a chat was still working.
  The author of the first review spotted that. The counts here include them.
- **Costs** count each model call once, at Anthropic's published prices. Deleted transcripts are missing.
- **Master turns** are sorted by their most valuable visible action. A turn that did two things counts once.
- **"In a message"** means the rule's key words appeared in something the chat received. That includes
  discussion of the rule as well as instructions to follow it.
- **Context shares** come from how much each call grew, split by the size of what arrived. Fixed text is
  measured at each chat's first call. Good to a few points, not better.
- **Merge delay** needs a pull request whose creating and merging commands I could both find:
  222 of the 257 merged when I measured.
- **The $46, $43 and $33** are whole-chat costs.
- **I am not neutral.** The master I am reviewing wrote my brief, and the rulebook is loaded in me. This
  review also adds one more document to a project I am telling to write fewer.

**Not done:** I ran nothing on the shared machine. The test that would settle the rulebook question is the
controlled trial the first review describes. Do it after the beta, if at all.

The scripts are in the shared notes folder, under `prompting-review/`.
