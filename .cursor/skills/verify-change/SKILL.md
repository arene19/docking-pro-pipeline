---
name: verify-change
description: Selects and runs the smallest reliable checks for changed Arene Docking files, then reports failures and residual risk. Use before finishing implementation or preparing a pull request.
disable-model-invocation: true
---

# Verify a change

1. Inspect `git status --short` and `git diff --stat`; do not alter unrelated work.
2. Classify changed files and run every applicable check:
   - Python/API/pipeline/tests: focused `PYTHONPATH=src python -m pytest <tests> -q --tb=short`.
   - SDK: `cd sdk/python && python -m pytest tests -q --tb=short`.
   - React/TypeScript/CSS: `cd web && npm run build`.
   - Tauri Rust/config: `cd desktop/src-tauri && cargo check`.
   - Shell: `bash -n <changed .sh files>`.
   - Customer packaging: focused `tests/test_customer_pack_asserts.py`; use `/verify-customer-pack` for an assembled pack.
   - Desktop launch/loopback: relevant `tests/test_*desktop*.py`; use `/debug-desktop` for a live failure.
3. Escalate when risk crosses boundaries:
   - Pipeline integration: `bash scripts/smoke_test.sh`.
   - Tier behavior: run affected tests under Academic, Pro, and Enterprise.
   - Release candidate: mirror the relevant jobs in `.github/workflows/ci.yml`.
4. Never claim an unavailable Docker, GPU, Windows, cloud, or external-infrastructure check passed.
5. Report: checks passed, checks failed, checks skipped with reason, and remaining risk.

Stop on the first meaningful failure, diagnose it, fix only if authorized, and rerun the failed check before broader checks.
