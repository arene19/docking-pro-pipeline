# Cursor setup for Arene Docking

This directory gives Cursor project-specific guardrails and repeatable workflows. Product behavior remains in the normal source tree.

## Rules

- `project-context`: always-on architecture, safety, and verification defaults.
- `python-backend`: Python, API, pipeline, tier, and scientific-change guidance.
- `web-desktop`: React, Tauri, launcher, port, and WSL guidance.
- `release-safety`: customer-pack, licensing, image, and secret-handling rules.

Manage rule activation in **Customize → Rules**. Keep the project-context rule always on; let Cursor select the scoped rules from matching files.

## Skills

- `/verify-change` — run checks proportional to the files and risk changed.
- `/debug-desktop` — diagnose startup, stale UI, health, port, Docker, or WSL failures from evidence.
- `/verify-customer-pack` — validate an assembled tier pack without editing generated output.

Invoke a skill by typing its slash command in Agent chat.

## Project subagents

- `scientific-tier-reviewer` — advisory review for scientific meaning, tier gates, deterministic behavior, and tests.
- `desktop-release-investigator` — advisory diagnosis for desktop launchers, packaging, Docker, ports, and WSL.

Ask Cursor to use the named subagent, or let it delegate when the description matches. These agents diagnose and review; the main agent owns authorized edits.

## Hooks

- `guard_shell.py` denies destructive Git history/worktree operations, force pushes, and recursive deletion of protected project/data paths.
- `check_edited_file.py` runs fast Python, shell, and JSON syntax checks after Agent edits. It does not run expensive builds or Docker tests.

Hooks are configured in `hooks.json`. Use `/verify-change` for full validation.

## GitHub and Bugbot

The private GitHub repository is the source for pull requests and CI. Use Cursor's GitHub connection to inspect Actions failures and PR context.

Bugbot should be enabled only for this repository with automatic PR review. It flags issues on PR diffs; it does not replace the project skills, focused tests, or CI. Trigger a manual review by commenting `bugbot run` on a PR.

## Installed editor extensions

- Python and Pylance/Cursor Pyright
- Ruff
- Docker/Containers
- rust-analyzer
- Tauri
- Error Lens

Ruff diagnostics are useful, but do not apply broad automatic formatting to legacy files unless the requested change requires it.

## Normal completion flow

1. Reproduce or inspect the requested behavior.
2. Make the smallest source change.
3. Run `/verify-change`.
4. Use a specialist subagent when scientific/tier or desktop/release risk is involved.
5. Open a pull request and let existing CI plus Bugbot review the diff.
