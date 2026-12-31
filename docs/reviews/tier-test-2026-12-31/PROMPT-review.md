# Prompt: review the fixes for the tier-test findings

Start a fresh chat with this, after the fix chat's PRs exist, so it does not inherit the fixer's conclusions. Pass the model and effort explicitly (`xhigh`).

```
Goal: Decide whether a lab buyer on Pro and on Enterprise, using only the screens, can now do what the fixes claim: see docked compounds on Compounds, get "already docked here", run covalent docking, have e-sign/webhook/SCIM/retention/ELN settings from the pack .env take effect, see why a mistyped or missing licence key was refused, load /openapi.json, read correct wording, and find the tier table and the code agreeing about the REST API. Try to break each fix.
Done when: one note in docs/reviews/ with a row per fix: the command you ran, what you saw, PASS/FAIL, and for every PASS the same command run red on origin/main. Also re-run the 27-route gate matrix (gate.py) and rows 6.01, 6.02, 6.04, 6.08 to show the fixes broke no gating. For the key-refusal fix, try to get a Pro or Enterprise route to answer on a missing key, a one-character-wrong key, a truncated key and an Academic start: any 200 on a paid route is a FAIL.
Don't: edit, push to or merge any fix branch or PR. Start from `git diff origin/main...<each fix branch>` and the reproduction commands in docs/reviews/tier-test-2026-12-31/, and read the fixer's PR text only after your commands have run. Leave pipeline science, CLAUDE.md, other chats' PRs and the live docking-pro-api container alone.
Check it: run /verify-change on your own note's PR (docs-only; say so).
Ask me only for: money, accounts, or a product choice.
```
