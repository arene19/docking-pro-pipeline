# Two bodies of unverified work, re-checked against main (2027-01-02)

`TREE-STAMP path=.../.claude/worktrees/verify-66 head=205dff24d12b branch=DETACHED
origin_main=205dff24d12b behind=0 ahead=0 dirty=0 fetched=2027-01-01T22:04:45Z`

Everything below was read and run from a detached worktree of `origin/main` at **`205dff2`**
(the merge of #369). Where a probe was first run at `55facb0` (the merge of #364) the row says
so; the six commits between the two touch only `scripts/merge-check.sh`,
`tests/test_merge_check.py`, `tests/test_tree_stamp.py`, `.claude/skills/verify-change/SKILL.md`
and `docs/HOW-I-RUN-THIS.md` (`git diff --stat 55facb0 origin/main`), and every such probe is
named with the file it reads so a reader can see the two sets do not overlap — except row #273,
whose subject *is* `SKILL.md`, and which was re-run at `205dff2`.

**Nothing here was fixed.** This is a survey of what is real, so the owner can choose what to fix.
No suite lock was taken and no container was started, and none was needed: a detached worktree and `git grep` answer most of this.

## The answer in one paragraph

Of the **44 triage rows**, 4 are live in full, 6 are part-fixed with a named remainder still
present, 33 are closed on main (fixed, or settled by an owner decision), and 1 could not be
reproduced and reads as wrong. **47 of the 359 merged PR bodies record no verification at all**;
the table here covers the union of those 47 and the brief's list of 25, **54 PRs**, of which
9 have a test that this pass showed going red without the change, 4 changed code and have
nothing covering it, and 41 changed only documents or notes and have nothing asserting what they
changed. The brief's list of 25 does not survive re-derivation: 7 of the 25 do record a test
or a result in the body, and 29 merged PRs that record none are missing from it.

**The one finding that is not a bookkeeping result:** PR #335 added the tree-stamp rule to
`CLAUDE.md` and its test goes red if the rule's command or flags are corrupted, but stays
**green if the rule is deleted**. Shown below under PR #335.

---

# Part 1 — the 44 triage rows

## Where the 44 come from

The list was re-derived, not taken from the brief:

```
awk -F'|' '/^\| #[0-9]/ {gsub(/^ +| +$/,"",$4); if ($4 ~ /^live but not fixed/) c++} END {print c}' \
  docs/reviews/UNCHECKED-PR-AUDIT-2026-12-31.md
```
```
44
```

Control, the same instrument without the filter: `178` rows in that table, so it can find the
other verdict classes too. The row ids are PR numbers in that audit:
#1 #3 #6 #11 #15 #20 #23 #26 #32 #45 #52 #54 #64 #72 #74 #75 #76 #85 #87 #88 #94 #104 #105 #116
#125 #126 #142 #155 #159 #165 #169 #172 #178 #219 #229 #252 #254 #273 #274 #292 #298 #304 #305
#306.

**The brief I was given understated this body of work as well.** It said three rows were fixed in
PR #364 (#6, #26, #52). #364 is the merge that was main's head when this pass started, and its own
ledger (`docs/reviews/KNOWN-PROBLEMS-TRIAGE-2027-01-01.md`) claims about thirty. The table below
is a check of the tree, not of either document.

## Verdicts

| Row | Verdict on `205dff2` | Command | What it printed |
|---|---|---|---|
| #1 | **part-fixed; remainder live** | `git grep -n 'PLIP\|ADMET' -- scripts/verify_pipeline_e2e.py` then `git grep -n -A30 '_write_scrubbed_env_template()' -- scripts/update-customer.sh` | The assertion half is gated: `def _licenses_plip_and_admet` asks `manager.is_feature_enabled(Feature.PLIP)`. The pack half is **live**: `local src=".env.customer.${tier}"` / `if [[ ! -f "${src}" ]]; then return 0; fi` — a silent skip. Those files are gitignored, so they exist only in the main checkout: `ls -la "$MAIN"/.env.customer*` lists academic, pro, enterprise; control `.env.customer.NOPE` absent. A pack built from a worktree therefore ships no `.env.customer.template`. |
| #3 | **part-fixed; remainder live by decision** | `git grep -rn 'H-bond candidate' -- web/src src/docking_pro/export` and `git grep -rn 'Hydrogen Bonds' -- src/` and `git grep -rn 'H_Bond_Residues' -- src/` | Fixed: `web/src/components/PlipDetailCard.tsx` carries `"H-bond candidate (donor–acceptor ≤ 4.1 Å)"`, `src/docking_pro/export/pdf_export.py` the ASCII form. Still present, left on purpose: `src/docking_pro/pipeline/analysis.py` pairs `("H-bond", "H_Bond_Residues")` (a stored-data change), and `src/docking_pro/viz/publication_plots.py` labels its series `"Hydrogen Bonds"`. |
| #6 | closed | `git grep -n 'more negative = stronger\|higher = stronger' -- web/src` | `ResultsOverviewPanel.tsx` now branches: `"...(higher = stronger)."` / `"...(lower / more negative = stronger)."`, with `web/src/components/affinityCaption.test.ts` asserting both. Control: `stronger` appears 2× in the panel, 5× in the test. |
| #11 | closed | `git grep -n 'init_poolmanager\|proxy_manager_for' -- src/docking_pro` | `src/docking_pro/integrations/safe_http.py` overrides **both** `init_poolmanager` and `proxy_manager_for`. |
| #15 | closed | `git grep -rn 'could not be removed' -- web/src desktop` and `git grep -n 'timeout' -- desktop/src-tauri/src/` | `web/src/Layout.tsx` sets the notice and `web/src/pages/LoginPage.test.tsx` asserts it renders. Rust side: `SESSION_HTTP_TIMEOUT` and `HEALTH_PROBE_TIMEOUT` on every `ureq` call. **Caveat: no `cargo` ran here.** |
| #20 | **LIVE — reproduced** | `python -I docs/reviews/verification-66-2027-01-02/repro/repro_20_23a.py .` | `no pdb_id (the defect): KeyError(KeyError('pdb_id'))`; control `pdb_id present: returned (0, 0) -> NO ERROR`. The source is `raw_crystal_pdb = raw_dir / f"{target_info['pdb_id']}.pdb"` — a bracket lookup one line above `target_info.get("native_ligand_resname")`. |
| #23 | **(a) LIVE — reproduced; (b) closed** | same script; `git grep -rn -A18 'def latest_run_id' -- src/` | (a) `_default_receptor_pdb('T1') -> T10_A_protonated.pdb`, both when T1 has no file **and when it does** (`"0"` sorts before `"_"`). Controls: `(empty)` when nothing matches, `T1_A_protonated.pdb` when only T1 exists. (b) `workflow/results_view.py` now returns "the newest run that COMPLETED, or None". |
| #26 | closed | `git grep -n -A4 -B4 'thread.start()' -- src/docking_pro/api/batch_routes.py` | `thread.start()` then `worker.launched = True`, with the reason in a comment. |
| #32 | closed | `git grep -n -A1 '#\[test\]' -- desktop/src-tauri/src/oauth_callback.rs` | A test named `a_stray_callback_with_a_code_but_no_state_does_not_end_sign_in()` exists, beside `a_stray_request_does_not_end_sign_in()` and `a_wrong_state_callback_does_not_end_sign_in()`. **Caveat: no `cargo` ran here.** |
| #45 | **LIVE — reproduced** | `python -I docs/reviews/verification-66-2027-01-02/repro/repro_45.py .` | `serial big.png=(3558, 1457) small.png=(1608, 1458)` / `concurrent big.png=(3318, 1380) small.png=(3318, 1380)` — under two threads both files get **the same** figure. 10 rows and 2 rows give different widths, which is what makes the swap visible. `analysis.py` still calls `plt.subplots` / `plt.savefig` / `plt.close` in four places. |
| #52 | closed | `git grep -n 'user_source' -- src/docking_pro` | `compliance/audit_events.py`: `fieldnames = ["recorded_at", "event_type", "user", "user_source", "detail"]`. (Neither the audit row nor mine names a path; the brief I was handed said `audit_events.py`, and the file is `compliance/audit_events.py`. The first grep I ran, at `api/audit_events.py`, returned nothing.) |
| #54 | closed | `git grep -rn 'audit_runs_missing_their_log\|runs_missing_audit_log' -- src/ web/src/ tests/` | `api/admin_routes.py` calls it and returns `"runs_missing_audit_log"`; `web/src/pages/AdminPage.tsx` shows `missingLogWarning(...)`; `tests/test_admin_station_rbac.py` and `tests/test_audit_trail_team_anchor.py` cover it. |
| #64 | closed | `git grep -rn 'time.sleep' -- tests/test_webhooks.py` | `_REAL_SLEEP = _time.sleep` is captured before any test patches it, with the reason in a comment. |
| #72 | closed | `sed -n '115,132p' scripts/release.sh` | `if [[ -z "${PROMOTE}" && "${PULL}" -ne 1 ]]; then` guards the window check, comment naming #72. |
| #74 | closed (F1 fixed, F2 unchanged by the owner's decision) | `sed -n '460,500p' src/docking_pro/api/report_routes.py` | `local_names()` now includes `_config_ligands()` beside the on-disk scans. F2: `len(n) >= 3` is still the filter, which is what the owner asked to keep. |
| #75 | **part-fixed; remainder live** | `git grep -rn 'gzip\|MAX_BODY_BYTES' -- infra/reports/` | Fixed: `zlib.decompressobj(16 + zlib.MAX_WBITS)` with `inflater.decompress(raw, MAX_BODY_BYTES + 1)` and an `unconsumed_tail` check. Still open, and the repo says so itself — `infra/reports/README.md`: "`inputs_attached` is recorded, but a report that attaches input files still needs a presigned upload". `ReservedConcurrentExecutions` needs AWS (owner). |
| #76 | closed | `git grep -n 'manifest_url' -- scripts/release.sh` | `manifest["manifest_url"] = sys.argv[2]` beside `manifest["channel"] = "stable"`, with the reason in a comment. |
| #85 | closed | `git grep -n 'node-version' -- .github` | `.github/actions/build-image/action.yml` pins `'24'`, as `ci.yml` does twice. |
| #87 | closed | `git grep -n -A25 'def apply' -- src/docking_pro/updates/client.py`; `sed -n '409,465p' src/docking_pro/updates/client.py`; `python -I -c "import http.client as h; print(issubclass(h.IncompleteRead, h.HTTPException))"` | Rollback: `except Exception as exc:  # noqa: BLE001 - a failed start is an unhealthy start (#87)` followed by a restart of the previous layer. Truncated download: `download_payload` catches `http.client.HTTPException`, and `IncompleteRead<=HTTPException: True` (control `TypeError<=HTTPException: False`). CDN redirect: `_is_github_host` allows `*.githubusercontent.com` over HTTPS — the owner's security choice, not a silent widening. |
| #88 | closed | `sed -n '630,655p' web/src/pages/FirstRunPage.tsx` | The "Preparing your docking project…" branch now renders `{(error \|\| savedStationUnlisted) && <Link to="/stations">Choose or create a project</Link>}`, and the missing-station branch above it has `<Link to="/stations">Open Projects</Link>`. |
| #94 | closed | `sed -n '15,35p' scripts/check-ui-everywhere.ps1` | `Invoke-Native` sets `$ErrorActionPreference = "Continue"` around `& $Block 2>$null` and restores it in `finally`, comment naming #94. |
| #104 | closed | same as #85 | same. |
| #105 | closed | `git grep -n 'git -C\|stash' -- .claude/hooks/git_guard.py`; `python -I .claude/hooks/test_git_guard.py` | The guard normalises global options between `git` and the subcommand; its own test suite passes, and the settings line reads `"matcher": "Bash\|PowerShell"`. Red control under Part 2, PR #105. |
| #116 | **LIVE — owner-only** | `gh api repos/arene19/docking-pro-releases/releases --jq 'length'` | `{"message":"Not Found", ... "status":"404"}` / `gh: Not Found (HTTP 404)`. No release exists to answer an update check. Nothing in the code can close this. |
| #125 | **LIVE — confirmed with a control** | `sed -n '1025,1050p' src/docking_pro/pipeline/orchestrator.py` and a window probe over that file | The tier gate `if tier_manager.is_feature_enabled(Feature.TAUTOMER_ENUM) and workflow_cfg.get("tautomer_enum", False):` drops a refused request with nothing said. The probe asks whether each `*_requested` name sits within 800 characters of an `add_run_warning`: `tautomers_requested ... near-window has add_run_warning: False`, control `stereoisomers_requested ... True`. The Streamlit half is unchanged for the reasons recorded in the triage. |
| #126 | closed | `git grep -n 'cpu_source' -- src/ tests/` | `workflow/run_manager.py`: `"cpu_source": "docking_params.n_cpu" if pinned else "all_cores"`, with four `cpu_source` assertions in `tests/test_manifest_execution.py`. |
| #142 | closed | `git grep -n '_stereo_export_fields' -- src/` | `report_export.py`: `_stereo_export_fields(species_smiles or smiles or None)` — the docked species first. |
| #155 | closed | `grep -n 'superseded\|must not be quoted' docs/validation/2026-12-28-levers-tuning/README.md` | "they are the superseded superimposing (`GetBestRMS`) values described above and must not be quoted." The JSON files are untouched, which is what was approved. |
| #159 | closed | flattened whole-file grep over `docs/VALIDATION_FOR_LABS.md` (`tr -d '\r' \| tr '\n' ' ' \| tr -s ' '`) for each retired phrase | `strongest claim`: **0**. `on every code change the build fails`: **0**. Control `redocking floors`: **1**. The replacement paragraph names the set and the date. |
| #165 | closed | `grep -ni 'rdkit' docs/IQOQ_RUNBOOK.md` | "A missing RDKit is a **fail**, never a skip." `tests/test_iqoq_critical_packages.py` exists and records that FastAPI stays a skip on purpose, which settles the skip-count half. |
| #169 | closed | `sed -n '467,530p' src/docking_pro/db/workspace_db.py` | `if entitlements.limits_unknown:` raises `PermissionError("License seat limit cannot be determined: ...")`, comment: "An unreadable quota is unknown, not unlimited". |
| #172 | **part-fixed; remainder narrowed to one file** | `git grep -rn 'first_run_licence_notice' -- src/ tests/`; `git grep -rniE 'DOCKING_PRO_TIER[^.]{0,80}(grants\|unlocks\|enables\|sets the tier)' -- .` | Banner fixed, with five references to `first_run_licence_notice` in `tests/test_license_status.py`. The "stale wording" sibling is **not** unswept: every hit in `scripts/` and `src/` reads "grants no tier" / "grants nothing". **One genuine stale claim survives**, in `AUDIT_BACKLOG.md`: "`DOCKING_PRO_TIER` env alone grants Pro/Enterprise — **honor system**". That is a backlog record of a past state; it ships in no pack. |
| #178 | closed | `git grep -n 'enable_flexible\|force_reprotonation\|report_current_only' -- src/docking_pro/api/server.py` | All three resolve through `_run_flag(payload.X, workflow, "run_X", <default>)` on the single-job route, the recovery path and the batch path; the request fields default to `None`. |
| #219 | closed | `git grep -n '_HERE=' -- scripts/release.sh scripts/update-customer.sh scripts/generate-customer-license.sh` | All three: `_HERE="$(cd "$(dirname "$0")" && pwd)"`, each sourcing `"${_HERE}/lib/maintenance_window.sh"`. |
| #229 | closed | `git grep -rniE 'thirty-one\|31 flags' -- tests/ scripts/` | **0 hits.** Control: `flag` appears 38× in `tests/test_documented_flags_exist.py`, so the grep can find something in the file the claim was in. |
| #252 | closed | `git grep -rn 'settings.json' -- .claude/hooks/test_git_guard.py` | `SETTINGS = os.path.join(HOOKS, "..", "settings.json")` — the test now reads the matcher, not just the tool name. Red control under Part 2, PR #105. |
| #254 | closed | `grep -n -A25 'reclaim_arene_ports()' start.sh` | It compares each candidate against `docker compose -f "${COMPOSE_FILE}" ps -aq` and otherwise warns "Port ${port} is held by ${name}, which this install does not own - leaving it alone." **`start.sh` is at the repo root.** The audit row names it without a path; I guessed `scripts/start.sh`, where `grep` reported *No such file or directory* — a miss that would have read as "the function is gone" had I not looked at the error. |
| #273 | closed (**re-run at `205dff2`**, because #369 edited this file) | `grep -n -- '--session' .claude/skills/verify-change/SKILL.md` | The skill now documents `--ci --session <your local_… id>` and "`--only`, `--session` and `--minutes` exit **64** without a value". `no fallback`: 0 hits. `mc--`: 0 hits. Control `merge-check.sh`: 8 hits. |
| #274 | **wrong / not reproducible** | `git grep -n -A12 'git-common-dir' -- .claude/hooks/rulebook_guard.py` | The row itself recorded "not reproduced (this git prints an absolute `--git-common-dir` from a subdirectory)". The guard also defends against the relative case anyway: `if not os.path.isabs(common): common = os.path.join(top, common)`. The "never fetches" half is true and documented in the guard's own docstring ("Never raises, never fetches"), so it is a stated limit, not a defect. |
| #292 | closed | `git grep -rn 'visible_name_map' -- src/ tests/` | Both the preview and the file routes return `"name_map": visible_name_map(name_map, payload)` — only the names whose placeholder appears in the payload. `tests/test_report_names_outlive_artefacts.py` exercises it. |
| #298 | closed | `grep -n 'Neither lever\|three docking arms' docs/validation/2026-12-30-selection-levers/README.md` | "**Neither lever raises the top-1 count on any arm: what consensus recovers (1H23, on baseline and repeat) it gives back elsewhere.**" and "(repeat is pose-for-pose identical to baseline, so two are independent)". Matches the approved wording. |
| #304 | **part-fixed; one residual** | `git ls-files scripts/ \| grep '\.bat$'`; `git grep -rn 'Port 8000 still in use\|from tests._bash' -- .` | `scripts/docking-pro-run.bat` ships. "Port 8000 still in use" survives nowhere outside the audit document. `tests/test_start_sh_port_reclaim.py` still opens with `from tests._bash import require_posix_bash`, the import style the row flagged — a test-layout nit, not a product defect. |
| #305 | closed | `grep -rn '50.0 %\|10/20' docs/VALIDATION.md` | **0 hits** for the 50.0 % headline. Control: `52.6` appears 11× in the same file. The held-out figure is published as "34 of 58 within 2.0 Å — 58.6 %, exact Clopper-Pearson 95 % interval". |
| #306 | closed by the owner's decision | `git grep -rn 'VALIDATION.md' -- scripts/` | `scripts/update-customer.sh` lists `VALIDATION.md` among the pages every tier's pack gets, with the reason in a comment. The owner chose to keep shipping it. |

## Part 1 counts

| | rows |
|---|---|
| Live in full, reproduced or confirmed with a control | **4** — #20, #45, #116, #125 |
| Part-fixed, with a named remainder confirmed present | **6** — #1, #3, #23, #75, #172, #304 |
| Closed on main (fixed, or settled by an owner decision) | **33** |
| Not reproducible; the row reads as wrong | **1** — #274 |
| Total | 44 |

Of the 4 live in full, **three are PR #365's work, and #365 was still open when this was
written** (#20, #45, #125); so is #23(a), counted above under part-fixed because #23(b) is
closed. The fourth, **#116, is the
owner's to close and nobody else's** — no release exists for an update check to find. So the
honest reading was: **the code side of the 44 is one unmerged PR away from done, and that PR is not
mine to merge.**

**Update, 2027-01-02:** PR #365 merged inside batch PR #378 (`origin/main` `125eb20`), so #20,
#23(a), #45 and the tautomer half of #125 are closed on main. The counts above stand as what was
found earlier that day, before the merge. #116 is unchanged and still the owner's. What #365 was
and was not verified on is in the run status line that names it, in
`UNCHECKED-PR-AUDIT-2026-12-31.md`: no `merge-check.sh` run of its own ever printed PASS on its
head, and the gate's `image` and `first-hour` steps boot the Academic pack only.

### Negative results worth keeping

- **#229, #305, #159 were confirmed fixed by an empty grep**, which is only evidence once the grep
  is shown able to find something. Each carries a control hit in the same file. Two of them (#159,
  #305) needed the wrapped-Markdown flatten first.
- **Two paths I probed first were wrong, and both greps came back silently empty.** `start.sh` is
  at the repository root, not `scripts/start.sh` (#254); the CSV writer is in
  `compliance/audit_events.py`, not `api/audit_events.py` (#52). Neither path is the audit's — the
  rows name no path, and I supplied one. An empty grep at a guessed path reads exactly like
  "fixed": **`ls` before calling anything gone.**
- **#172's "not swept" is an overstatement**: the sweep finds one stale hit, in a backlog record.
- **Rust is read, not compiled** (#15, #32): no `cargo` ran on this box.
- **No vitest ran** (#6, #15, #88, #3's web half): `web/node_modules` here holds no vitest, and
  installing it is a heavy step the shared box did not have room for. Those four rows rest on
  reading the component and its test file, not on a run.

---

# Part 2 — merged PRs whose bodies record no verification

## The brief's list of 25 does not survive re-derivation

Scan of every merged PR body for positive evidence — a named test file, a runner, a result, a
red/green control, or a command's exit code
(`docs/reviews/verification-66-2027-01-02/repro/scan2.py`):

```
total merged: 359
bodies with NO positive verification evidence: 47
CONTROL - bodies WITH positive evidence: 312
```

**7 of the brief's 25 do record a test or a result** and are not in the 47:

| PR | What its body actually says |
|---|---|
| #335 | names `tests/test_rulebook_stays_small.py` and `tests/test_tree_stamp.py`, and quotes "rulebook stamp commands checked: 1" |
| #227 | "**50 tests pass**", plus a run transcript with `exit=1` |
| #217 | "5,248 of 5,292 present (99.2 %)" from a line-presence probe, with its control |
| #146 | a decisions document citing its own measurements |
| #121 | `CLAUDE.md` only; cites the rulebook tests |
| #117 | ships `tests/test_product_routes.py` in the same PR |
| #105 | ships `.claude/hooks/test_git_guard.py` in the same PR |

And **29 merged PRs that record no verification are missing from the brief's list**: #354, #347,
#296, #286, #264, #260, #253, #249, #248, #247, #246, #242, #241, #234, #224, #222, #220, #213,
#210, #204, #195, #181, #177, #153, #130, #119, #95, #93, #70.

The table below covers the **union**: the brief's 25 plus the re-derived 47, **54 PRs**. Of those,
**10 touched code** and 44 touched only documents or notes
(`docs/reviews/verification-66-2027-01-02/repro/cover_scan.py`, whose controls are
`scripts/release.sh` → 2 test files, `Dockerfile.wsl` → 1, `docs/reviews/NO-SUCH.md` → 0).

## The 10 that changed code

| PR | What it changed | Covered? | The red control, and what it printed |
|---|---|---|---|
| **#347** | `api/ligand_records.py`, `api/server.py`, `pipeline/covalent_prep.py`, `pipeline/orchestrator.py` — a saved warhead reaches the job request | **yes** | Removed `"warhead"` from `CARRIED_LIGAND_FIELDS` (a value out of the set, not a reorder): `8 failed, 18 passed, 1 skipped` in `tests/test_job_request_carries_ligand_warhead.py` + `tests/test_covalent_residue_numbering.py`, including `test_a_custom_warhead_brings_its_tether_with_it` and `test_the_covalent_dry_run_no_longer_says_none_for_a_saved_warhead`. Clean tree: all pass. |
| **#227** | `scripts/release.sh`, `scripts/update-customer.sh`, `scripts/rebuild-all-tiers.sh`, `docs/SHIPPING_RUNBOOK.md` | **yes** | Put the invented `--customer "…" --tier pro --expires …` command back into the runbook: `2 failed, 7 passed` — `test_documented_flags_exist_in_the_scripts_they_are_passed_to` and `test_the_runbook_mints_a_key_the_way_the_script_takes_one`. **Negative result in the same pass:** reverting only a `--help` usage string from `YYYY-MM-DD\|+12m` to `YYYY-MM-DD` reddened **nothing** (`22 passed, 3 skipped` across `test_maintenance_window_relative_form.py`, `test_documented_flags_exist.py`, `test_release_script_window_and_promote.py`). The usage strings this PR also edited are uncovered. |
| **#199** | `Dockerfile.wsl`, `scripts/wsl/*`, ships `tests/test_wsl_dockerfile_stage.py` (193 lines) | **yes** | `ARG BASE_IMAGE` → `ARG BASE_IMAGE=python:3.12-slim`: `1 failed, 9 passed` — `test_the_stage_has_no_default_base_image`. Its body is the literal string `-`. |
| **#117** | `api/product_routes.py` — a shipped support address when nothing is configured | **yes** | Deleted the two-line fallback: `1 failed, 27 passed` — `test_an_unconfigured_install_names_the_shipped_support_address`. |
| **#105** | `.claude/hooks/git_guard.py`, `.claude/settings.json`, `CLAUDE.md`, and 34 files under `docs/reviews/` (6 other paths, 40 in all) | **yes** | `"matcher": "Bash\|PowerShell"` → `"Bash"`: `python -I .claude/hooks/test_git_guard.py` prints `FAIL settings matcher covers Bash and PowerShell: ['Bash']` and **exits 1** (clean tree: `PASS ... ['Bash\|PowerShell']`, exit 0). The exit code was checked separately, because a script that prints FAIL and exits 0 is not a test. |
| **#37** | a **revert** of #35/#36; deleted 135 lines of their tests | **yes, and the revert is no longer in force** | Current main carries the 10#4 staging fix again (`with tempfile.TemporaryDirectory(prefix="docking_pro_s3_import_")`), re-landed by #38/#40. Putting #37's behaviour back (`staged = results_dir`): `2 failed, 26 passed` — `test_import_results_from_s3_rejects_prefix_without_results` and `test_import_results_from_s3_returns_the_downloaded_results`. |
| **#158** | `web/src/api.ts` — adds `"unlicensed"` to the `LicenseStatus.state` union and two optional fields | **no** | `git grep -rn 'LicenseStatus' -- tests/` → **empty**. Control: 19 test files name a `web/src` path, six of them name `api.ts`, three with its full path (`test_api_coded_errors.py`, `test_doc_claims_match_code.py`, `test_setup_coded_errors.py`) — for coded errors and session keys, not for this union; control `web/src/NO_SUCH.ts` → 0. A union member that is merely *missing* is not a type error, so `tsc` cannot catch it either. Nothing asserts that the client's set of states matches the server's. |
| **#70** | moved `desktop/{index,quit,settings}.html` into `desktop/ui/`, changed `tauri.conf.json`, dropped 10 lines of `ci.yml` | **no** | `git grep -rn 'desktop/ui\|tauri.conf' -- tests/` → **empty**. Control: 5 test files do read `desktop/` paths, so the instrument works. Two files it touched are named by tests (`.github/workflows/ci.yml` by `test_batch26_remaining.py` and `test_merge_check_ci.py`; `.gitignore` by `test_tree_stamp.py`) but neither asserts anything #70 changed. |
| **#93** | `scripts/build-desktop-windows.ps1`, `build-desktop-linux.sh`, `apply-ui-everywhere.ps1` — `cargo clean -p` so icons and shell pages are re-embedded | **no** | `git grep -rln 'build-desktop' -- tests/` → **0 files**. The third file it touched is named by two tests, both incidentally: `git grep -rln 'apply-ui-everywhere' -- tests/` finds `test_maintenance_window_is_chosen_not_inherited.py`, which reads that script for maintenance windows, and `test_wsl_dockerfile_stage.py`, which names it in a docstring. Nothing asserts the clean or the icon copy. |
| **#95** | `scripts/sync-shortcuts.ps1` — a new icon file name per icon version | **no** | `git grep -rl 'sync-shortcuts' -- .` names only `apply-ui-everywhere.ps1`, `check-ui-everywhere.ps1` and `link-desktop-to-wsl.ps1` (and this page); `git grep -rl 'sync-shortcuts' -- tests/` → **0**. No test anywhere. The only check is `scripts/check-ui-everywhere.ps1`, which runs on the owner's box by hand, not in the gate. |

## The 44 that changed only documents or notes

Nothing asserts what they changed, with three exceptions, all in `CLAUDE.md`:

| PR | Covered? | The control |
|---|---|---|
| **#177, #253** (the two rulebook shortenings) | **yes** | Appending 400 filler lines took `CLAUDE.md` to 35,992 characters: `1 failed, 1 passed` — `tests/test_rulebook_stays_small.py::test_rulebook_has_not_grown_back`. Clean tree: `2 passed`. |
| **#335** (the tree-stamp bullet) | **partly — and this is the finding** | Three mutations, all with the file restored afterwards. (1) Replace the backticked command with prose that no longer names the script: `3 passed, 59 deselected` — **green**. (2) Keep the path, drop the backticks: `1 failed` — `test_the_rulebook_agrees_with_the_script`. (3) Change `--require-clean` to `--require-everything`: `1 failed` — the same test. |

`rulebook_problems()` in `tests/test_tree_stamp.py` only inspects bullets that contain the literal
`scripts/tree-stamp.sh`, and `test_the_rulebook_agrees_with_the_script` asserts `problems == []`
while printing `count` rather than asserting it. Its own docstring says it is "VACUOUS until the
stamp bullet is in it (count 0)". So the rule is pinned against being **corrupted** and not against
being **deleted** — the check cannot go red for the one change most worth catching. It is a
one-line fix (assert `count >= 1`), and it is not in this pass's scope.

The other 41 are review write-ups, handover notes, owner records, prompt files, corrections to
earlier notes, and single-rule `CLAUDE.md` edits. The `CLAUDE.md` ones are named by the rulebook
guard and the size test, but no test asserts the individual rule any of them added. **Seventeen of the 44
say in their own bodies that nothing was run** ("Docs only — no code, no test, no suite run",
"Nothing was run"), which is a record of the absence rather than a gap nobody noticed.

## Part 2 counts

| | PRs |
|---|---|
| Have a test that this pass showed going red without the change | **9** — #37, #105, #117, #177, #199, #227, #253, #347, and #335 (partly) |
| Changed code and have nothing covering it today | **4** — #70, #93, #95, #158 |
| Changed only documents or notes; nothing asserts what they changed | **41** |
| Total in the union of the brief's 25 and the re-derived 47 | 54 |

---

# Both parts together

The brief framed this as 66 items (41 rows plus 25 PRs). Re-derived, it is **98**: 44 rows and 54
PRs.

| | count |
|---|---|
| Genuinely live (rows reproduced or confirmed with a control) | **10** — 4 whole rows, 6 with a confirmed remainder |
| Genuinely closed (rows fixed or settled by a decision) | **33** |
| Genuinely covered (PRs with a shown red control) | **9** |
| Genuinely uncovered, code (PRs) | **4** |
| Genuinely uncovered, documents and notes (PRs) | **41** |
| Wrong (a row that does not reproduce) | **1** |
| **Still unknown after this pass** | **0 rows, 0 PRs** — every item got a verdict |

"Still unknown" is zero only for the question each item was asked. **Five rows rest on reading
rather than running**, and every one is named above: **#15 and #32 were not compiled** (no `cargo`
on this box), and **#3 (web half), #6, #15 and #88 were not run** (no vitest installed here) —
#15 is in both. If any of those five must be a run rather than a read, it needs the container gate
or an `npm ci`, and neither happened in this pass.

# What I did not check

- **No suite leg, no container, no image, no `docker build`.** No queue ticket was filed, because
  nothing here needed one. The lock was held by other sessions throughout; read at the end of this
  pass its owner file named `local_c3a8501e-9ab1-4a3b-82ae-e238e552d2ed` ("PR363 re-gate"), with
  `ahk-c3a8501e-*` containers running and six tickets in the queue. **The brief I was given said
  #369 held it; I did not check that at the time and am not asserting it.**
- **No CI was used for any probe above.** Every verdict here is a local read or a local run.
  Actions works again and is what gates this PR itself (`merge-check.sh --ci`), but no row or PR
  row below rests on a CI result.
- **The 120-test `import fcntl` wall.** `python -c "import fcntl"` raises on this box (control:
  `json` imports). The host legs I ran deliberately avoid the API layer, except
  `tests/test_product_routes.py`, which ran clean: `28 passed, 2 warnings in 22.95s`.
- **Six of the ten code PRs' red controls were run at `55facb0`**, before #369 landed. Their files
  are disjoint from #369's five, shown by `git diff --stat 55facb0 origin/main`, so they were not
  re-run. #273's was, because #369 edited its subject.
- **The 112 "good" PRs of the original audit** were not re-opened, and neither were the 19 with
  fixes on branches. This pass is only the 44 rows and the no-verification PRs.
- **Nothing was fixed**, including the one-line `count >= 1` that would close #335's gap.
