# Batch 26 — Copy-paste chat prompts

Open a **new Agent chat**, paste **one** block below as the entire first message, then wait for it to finish before starting the next.

Order: **1 → 2 → 3 → 4**.

---

## CHAT 1 — copy everything below this line

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Implement Batch 26 Chat 1 — all product fixes listed below. Minimal diffs. Add focused tests where noted. Summarize what landed vs deferred at the end.

## Do NOT
- Edit AUDIT_BACKLOG.md (Chat 4 does that)
- Reopen Batch 24 (N-001–N-019), Batch 25/25.1 (NEW-001–NEW-011 + OPEN-*), E-/S- series, or any row already tagged [FIXED] / [ALREADY OK] / [WONTFIX] without file:line regression proof
- Re-fix items already OK this pass: P11-008/012/013/015, P4-017, P10-15, P2-006/016/019, P5-007, P7-015/017/018, P9-003, P3-014 complexity formula, P3-015 upsert
- Override WONTFIX unless I ask: P4-015/016/018, P10-13, P3-015 cancel cross-process, P9-013/014, P12-013
- Start Chat 2/3/4 work (UI test suite, broad test debt, backlog tagging)

## Implement ALL of these

### Ops
1. P10-11 — In scripts/verify-release.sh: when Docker is available but scripts/verify_desktop_launch.sh is missing or not executable, emit an else-warn (do not silently skip). Optional small test asserting the warning.
2. P10-07 — requirements.txt still lists bare plip while Docker installs PLIP after openbabel-wheel with pip install plip --no-build-isolation. Fix via comment + install-order docs, OR remove plip from requirements.txt with a Docker-only pointer. Do not break the Dockerfile PLIP path.

### ChimeraX / publication
3. P7-014 — In src/docking_pro/viz/chimerax_export.py: do not increment success_runs before a PNG exists; count after successful render (or split script vs render counts). Add/adjust test with mocked render failure after .cxc write.
4. P7-013 — Gate WSL GL sanitization on real WSL detection (or env override DOCKING_PRO_CHIMERAX_GL=auto|wsl|host). Do not force llvmpipe on non-WSL paths.
5. P7-016 — In publication_plots.py ADMET table: include heuristic columns / triage caption aligned with CSV heuristic_* columns and docs/SCIENTIFIC_LIMITATIONS.md. Assert in tests/test_publication_plots.py.

### Desktop
6. P9-008 — Remove unused shell:allow-execute and shell:allow-spawn from desktop/src-tauri/capabilities/default.json (Docker uses std::process::Command). Keep shell:allow-open only if used. Run cargo check if available.
7. P9-001 — Splash/startup: show elapsed time and/or health status during the 90s/180s health wait (prefer progress text). Files: desktop splash HTML + src-tauri lib.rs as needed.
8. P9-009 — Align start-desktop.sh vs start-desktop-dev.sh PATH binary discovery, OR document the intentional difference in docs/DEV_DESKTOP.md.

### Audit / run history
9. P3-017 — In workflow/run_manager.py list_run_history: set orphaned only when in_progress is NOT the live lock owner (use run_lock helpers). Test live lock vs stale in_progress.
10. P11-007 — Minimal audit closure in compliance/audit_trail.py only: add station_id + app version to per-run audit; make load station-safe; optional station_created event. NO WORM/hash-chain rewrite. Extend existing audit regression test.
11. P11-009 / P11-010 — Docs only: short ops note on shared MPLCONFIGDIR=/tmp/matplotlib and global ./runs ./results mounts + paths.rel() root fallback. No compose redesign.

### Chemistry / tier UX
12. P2-011 — Propagate multi-center stereo warnings / stereocenter summary into CSV/Excel export (not UI-only). Regression test with a multi-center ligand.
13. P5-009 — Expand upgrade_panel tier comparison table to match Feature enum / docs/TIER_COMPARISON.md. Test that customer-facing Features appear in the table data.

### Optional if time
- P5-012 RCSB 4-char PDB ID check in receptor_input.py
- P6-015 cap batch_run displayed frames (mirror results_table 500 + download-for-full)
- P2-017 SA heuristic naming/tooltip consistency

Begin implementing now. End with a short landed vs deferred list.
```

---

## CHAT 2 — copy everything below this line

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Implement Batch 26 Chat 2 — finish remaining P12-001 UI helper tests. Minimal diffs. Prefer pure helpers + mocked streamlit (st). No full Streamlit E2E.

## Do NOT
- Edit AUDIT_BACKLOG.md
- Reopen Batch 24–25.1 product bugs or Chat 1 product fixes unless you find a regression with file:line proof
- Duplicate tests for modules already covered

## Already covered — do not re-test from scratch
results_filters, structure_viewer, admet_dashboard, results_scope, batch_run,
export_panel, progress_panel, vs_metrics_panel, help_text,
ligand_detail, ligand_input, onboarding, result_previews, run_comparison,
station_selector, upgrade_panel

## Still needed — implement tests for
1. results_table — Extract a tiny pure helper (row cap / display slice / column selection) from src/docking_pro/ui/components/results_table.py and unit-test it (mock st if needed). If truly Streamlit-only with nothing extractable, document WONTFIX with evidence and add a smoke import test only.
2. receptor_input — Pure-helper tests beyond widget-key source inspection (PDB ID validation helper is ideal if Chat 1 already added P5-012).
3. complexity_panel — Runtime/unit assertions beyond source-string scans (caption/proxy wiring). Formula logic is already covered by test_complexity_estimate — focus on panel helpers/wiring.

## Rules
- One focused test file per module OR grouped tests/test_ui_*_helpers.py
- Prefer pure helpers + mocked st
- No full Streamlit E2E

Begin now. End by listing which modules are covered vs still missing.
```

---

## CHAT 3 — copy everything below this line

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Implement Batch 26 Chat 3 — high-signal test debt + remaining UI QoL. Minimal diffs. Highest-value tests first.

## Do NOT
- Edit AUDIT_BACKLOG.md
- Reopen Chat 1 product items unless regressing with file:line proof
- Boil the ocean on CI architecture

## Priority unit tests — implement
1. P2-012 — chiral SMILES round-trip via canonicalize_ligand_smiles (retain stereo)
2. P2-018 — vs_metrics NaN edges (all-positive, all-negative, zero actives) + default fraction
3. P2-020 — format_stereocenters / count_chiral_centers / multi-center warnings
4. P2-021 — ensemble scoring="worst" + GNINA best_cnn_affinity collapse
5. P2-022 — enumerate_tautomers("??") raises ValueError
6. P2-023 — WARFARIN_R_SMILES vs S are distinct / opposite CIP
7. P3-014 test-coverage row — unit tests for merge_run_defaults() and validate_pipeline_config_file()
8. P3-012 — at least one of: cache_manager.remove_csv_row, pose-glob, find_archivable_results completeness
9. P12-004 — validate_receptor() fixture PDB pass/fail (not only _parse_flex_residue)
10. P12-014 — make Protein_A PDF integration use tmp_path (no skip-on-missing workspaces/Protein_A)

## UI QoL — implement if Chat 1 did not already
11. P5-011 — sanitize user-visible errors from smiles_validator / pdb_validator / ligand_input / receptor_input (detail in logs); one redaction test
12. P5-012 — RCSB 4-char PDB ID check in receptor_input.py
13. P5-015 — split onboarding checklist into Setup vs After first run
14. P6-013 — either wire scores_df in vs_metrics_panel OR leave as-is and note WONTFIX for Chat 4
15. P6-015 — cap batch_run displayed frames like results_table (500 + download-for-full)

## Explicitly defer (do not implement unless trivial one-liner)
P12-007 conftest rewrite, P12-008 unified CI artifact, P12-009 GPU nightly, P12-010 live AWS,
P12-011 academic double pytest (optional one-liner OK), P12-015 PR cargo check,
P3-012 pre-dock filter order (perf-only), P4-011 batch size hard caps (needs product policy)

Begin now. End with landed vs deferred.
```

---

## CHAT 4 — copy everything below this line

```text
You are working in the Arene Docking repo: docking_pro_pipeline (workspace root).

## Mission
Update AUDIT_BACKLOG.md for Batch 26. Chats 1–3 should already have landed code. This chat is status/docs only unless a tag needs a one-line clarification.

## Do NOT
- Invent NEW-1xx findings
- Silently rewrite Batch 24 / Batch 25 / Batch 25.1 history
- Large product code changes (fix regressions only if you must for an accurate tag)

## Tasks
1. Tag ALREADY OK — verified 2026-07-09 on:
   P11-008, P11-012, P11-013, P11-015, P4-017, P10-15, P2-006, P2-016, P2-019,
   P5-007, P7-015, P7-017, P7-018, P9-003
   Clarify P3-014: complexity row is FIXED Batch 25.1; the separate test-coverage P3-014 row should reflect Chat 3 status if fixed.

2. Tag WONTFIX with short reasons:
   P4-015 (Academic basic PDF policy), P4-016 (air-gap unbound keys), P4-018 (FS run history),
   P10-13 (legacy archive), P3-015 cancel cross-process (documented cooperative cancel),
   P9-013 (no WebView :8000), P9-014 (keep), P12-013 (legacy isolated)
   Plus any Chat 3 explicit WONTFIX (e.g. P6-013 if left unwired).

3. Tag FIXED vYYYY-MM-DD — Batch 26 on items actually fixed in Chats 1–3. Cite files + proving tests.

4. Append a ## Batch 26 section listing FIXED items with evidence. Update the Current status snapshot (date, untagged counts, P12-001 remaining modules).

5. Hygiene note: NEW-006 / P2-007 / P5-008 / P10-06 findings-table rows are already tagged — do not duplicate work.

When done, paste: (a) Batch 26 summary bullets, (b) remaining OPEN list, (c) confirmation that snapshot + P12-001 status were updated.
```

---

## Cheat sheet

| New chat | Action |
|----------|--------|
| Chat 1 | Copy the **CHAT 1** fenced block |
| Chat 2 | Copy the **CHAT 2** fenced block |
| Chat 3 | Copy the **CHAT 3** fenced block |
| Chat 4 | Copy the **CHAT 4** fenced block (after 1–3 finish) |
