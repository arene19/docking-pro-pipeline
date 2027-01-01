# How I run this project

One page for the owner. Everything here is for a non-programmer. The chats have
their own rules in `CLAUDE.md`; this is the human half.

## The one command

```
bash scripts/merge-check.sh --ci --session <this chat's id>
```

It installs nothing and asks nothing. It checks that GitHub ran all the tests on this exact
change and they passed, builds the app the way a
customer gets it, and then walks the professor's first hour: load the demo, dock on
the settings the app ships with, and read the verdict the user would read. It ends
in one line, `PASS` or `FAIL`.

**Nothing merges unless it says PASS.** That is the whole rule. You do not have to
read the output; a chat that merges on a FAIL has broken a standing rule, and the
PR body has to say which step failed and why it does not apply.

GitHub takes about half an hour, on its own machines, so several chats can wait on it at
once. The part on this PC is about ten minutes, one chat at a time. A change that touches
only tests or review notes skips that part, and the line then says `PASS (light)`.
GitHub minutes are paid for: about 100 for each push to a pull request. If they run out,
the same command without `--ci` runs everything here and takes about 40 minutes: the test suite
runs once at each tier hosted CI tests (academic, pro, enterprise), one after another, because
CI once found four failures that exist only at the enterprise tier on a main that the gate had passed.
`--quick` runs only the fast half (the academic suite alone) and is never a pass.
The full run refuses a stale or uncommitted tree before anything runs, and says which commit it tested.

## How to ask for work

Five lines. No technical words needed.

> **Goal:** what a user should be able to do.
> **Done when:** something I can see working.
> **Don't:** what to leave alone.
> **Check it yourself:** run it the way a user would and fix what fails.
> **Come back to me only for:** money, accounts, or a choice about the product.

A real example that worked:

> Goal: a professor installs the Academic pack and gets one believable result without
> my help. Done when you go from download to exported report with no workaround. Don't
> start anything else. Check it yourself by walking it. Come back only if you need an
> account or money.

What to avoid, with the reason:

| Don't say | Why |
|---|---|
| "What else can we do?" / "I have spare usage" | It buys work nobody needed. 28 December cost about a third of the project this way. |
| "Fix everything in this document" | No finish line, so it never finishes. |
| "Make a chat to decide what to look at" | A plan about plans. Name the goal instead. |

## When a chat says it is done

Ask: **"What did you run, what happened, and what did you not check?"**

If the answer is only that it read the code or that the tests pass, it is not done.
If it ran `merge-check.sh`, it is. A chat that gives you a caveat is doing it right.

## How many chats

- **One chat building.** It owns the work and merges its own pull request.
- **At most one more reviewing**, started fresh, when the change touches the science,
  the licence, or anything a lab sees.
- More than that costs more than it finds, and they start writing to each other.

## Your own ten minutes a week

Open the app and try to do what a professor would do. You found the two worst defects
of the project this way, by asking whether anyone had actually tried it. Nothing in
this file replaces that.

## What only you can do

Money, accounts (domain, mailbox, signing certificate, AWS, Actions billing), and
deciding what the product should be. Everything else — which model, which branch, when
to merge, how to test — is the chats' to decide, and asking you about it is the error.
