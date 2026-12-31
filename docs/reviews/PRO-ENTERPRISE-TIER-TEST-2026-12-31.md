# Pro and Enterprise tier test, 2026-12-31

Opening stamp (report worktree, before the tests started; the tests ran in the detached build tree quoted at the end):

```
TREE-STAMP path=C:/Users/Admin/AppData/Local/DockingProBuild/repo/.claude/worktrees/affectionate-sammet-0fad3b head=54df6c483fc8 branch=claude/pro-enterprise-tier-test-17de46 origin_main=54df6c483fc8 behind=0 ahead=0 dirty=0 fetched=2026-12-31T16:19:52Z
```

*Built-in browser pane for the screens (section 8); the same features were also driven through the REST routes the screens call (sections 2 to 7). Report only: nothing was fixed, no source file was touched. Probe scripts, raw outputs and the row data are in [`tier-test-2026-12-31/`](tier-test-2026-12-31/README.md).*

## Result

**96 rows: 59 PASS, 13 FAIL, 14 NOTE, 10 NOT RUN.**

**A lab buyer on Pro can use the Pro feature set the app advertises, with two exceptions (covalent docking, and the "have we docked this before" compound registry). A lab buyer on Enterprise gets the Enterprise features, except that seven settings the pack `.env` is supposed to switch on cannot reach the container.** Ranked by what a buyer would hit first:

| # | Finding | Tier | Rows |
|---|---|---|---|
| F1 | **Compound registry stays empty after normal runs.** `Compounds` shows "0 compound(s)" and "already docked here" answers `known:false` for a compound that was docked twice. | Pro, Enterprise (the check itself: every tier) | 2.23, 3.08, 6.04, 8.12 |
| F2 | **Covalent docking cannot run through the app.** The dry run refuses "warhead is (none)" although the Ligands screen shows `acrylamide`; with validation bypassed the job fails "requires prepared conjugate PDBQT paths". | Pro (Enterprise not re-run, same path) | 2.09, 8.09 |
| F3 | **The customer compose does not forward seven Enterprise settings** (e-sign secret, webhook secret and URL, SCIM token, retention days, ELN list, force-downgrade). Putting them in the pack `.env`, as the app's own error message says, does nothing. E-signature returns 400; webhooks are skipped with only a log line; SCIM stays disabled; retention stays at its default. Forced in by an extra compose file, each of them works. | Enterprise | 4.07, 7.01 to 7.07 |
| F4 | **A mistyped or missing licence key gives no page at all**: the container restarts in a loop and the reason is only in `docker logs`. A lapsed key degrades gracefully, a bad one does not. | Pro, Enterprise | 6.05, 6.06 |
| F5 | **`/openapi.json` answers 500 E9000** on both tiers, so the API schema cannot be fetched (already noted, "not chased", in `docs/reviews/sec-isolation-2026-12-29/FINDINGS.md`). | all | 2.25 |
| F6 | **The REST API is open on Academic** although `docs/TIER_COMPARISON.md` and the in-app table list it as Pro+. The code does this on purpose in `DOCKING_PRO_UI=react` mode; the copy and the code disagree. A product call. | Academic | 6.03 |
| F7 | Wording and small slips: "Upgrade to Pro" link on a Pro licence; the Admin gate page on Pro says "Enterprise desktop shortcut"; the Run-page webhook hint says localhost is allowed but it is rejected on a customer deploy; SAML route on Pro answers with the metering message; `_compliance` appears in the Projects list as an unopenable project after IQ/OQ; an empty audit log reads `ok:false`; `/admin/capabilities` after a downgrade still lists every permission true. | various | 8.02, 8.16, 8.17, 7.04, 5.02, 6.07, 6.08 |

What held up: none of the 19 Pro-gated probes was refused by tier on Pro or on Enterprise (17 returned 200; the other two were my own inputs, a 404 for an unknown target and a 400 for a bad token), and the 8 Enterprise-only probes returned 403 on Pro and 200 on Enterprise (rows 2.01, 3.01, 5.01); Vina, Vinardo, consensus, tautomer, stereoisomer, ensemble (rigid frames), P2Rank pockets, PLIP, ADMET, run history and comparison, publication figures, ChimeraX export, PDF, medchem pack, diverse export, benchmark demo, library presets, batch queue and the backup ZIP all worked on both tiers; `AUDIT_STRICT=1` reaches the Enterprise container and does what it says (500 E9000 when the audit write fails, versus a silently lost event with it unset, row 7.08); legal holds, IQ/OQ, evidence ZIP, audit trail, certificates, central audit export, usage, cloud batch scripts, identity metering and SCIM status all work on Enterprise; Pro refuses 36 of 38 Enterprise calls with a plain "requires Enterprise tier" message; a lapsed Pro key keeps every Pro feature; upgrading a Pro pack to an Enterprise key, and downgrading an Enterprise pack to a Pro key, both behave without data loss.

Counts are single checks, not rates. No success rate is claimed, so no interval is given.

## Wrong gating (visible but refused, or reachable on the wrong tier)

| Case | What happened | Row |
|---|---|---|
| REST API on Academic | Reachable: an Academic job completed through `POST /jobs`; the copy says Pro+. | 6.03 |
| "Already docked here" on Academic | Offered on every tier, as the copy says, but answers `known:false` for docked compounds (F1). | 6.04 |
| Compound registry list on Academic | 403 "requires Arene Docking Pro", as intended. | 6.02 |
| Enterprise routes on Pro | 403 with a plain message; `/admin/capabilities` and `/admin/runs/history` answer 200 by design. | 5.01 |
| Admin screen on Pro | No nav item; direct URL shows a tier gate page. | 8.17 |
| After a lapse (Pro, window ended) | Pro kept, warning shown, nothing withdrawn. | 6.01 |
| After a downgrade, Pro to Academic | Pro-only routes return E5003 and the old results stay readable. | 6.02 |
| After a downgrade, Enterprise to Pro | 36 of 36 Enterprise calls refused; data kept on disk, unreadable through the app. `/admin/capabilities` still lists every permission true next to `tier=pro`. | 6.08 |
| GNINA | The Run screen shows "GNINA (GPU edition only)" with a plain message; `results/capabilities` still says `gnina=true` on Pro on the CPU image. | 2.10 |
| Webhook field on Pro | Absent, as intended. On Enterprise it is offered but delivery is skipped on the shipped pack (F3). | 8.08, 8.15 |

## What was tested, and how

- **Tree:** a fresh detached worktree of `origin/main` (`.claude/worktrees/tier-test-build`), built there, with `web/dist` built there. Its stamp before the closing checks is quoted in the closing block. Image `docking-pro:tier-d8cfa6de`, id `sha256:7d04026aa0e9ea24db5382faf63074e9d0d9d6c1fa6d0d1bee93cb8eb1022ef9`. Its `server.py`, `tier_manager.py`, `upgrade.py`, `backfill.py` and `webhooks.py` match the tree byte for byte (hashed inside the container) and the served web bundle matches `web/dist`.
- **Stacks:** the shipped `docker-compose.customer.yml`, compose projects `tier-d8cfa6de-pro` (container `tier-d8cfa6de-pro-api`, `127.0.0.1:8101`) and `tier-d8cfa6de-ent` (`tier-d8cfa6de-ent-api`, `127.0.0.1:8102`); neither is named `repo`. The live `docking-pro-api` container was not touched: no compose or docker command was run against it, and it still reads `Up 32 hours (healthy)`.
- **Licences:** Enterprise uses the main checkout's own `.env` licence passed with `--env-file` (not copied into any tree). Pro was minted with the main checkout's `generate-customer-license.sh` through WSL, output outside the tree. Neither licence value, nor any API key, is in this report or in the folder beside it (scanned: every secret value from the env files searched for in the folder, with a planted-secret control that the scan found).
- **Tier as the app reports it:** Pro `tier=pro`, licence `valid`, expiry 2027-12-31, provenance vendor, customer build, production. Enterprise `tier=enterprise`, `valid`, expiry 2099-12-31, provenance vendor, production. Sidebar: "Pro · v1.0.4" and "Enterprise · v1.0.4".
- **Container settings that reach the API:** Enterprise `AUDIT_STRICT=1` and `API_REDACT_JOBS=1`; Pro `API_REDACT_JOBS=1` with `AUDIT_STRICT` unset; both `DOCKING_PRO_DEPLOY=customer`.
- **Lock:** `suite.lock` held 15:32:50Z to 16:54:14Z by one runner (`tier-runner.sh`) with ticket `1798726079-d8cfa6de`; containers named `<job>-d8cfa6de`; all test containers removed afterwards.
- **Data:** the bundled VKORC1 / 6WV3 demo target and 24-compound demo presets. Scores are demo-grade; no docking score here is a scientific result and none is used for a conclusion.
- **Two ways in.** The probe scripts replay the wizard's own API sequence (`run_job.py`) and call each tier-gated route (`gate.py`, `ent_probe.py`, `results_probe.py`, `batch_probe.py`). The browser walk (section 8) then opened the screens on both stacks. Where a screen button downloads a file I did not click it (downloads need your approval per file); the same file was fetched through the API instead and is marked so in the row.

### Feature inventory (from `src/docking_pro/shared/upgrade.py` `TIER_COMPARISON_ROWS` on the tested tree, not from memory)

| Tier feature | Rows |
|---|---|
| Pro: GNINA (GPU edition) | 2.10 NOT RUN (CPU image, no GPU) |
| Pro: P2Rank pockets | 2.03, 8.05 |
| Pro: Covalent docking | 2.09, 8.09 FAIL |
| Pro: Ensemble docking | 2.08, 2.08b, 2.08c, 8.06 |
| Pro: Tautomer / stereoisomer enumeration | 2.06, 2.07, 8.07 |
| Pro: ADMET dashboard, PLIP | 2.12, 2.13, 8.10 |
| Pro: Batch CSV import and queue | 2.20, 8.08 |
| Pro: Run history and comparison | 2.11, 8.10 |
| Pro: Publication figures, PDF embedded figures, ChimeraX | 2.14, 2.15, 8.11 |
| Pro: REST API | 2.25 FAIL (`/openapi.json`), 6.03 |
| Pro: Benchmark / enrichment pack | 2.18, 8.11 |
| Pro: Vinardo + consensus | 2.04, 2.05, 8.08 |
| Pro: Medchem / investor pack | 2.16, 8.11 |
| Pro: Library screening presets | 2.19, 8.07 |
| Pro: Compound registry and "already docked here" | 2.23, 2.24, 3.08, 6.04, 8.12 FAIL |
| Pro: Diverse export | 2.17 |
| Pro: Station backup ZIP | 2.21 |
| Pro: Job-list redaction (`API_REDACT_JOBS`) | 2.26 |
| Enterprise: Audit trail, certificates, central audit export, strict audit | 4.01 to 4.04, 7.08 |
| Enterprise: Team workspace, users, grants, per-user keys | 4.01, 4.13 (needs real SSO users: NOT RUN) |
| Enterprise: Compliance pack (legal hold, retention, IQ/OQ, evidence ZIP, e-sign) | 4.05 to 4.07, 7.02, 7.06, 8.14 |
| Enterprise: Cloud batch | 4.09, 4.10, 8.15 |
| Enterprise: Job webhooks | 4.15, 7.03, 7.04, 8.15 |
| Enterprise: ELN / LIMS connectors | 4.12, 7.07 |
| Enterprise: Identity and metering, SSO, SCIM | 4.11, 4.14, 7.05 |
| Tier changes: lapse, downgrade, upgrade, bad key | section 6 |

## Findings, with the reproduction beside each

All commands run from `docs/reviews/tier-test-2026-12-31/` against stacks started as in `dcx.sh`. `$KEY` is the stack's throwaway test API key, never shown.

### F1. Compound registry stays empty; "already docked here" says no

Observed on a project with three completed runs (Pro, then again on Enterprise): `Compounds` -> "Index existing runs" -> "Indexed 1 run(s) (2 already up to date), 0 compound/run record(s)", then "0 compound(s) / Nothing indexed yet". API twin: `GET /stations/<s>/compounds` total 0; `POST .../compounds/backfill` -> `runs_indexed 2, compounds_registered 0, problems []`; `POST .../compounds/seen-before {"smiles":"CC(=O)Oc1ccccc1C(=O)O"}` -> `known:false` for aspirin that was docked in both runs.

Cause, read on the tested tree: `src/docking_pro/registry/backfill.py` reads only `docked_poses/<target>/<target>_screening_results.csv` and takes each row's compound through `integrations/eln/payload._row_to_ligand`, which looks for a column named `SMILES`, `smiles` or `Smiles` (`_SMILES_COLS`). A normal run's screening CSV has `ligand_name, target_name, best_affinity, ...` and no SMILES column, so every row is dropped without a message.

Control (shown able to pass): a hand-made run folder on a fresh station whose screening CSV has a SMILES column -> `compounds_registered 2`, and seen-before aspirin -> `known:true`. So the registry works when it is fed a SMILES column; a normal docking run does not write one.

```
python results_probe.py http://127.0.0.1:8101 pro <station> <run_a> <run_b>   # COMPOUNDS lines
curl -s -X POST -H "X-API-Key: $KEY" -H 'Content-Type: application/json' \
  -d '{"smiles":"CC(=O)Oc1ccccc1C(=O)O"}' http://127.0.0.1:8101/stations/<station>/compounds/seen-before
```

### F2. Covalent docking cannot be run from the screens

Project `pro-f-covalent`: residue A:277 (CYS) saved and validated, Run -> Docking mode Covalent -> Save run settings -> Dry-run validation: *"Dry-run failed: Ligand acrylamide_probe: warhead is (none). Choose a warhead for covalent docking."* The Ligands screen shows `acrylamide` for that ligand and the setting reads back as saved through `PUT /config`. With `run_validation:false` the job starts and fails: *"Covalent docking requires prepared conjugate PDBQT paths"*, and the run page then lists "covalent prep failed for ligand acrylamide_probe, skipped".

Probable cause, read on the tree: `DockJobRequestModel.ligands` is `dict[str, str]` ("ligand_id -> SMILES") and `_build_runtime_config` builds `{"active": True, "smiles": smiles}` per ligand (`src/docking_pro/api/server.py`), so the per-ligand warhead is not in what the Run screen posts. I did not trace whether the station config's warhead is merged in elsewhere; the observed dry-run refusal is the evidence, the code reading is a lead.

```
python run_job.py http://127.0.0.1:8101 pro-f-covalent F_covalent --covalent --max-ligands 1
# then POST /jobs with run_validation=false
```

### F3. Seven Enterprise settings never reach the container

`docker-compose.customer.yml` hard-codes `DOCKING_PRO_DEPLOY=customer` and forwards 41 variables. With all of the following set in the pack `.env`, only `DOCKING_PRO_AUDIT_STRICT` and `DOCKING_PRO_AUDIT_HMAC_KEY` arrive. Count of each name in the shipped compose file (`git show HEAD:docker-compose.customer.yml | grep -c <name>`), with the forwarded ones as controls:

| Variable | In compose | What the user sees as shipped | Forced in by `pass-through.yml` |
|---|---|---|---|
| `DOCKING_PRO_ESIGN_REAUTH_SECRET` | 0 | e-sign 400 "must be set ... add it to `.env`" (the Admin field says "signing disabled") | 200, signed record |
| `DOCKING_PRO_WEBHOOK_SECRET` / `_URL` | 0 / 0 | Run page accepts a URL; the run log says "Webhook delivery skipped ... refusing unsigned delivery"; the user is told nothing | delivery attempted 3 times, failed closed on DNS for a deliberately unresolvable `https://hooks.tiertest.invalid/x`; no data left the box |
| `DOCKING_PRO_SCIM_TOKEN` | 0 | `/admin/identity/scim` -> `enabled:false` | enabled; 200 with the token, 401 with a wrong one |
| `DOCKING_PRO_RETENTION_DAYS` | 0 | `retention_days:null`, default 90 | 45 |
| `DOCKING_PRO_ELN_ENABLED` | 0 | Benchling `enabled:false`, "registered but not listed in DOCKING_PRO_ELN_ENABLED" | `enabled:true`, `configured:false` (credentials not given) |
| `DOCKING_PRO_FORCE_DOWNGRADE` | 0 | not testable | not tested |
| `DOCKING_PRO_AUDIT_STRICT`, `_API_REDACT_JOBS` (controls) | 1, 1 | reach the container | n/a |

Also not forwarded (names only, from the same `config` output): `DOCKING_PRO_LICENSE_SEATS`, the ELN base-URL and API-key variables, the AWS and Slurm variables. The error text in `src/docking_pro/compliance/pack/esign.py` tells the user to "add it to `.env`", which cannot work from the pack.

```
bash dcx.sh ent "<main>/.env secrets/ent-passthrough.env" "" config   # names only: pipe through a name filter, never print values
bash dcx.sh ent "<main>/.env ent-override.env" "pass-through.yml" up -d
```

### F4. A mistyped key gives a dead page

`TIER=pro` with no key, or with one character of the key changed, starts a crash loop (`docker ps` shows "Restarting"); the browser gets no response. Only `docker logs` says *"DOCKING_PRO_LICENSE_KEY is required for Pro/Enterprise tiers in production deployments."* or *"... is invalid (it does not verify as a vendor-signed key)."* Fail-closed on purpose; the cost is that a lab owner who mistypes the key sees nothing. `TIER=academic` with no key starts as the Academic edition.

```
bash dcx.sh pro secrets/pro-badsig.env "" up -d ; docker ps ; docker logs tier-d8cfa6de-pro-api | tail -3
```

### F5. `/openapi.json` is a 500

```
curl -s -o /dev/null -w '%{http_code}' -H "X-API-Key: $KEY" http://127.0.0.1:8101/openapi.json   # 500 (same on :8102)
```
pydantic: `TypeAdapter[Annotated[ForwardRef('FileResponse') ...]] is not fully defined`.

### F6 and F7

F6 reproduction: `python run_job.py http://127.0.0.1:8101 acad-a-vina ACAD_vina --max-ligands 1` on a pack started with `TIER=academic` and no key; the job completes. The relevant code comment (`_require_jobs_api`) says it is open for "React UI mode (Academic dual-run needs job routes)". F7: each item has its row; the "Upgrade to Pro" link is unconditional at `web/src/pages/SettingsPage.tsx` (the `<a href={upgradeUrl}>Upgrade to Pro — contact sales</a>` after the comparison table); the webhook hint is at `web/src/pages/RunPage.tsx` ("Only https webhooks are allowed (except localhost).") while `src/docking_pro/integrations/url_safety.py` honours `allow_localhost_http` only when `is_customer_deploy()` is false, and both `http://localhost:9911` and `http://127.0.0.1:9911` were rejected.

Other notes that are not defects: the browser opens on "Enter your license API key" because Docker's port mapping hides loopback, so no shared key is offered (B3; `CUSTOMER_INSTALL.md` says to paste it); the ensemble dry run accepts frames whose atoms were randomly jittered but the job then fails in flexible receptor prep (2.08c, my own bad geometry, so a NOTE only); the first-run screen's draft EULA is a placeholder labelled "DRAFT — needs lawyer review" (accepted with the owner's go-ahead on the two throwaway stacks).

## NOT RUN, and why

| What | Why |
|---|---|
| GNINA scoring (2.10) | CPU image, no GPU runtime here. The Run screen says so in plain words. |
| Covalent docking on Enterprise (3.09) | Same payload and code path as Pro, which fails (F2). |
| Cloud batch against a real Slurm / AWS Batch (4.10) | No scheduler, no AWS credentials, no spend authorised; submissions only wrote job scripts (4.09). |
| Google SSO sign-in, RBAC with real users, SCIM user creation, per-user API keys, station grants for real users (4.13 partly, 4.14) | Needs the owner's Google account; with SSO off there are no users. |
| Identity enforcement kept after a downgrade (6.09) | Needs real SSO users and per-user keys. |
| `DOCKING_PRO_FORCE_DOWNGRADE=1` (6.10) | The customer compose does not forward it (F3). |
| Webhook delivery to a real endpoint and the `X-Arene-Signature` header (4.15, 7.04) | Only public https URLs pass on a customer deploy; I will not send run data off the box. |
| ELN push with credentials (7.07) | No Benchling tenant. |
| File picker upload of an ensemble ZIP, and every download button in the UI (8.18) | Each download needs approval; the files were fetched through the API instead (rows 2.14 to 2.22). |

## What I did not check

- The REST probes prove the routes; the browser walk covered only the screens listed in section 8, and not every button on them.
- Admin -> "Run history" was not opened in the browser (8 of 9 Admin sections opened); its API twin (`/admin/runs/history`) answered.
- I did not count the rows of the in-app "Show tier comparison" table.
- A single run of each job type per tier; no repeat for flakiness, no load.
- The three-frame ensemble that completed used rigid shifts of one structure (`make_ensemble_zip.py shift`), not real molecular-dynamics frames.
- The tree-stamp helper reports `id=UNAVAILABLE` for `--image docking-pro:tier-d8cfa6de` on this box; the image id above came from `docker image inspect`, and "Created" shows 13:42Z because the build hit cached layers (the in-container file hashes, not the timestamp, tie it to the tree).
- Merged without CI: CI is off until 2027-01-01. This PR is docs-only (a report and the scripts beside it); no `src/`, `web/`, Dockerfile, compose or script was changed.

## Rows

Result key: PASS = worked as the tier table says; FAIL = errored or contradicted the copy; NOTE = worked but wrong, surprising or only partly checked; NOT RUN = not done, reason given. Section 2 is Pro, section 3 Enterprise running the Pro features, section 4 Enterprise-only features, section 5 Pro refusing them, section 6 tier changes on the same data, section 7 Enterprise settings a pack `.env` cannot reach, section 8 the browser walk.

### 0. Pre-flight (no container)

| ID | Feature | What I clicked | What I saw | Result | Command |
|---|---|---|---|---|---|
| P1 | Pro licence key minted by main checkout's generate-customer-license.sh | ran the script via WSL (output outside tree); verified with origin/main's diagnose_license_key on the host | tier=pro, reason=valid, maintenance end 2027-12-31 (key value never shown) | **PASS** | `wsl.exe -d Ubuntu -- bash -c 'cd <main> && bash scripts/generate-customer-license.sh pro 2027-12-31'; python scratchpad/verify_keys.py` |
| P2 | Enterprise licence key from main checkout .env | verified with origin/main's diagnose_license_key on the host | tier=enterprise, reason=valid, maintenance end 2099-12-31 (a 75-year window, minted before the script required a date) | **PASS** | `python scratchpad/verify_keys.py (reads main .env by path, prints tier/reason only)` |
| P3 | Pro key with a lapsed maintenance window (for the lapse test) | minted with a 2025-06-30 end via the main checkout's signer; verified | tier=pro, reason=maintenance_expired | **PASS** | `python scratchpad/verify_keys.py` |

### 1. Boot: tier as each app reports it

| ID | Feature | What I clicked | What I saw | Result | Command |
|---|---|---|---|---|---|
| B1 | Pro container (compose project tier-d8cfa6de-pro, image built from detached origin/main 54df6c483fc8) | (no click, API only) | GET /ui/client-config on :8101: tier=pro, license state=valid, effective_tier=pro, licensed_tier=pro, expiry 2027-12-31, provenance=vendor, customer_build=true, production=true | **PASS** | `curl -s http://127.0.0.1:8101/ui/client-config` |
| B2 | Enterprise container: the main checkout's real .env licence (via --env-file, not copied) and DOCKING_PRO_AUDIT_STRICT=1 | (no click, API only) | GET /ui/client-config on :8102: tier=enterprise, license state=valid, effective_tier=enterprise, expiry 2099-12-31, provenance=vendor, production=true. Container env: AUDIT_STRICT=1 and API_REDACT_JOBS=1 reached the Enterprise API container (#332); the Pro container has API_REDACT_JOBS=1 and AUDIT_STRICT unset. | **PASS** | `curl -s http://127.0.0.1:8102/ui/client-config ; docker exec tier-d8cfa6de-ent-api env \| grep -E 'STRICT\|REDACT'` |
| B3 | Shared API key offered to the browser? | (no click, API only) | client-config carries no local_api_key when the browser reaches the container through Docker's port mapping (peer 172.25.0.1 is not loopback inside the container), so the SPA opens on 'Enter your license API key to continue.' and the user pastes the key from .env (CUSTOMER_INSTALL.md says so). | **NOTE** | `curl -s http://127.0.0.1:8101/ui/client-config \| grep -c local_api_key   (prints 0)` |

### 2. Pro (container :8101): features the tier advertises

| ID | Feature | What I clicked | What I saw | Result | Command |
|---|---|---|---|---|---|
| 2.01 | Gate matrix: Pro-gated routes answer on Pro | (API call, no click: see section 8 for the UI walk) | Of 27 probes, the 19 Pro-gated ones: 17 answered 200; 1 answered 404 (unknown target for pocket detect, i.e. past the tier check) and 1 answered 400 (diversity_mode=scaffold is not a valid token: off\|per_scaffold\|per_cluster; past the tier check). The other 8 probes are Enterprise-only and answered 403. /stations/<id>/results/capabilities reports tier=pro, gnina=true, pocket_engines=[fpocket,p2rank], max_ensemble_frames=20, max_batch_ligands=2000, cloud_backends=[local]. | **PASS** | `gate.py http://127.0.0.1:8101 pro   (one representative call per gated route)` |
| 2.02 | Guided demo run: Vina + PLIP + P2Rank pockets | (API call, no click: see section 8 for the UI walk) | Demo station (6WV3, warfarin_S + aspirin): p2rank pocket detect HTTP 200, 3 pockets; dry run ok; job completed in 54 s; warfarin_S -10.932, aspirin -6.812 kcal/mol; PLIP table 1 row; ADMET 2 rows. | **PASS** | `run_job.py http://127.0.0.1:8101 pro-a-vina-plip-p2rank A_vina_plip_p2rank --plip --pocket p2rank` |
| 2.03 | P2Rank pocket detection (Pro engine) | (API call, no click: see section 8 for the UI walk) | POST .../pockets/detect with method=p2rank: HTTP 200, 3 pockets (fpocket on the same receptor gave 5). | **PASS** | `same job as 2.02 (pocket step)` |
| 2.04 | Vinardo scoring engine | (API call, no click: see section 8 for the UI walk) | Job completed in 43 s; warfarin_S -8.442, aspirin -5.055 (different from Vina, as expected). | **PASS** | `run_job.py http://127.0.0.1:8101 pro-b-vinardo B_vinardo --engine vinardo` |
| 2.05 | Consensus scoring (Vina + Vinardo rank) | (API call, no click: see section 8 for the UI walk) | Job completed in 63 s; result rows carry Consensus_Rank, Consensus_Engines=vina,vinardo, Consensus_Method=mean_rank, Rank_Disagreement. | **PASS** | `run_job.py http://127.0.0.1:8101 pro-c-consensus C_consensus --consensus` |
| 2.06 | Tautomer enumeration | (API call, no click: see section 8 for the UI walk) | Preview HTTP 200 (rows t1_taut_1.. for a 2-pyridone input). Docking job with tautomer_enum=true completed in 98 s; warfarin_S -11.151 vs -10.932 without, so the enumeration changed the result. | **PASS** | `run_job.py http://127.0.0.1:8101 pro-d-tautomer D_tautomer --tautomer --plip   +  gate.py (preview route)` |
| 2.07 | Stereoisomer enumeration | (API call, no click: see section 8 for the UI walk) | POST .../ligands/chemistry/stereoisomers HTTP 200, entries s1_R and s1_S for an alanine input. | **PASS** | `gate.py http://127.0.0.1:8101 pro` |
| 2.08 | Ensemble docking (3 receptor frames) | (API call, no click: see section 8 for the UI walk) | ZIP upload accepted (3 members), ensemble_enabled set, dry run ok, job completed in 110 s (-10.932 / -6.816). Two rough edges recorded as NOTE 2.08b/2.08c. | **PASS** | `run_job.py http://127.0.0.1:8101 pro-e-ensemble3 E_ensemble --ensemble-zip inputs/ensemble_6WV3_shifted.zip` |
| 2.08b | Ensemble: frames of a different protein | (API call, no click: see section 8 for the UI walk) | A ZIP of 1HSG frames against the 6WV3 demo target: dry run refused with plain errors ('grid box failed', 'Flexible residue A:217 not found in frame1.pdb'). | **NOTE** | `run_job.py http://127.0.0.1:8101 pro-e-ensemble E_ensemble --ensemble-zip inputs/ensemble_1HSG_3frames.zip` |
| 2.08c | Ensemble: frames with randomly jittered atoms | (API call, no click: see section 8 for the UI walk) | Dry run said ok=True, then the job failed 89 s later: 'Flexible receptor prep failed ... Explicit valence for atom # 14 C, 5, is greater than permitted'. The dry run did not catch it. The input was my own bad geometry, so this is a NOTE, not a defect claim. | **NOTE** | `run_job.py http://127.0.0.1:8101 pro-e-ensemble2 E_ensemble --ensemble-zip inputs/ensemble_6WV3_3frames.zip` |
| 2.09 | Covalent docking (Pro) | (API call, no click: see section 8 for the UI walk) | Residue A:277 (CYS) saved and validated, warhead 'acrylamide' saved on the ligand through PUT /config (read back OK). Dry run REFUSES: 'Ligand acrylamide_probe: warhead is (none). Choose a warhead for covalent docking.' With run_validation=false the job starts and fails: 'Covalent docking requires prepared conjugate PDBQT paths'. The job request carries ligands as name->SMILES only (DockJobRequestModel.ligands: dict[str,str]; _build_runtime_config keeps {active, smiles}), so the warhead set on the Ligands screen never reaches the run. The Run screen posts the same payload, so I expect the same refusal there (to confirm in the browser). | **FAIL** | `run_job.py http://127.0.0.1:8101 pro-f-covalent F_covalent --covalent --max-ligands 1  (then POST /jobs with run_validation false)` |
| 2.10 | GNINA scoring engine (Pro, GPU edition) | (API call, no click: see section 8 for the UI walk) | results/capabilities says gnina=true on Pro, but the shipped customer image is the CPU edition (no GNINA binary); docs/TIER_COMPARISON.md marks it GPU-only. Not run: no GPU runtime on this box. | **NOT RUN** | `docker image inspect docking-pro:tier-d8cfa6de  (CPU build); docs/TIER_COMPARISON.md` |
| 2.11 | Run history + run comparison | (API call, no click: see section 8 for the UI walk) | Two runs on one station: GET /runs lists both; GET /runs/compare?run_a=..&run_b=.. HTTP 200 with signature_a/signature_b (vina vs vinardo). | **PASS** | `results_probe.py http://127.0.0.1:8101 pro pro-a-vina-plip-p2rank <run_a> <run_b>` |
| 2.12 | ADMET dashboard | (API call, no click: see section 8 for the UI walk) | GET results/admet HTTP 200, 2 rows (MW, LogP, HBD, HBA, TPSA, QED, SA, PAINS, heuristic hERG/CYP/logS). | **PASS** | `results_probe.py (same)` |
| 2.13 | PLIP interaction profiling | (API call, no click: see section 8 for the UI walk) | Run A (PLIP on): results/plip 1 row (aspirin, 0 H-bonds, 2 hydrophobic). View scope 'comparable' shows the latest run, so after the PLIP-less rerun it showed 0 rows: expected. | **PASS** | `results_probe.py (same)` |
| 2.14 | Publication figures + ChimeraX export | (API call, no click: see section 8 for the UI walk) | plan HTTP 200 (per-figure ready/reason); POST generates PNGs (interaction heatmap ...); chimerax-export 3/3 ok. | **PASS** | `results_probe.py (same)` |
| 2.15 | PDF report with embedded figures | (API call, no click: see section 8 for the UI walk) | exports/report.pdf 200, 15 405 bytes, %PDF-1.3. (Content not rendered here.) | **PASS** | `results_probe.py (same)` |
| 2.16 | Medchem pack (PDF + ZIP) | (API call, no click: see section 8 for the UI walk) | medchem-pack.pdf 540 073 bytes (6-page PDF); medchem-pack.zip 1 189 244 bytes. | **PASS** | `results_probe.py (same)` |
| 2.17 | Diverse export (scaffold / cluster) | (API call, no click: see section 8 for the UI walk) | exports/report.csv?diversity_mode=per_scaffold 200, 19 974 bytes; the plain merged CSV is 19 751 bytes. (diversity_mode=scaffold is refused 400 with the valid tokens off\|per_scaffold\|per_cluster.) | **PASS** | `results_probe.py (same)` |
| 2.18 | Benchmark pack (demo mode) | (API call, no click: see section 8 for the UI walk) | POST results/benchmark mode=demo HTTP 200, report.is_demo=true. | **PASS** | `results_probe.py (same)` |
| 2.19 | Library presets | (API call, no click: see section 8 for the UI walk) | GET library-presets 200 (enabled, disclaimer); apply fragment_like_demo added 24 ligands. | **PASS** | `results_probe.py (same)` |
| 2.20 | Local batch (CSV queue) | (API call, no click: see section 8 for the UI walk) | csv/parse 5 ligands -> start -> completed in 85 s; results 5 rows (aspirin -6.901, ibuprofen -7.414 ...); results download CSV 293 bytes. | **PASS** | `batch_probe.py http://127.0.0.1:8101 pro pro-a-vina-plip-p2rank   (inputs/batch_5.csv)` |
| 2.21 | Station backup ZIP (Pro+) | (API call, no click: see section 8 for the UI walk) | GET /stations/<id>/export.zip 200, 1 711 019 bytes, PK zip. (Import round trip not run.) | **PASS** | `results_probe.py (same)` |
| 2.22 | Methods paragraph / merged CSV / XLSX / SDF / PyMOL | (API call, no click: see section 8 for the UI walk) | methods.txt 200 (text names the engine and run); report.csv, report.xlsx (12 269 bytes), poses.sdf (3 621 bytes), pymol.pml (495 259 bytes) all 200. | **PASS** | `results_probe.py (same)` |
| 2.23 | Compound registry on Pro: 'have we docked this before?' | (API call, no click: see section 8 for the UI walk) | After TWO completed runs that docked aspirin and warfarin_S: GET /compounds -> total 0; POST /compounds/backfill -> runs_indexed 2, compounds_registered 0, observations 0, problems []; POST seen-before for aspirin -> known:false. Cause: the registry reads only *_screening_results.csv under the run, and that file has no SMILES column (ligand_name,target_name,best_affinity,...), so every row is dropped silently. CONTROL on a fresh station: same backfill on a run folder whose screening_results.csv has a SMILES column -> compounds_registered 2, seen-before aspirin known:true. So the registry works only when fed a SMILES column and a normal docking run does not write one. | **FAIL** | `results_probe.py (COMPOUNDS lines); control: mkdir pack-pro/workspaces/pro-ctrl-registry/runs/run_ctrl_smiles/docked_poses/VKORC1_Human + CSV with SMILES column, POST /stations/pro-ctrl-registry/compounds/backfill` |
| 2.24 | Compound registry meta / export CSV | (API call, no click: see section 8 for the UI walk) | GET /compounds/meta 200 (decision states untriaged/shortlisted/ordered/rejected, identity caveat text, cross_run_view_enabled true, eln_push_enabled false on Pro); compounds/export/csv 200 (header only, registry empty). | **PASS** | `gate.py / results_probe.py` |
| 2.25 | REST API reachability and schema | (API call, no click: see section 8 for the UI walk) | REST calls with X-API-Key work throughout (every row above). GET /openapi.json answers 500 E9000 (pydantic: TypeAdapter[Annotated[ForwardRef('FileResponse')...]] not fully defined) on both tiers, so a lab cannot fetch the API schema; /docs loads but cannot render. Already noted, not chased, in docs/reviews/sec-isolation-2026-12-29/FINDINGS.md. | **FAIL** | `curl -s -o /dev/null -w '%{http_code}' -H 'X-API-Key: <test key>' http://127.0.0.1:8101/openapi.json   (prints 500; same on :8102)` |
| 2.26 | Job-list redaction (API_REDACT_JOBS=1 on Pro) | (API call, no click: see section 8 for the UI walk) | GET /jobs/<id> shows request.ligands values as '[redacted]'. | **PASS** | `curl -H 'X-API-Key: <test key>' http://127.0.0.1:8101/jobs/<id>  (request field)` |

### 3. Enterprise (container :8102): the Pro features, same checks

| ID | Feature | What I clicked | What I saw | Result | Command |
|---|---|---|---|---|---|
| 3.01 | Gate matrix: same 19 Pro-gated routes | (API call, no click: see section 8 for the UI walk) | Same 17 x 200, 1 x 404, 1 x 400 as on Pro; the 8 Enterprise-only probes answered 200. Only the tier fields differ: tier=enterprise, max_batch_ligands=0 (no cap) and cloud_backends=[local,slurm,aws]. | **PASS** | `gate.py http://127.0.0.1:8102 ent` |
| 3.02 | Guided demo run + PLIP + P2Rank | (API call, no click: see section 8 for the UI walk) | completed 54 s, p2rank 3 pockets, same scores as Pro (-10.932 / -6.812). | **PASS** | `run_job.py http://127.0.0.1:8102 ent-a-vina-plip-p2rank A_vina_plip_p2rank --plip --pocket p2rank` |
| 3.03 | Vinardo | (API call, no click: see section 8 for the UI walk) | completed 43 s, -8.442 / -5.055 (identical to Pro). | **PASS** | `run_job.py ... ent-b-vinardo B_vinardo --engine vinardo` |
| 3.04 | Consensus scoring | (API call, no click: see section 8 for the UI walk) | completed 58 s, -10.932 / -6.812. | **PASS** | `run_job.py ... ent-c-consensus C_consensus --consensus` |
| 3.05 | Tautomer enumeration | (API call, no click: see section 8 for the UI walk) | completed 98 s, -11.151 / -6.812 (identical to Pro). | **PASS** | `run_job.py ... ent-d-tautomer D_tautomer --tautomer --plip` |
| 3.06 | Run history + comparison, ADMET, PLIP, figures, medchem, diverse export, benchmark, presets, backup ZIP | (API call, no click: see section 8 for the UI walk) | every route answered exactly as on Pro (diff of the two outputs shows only the station name, run ids and tier). | **PASS** | `results_probe.py http://127.0.0.1:8102 ent ent-a-vina-plip-p2rank <run_a> <run_b>` |
| 3.07 | Local batch (CSV queue) | (API call, no click: see section 8 for the UI walk) | 5 ligands completed in 85 s, same scores as Pro; batch cap 0 = unlimited on Enterprise vs 2000 on Pro. | **PASS** | `batch_probe.py http://127.0.0.1:8102 ent ent-a-vina-plip-p2rank` |
| 3.08 | Compound registry on Enterprise | (API call, no click: see section 8 for the UI walk) | Same defect as Pro 2.23: after runs that docked aspirin, GET /compounds total 0, backfill compounds_registered 0 (registry_present false until first backfill). The Enterprise cross-project compound view has nothing to show for the same reason. | **FAIL** | `results_probe.py http://127.0.0.1:8102 ent ... (COMPOUNDS lines)` |
| 3.09 | Covalent docking on Enterprise | (API call, no click: see section 8 for the UI walk) | Not repeated: same code path and the same job payload as Pro 2.09. | **NOT RUN** | `see 2.09` |

### 4. Enterprise-only features (container :8102, AUDIT_STRICT=1, real licence)

| ID | Feature | What I clicked | What I saw | Result | Command |
|---|---|---|---|---|---|
| 4.01 | Admin capabilities / team workspace audit | (API call, no click: see section 8 for the UI walk) | GET /admin/capabilities tier=enterprise with every permission true (RBAC off: the caller counts as full admin). GET /admin/team-runs lists runs with user_id 'local', project, status. | **PASS** | `ent_probe.py http://127.0.0.1:8102 ent ent-a-vina-plip-p2rank run_20261231_154108` |
| 4.02 | Per-run audit trail + certificate | (API call, no click: see section 8 for the UI walk) | GET /admin/audit/runs/<id> returns the hash-chained trail (chain seq 1, prev_hmac null, config/docking hashes); certificate.pdf 2 152 bytes %PDF; certificate.txt 479 bytes. | **PASS** | `ent_probe.py (same)` |
| 4.03 | Central audit event log (prepare + export) | (API call, no click: see section 8 for the UI walk) | POST events/prepare: verified 12 of 12, integrity_error null, ok true; GET events/export streams signed JSONL events (run_started ...). | **PASS** | `ent_probe.py (same)` |
| 4.04 | Strict audit (AUDIT_STRICT=1) | (API call, no click: see section 8 for the UI walk) | Container env confirms AUDIT_STRICT=1. With a trigger that aborts every INSERT into audit_events (_team.db), POST /admin/compliance/legal-holds returned 500 E9000 and the traceback ends in record_audit_event -> insert_audit_event: the audit failure is NOT swallowed. The hold itself was written (GET legal-holds lists it), i.e. action applied, caller told it failed. Trigger dropped afterwards; the non-strict control is in section 7. | **PASS** | `docker exec tier-d8cfa6de-ent-api python -c "...CREATE TRIGGER tiertest_block BEFORE INSERT ON audit_events..." then POST /admin/compliance/legal-holds` |
| 4.05 | Legal holds + retention | (API call, no click: see section 8 for the UI walk) | Hold created and listed; retention preview 200 (0 candidates); retention/apply with the hold in place: purged [], skipped_legal_hold lists the run; hold released ({cleared:true}). | **PASS** | `ent_probe.py (same)` |
| 4.06 | Compliance pack: IQ / OQ / evidence ZIP | (API call, no click: see section 8 for the UI walk) | POST iq and oq 200 with per-check pass/fail lists (iq_version VERSION=1.0.4, tier/licence present ...); evidence.zip 2 306 bytes PK. | **PASS** | `ent_probe.py (same)` |
| 4.07 | E-signature on an audit certificate | (API call, no click: see section 8 for the UI walk) | POST /admin/audit/esign: 400 'DOCKING_PRO_ESIGN_REAUTH_SECRET must be set for electronic signatures in production deployments. Generate a PIN with `openssl rand -hex 16`, add it to `.env`, restart.' The customer compose does not pass that variable to the container (section 7), so following the message cannot work from the pack .env. | **FAIL** | `ent_probe.py (ESIGN line); docker compose ... config shows no DOCKING_PRO_ESIGN_REAUTH_SECRET` |
| 4.08 | Usage dashboard | (API call, no click: see section 8 for the UI walk) | GET /admin/usage/dashboard 200: total_runs 6, runs_by_user (local: 6 completed), runs_by_station. | **PASS** | `ent_probe.py (same)` |
| 4.09 | Cloud batch: slurm and aws submission | (API call, no click: see section 8 for the UI walk) | POST cloud/batch/submit backend=slurm and backend=aws each return a submission record (job id, job_dir under results/cloud_batch, script_path) with no scheduler present; refresh returns {refreshed:0}; jobs list empty. These only write the job scripts: nothing was submitted to a real Slurm or AWS Batch. | **NOTE** | `ent_probe.py (CLOUD lines)` |
| 4.10 | Cloud batch against a real Slurm / AWS account | (API call, no click: see section 8 for the UI walk) | No scheduler, no AWS credentials, no spend authorised. | **NOT RUN** | `-` |
| 4.11 | Identity & metering: metering, SCIM status, SAML readiness | (API call, no click: see section 8 for the UI walk) | metering 200 (seats_used 0, jobs_used 6, no limits, enforcement_active false); scim {enabled:false,base_path:/scim/v2}; saml-readiness: oidc_configured true, provider google, redirect_uri_ok true. | **PASS** | `ent_probe.py (same)` |
| 4.12 | ELN connectors (Benchling): list, test, dry-run preview, run preview/push | (API call, no click: see section 8 for the UI walk) | connectors lists Benchling registered but enabled:false, configured:false; test: ok:false 'registered but not listed in DOCKING_PRO_ELN_ENABLED'; dry-run preview returns a sample payload (marked not a real result); run preview ready:false 'Ask an Admin to set DOCKING_PRO_ELN_ENABLED=benchling'; run push without confirm 400. The customer compose does not pass DOCKING_PRO_ELN_* (section 7). | **NOTE** | `ent_probe.py (ELN lines)` |
| 4.13 | Team workspace: users, station grants, per-user API keys, role change | (API call, no click: see section 8 for the UI walk) | /admin/users {users:[],sso_enabled:false}: with SSO off there are no users. PUT /admin/users/<email>/stations stored a grant for an address that does not exist; role PATCH 404 'User not found'; API-key mint 400 'No user found with email'. Real users need a Google sign-in (the owner's account). | **NOTE** | `ent_probe.py (USERS / APIKEY lines)` |
| 4.14 | Google SSO sign-in, RBAC with real users, SCIM provisioning | (API call, no click: see section 8 for the UI walk) | Needs the owner's Google account (registered redirect URIs are for port 8000). The test stack runs with SSO blanked and a throwaway key. | **NOT RUN** | `-` |
| 4.15 | Webhook on run completion | (API call, no click: see section 8 for the UI walk) | See section 7: webhook variables are not passed by the customer compose. | **NOT RUN** | `see section 7` |

### 5. Pro refuses the Enterprise-only features (container :8101)

| ID | Feature | What I clicked | What I saw | Result | Command |
|---|---|---|---|---|---|
| 5.01 | All 38 Enterprise-only calls on a Pro licence | (API call, no click: see section 8 for the UI walk) | ent_probe.py against Pro: 36 of 38 answered 403 'X requires Enterprise tier' (team runs, audit trail, certificates, audit events, e-sign, retention, legal holds, IQ/OQ, evidence ZIP, usage dashboard, cloud refresh, cloud batch ('Enterprise tier or higher'), identity metering/SCIM/SAML, ELN, users, grants, per-user keys). Two answered 200: /admin/capabilities (reports tier pro) and /admin/runs/history (empty list). | **PASS** | `ent_probe.py http://127.0.0.1:8101 pro pro-a-vina-plip-p2rank run_20261231_153631` |
| 5.02 | Wording slip on the SAML route | (API call, no click: see section 8 for the UI walk) | GET /admin/identity/saml-readiness on Pro answers 'Identity metering requires Enterprise tier' (the metering message, not a SAML one). Cosmetic. | **NOTE** | `ent_probe.py (IDENTITY(saml) line)` |

### 6. Downgrade, lapse and upgrade (same data folders, container recreated with a different licence)

| ID | Feature | What I clicked | What I saw | Result | Command |
|---|---|---|---|---|---|
| 6.01 | Pro, maintenance window lapsed (key dated 2025-06-30) | (API call, no click; the same container swap is what an owner does by editing .env and restarting) | /ui/client-config: tier=pro, licence.state=maintenance_expired, effective_tier=pro, severity warning, message 'Your Pro licence covered updates until 2025-06-30. Pro features keep working and this install keeps them permanently — nothing has been withdrawn ... What stops is new versions'. Gate matrix: identical to a valid Pro key (17 x 200, 8 Enterprise probes 403). | **PASS** | `dcx.sh pro secrets/pro-expired.env '' up -d ; state_probe.py http://127.0.0.1:8101 ; gate.py http://127.0.0.1:8101 g-pro-expired` |
| 6.02 | Pro down to Academic (TIER=academic, no key), same data | (API call, no click; the same container swap is what an owner does by editing .env and restarting) | client-config: tier=academic, state=missing, message 'No license key is installed, so this is the Academic edition ... put it in DOCKING_PRO_LICENSE_KEY'. Refused with E5003 'This feature needs a higher tier': tautomer/stereoisomer enumeration, ADMET, run comparison, publication figures, ChimeraX export, medchem pack, diverse export, benchmark pack, station backup ZIP (403 'requires Pro or Enterprise'), compound registry list/backfill/export, batch CSV parse. Still answering 200 on Academic: results screening/export, merged CSV, XLSX, PDF, poses SDF, PyMOL, methods text, PLIP table, run history, library-presets (enabled:false). Earlier Pro-era runs stay readable; their ADMET/figures/medchem outputs are refused until a Pro key is back. | **PASS** | `dcx.sh pro secrets/pro-academic.env '' up -d ; results_probe.py http://127.0.0.1:8101 academic pro-a-vina-plip-p2rank <run_a> <run_b>` |
| 6.03 | Wrong gating: the REST API is open on Academic | (API call, no click; the same container swap is what an owner does by editing .env and restarting) | TIER_COMPARISON.md and shared/upgrade.py list 'REST API (port 8000)' as Pro+ (Academic '—'). On the shipped default DOCKING_PRO_UI=react the Academic tier answers every REST route: GET /stations 200, POST /stations, onboarding, POST /jobs: an Academic docking job completed through the API (acad-a-vina, -10.932). The code does this on purpose (_require_jobs_api: 'Pro REST API, or React UI mode (Academic dual-run needs job routes)') because the SPA itself uses these routes, so the advertised row cannot be enforced; the copy and the code disagree. Owner's product call. | **NOTE** | `run_job.py http://127.0.0.1:8101 acad-a-vina ACAD_vina --max-ligands 1 (state 6.02)` |
| 6.04 | 'Already docked here' check on Academic | (API call, no click; the same container swap is what an owner does by editing .env and restarting) | POST /stations/<id>/compounds/seen-before answers 200 on Academic (copy: 'stays available on every tier'), but returns known:false for aspirin that had been docked twice, for the registry-feed reason in 2.23. The Pro-only registry list says 'requires Arene Docking Pro' (403) as intended. | **FAIL** | `curl -X POST .../compounds/seen-before -d '{"smiles":"CC(=O)Oc1ccccc1C(=O)O"}'  (see 2.23)` |
| 6.05 | Pro pack with TIER=pro and no licence key | (API call, no click; the same container swap is what an owner does by editing .env and restarting) | The container refuses to start and restarts in a loop: 'DOCKING_PRO_LICENSE_KEY is required for Pro/Enterprise tiers in production deployments.' Fail-closed by design; the only place the message appears is `docker logs`. | **NOTE** | `dcx.sh pro secrets/pro-nokey.env '' up -d ; docker logs tier-d8cfa6de-pro-api \| tail -3` |
| 6.06 | Pro key with one character changed (bad signature) | (API call, no click; the same container swap is what an owner does by editing .env and restarting) | Same crash loop: 'DOCKING_PRO_LICENSE_KEY is invalid (it does not verify as a vendor-signed key).' The app is simply unreachable (HTTP 000); a lab owner who mistypes the key sees no page, only `docker ps` showing 'Restarting'. Note the contrast with the lapsed key (6.01) which degrades gracefully. | **NOTE** | `dcx.sh pro secrets/pro-badsig.env '' up -d ; docker ps ; docker logs tier-d8cfa6de-pro-api \| tail -3` |
| 6.07 | Pro pack upgraded to Enterprise key, same data | (API call, no click; the same container swap is what an owner does by editing .env and restarting) | client-config tier=enterprise, state valid, expiry 2099-12-31. Enterprise routes open (31 x 200; the 400/404s are my probe's missing users and e-sign secret). Runs made while on Pro have no audit trail: GET /admin/audit/runs/<pro-era run> 404 'No audit log for run', and /admin/audit/events/prepare on the new stack reports verified 0 / total 0 / ok:false (an empty log reads as not-ok). Usage dashboard does count the Pro-era runs (total_runs 10). | **PASS** | `dcx.sh pro "<main>/.env secrets/pro-as-ent-override.env" '' up -d ; ent_probe.py http://127.0.0.1:8101 upgraded pro-a-vina-plip-p2rank <pro-era run>` |
| 6.08 | Enterprise pack downgraded to a Pro key, same data | (API call, no click; the same container swap is what an owner does by editing .env and restarting) | client-config tier=pro. All 36 Enterprise-only calls answer 403 'requires Enterprise tier'; Pro features (run comparison, ADMET, backup ZIP 4 064 829 bytes, batch cap 2000) still work. Nothing is deleted: the earlier run folder still holds audit.jsonl, audit.head.json and esign.jsonl, results/cloud_batch job folders remain and _team.db still has the 29 audit events; they are simply unreadable through the app until Enterprise returns. /admin/capabilities on the downgraded stack still reports every permission true (view_audit_trail, manage_users ...) next to tier=pro. | **PASS** | `dcx.sh ent "<main>/.env secrets/ent-as-pro-override.env" '' up -d ; ent_probe.py http://127.0.0.1:8102 downgraded ent-a-vina-plip-p2rank run_20261231_154108` |
| 6.09 | Identity enforcement kept after a downgrade (per-user keys + SSO) | (API call, no click; the same container swap is what an owner does by editing .env and restarting) | tier_manager/api_identity_enforced() is meant to keep enforcement after a downgrade when per-user keys exist. This needs real SSO users and per-user keys (Google sign-in with the owner's account). | **NOT RUN** | `-` |
| 6.10 | DOCKING_PRO_FORCE_DOWNGRADE=1 | (API call, no click; the same container swap is what an owner does by editing .env and restarting) | Not testable through the pack: the customer compose does not forward it (see 7.01). | **NOT RUN** | `-` |

### 7. Enterprise settings a pack .env cannot reach (as shipped vs variable forced in)

| ID | Feature | What I clicked | What I saw | Result | Command |
|---|---|---|---|---|---|
| 7.01 | Which variables does the shipped customer compose forward? | (API call, no click: see section 8 for the UI walk) | With a pack .env that sets DOCKING_PRO_WEBHOOK_SECRET, _WEBHOOK_URL, _ESIGN_REAUTH_SECRET, _SCIM_TOKEN, _RETENTION_DAYS, _ELN_ENABLED, _FORCE_DOWNGRADE and _AUDIT_STRICT, `docker compose config` lists 41 container variables: only AUDIT_STRICT (and AUDIT_HMAC_KEY, the control) arrive. The other seven, and DOCKING_PRO_LICENSE_SEATS, the ELN base-URL/API-key variables, the cloud (AWS/Slurm) variables, are NOT passed. Names only were extracted; no values printed. | **FAIL** | `dcx.sh ent "<main>/.env secrets/ent-passthrough.env" "" config \| <names-only filter>   (docker-compose.customer.yml has no such entries: git grep -c WEBHOOK_SECRET origin/main -- docker-compose.customer.yml -> 0)` |
| 7.02 | E-signature: as shipped vs with DOCKING_PRO_ESIGN_REAUTH_SECRET forced in | (API call, no click: see section 8 for the UI walk) | As shipped: 400 'DOCKING_PRO_ESIGN_REAUTH_SECRET must be set ... add it to .env, restart' (and adding it to .env does nothing, see 7.01). With the variable forwarded by an extra compose override: POST /admin/audit/esign HTTP 200, a signed record (signer 'api', meaning reviewed, artifact sha256, kind audit_certificate_text). | **FAIL** | `as shipped: ent_probe.py (ESIGN line). forced in: dcx.sh ent ... pass-through.yml up -d, then POST /admin/audit/esign with password_or_reauth_token` |
| 7.03 | Webhook on run completion: as shipped vs secret forced in | (API call, no click: see section 8 for the UI walk) | The Run page / station config accepts a webhook URL and the job completes. As shipped the run log says 'Webhook delivery skipped ... DOCKING_PRO_WEBHOOK_SECRET is unset — refusing unsigned delivery' and nothing reaches the endpoint; the user is not told. With the secret forwarded: delivery attempted 3 times and fail-closed on DNS for my deliberately unresolvable public-https name (no data left the box). | **FAIL** | `run_job.py http://127.0.0.1:8102 ent-a-vina-plip-p2rank W4_webhook_as_shipped --reuse-station --max-ligands 1 ; docker logs tier-d8cfa6de-ent-api \| grep -i webhook` |
| 7.04 | Webhook receiver reachable inside a customer deploy | (API call, no click: see section 8 for the UI walk) | A local receiver cannot be used: on a customer deploy only public https URLs pass validation. http://localhost:9911 and http://127.0.0.1:9911 were both 'rejected (invalid or unsafe)' (url_safety.py: allow_localhost_http is honoured only when not is_customer_deploy()). The Run page hint reads 'Only https webhooks are allowed (except localhost)', which is not true on the shipped pack. End-to-end delivery and the X-Arene-Signature header therefore NOT RUN (would need a public https endpoint; I will not send run data off the box). | **NOT RUN** | `station config PUT workflow.webhook_url=http://localhost:9911/hook, then docker logs ... \| grep 'Webhook URL rejected'` |
| 7.05 | SCIM provisioning: as shipped vs token forced in | (API call, no click: see section 8 for the UI walk) | As shipped /admin/identity/scim -> enabled:false. With DOCKING_PRO_SCIM_TOKEN forwarded: enabled:true, GET /scim/v2/Users with the bearer token -> 200 empty ListResponse, wrong token -> 401. (SCIM user creation not run.) | **FAIL** | `curl -H 'Authorization: Bearer <test token>' http://127.0.0.1:8102/scim/v2/Users` |
| 7.06 | Retention window: as shipped vs DOCKING_PRO_RETENTION_DAYS forced in | (API call, no click: see section 8 for the UI walk) | As shipped GET /admin/retention/config -> retention_days null, default_days 90. With 45 forwarded -> retention_days 45, default_days 45. | **FAIL** | `curl http://127.0.0.1:8102/admin/retention/config` |
| 7.07 | ELN: DOCKING_PRO_ELN_ENABLED forced in | (API call, no click: see section 8 for the UI walk) | With the variable forwarded Benchling shows enabled:true, configured:false (its base-URL and API-key variables are not forwarded either). A real push needs a Benchling tenant: NOT RUN. | **NOT RUN** | `curl http://127.0.0.1:8102/admin/eln/connectors` |
| 7.08 | Strict audit vs non-strict control | (API call, no click: see section 8 for the UI walk) | Same fault (every INSERT into audit_events aborted) and the same action (create legal hold). AUDIT_STRICT=1: HTTP 500 E9000 (see 4.04). AUDIT_STRICT empty: HTTP 200, hold created, audit_events count unchanged (26 -> 26): the audit record is silently lost. So AUDIT_STRICT does what it says, and only Enterprise's AUDIT_STRICT reaches the container. | **PASS** | `dcx.sh ent ... pass-through.yml (strict empty) then the trigger probe of 4.04` |

### 8. Browser walk (built-in browser pane, http://127.0.0.1:8101/app and :8102/app)

| ID | Feature | What I clicked | What I saw | Result | Command |
|---|---|---|---|---|---|
| 8.01 | First run: licence + privacy screen | Logged in with the test API key; opened the Privacy tab, ticked the box, clicked 'I accept' on each stack (owner said yes in chat). | 'Before you start': DRAFT EULA (draft-2026-12-06) and privacy statement, labelled 'DRAFT — needs lawyer review'; accept enabled only after the Privacy tab is opened. Settings later shows 'Accepted ... (EULA draft-2026-12-06, privacy draft-2026-12-25)'. | **PASS** | `browser: http://127.0.0.1:8101/app, then :8102/app` |
| 8.02 | Tier as the app reports it: Pro | Opened the app, sidebar, Settings, 'Show tier comparison'. | Sidebar 'Pro · v1.0.4'. Nav: New docking, Projects, Setup, Ligands, Run, Results, Compounds, Export, Settings: NO Admin item. Settings -> 'Show tier comparison' renders the plan table. Below it the link reads 'Upgrade to Pro — contact sales' while the licence is already Pro (web/src/pages/SettingsPage.tsx renders it unconditionally; it should point at Enterprise on a Pro licence). I did not count the table's rows in the browser. | **NOTE** | `browser: :8101/app/settings` |
| 8.03 | Tier as the app reports it: Enterprise | Logged in on :8102, read the sidebar. | Sidebar 'Enterprise · v1.0.4' and an extra 'Admin' nav item. Admin page header flags: audit_trail, team_workspace, compliance_pack, eln_connectors, identity_metering, cloud_batch, run_history all 'on'; 'SSO disabled · RBAC inactive'. | **PASS** | `browser: :8102/app/admin` |
| 8.04 | Guided new-docking wizard (Pro) | Opened 'New docking' on project pro-a-vina-plip-p2rank. | 5-step guide (Protein structure, Binding area, Test compounds, Review & dock, Download figures); step 4 shows protein VKORC1_Human, 'Search box from the bound molecule SWF.', engine 'vina · exhaustiveness 4 · 5 poses · PLIP on', a 'Dock now' button. The sidebar checklist has every setup item ticked; only 'Export CSV or PDF report' is open. I did not press 'Dock now' (the jobs were driven through the same API calls, 2.02). | **PASS** | `browser: :8101/app/` |
| 8.05 | P2Rank pocket detection (Pro) on the Setup screen | Setup -> Detection method 'p2rank' -> 'Auto-detect binding sites'. | 3 pockets ranked by score: 25.730 centre (-8.2, 22.9, 56.1), 11.270, 1.800, with an 'Apply selected pocket' button. The method list offers fpocket and p2rank. | **PASS** | `browser: :8101/app/setup` |
| 8.06 | Setup screen: covalent residue, ensemble upload, redock validation | Read the Setup page. | Present on Pro: 'Covalent residue (Pro+)', 'Ensemble docking (Pro)' with 'Upload ensemble ZIP (2–20 PDB frames)', redocking validation. I did not use the file picker (ensemble was uploaded through the API, 2.08). | **PASS** | `browser: :8101/app/setup` |
| 8.07 | Ligands screen (Pro): presets, stereo, tautomers | Read the Ligands page. | PubChem search, add from SMILES (R/S pair or single), batch paste, SDF/MOL2 upload, 'Library screening presets' (Fragment-like demo (24), Drug-like mini set (24), Diversity POC set (24)), 'Expand stereoisomers', 'Preview tautomers'. With Covalent mode saved, the page says 'Covalent mode is on — set a warhead per ligand (acrylamide, chloroacetamide, or custom).' and each ligand gets a 'Warhead' select showing '(none)' or 'acrylamide'. A scripted attempt to switch acrylamide_probe's select to chloroacetamide snapped back to acrylamide (not diagnosed: option value may differ from its label). | **NOTE** | `browser: :8101/app/ligands` |
| 8.08 | Run screen (Pro): engines, consensus, modes, batch | Read the Run page. | Scoring engine: 'AutoDock Vina', 'Vinardo (Pro+, runs on CPU)', 'GNINA (GPU edition only)' with the plain message 'GNINA needs the GPU edition ... This installation is the standard CPU edition, so runs use AutoDock Vina.' Consensus scoring Off / On (Vina + Vinardo rank). Docking mode Standard / Covalent. Workflow options: tautomers, PLIP, PAINS, SA filter. 'Batch screening (CSV queue)' with 'Run local batch'. No webhook field and no cloud backend on Pro. | **PASS** | `browser: :8101/app/run` |
| 8.09 | Covalent docking from the Run screen | Run -> Docking mode Covalent -> 'Save run settings' -> 'Dry-run validation' on project pro-f-covalent (residue A:277 and the warhead were set earlier through the API, 2.09; the Ligands screen shows acrylamide_probe with warhead 'acrylamide'). Dry-run clicked twice, the second time after revisiting the Ligands screen. | Live run log: 'Dry-run failed: Ligand acrylamide_probe: warhead is (none). Choose a warhead for covalent docking.' The Ligands screen still shows 'acrylamide'. The Run screen also shows the earlier job: 'Run error: Covalent docking requires prepared conjugate PDBQT paths' and 'covalent prep failed for ligand acrylamide_probe, skipped'. Same result as the API (2.09). | **FAIL** | `browser: :8101/app/run (project pro-f-covalent)` |
| 8.10 | Results (Pro): scope, hits, interactions, ADMET, compare, analysis | Results page; Interactions tab; Compare tab with baseline run_20261231_153631 and compare run_20261231_155136 -> 'Compare'; Analysis tab. | Interactions tab: 'No PLIP rows for this scope yet' with an 'Analyze missing PLIP' button, and the ADMET cards (aspirin, ibuprofen, caffeine ...). Compare tab: banner 'Scoring engines differ (vina vs vinardo); deltas are directional only.' aspirin -6.812 -> -5.055, delta 1.757. Analysis tab: score-vs-size plot (Pearson r -0.96, n 5). | **PASS** | `browser: :8101/app/results` |
| 8.11 | Benchmark / enrichment, publication figures, medchem pack buttons | Analysis tab -> 'Generate enrichment report' (benchmark demo) and 'Generate publication figures'. The medchem pack buttons were looked at, not clicked. | Enrichment: ROC-AUC 0.965, EF@1% 3, n 30 (10 actives). Publication figures: the post-docking suite produced files (e.g. VKORC1_Human_interaction_heatmap.png, publication_admet_table_*.png); GNINA-dependent figures show 'Waiting ... Needs a GNINA run'. Medchem pack buttons are present; the file itself was fetched through the API (2.16). | **PASS** | `browser: :8101/app/results (Analysis)` |
| 8.12 | Compounds screen (Pro): the registry as the user sees it | Compounds -> 'Index existing runs'. | 'Indexed 1 run(s) (2 already up to date), 0 compound/run record(s).' then '0 compound(s)' and 'Nothing indexed yet' on a project with three completed runs (Pro, :8101). Enterprise (:8102) shows the same empty state on first open (I did not press Index there; API result in 3.08). | **FAIL** | `browser: :8101/app/compounds and :8102/app/compounds` |
| 8.13 | Export screen (Pro) | Read the Export page (project with no results in scope). | Merged CSV / Excel / PDF / summary.txt / Raw screening CSV, poses SDF + PyMOL script, methods paragraph, 'Project backup ZIP' with 'Download project ZIP'. I did not click any download (API fetches in 2.15-2.22). | **PASS** | `browser: :8101/app/export` |
| 8.14 | Admin (Enterprise): Overview, Audit, Retention, Compliance pack, Usage/cloud, Identity, ELN, Users/SSO, Run history | Opened Overview, Audit, Retention, Compliance pack, Usage / cloud, Identity, ELN, Users / SSO (8 of the 9 sections; 'Run history' not opened in the browser). Pressed 'Run IQ' on Compliance pack. Other buttons in those sections were not pressed (their API twins are 4.01-4.13). | All eight sections load with their controls. Overview: flag list all 'on'. Audit: Load team runs, certificate PDF download, 'E-sign audit certificate' whose re-auth field is greyed with the placeholder 'signing disabled — e-sign...' (secret unset, see 4.07), central audit event export. Compliance pack: legal holds, 'Run IQ' -> 'IQ: 8 check(s)' with the JSON check list (first checks pass), 'Run OQ', 'Evidence ZIP'. Retention: threshold + scope + Preview / Confirm purge. Usage / cloud: 'Load dashboard', 'Refresh all cloud jobs'. Identity: 'SCIM is Users only (no Groups). SAML is supported via an IdP SAML→OIDC bridge — there is no native SAML SP / ACS URL.' ELN: 'List connectors', 'Benchling dry-run preview', a live-push confirmation checkbox. Users / SSO: 'Load users'. | **PASS** | `browser: :8102/app/admin` |
| 8.15 | Run screen (Enterprise): webhook field and cloud backend | Run page on ent-a-vina-plip-p2rank (read only; I typed no URL there). | 'Completion webhook URL (Enterprise)' field (placeholder https://hooks.example.com/..., tooltip 'HTTPS webhook notified on job completion/failure (Slack/Teams incoming webhooks or custom endpoints)') and a 'Cloud backend' select (currently 'local', help text 'Enterprise cloud offload for batch CSV queue (Slurm or AWS Batch)') with a 'Cloud batch jobs' heading. The field is offered, but on the shipped pack delivery is skipped without telling the user (7.03). | **NOTE** | `browser: :8102/app/run` |
| 8.16 | Projects list on Enterprise after IQ/OQ | Projects page. | A row '_compliance' with 'Cannot open: folder has no station.yaml (incomplete station)' sits among the user's projects (an internal folder the compliance checks create). | **NOTE** | `browser: :8102/app/stations` |
| 8.17 | Pro refuses the Enterprise screens | Looked for Admin on Pro (nav, Run page); typed the direct URL http://127.0.0.1:8101/app/admin. | No Admin nav item, no webhook field, no cloud backend on Pro. The direct /app/admin URL renders a gate page: 'Server tier is pro. Enterprise Admin (SSO users, ELN, audit, retention) requires the Enterprise desktop shortcut / license.' with 'Available on this tier' (batch CSV queue). The wording talks about a 'desktop shortcut', which a Docker customer pack does not have (wording NOTE). The API answers 403 for the same features (section 5). | **PASS** | `browser: :8101/app/admin` |
| 8.18 | Ensemble ZIP upload through the file picker, medchem/CSV/PDF downloads, Dock now button | Not clicked: file picker and downloads need approvals I did not have; the same calls ran through the API. | API-level results in 2.08, 2.15-2.22. | **NOT RUN** | `-` |



## Closing stamps

Taken after the last test and after `git fetch origin`. First the report worktree (`dirty=1` is this report and its folder, not yet committed), then the detached build tree the containers were built from:

```
TREE-STAMP path=C:/Users/Admin/AppData/Local/DockingProBuild/repo/.claude/worktrees/affectionate-sammet-0fad3b head=54df6c483fc8 branch=claude/pro-enterprise-tier-test-17de46 origin_main=54df6c483fc8 behind=0 ahead=0 dirty=2 fetched=2026-12-31T17:02:00Z
TREE-STAMP path=C:/Users/Admin/AppData/Local/DockingProBuild/repo/.claude/worktrees/tier-test-build head=54df6c483fc8 branch=DETACHED origin_main=54df6c483fc8 behind=0 ahead=0 dirty=0 fetched=2026-12-31T17:02:03Z
```

`origin/main` did not move: opening and closing stamps carry the same `origin_main` (`54df6c483fc8`), so no commit landed during the test and nothing needs re-checking against `src/`, `web/`, the Dockerfile, the compose files or `scripts/`.

TREE-STAMP path=C:/Users/Admin/AppData/Local/DockingProBuild/repo/.claude/worktrees/affectionate-sammet-0fad3b head=54df6c483fc8 branch=claude/pro-enterprise-tier-test-17de46 origin_main=54df6c483fc8 behind=0 ahead=0 dirty=2 fetched=2026-12-31T17:02:00Z

