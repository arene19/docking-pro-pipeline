# Prompt: fix the tier-test findings

Start a fresh chat with this. Pass the model and effort explicitly (`xhigh`); the chat moves to Opus 5 at extra high only if the covalent diff touches `pipeline/` or `viz/`.

```
Goal: A lab on Pro or Enterprise, using only the app's screens, sees what they docked on Compounds, gets "already docked here" = yes for it, and can run a covalent docking from the Run tab. An Enterprise lab that puts e-sign, webhook, SCIM, retention or ELN settings in the pack .env gets them (today the compose drops them silently). The API schema loads, and the wording slips in the report read right.
Done when: each reproduction in the report (PR 342, branch claude/pro-enterprise-tier-test-17de46, docs/reviews/PRO-ENTERPRISE-TIER-TEST-2026-12-31.md, rows 2.23, 2.09, 4.07, 7.02-7.06, 2.25, 8.02, 8.16, 8.17, 7.04, 5.02, 6.07) is red on origin/main and green on your branch, shown by running it against containers built from your branch (scripts in docs/reviews/tier-test-2026-12-31/). One PR per finding group, no two groups touching the same files.
Don't: pipeline science (if covalent needs pipeline/ or viz/, switch to Opus 5 at extra high), licence code (so the bad-key crash loop stays), CLAUDE.md, other chats' PRs (#340, #341), the live docking-pro-api container, key values anywhere. Leave the REST-open-on-Academic finding alone.
Check it: run /verify-change on each PR (full gate before merge; --quick only mid-work); take the suite lock first.
Ask me only for: money, accounts, or a product choice; one is waiting (close REST on Academic, or change the copy).
```
