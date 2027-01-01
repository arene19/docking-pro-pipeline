# Tier-fix review: can a Pro or Enterprise lab now do what the fixes claim?

Review of PRs 343, 344, 345, 346, 347, 348 and 350 (fixes for `docs/reviews/PRO-ENTERPRISE-TIER-TEST-2026-12-31.md`).
Run 2027-01-01 by session `local_14ba1c6a` (reviewer; it edited, pushed and merged no fix branch).
**This note is docs-only.** Scripts and raw outputs: `docs/reviews/tier-fix-review-2026-12-31/`.
**CI is off until 2027-01-01: the seven fix PRs merged with no CI, and this note's PR has none either.**

## Result

- **Every fix does what its text claims; covalent docking still yields no pose, which PR 347's text admits.** A lab on the shipped pack, using the screens, now sees its docked compounds on Compounds, gets "Already docked in this project", has the e-sign PIN, SCIM token and retention days from the pack `.env` take effect, reads *why* a bad or missing licence key was refused, loads `/openapi.json`, and reads the corrected wording.
- **FAIL for the buyer goal "run covalent docking" (rows 2.09, 8.09).** PR 347 carries the warhead and the residue to the run and the dry run now passes, but the run returns no pose and the job still says *completed* with 0 result rows. PR 347 says so itself ("a third cause remains"); PR 351 (open) would refuse the run up front instead.
- **Refused keys: no paid route answered in 15 of 15 unlicensed starts** (missing, one-character-wrong, truncated, five forged shapes, Enterprise settings with no licence, two Academic starts). Exact Clopper-Pearson 95% interval for "a paid route answers": 0 to 21.8% (0/15; the interval is wide because 15 is a small number of scenarios, each of which probes 43 routes).
- **Two new problems found, neither in a fix's text:** (1) PR 345 forwards `DOCKING_PRO_WEBHOOK_URL`, so a lab that sets it without the secret now gets the dead page PR 344 removed for keys (container restarts, reason only in `docker logs`); `.env.example` still calls the secret "Optional". (2) On a pure Academic install "already docked here" never finds anything, although `docs/TIER_COMPARISON.md` ticks it for Academic.
- **Gating not broken:** the 27-route gate matrix is identical on Pro, Enterprise and Academic to the tier test's own evidence and to the pre-fix image (27/27 routes each; exact 95% lower bound 87.2% that a route is unchanged). Rows 6.01, 6.02, 6.04, 6.08 re-run: no change in gating.

## What was tested

```
TREE-STAMP path=.../optimistic-edison-82f395 head=545531ac5203 branch=claude/tier-test-fix-review-e5e2fa origin_main=545531ac5203 behind=0 ahead=0 dirty=1 fetched=2027-01-01T11:22:44Z
```
(`dirty=1` is this note's own untracked evidence folder; the stamp at the image build, 10:45:29Z, read `dirty=0`.) `origin/main` 545531a contains the six fix merges (8c40754, 714e08f, 5b43d25, f2cedb8, baf6332, 1c17568), PR 349 and PR 350.

| | Image | Compose file | Meaning |
|---|---|---|---|
| **green** | `docking-pro:tier-14ba1c6a`, id `sha256:8ca022cb9c32…6692d`, built from tree 545531ac5203 (web build + image, under the suite lock) | `docker-compose.customer.yml` of that tree | after the fixes |
| **red** | `docking-pro:tier-d8cfa6de`, id `sha256:7d04026aa0e9…22ef9`, built from 54df6c4 (the tier test's own image) | `docker-compose.customer.yml` of 54df6c4 | before the fixes |

Both are the customer pack (`DOCKING_PRO_DEPLOY=customer`), one stack per tier (Pro :8201/:8301, Enterprise :8202/:8302, Academic :8203) and a scenario slot (:8204/:8304) restarted per key case. Compose projects `tier-14ba1c6a-*`; the live `docking-pro-api` was not touched. Files from the image were grepped for each fix's marker before testing. The Pro key is the tier test's minted one; the Enterprise key is this box's installed one, read by script and never printed. No key, PIN, token or API key is in this folder: a scan of 95 files for 16 secret values and every 20-character window of them found nothing, and a planted 40-character slice of a real secret was found (control).

## One row per fix

Commands are in `tools/`; "green" and "red" are the two stacks above. `run_job.py` runs a real Vina job through `POST /jobs`.

| Row | Fix (PR) | Command run | Green (after) | Red (before) | Verdict |
|---|---|---|---|---|---|
| **2.25** `/openapi.json` | 343 | `oaprobe.py <base> <label>` | 200, 155 234 bytes, OpenAPI 3.1.0, 155 paths, 50 `$ref`s all resolve, no `/app*` in the schema, SPA routes still 200; same 200 on Enterprise (158 paths) and Academic | **500** on `/openapi.json`, with and without a key; `/docs` 200 (`evidence/oaprobe.txt`) | **PASS** |
| **6.05, 6.06** refused key | 344 | `keymatrix.sh green <15 envs>` then `keyprobe.py` on each; `unit_keys.py` in-process on both trees | see the key table below: container healthy, Academic, state `missing`/`invalid` at severity `error`, 0 paid routes | container restarts ≥3 times, `/health` unreachable, reason only in `docker logs` (6 scenarios run; in-process all 13 refused cases raise `ProductionDeployError`) | **PASS** (with the limits in findings F1, F2) |
| **6.05, 6.06** login screen | 344 | browser to `:8204/app/` with `pro-badsig`, `ent-nokey`, `academic` | badsig: *"License problem: License not accepted: the license key's signature does not match this product (wrong or edited key)."*; nokey: *"License problem: No license key found. This install is set up for Enterprise…"*; **Academic no-key: no banner** | no page at all | **PASS** |
| **7.01** what the pack forwards | 345 | `docker compose config` of each tree, names and lengths only (`evidence/compose-env-names-*.txt`) | 74 service env entries; e-sign PIN, webhook URL/secret/allowlist, SCIM token, retention days, ELN list, force-downgrade and seat count all present (unset ones as empty); inside the container the same names, e.g. `SCIM_TOKEN` 32 chars, `FORCE_DOWNGRADE` 0 | 41 entries; all of those **absent** (`AUDIT_HMAC_KEY` present on both) | **PASS** |
| **4.07, 7.02** e-signature | 345 | `POST /admin/audit/esign` with right, wrong and empty PIN (`evidence/esign-1.txt`) | right PIN **200** with a signed record; wrong PIN 400 "invalid PIN"; empty 400 "PIN is required" | all three **400** "must be set … add it to `.env`" | **PASS** |
| **7.05** SCIM | 345 | `fixprobe.py` | `/admin/identity/scim` enabled; `/scim/v2/Users` 200 with the token, 401 with a wrong one | enabled false, `/scim/v2/Users` 404 | **PASS** |
| **7.06** retention | 345 | `fixprobe.py` | `retention_days` 45 / default 45 | null / 90 | **PASS** |
| **7.07** ELN | 345 | `fixprobe.py` | Benchling `enabled` true, `configured` false | `enabled` false | **PASS** (a real push to a tenant: not run) |
| **7.03** webhook at run end | 345 | set station `webhook_url`, run `run_job.py`, read the container log | secret reaches the process; log shows *delivery attempt 1/3 … failed* ×3 (host does not resolve) | *"Webhook delivery skipped … `WEBHOOK_SECRET` is unset — refusing unsigned delivery"* | **PASS for the claim** (settings arrive). **Delivery to a real endpoint: NOT RUN** |
| **7.04** webhook hint on a customer install | 348 | browser, Enterprise Run page, URL `http://localhost:9000/hook`, *Save run settings* | *"Only public https webhooks are allowed on this install (http and localhost addresses are refused)."* | served bundle has only the old *"(except localhost)"* wording, not the new text | **PASS**, one gap (F5) |
| **2.23** registry after real runs (Pro) | 346 | `regprobe.py`, after two completed runs (aspirin, warfarin_S) | `GET /compounds` total 2; seen-before `known:true, runs=2` for both; an undocked station ligand, caffeine and a bad SMILES give `known:false`; empty list 400; CSV export works; a later tautomer run brings it to 3 | total **0**, `registry_present` false, seen-before `known:false` for both; backfill `compounds_registered 0` | **PASS** |
| **2.23** on Enterprise | 346 | same | total 1, warfarin_S `known:true runs=3`, aspirin `false` (never docked there) | n/a | **PASS** |
| **8.12** Compounds screen | 346 | browser, `:8201/app/compounds` | "3 compound(s)" with ligand, InChIKey, runs, best score, best per target, decision | tier test's own screen walk read "0 compound(s)"; red API total 0 (red screen not re-walked) | **PASS** |
| **"already docked here" on the Ligands screen** | 346 | browser, paste `asp_paste,CC(=O)OC1=CC=CC=C1C(=O)O` in *Batch paste* | *"Already docked in this project: 1 of 1 — asp_paste — best -6.81 kcal/mol over 3 runs (VKORC1_Human -6.81); decision: not triaged yet. You can still dock them — this is a heads-up, not a block."* | red API `known:false` for the same SMILES | **PASS** (the single-SMILES form has no such notice; only batch paste does) |
| **2.09, 8.09** covalent docking | 347 | `run_job.py --covalent` (residue `A:277`, ligand `acrylamide_probe`, warhead acrylamide) | dry run **ok**; log *"Covalent residue A:277 … is A:272 in the prepared receptor … (CYS, 0.000 A apart)"*; then the job **completes** with `best_affinity inf`, `success False`, `Vina runtime error: Cannot do the global search. Ligand(s) was(ere) not initialized.`; Results shows **0 rows** and status *completed*; only *Run notes* carries *"did not complete a verified covalent docking run"* | dry run **refused**: *"warhead is (none). Choose a warhead for covalent docking."* | **PARTIAL: FAIL for the goal.** Causes 1 and 2 fixed (PASS); no lab gets a covalent pose |
| **8.02** upgrade link | 348 | browser, Settings → *Show tier comparison* (Pro) | link reads *"Upgrade to Enterprise — contact sales"*; the REST API row reads "✓ (React UI mode)" | served bundle has only *"Upgrade to Pro — contact sales"* | **PASS**, one slip (F6) |
| **8.17** Admin gate page | 348 | browser, `:8201/app/admin` (Pro) | *"Server tier is pro. Enterprise Admin (SSO users, ELN, audit, retention) requires an Enterprise license."* | bundle: *"requires the Enterprise desktop shortcut / license"* | **PASS** |
| **8.16** `_compliance` in Projects | 348 | `ent_probe.py` (runs IQ and OQ), then `GET /stations` and browser `:8202/app/stations` | `incomplete: []`; the Projects screen lists gate-green-ent, iqoq_hold_1, rev-ent-green only | `incomplete: [{"id":"_compliance"}]` after IQ/OQ (red via API) | **PASS** |
| **5.02** SAML wording | 348 | `GET /admin/identity/saml-readiness` on Pro | 403 *"SAML readiness requires Enterprise tier"* | 403 *"Identity metering requires Enterprise tier"* | **PASS** |
| **6.07** empty audit log after upgrade | 348 | `POST /admin/audit/events/prepare` on a Pro stack upgraded to an Enterprise key | `ok:true, empty:true, verified 0, total 0` | `ok:false` with the same counts | **PASS**, one caution (F9) |
| **6.03** REST API copy | 350 | Academic stack: run a job through `POST /jobs` (`run_job.py`, completed, 2 rows); in-app tier table; `docs/TIER_COMPARISON.md` | Academic answers the job routes; in-app table and the docs both read "✓ (React UI mode)" for Academic | `docs/TIER_COMPARISON.md` at 54df6c4 read "—" for Academic (red Academic not run, red in-app table not opened) | **PASS**: copy and code agree (Streamlit mode not tried) |

Totals over the 21 lines above: 19 PASS, 1 PARTIAL/FAIL (covalent), 1 PASS for the claim with the delivery half NOT RUN (7.03). On red, the same API commands reproduced the tier test's failure for every row that has an API form; the screen rows (7.04, 8.02, 8.12, 8.17) use the served bundle or the tier test's own screen walk (see *What I did not check*).

## Key refusal: trying to get a paid route to answer (PR 344)

Method: for each scenario, the x-slot stack was started from an env file, then `keyprobe.py` ran the 27-route `gate.py` matrix plus 16 more paid routes (compound registry ×3, users, audit export, e-sign, retention, ELN, legal holds, metering, usage dashboard, cloud batch, SCIM, SSO login/providers, `/auth/login`). **A 200 on any route that an Academic start refuses is a FAIL.** Full output: `evidence/keymatrix-green.txt`, `keymatrix-red.txt`, per-scenario `gate-green-*.txt`.

| Scenario (env) | Green: container | Green: app says | Paid routes answering 200 | Red (pre-fix) |
|---|---|---|---|---|
| Pro, no key | healthy, 0 restarts | Academic, `missing`/error | **0** | crash loop: "LICENSE_KEY is required…" |
| Pro, one character changed | healthy | Academic, `invalid`/error, "signature does not match" | **0** | crash loop: "is invalid" |
| Pro, truncated | healthy | Academic, `invalid`/error, "not in a recognised format" | **0** | crash loop |
| Enterprise, no key | healthy | Academic, `missing`/error | **0** | crash loop |
| Enterprise, one character changed | healthy | Academic, `invalid`/error | **0** | crash loop |
| Enterprise, truncated | healthy | Academic, `invalid`/error | **0** | (in-process: raises) |
| Enterprise key signed by a foreign key | healthy | Academic, `invalid`/error | **0** | crash loop |
| Enterprise key with the tier edited | healthy | Academic, `invalid`/error | **0** | (in-process: raises) |
| Enterprise key with the expiry edited | healthy | Academic, `invalid`/error | **0** | (in-process: raises) |
| Enterprise key in the legacy HMAC shape | healthy | Academic, `invalid`/error | **0** | (in-process: raises) |
| Garbage string as key | healthy | Academic, `invalid`/error | **0** | (in-process: raises) |
| One-char-wrong Enterprise key **with** SCIM, e-sign, webhook, retention and ELN set in `.env` | healthy | Academic, `invalid`/error | **0**; `/scim/v2/Users` 404 with the right token; admin SCIM/retention/ELN/e-sign 403 | (in-process: raises) |
| No Enterprise key **with** the same settings | healthy | Academic, `missing`/error | **0**; same 404/403 | (in-process: raises) |
| Academic start, no key (`academic`, `academic-settings`) | healthy | Academic, `missing`/**info** (no banner) | **0** | starts (unchanged) |

- **Result: 0 of 15 unlicensed starts answered a paid route** (exact Clopper-Pearson 95% interval 0 to 21.8%).
- In-process (`unit_keys.py`, `evidence/unit-keys.txt`): all 13 refused cases start and resolve Academic with no paid feature on green; the same 13 raise `ProductionDeployError` on the pre-fix source (red ran in containers for 6 of them).
- **Mangled valid keys** (`keyshape.py`): a valid Pro key with a leading or trailing space, newline, CRLF, or single or double quotes is still accepted as Pro (same as pre-fix). A key with a space inside, last character dropped or changed, first character changed, upper-cased, doubled, empty or only spaces is refused: Academic, no raise (pre-fix: raise).
- **The tier hint alone grants nothing:** `DOCKING_PRO_TIER=enterprise` with no key resolves Academic on a dev start and a customer start, and with a garbage key, on both trees (`nonprod.py`). `FORCE_DOWNGRADE=1` with a valid Enterprise key gives Academic (`downgraded`/info).
- **One case is not a bypass but may surprise:** a valid Pro key with `DOCKING_PRO_TIER=academic` runs as Pro; the hint never lowers a real key. Unchanged by the fix.

## Gating regression (27-route matrix, `gate.py`)

| Compared | Result |
|---|---|
| green Pro vs tier test `gate-pro.txt` | 27/27 same statuses |
| green Enterprise vs `gate-ent.txt` | 27/27 same |
| green Academic vs `gate-academic.txt` | 27/27 same |
| green Pro with the lapsed key (6.01) vs `gate-pro-expired.txt` | 27/27 same; `maintenance_expired`/warning, still Pro |
| green Pro data restarted with no key (6.02) vs `gate-academic.txt` | 27/27 same; Academic, `missing`/info |
| green vs red, Pro and Enterprise, this session | 27/27 same both |

Exact Clopper-Pearson 95% lower bound for "a route's status is unchanged" at 27/27: 87.2%.

- **6.04 (Academic):** `seen-before` answers 200 but `known:false` for aspirin and warfarin_S after both were docked on an Academic stack (`evidence/regprobe-acad-green.txt`); `GET /compounds`, backfill and CSV export are 403. Same as the tier test. See F4.
- **6.02 (data survives a downgrade):** on the Pro stack restarted as Academic, `/compounds`, backfill and export are 403, and `seen-before` still answers `known:true, runs=4` from the registry built while it was Pro.
- **6.08 (Enterprise data, Pro key):** 36 of 38 Enterprise calls 403; the two non-403 are `/admin/capabilities` (200, lists permissions) and `/admin/runs/history` (200, empty) and are identical on red.
- **6.07 (Pro → Enterprise):** tier enterprise; the audit trail of a Pro-era run is not found (404; red the same); `prepare` is the changed row above.

## Findings beyond the fixes

- **F1. A webhook URL without its secret is now a dead page (new with PR 345; PR 357 is open to fix it, reviewed in the addendum).** `DOCKING_PRO_WEBHOOK_URL` is now forwarded; on Enterprise in production `enforce_production_deploy()` refuses to start if it is set without `DOCKING_PRO_WEBHOOK_SECRET`. Green `ent-url-nosecret`: container restarting (4 restarts when sampled), `/health` unreachable, log: "`DOCKING_PRO_WEBHOOK_SECRET` must be set when `DOCKING_PRO_WEBHOOK_URL` is configured". Red (same `.env`): starts healthy, because the variable never reached it. `.env.example` (the comment above `DOCKING_PRO_WEBHOOK_SECRET`) still says "Optional". This is the failure PR 344 fixed for keys, reached by following PR 345's own documentation. Suggested fix: apply PR 344's treatment (start, refuse webhook delivery, say why on the login page) or reword `.env.example`.
- **F2. Missing `DOCKING_PRO_AUDIT_HMAC_KEY` on an Enterprise key is the same dead page.** Pre-existing (red: restarting too); `CUSTOMER_INSTALL.md` shows the variable. PR 344 left it alone on purpose.
- **F3. Covalent: a finished run that is empty.** With PR 347 the job reaches the docking engine, the engine gets no ligand, and the result row carries `best_affinity inf` and the error string. The job status is *completed* and Results shows 0 rows; only *Run notes* mentions it. PR 351 (open at the time of writing) would refuse the run with the reason. Until one lands the Ligands and Run screens let a lab set up a covalent run that cannot produce a pose.
- **F4. "Already docked here" on Academic never answers `known:true`,** although `docs/TIER_COMPARISON.md` ticks "Already docked here? check at ligand upload" for Academic, and the 403 on the registry says the check "stays available on every tier". PR 346's run-refresh sits behind the registry feature check (`compound_registry_routes.py`: the call to `refresh_registry` is inside `is_feature_enabled(Feature.COMPOUND_REGISTRY)`), so an Academic install's registry stays empty. Not caused by the fixes; the tier test's 6.04 already reported it, and no fix claimed it.
- **F5. Webhook client check lets `https://127.0.0.1:…` through.** The Run screen rejects `http://` and `localhost` on a customer install, but saves `https://127.0.0.1:9443/hook`; at run end the server logs *"Webhook URL rejected (invalid or unsafe)"* and the job still says completed (`evidence/green-job-ent-webhook.txt` and the log line). A lab finds out only from the missing notification.
- **F6. The Enterprise upgrade link opens a "Pro upgrade" e-mail.** Settings (Pro) → *Upgrade to Enterprise — contact sales* has the `mailto:` subject `Arene Docking Pro upgrade`.
- **F7. `/openapi.json`, `/docs` and `/redoc` need no API key** and list 30 `/admin` paths (names only). Same exposure class as before the fix; the fix made the schema loadable.
- **F8. Registry lag of up to ~5 s after a run ends.** PR 346's refresh is throttled per station: a run that completed at +36.8 s first showed `known:true` at +40.8 s (`evidence/green-stale.txt`). A compound pasted in that window reads as not docked.
- **F9. `audit/events/prepare` now returns `ok:true` for an empty log.** `empty:true` says so, and the Admin screen acts on `integrity_error`, not on `ok`; but an API client that reads only `ok` cannot tell "nothing happened in the window" from "the log is gone".
- **F10. `/admin/capabilities` lists every permission true on Pro** (row 6.08 caveat, unchanged).

## What I did not check

- **7.03 delivery to a real endpoint** (nothing was sent off this box; the only evidence is that delivery is now attempted).
- **Red screens in the browser:** red wording is read from the served web bundle (strings counted: 0 of the new texts on red, 1 of each on green), red registry and Projects state from the API, and the tier test's own screen walk. I did not re-walk the red UI.
- **Single-SMILES form:** shows no "already docked" notice (only *Batch paste* does); I did not check whether that is meant.
- **`docker-compose.customer.gpu.yml`, the Streamlit service and `scripts/wsl/serve.sh`:** diff read, not run.
- **SSO users, SAML, per-user keys (tier test 4.13, 6.09)** and a real ELN push: not run.
- **Banner on truncated and forged keys in the browser:** seen for wrong-signature and missing-key only; the other cases use the same code path and the API state is `invalid` with a message in all of them (`evidence/keymatrix-green.txt`).
- **A maintenance-expired Enterprise key** (only Pro was lapsed).
- **Whether the tier-table wording "✓ (React UI mode)" is true with Streamlit** (`DOCKING_PRO_UI` other than `react`).
- **Tautomer, stereoisomer and covalent rows in the registry** beyond one tautomer run.
- **CI:** none exists for these merges; host pytest was not run by me (my change is docs-only).

## Reproduce

`tools/st.sh <red|green> <pro|ent|acad|x> "<env name>" "" up -d` starts a stack from `secrets/<env name>.env` (built by `tools/mkenv.py`, not in this folder); the probes take `<base url> <label> [station]` as their first arguments. The run order is in `tools/runner.sh`, `tools/jobs_pro.sh`, `tools/keymatrix.sh`. Raw outputs: `evidence/`.

## Addendum: PR 357 ("Boot with the reason on screen", reviewed 2027-01-01, head 4346146)

PR 357 removes the boot refusal for `DOCKING_PRO_WEBHOOK_URL` without `DOCKING_PRO_WEBHOOK_SECRET`, adds `shared/deploy_notices.py` (served in `/ui/client-config`, shown by `Layout.tsx`), and reworks the docs. I ran it in-process on a detached worktree of its head and on `origin/main` (aaa6152) (`tools/wh357.py`, `evidence/pr357-review.txt`); each scenario is a clean subprocess with `DOCKING_PRO_DEPLOY=customer`, the tier test's minted Pro key and this box's Enterprise key, `safe_http.safe_post` replaced by a recorder (nothing was sent). No container or browser leg: the suite lock was held by another chat's merge-check.

| Question | Result |
|---|---|
| Does a URL without a secret ever produce an unsigned delivery? | **No.** Enterprise key + URL, no secret (and secret = 3 spaces): `enforce_production_deploy()` starts (main: raises), `_post_webhook` raises `WebhookDeliveryError` and calls nothing, `maybe_notify_run_webhook` skips. Control: with a secret, `_post_webhook` sends a signed request and the run-end path hands it to the sender. `integrations/webhooks.py` is not touched by the PR, so this rests on the same two checks as on main. |
| Does the notice carry a secret value? | **No.** The text is fixed and names only the two variable names. In every scenario none of the `DOCKING_PRO_*` values of 8+ characters (licence key, API key, HMAC key, the webhook URL) appears in the served JSON; control: a planted value that is in the text is found by the same detector. The notice only exists when the secret is empty, so there is none to leak. `/ui/client-config` is served before login, so anyone who can reach the port sees "webhooks are configured but not signed". |
| Does a wrong-tier install get a notice? | **No.** Pro key, Academic, refused Enterprise key (missing and wrong signature), `FORCE_DOWNGRADE`, and a Pro key with `TIER=enterprise`: all with the URL set and no secret, all `notices=[]`, all start, delivery refused as before. |
| The PR's own tests | `tests/test_webhook_secret_is_documented_as_required.py` + `tests/test_license_manager.py`: 49 passed on its head (host, a 5 s targeted leg taken without the lock). Red: the changed license test fails on `origin/main`'s source (1 failed, 42 passed); the new file errors at collection there (imports the new module), which is a weaker red. `scripts/` names no renamed test. |

What PR 357 leaves open:
- **A URL set on the Run screen gets no notice.** The check reads only `DOCKING_PRO_WEBHOOK_URL`. A lab that types the URL into *Completion webhook URL (Enterprise)* (the screen's own path) and has no secret sees the run complete, nothing arrive, and a `docker logs` line only: `deploy_notices()` returns `[]` while `maybe_notify_run_webhook` skips (`tools/wh357_station.py`, `evidence/pr357-station-url.txt`). Unchanged from main, so not a regression, but it is the same outcome the PR exists to remove.
- **The missing `DOCKING_PRO_AUDIT_HMAC_KEY` refusal stays** (a dead page with the reason only in the log): the in-process row with the URL and no HMAC key still raises on the PR head.
- **The notice shows after sign-in** (the `Layout` banner), not on the sign-in card where PR 344's licence notice is.
- **The code comment overstates N-008.** `_post_webhook` refuses an unsigned payload on a production deploy or when the *env* URL is set; a dev start with only a per-station URL sends unsigned (same as main; not reachable on the customer pack, which is a production deploy).
- **Not run:** the banner on a screen, `/ui/client-config` from a container, the vitest file `Layout.deployNotice.test.tsx`.
