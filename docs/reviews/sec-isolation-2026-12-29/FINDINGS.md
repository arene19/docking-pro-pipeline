# Cross-user isolation and egress probe — 2026-12-29

**Claim under test (owner brief):** *one user cannot read, list or export another
user's jobs, files or results, and nothing leaves the machine.*

**Tree:** detached worktree of `origin/main` at `50a1835` (`origin/main` was
`dba8586` when this session started; #274 landed during it).
**Nothing was fixed in this pass** — the brief asked for findings only.

## How this was tested

| | |
|---|---|
| Probe | `tests/test_user_isolation_probe.py` (24 tests, this directory's sibling) |
| Egress probe | `docs/reviews/sec-isolation-2026-12-29/full_run_egress_probe.py` |
| Static route audit | AST, two-pass with transitive closure over same-file helpers |
| Where it ran | container image `docking-pro:1.0.4`, tree mounted at `/app` |

Every probe has a **red control** beside it that removes the one check the probe
relies on and asserts the probe then fails. A probe with no red control cannot
tell *isolated* from *never reached*, and this file marks any such gap.

## Route authorization map (static, AST)

178 routes across `src/docking_pro/api/*.py`; no route decorator exists anywhere
else in `src/`. The first pass of this audit used a guessed list of guard names
and reported 7 unguarded compound-registry routes; that was **wrong** — they call
`_station(caller, station_id)`, which calls `assert_station_access`. The figures
below come from the corrected two-pass version.

- 96 routes carry `{station_id}`; **all 96** reach a station-access primitive.
- 156 of 178 reach an authentication call.
- 22 reach none: `/health`, `/app*` (SPA assets), `/oauth/login`, `/oauth/callback`,
  `/ui/mode`, `/ui/client-config`, `/ui/tier-comparison`, `/ui/desktop-exchange`,
  `/desktop/auth`, `/desktop/session`, `/desktop/session/revoke`, and the six SCIM
  routes. SCIM is gated by its own `Authorization: Bearer` check and 404s when
  `DOCKING_PRO_SCIM_TOKEN` is unset; `/desktop/auth` verifies an OIDC id_token
  against the IdP's JWKS and is rate-limited.

## What in this product can reach the network (static inventory)

Every module in `src/` that imports `requests`, `httpx`, `urllib.request`,
`aiohttp`, `http.client`, `boto3` or `smtplib`:

| Module | Reaches | Trigger |
|---|---|---|
| `pipeline/protein_prep.py` | `https://files.rcsb.org/download/<PDBID>.pdb` | a run whose receptor is not already prepared |
| `chemistry/ccd_cache.py` | CCD component definitions | covalent/residue work needing a component |
| `integrations/pubchem.py` | `https://pubchem.ncbi.nlm.nih.gov` | `POST /stations/{id}/ligands/pubchem/lookup`, a user action |
| `api/product_routes.py` → `updates/client.py` | the configured update manifest URL | `POST /ui/product/update-check`; the SPA calls it when Settings opens |
| `api/report_routes.py` | the configured report URL | **Report this problem**, a user action |
| `shared/desktop_sso.py` | the configured IdP (JWKS) | Enterprise SSO sign-in |
| `integrations/webhooks.py`, `integrations/eln/*` | whatever the admin configured | only when configured |
| `cloud/aws_batch.py` | AWS Batch / S3 | cloud screening, opt-in |
| `integrations/safe_http.py`, `url_safety.py` | — | the SSRF guard the above are meant to go through |

Nothing here is a background beacon: there is no telemetry client, no crash
reporter that is on by default (`crash_report_url` is documented opt-in and
off), and no startup phone-home. The update check carries
`User-Agent: AreneDocking/<version>` and no licence key or install id, and
`DOCKING_PRO_UPDATE_CHECK=0` stops it entirely.

**The browser is clean too.** `web/index.html` and `web/src` reference no
external host: no CDN, no font service, no analytics, and no `fetch()` to an
absolute URL. The built bundle in the live container
(`/app/web/dist/assets/*`) does contain `files.rcsb.org`, `models.rcsb.org` and
`pubchem.ncbi.nlm.nih.gov`, all inside the vendored 3Dmol.js viewer; the app
drives that viewer only through `addModel(data, format)` with data the API
returned, never `$3Dmol.download()`, so those addresses are dead code.

## Network exposure of the API itself

- `docker-compose.customer.yml` publishes `127.0.0.1:8000` and `127.0.0.1:8501`
  — loopback only, not the lab LAN. `DOCKING_PRO_API_BIND` is `0.0.0.0` *inside*
  the container (deliberate, documented in `scripts/wsl/serve.sh`) and the code's
  own default is `127.0.0.1`.
- There is **no CORS middleware** anywhere in `src/`, so a hostile web page
  cannot read a response from the loopback API cross-origin.
- There is also **no `Host`-header allowlist** (`TrustedHostMiddleware` is not
  used). See the DNS-rebinding note under *Didn't check*.
## The red controls, and what each one removes

A green probe here means something only because the same probe is shown able to
go red with one check taken away. Seven of the 26 tests exist for that, and each
removes exactly the check the probe beside it leans on:

| Control | Check removed | What it must then show |
|---|---|---|
| `..._job_gate_is_what_stops_the_peer` | `server._assert_job_owner` | A reads B's job: 200 carrying B's ligand name |
| `..._active_job_listing_filter` | `server._assert_job_owner` | `/jobs/active` hands A the peer's job record |
| `..._station_grant_is_what_stops_the_sweep` | `api.auth.filter_accessible_stations` | the 96-route sweep stops being mostly 403 |
| `..._run_id_sanitizer_is_load_bearing` | `results_export_routes._safe_run_id` | `selected_run_id=../../<other station>/runs/x` is no longer refused |
| `..._station_directories_are_reachable_without_the_filename_check` | the inline `Path(filename).name` test | the traversal target is a real, readable file through the same construction |
| `..._the_egress_recorder_can_see_a_connection` | — (instrument control) | a deliberate connect to 198.51.100.7 appears in the recorder |
| `..._redactor_is_not_simply_emptying_the_line` | — (instrument control) | ordinary log text survives, so the redaction assertion is not vacuous |

Two positive controls sit beside them: `test_route_inventory_is_the_whole_api`
fails if a router silently failed to mount (every `mount_*` call in
`create_app` is wrapped in `try/except Exception: log`), and
`test_owner_can_read_own_job` fails if the probe cannot see a job it *should*
see. The egress script carries its own control inline, so a quiet run cannot be
confused with a blind recorder.

## What this instrument cannot see (carried into the report)

- **A 422 is not a denial.** FastAPI validates path and query parameters before
  the handler runs, so a swept route whose substituted parameter fails
  validation never reaches the station gate. Those are counted and reported as
  *unexercised*, never as isolated.
- **The Streamlit surface is not exercised.** Statically it uses the same
  primitives — `ui/auth.py:159-160` calls `rbac.filter_accessible_stations` and
  `ui/auth.py:172-173` calls `rbac.can_access_station`, and
  `station_selector.py` filters the picker through them — including the same
  "SSO-off installs see everything unrestricted" property. Not run.
- **The browser is not exercised.** The in-process recorder sees what the
  container's Python opens, not what a page in the user's browser fetches.
- **The desktop (Tauri) build is not exercised**, including its local OAuth
  callback listener.
## Logs: what the live install's own log carries

The repo's `workspaces/A/logs/docking_pro.log` is 0 bytes because **nothing ever
ran there** — station A holds four files and an empty `runs/` — not because
logging fails to reach disk. It does reach disk: `/app/logs/docking_pro.log` in
the live container carries startup records from 2026-12-28 07:36.

The install's real data root is **not** the repo. `docking-pro-api` binds
`/mnt/c/Users/Admin/AreneDocking/Pro/{workspaces,results,runs}`; the repo
supplies only `src`, `config`, `scripts`, `tests`, `data`, `VERSION` and
`web/dist`. That root holds four stations and 1676 files, with station logs of
575 KB, 305 KB and 154 KB.

*(Noted in passing, not a security finding: `find /app/workspaces -type f`
inside the running container returns 0 while the host folder holds 1676 files,
so the live API is serving none of that data.)*

Over `Coumarin_CA_FXI/logs/docking_pro.log`, with the ligand names taken from
column 1 of that station's own `results/docking_results.csv`:

| Measure | Result |
|---|---|
| Distinct ligand names present in the log | **13 of 13** |
| Log lines carrying one | **572** |
| Control: same `grep -F -f` over the results CSV | 13 of 13 (instrument works) |
| `grep -ci smiles` over the log | **0** |

So the log carries compound *identity*, not compound *structure*. Structures sit
in `config.yaml` and `results/admet_profile.csv`. Six distinct message shapes
carry a name; two deserve attention:

- `docking_pro.pipeline.analysis | PLIP profile saved for <ligand>_prot_2 (score=<n>)`
  — the score travels with the name, so this is a result, not just an identifier.
- `plip.structure.preparation | protonated structure written to /tmp/temp_<ligand>_prot_2_FXIa_FXIa_complex_protonated.pdb`
  — **PLIP's logger, not this project's**, carrying the name inside a path. A
  redactor written around this project's own shapes is likeliest to miss that one.

Those six shapes, names swapped for the canary, are now what
`test_report_bundle_redaction_of_real_log_shapes` feeds to `redact_log_text` —
the function the problem-report bundle relies on before a log tail leaves the
machine. Unrun at the time of writing.

## Runtime results, window 1 (2026-12-29 16:21:03 → 16:22:02 UTC)

`docking-pro:1.0.4`, tree mounted at `/app`, suite lock held, one leg at a time.
**25 passed, 6 failed.** Four of the six failures are one instrument defect
(below); two are findings.

### F1 — a compound whose ligand file is gone keeps its name in the report bundle

**Severity: high.** It breaks the one promise `report_routes` says is mechanical.

`report_routes.py` states the promise and then says, in as many words, *"That is
not a matter of the user reading the preview carefully. Three things enforce
it."* The third is pseudonymisation, and it works by discovery: `local_names()`
globs the station's ligand/receptor/run artefacts, `build_name_map` turns each
name it found into `<ligand-1>`, and `log_tail` applies scrub → `redact_log_text`
→ `pseudonymise`. A compound whose artefact is no longer on disk — deleted,
archived, cleaned up after a run, or on a station whose ligand folder has been
tidied — is **not discovered, so it is not in the map, so its name is copied
into the bundle verbatim**, together with the docking score on the same line.

Reproduction: `tests/test_user_isolation_probe.py::test_report_bundle_and_a_compound_whose_file_is_gone`.
Eight of the eleven real log shapes carry the name through. Two examples as the
chain emitted them:

```
docking_pro.pipeline.analysis       | PLIP profile saved for canary_b_7f3a9d_prot_2 (score=-8.4)
docking_pro.pipeline.docking_engine | Docking failed for canary_b_7f3a9d: Vina returned 1
```

The second shape is the one that matters: the same line with the ligand file
*present* comes out as `Docking failed for <ligand-2>: Vina returned 1`, which is
the red control for this finding and it passes. So the chain is not broken — it
is **exactly as good as its discovery step**, and discovery is a directory
listing of a folder the user is free to empty.

### F2 — a compound name under three characters is never pseudonymised

**Severity: high**, same promise, and not hypothetical: the live Pro install
under `C:/Users/Admin/AreneDocking/Pro` has ligand artefacts named `J8_*`.

`local_names()` drops every candidate shorter than three characters. `J8`
therefore never enters the name map and survives the whole chain:

```
IN : GNINA docking J8 -> FXIa
OUT: GNINA docking J8 -> FXIa
```

Reproduction: `::test_report_bundle_and_a_two_character_compound_name`.

### Both findings are latent on this install, and live on the next one

`DOCKING_PRO_REPORT_URL` and `DOCKING_PRO_CRASH_REPORT_URL` are both unset on
the running `docking-pro-api` container (checked by length, not value), so
`POST /ui/product/report` answers `{"sent": false, "reason": "No report address
is configured..."}` and nothing leaves by that route today. Two things change
that: configuring a report URL, which is the whole point of the module; and
`POST /ui/product/report/file`, which writes the bundle for the user to attach
to an email by hand — that path needs no configuration and works now.

### Instrument defect — the probe built a 17-route app, so the sweep swept nothing

`test_route_inventory_is_the_whole_api` is a control, not a finding, and it did
its job: the app the probe built had **17 route paths, not 178**, so
`_station_routes()` returned 0 and the 96-route sweep, its red control and the
same-station test all failed on their own "is this instrument pointed at
anything" assertions rather than reporting a clean pass over nothing.

Cause: the enterprise fixture never set `DOCKING_PRO_UI`. The live container
answers `{"ui":"react"}` on `/ui/mode`, and `server.py` refuses REST calls with
`E5003` below Pro when the UI is not react. The same omission is what made the
full-run legs useless (`POST /jobs` → 403, exit 0 regardless).

What the live container does serve, probed over HTTP with no key — 401 for a
station route versus 404 for a path that does not exist, which is the
discriminator:

```
GET /stations/NoSuchStation_probe/results/capabilities   401 {"detail":"API key required"}
GET /stations/NoSuchStation_probe/setup/capabilities     401 {"detail":"API key required"}
GET /admin/capabilities                                  401 {"detail":"API key required"}
GET /ui/backup-status                                    401 {"detail":"API key required"}
GET /definitely/not/a/route                               404 {"detail":"Not Found"}
```

So the routes exist and authenticate on the real deployment. Whether the sweep
*behind* that authentication holds is re-run in window 2, together with a new
test that compares the route surface in both UI modes, because an audit of
"which routes exist" now has to name the mode it was taken in.

Noted in passing, not chased: `GET /openapi.json` on the live container answers
**500 E9000 ref FVT-T9F**. Schema generation, not authorization — but it means
the API cannot describe itself to a client today.

## Window 2 (18:09:29 → 18:11:00 UTC) — the mount defect was mine, and it was not the UI mode

26 passed, 6 failed: the same six, with the new UI-mode test passing. The
diagnostic I added says the route count is **not** what I guessed:

```
ui mode      : 'react'
app paths    : 17
direct build : 132 router paths
log during create_app:
LICENSE: License OK: enterprise (expires 2099-12-31)
Mounted browser OAuth at /oauth/login and /oauth/callback
React UI build not found (web/dist/index.html)
```

No exception, no swallowed mount failure, and `test_station_route_surface_does_
not_depend_on_ui_mode` passed — the surface is identical in both modes, so the
UI-mode hypothesis from window 1 was wrong.

Four small container probes (~10 s each, no docking, `--network none`) found it:

```
router routes   : 143
router types    : Counter({'APIRoute': 143})
app before      : 4
app after       : 5        <-- include_router added ONE route
app via mount   : 5
control: a 2-route router into a clean FastAPI app -> 1 added
```

A clean FastAPI app and a hand-written two-route router reproduce it, so this is
not this product's code at all. **FastAPI 0.170.2 does not flatten
`include_router` into `app.routes`.** It appends a single `_IncludedRouter` node:

```
_IncludedRouter  path=''  has_routes=False  n=0
attrs: ['original_router', 'include_context', '_prefix_cache', ...]
   original_router  APIRouter  routes=143
```

`path=''`, no `methods`, no `.routes` — the real router hangs off
`.original_router`. So `{r.path for r in app.routes}` reports 17 for an app that
serves 160, and the empty string in that set of 17 *was* the entire workspace
API. Every route-enumeration number in windows 1 and 2, including the "a router
failed to mount" message, was this and nothing else. `_all_routes()` in the
probe now descends through `original_router`.

What this cost: three windows, and it would have cost the whole probe if the
inventory control had not been there. What it did **not** cost is a false clean
bill, which is the only outcome that would have mattered.

Two live-install observations that belong with it:

* `requirements-docker.txt:56` pins `fastapi>=0.115.0` with no upper bound, and
  the image resolved to **0.170.2**. An unpinned ceiling is how a behaviour
  change like `_IncludedRouter` arrives without a release note.
* `GET /openapi.json` answers **500 E9000** on the live container. Not chased,
  but a schema-generation failure under a FastAPI the pin never promised is the
  first thing I would look at.

Checked and **not** a finding: the two suite tests that enumerate routes
(`tests/test_api_station_rbac.py:26`, `tests/test_export_page_consistency.py:223`)
iterate a **router**, not an app, so they still see all 143 and are not vacuous.

## Window 3 (18:17:15 → 18:19:40 UTC) — the probe finally measured something

**30 passed, 2 failed**, and the two failures are F1 and F2. Route enumeration
now agrees with the deployment: `app paths: 161` where the flat `app.routes` sees
17, and the UI-mode comparison reports
`{'streamlit': {'all': 161, 'station': 96}, 'react': {'all': 161, 'station': 96}}`
— identical, measured rather than assumed.

### The sweep, now that it sweeps

```
SWEEP denied=76 unexercised=20 leaked=0 server_error=0 raised=0
```

96 station-scoped routes, user A holding a valid key for StationA, every route
called against **StationB**. No route returned 200. No route returned 5xx, which
would have meant the handler ran past the gate and failed inside. The red
control (`test_red_control_station_grant_is_what_stops_the_sweep`) passes, so the
station grant is demonstrably what produces the denials.

**The 20 unexercised are the honest gap.** All answered 422: FastAPI validated
the request body before the auth dependency ran, so the gate was never reached
and the route is unmeasured, not cleared. Nineteen are POST/PUT; the single GET
is `/stations/{station_id}/runs/compare`. Exercising them needs a valid body per
schema, which is 20 separate fixtures. Every GET, export, results, poses and
download route except that one is in the denied 76 — which is the half the claim
is actually about.

### Egress during a run: the claim is false as written, and harmless as it happens

Both legs ran with the socket recorder; the red control fired in both
(`control_recorder_can_see_a_connection: true`), so the recorder is shown able to
see a connection before any quiet result is read as silence.

With the network up, submitting one job produced exactly two outbound events:

```
getaddrinfo files.rcsb.org:443
connect ('108.138.26.123', 443)
"VKORC1: downloaded PDB 6WV3."
```

With `--network none`, the same submission reports
`VKORC1: offline or blocked network — pre-stage 6WV3.pdb under proteins/raw/
before docking` and `PDB download failed — HTTPSConnectionPool(host='files.rcsb.org'...)`.

So a job **fetches its receptor from RCSB over the internet**, at submission,
during validation, before any docking starts. What leaves: a DNS query for
`files.rcsb.org` and a TLS connection to it. What does not: the canary ligand
name and SMILES appear in no event — `external_events` holds those two entries
and nothing else. RCSB learns which PDB id this install asked for, i.e. **which
target the lab is working on**; the ligands stay home.

Not a hole, and the offline message shows it was designed for air-gapped use.
But "nothing leaves the machine" is not what the code does, and a lab that reads
the claim literally and docks against an unpublished target should know that the
target id reaches a third party unless the PDB is pre-staged.

**Both runs stopped before docking**: the first on the missing PDB, the second on
`grid box calculation failed — Could not define a docking grid`. So Vina, GNINA,
PLIP and export were never reached, and nothing here speaks for what those
stages do on the network. That is the largest remaining gap in this probe.

## Window 4 (18:23:45 → 18:24:45 UTC) — a complete dock, twice, and it is silent

The earlier egress legs never reached Vina, so they could only ever show the
receptor download. This leg pre-stages the receptor from the repo's own beta
smoke-test data — `test_data/smoke_test/1HSG.pdb` copied into the station's
`proteins/raw/`, native ligand `MK1`, aspirin as the ligand — so there is
nothing left to fetch and the run has to answer for itself.

Both legs completed a real docking run:

```
dock-offline (--network none)  rc=0   docked=true
dock-online                    rc=0   docked=true
aspirin_probe_7f3a9d   Docking score (kcal/mol) = -4.97
ADMET: MW=180  LogP=1.31  QED=0.550  Lipinski=PASS
status: completed, pipeline_status: completed, PLIP enabled
```

`-4.97` is inside the `~ -4 to -5` the README documents for this pair, which is
independent corroboration that the pipeline really ran rather than returning a
cached or empty result.

The recorder, in **both** legs:

```
"control_recorder_can_see_a_connection": true,
"events_total": 1,
"external_events": []
```

One event each, and it is the deliberate control connection to TEST-NET-3. **A
complete docking run — validation, protonation, receptor prep, Vina, PLIP, ADMET,
summary report — opens no outbound connection at all.**

The offline leg is what makes that worth anything: a run that *can* finish with
the network switched off, finishing silently with it switched on, is evidence.
The same quiet result from a run that died early (windows 2 and 3) was not.

So the egress position is precise: the only thing that reaches the network in a
docking run is **fetching a receptor by PDB id**, and pre-staging the file
removes even that. Nothing in docking, scoring, interaction profiling, ADMET or
reporting wants the network.

## F1, sharpened: the mechanism fails in the exact case it was chosen for

Read from `origin/main:src/docking_pro/api/report_routes.py`, lines 299-325, not
relayed. `local_names()` carries its own rationale:

> Read from the workspace rather than from a run manifest on purpose: a log
> tail can mention a ligand from an earlier run, and the promise is about the
> whole tail, not about one job.

The glob was chosen **because** a log tail can name a ligand from an earlier
run. A ligand from an earlier run is the one most likely to have been tidied,
archived or deleted — so the case the mechanism was picked for is the case where
it silently stops working. The rationale is written down beside the defect.

That also says where a fix has to go: the run manifest the docstring rejected is
the thing that still knows a name whose artefact is gone. The answer is the
union of both sources, not a swap from one to the other.

Two corrections to my own first write-up, from the same read:

* The length floor at line 324 is applied to **all three kinds** — `ligand`,
  `receptor` and `station` — so F2 is not only about compounds. A
  two-character **target** name survives too, and a target name is the thing a
  lab is often least willing to disclose.
* Receptors are discovered the same way (`_stems(rel("proteins", "raw"), ...)`,
  `_stems(rel("pdbqt_receptors"), ...)`), so F1 covers deleted **receptors** as
  well as deleted ligands. I wrote "compound" throughout; read "compound, target
  or station name".

## How the reproduction is recorded

`tests/test_user_isolation_probe.py` is committed with the two finding tests
marked `@pytest.mark.xfail(strict=True)`, each reason naming its finding and
pointing here. The other 30 assert normally.

`strict=True` matters: an ordinary `xfail` would hide a silent fix, and a bare
failing test would move the container baseline from "0 failed" to "2 failed" and
mislead every later comparison. Strict means the day either finding is fixed,
the suite fails with "XPASS(strict)" and whoever fixed it is told to delete the
marker and close the finding. The defect stays mechanically recorded without
pretending to be either a pass or a regression.

Nothing in the product was changed. The markers are how the reproduction lands
in the repo, not a fix for what it reproduces.

## F1 severity, corrected against the live install (2026-12-29, later)

Measured on the owner's own data under `C:/Users/Admin/AreneDocking/Pro/workspaces`,
read-only, counts and masked shapes only:

| station | names in `results/docking_results.csv` | `ligands/` | `pdbqt_ligands/` | discoverable |
|---|---|---|---|---|
| `Coumarin_2OMe_VKOR` | 13 | **0 files** | 26 files | **13 of 13** |
| `Coumarin_CA_FXI`    | 13 | **0 files** | 52 files | **13 of 13** |

So the input folder is *already* empty in the steady state — the case F1
describes is the normal state of a real station, not an edge case. But
`pdbqt_ligands/` keeps `<name>_prot_1.pdbqt` / `<name>_prot_2.pdbqt` for every
compound, and discovery finds all 13 from there.

**On this install, today, F1 leaks nothing.** Every compound named in the log is
discoverable, so every one would be pseudonymised. That is a correction to the
severity I first gave it: I wrote that it was latent only because no report
endpoint is configured, which implied the mechanism was already failing. It is
not. Reaching the leak needs the prepared pdbqt cleaned as well as the input,
which is a narrower case than I implied.

F1 stays a real defect and the marker stays: the promise is stated as
mechanical, the mechanism is a directory listing, and a lab is free to empty the
folder the listing depends on. But it is a latent mechanism defect, not an
active leak, and the difference matters to anyone deciding what to fix first.

**The source that does cover everything** is `results/docking_results.csv`:
13 of 13 in both stations, `Ligand` in column 1, targets as the other headers.
It survives when every artefact is tidied, and it is the on-disk form of the run
manifest `local_names()`'s docstring declined to read.

**A note for any fix that adds the pose tree**: `results/docked_poses/` holds
*target* directories, not ligand files —

```
results/docked_poses/CA_IX/<name>_prot_1_CA_IX_docked.pdbqt
```

— 27 entries per target, four targets. A non-recursive stem scan of
`docked_poses/` yields four target names and **zero** ligand names (measured, both
stations). A fix has to descend per target, and the stem carries a trailing
`_<target>_docked` as well as a leading `_prot_N`, so stripping only the leading
suffix leaves a stem that matches nothing a log line contains.

## Retraction: the `J8_*` justification for F2 was wrong

F2's write-up above says *"The live Pro install has ligand artefacts named
`J8_*`, so short compound names are not hypothetical here."* **That inference is
wrong and I am retracting it.** The same sentence is in the probe's docstring for
`test_report_bundle_and_a_two_character_compound_name` and in #284's commit
message.

The artefacts exist — 40 files, e.g. `WJ_Gnina/gnina_out/J8_R_prot_1.log`,
`WJ_Vina/cxfigs/J8_S.sdf`. But the names are **`J8_R` and `J8_S`, four
characters**. The `len(n) >= 3` floor never reached them. I saw the `J8` prefix
and wrote down a two-character name; nothing on disk has one.

Measured across all four live stations:

| measurement | result |
|---|---|
| ligand names under 3 characters | **0** |
| shortest name, both Coumarin stations | **6** characters |
| `WJ_Vina/pdbqt_ligands` stem lengths | 16 of length 4, 2 of length 10, none of length 2 |

So **F2 is a real mechanism defect with no live trigger.** The floor is wrong and
the fix is right, but a two-character name here is *untested*, not *observed*,
and the distinction is the whole of F2's urgency.

## F1 is closer to live than my severity correction said

That correction was measured on the two Coumarin stations, where
`pdbqt_ligands/` covers 13 of 13. `WJ_Gnina` is not like them:

```
WJ_Gnina/ligands        : 0 entries
WJ_Gnina/pdbqt_ligands  : 0 entries     <- local_names()["ligand"] is EMPTY
WJ_Gnina/gnina_out      : 73 entries    <- compound-named, never scanned
```

One of the four live stations **already has an empty ligand discovery set**,
while 73 compound-named artefacts sit in a directory `local_names()` does not
read. It does not leak today: that station's `logs/docking_pro.log` is 8 lines
and names no compound, because nothing has run there since 9 December. But it
reached that state through ordinary use, not through anyone tidying up, and one
run that writes `docking_pro.pipeline.*` lines — 572 of them in the station that
has run — would make it the live case.

Engine output directories are therefore the discovery sources worth adding:
`gnina_out/` (stems `<name>_prot_N`) and `cxfigs/` (`<name>_R.sdf`). In WJ_Gnina
they are the only record of the compound names on disk.

Net: F1 and F2 are both latent across all four stations today. F1 has one station
one run away from active; F2 has no name short enough to trigger it anywhere.

## Correction: the pose-tree measurement in #285 and #286 was my shallow listing

#285 recorded that `results/docked_poses/` "yields four target names and **zero**
ligand names (measured, both stations)" and #286 repeated it. **That number came
from a non-recursive `ls` of my own, not from the directory.** It is the same
instrument error as counting `app.routes` flat: I measured one level up from the
data and published the result as a property of the tree.

Re-measured recursively:

| station | pose files (recursive) | names discoverable from the pose tree |
|---|---|---|
| `Coumarin_2OMe_VKOR` | 140 | **13 of 13** |
| `Coumarin_CA_FXI` | 108 | **13 of 13** |

The pose tree is a good discovery source. A fix that descends per target and
reduces the stem recovers every name in both stations. The real defect in that
area was the *other* half of the same note — the target segment sits between the
name and the suffix (`<name>_ref_prot_1_CA_IX_docked` while the log writes
`<name>_ref_prot_1`), so a single strip leaves a stem that matches nothing.

## Correction: `results/docking_results.csv` does not cover everything

#285 called it "the source that covers everything". It is not. My own probe
output said `WJ_Gnina: no results csv` and `WJ_Vina: no results csv` on the same
run, and I wrote the claim anyway, having measured only the two stations that
have one.

## Discovery coverage, all four live stations, measured

| station | `ligands/` | `pdbqt_ligands/` | pose files | `results.csv` | other |
|---|---|---|---|---|---|
| `Coumarin_2OMe_VKOR` | 0 | 26 | 140 | present | — |
| `Coumarin_CA_FXI` | 0 | 52 | 108 | present | — |
| **`WJ_Gnina`** | **0** | **0** | **0** | **absent** | `gnina_out/` 73 entries, 19 stems |
| `WJ_Vina` | 0 | 72 | 38 | absent | `cxfigs/` 30 entries |

`ligands/` is empty in all four — the input folder is empty in the steady state.
**`WJ_Gnina` has nothing in any source `local_names()` reads, and nothing in the
pose tree or the results CSV either.** Its nineteen compound names exist on disk
only in `gnina_out/`. A quarter of the live stations is therefore invisible to
every discovery source currently proposed, which is the gap to close if F1 is to
be closed rather than narrowed. `gnina_out/` stems are `<name>_prot_N` with
`_gnina.sdf` or `.log` extensions and reduce the same way pose stems do.

It still does not leak there: that station's `logs/docking_pro.log` is 8 lines
and names no compound.

## F3 — the report preview names every station to any authenticated caller

**Severity: medium, and the first of the three that is live rather than latent.**
Found because a draft fix for F1 nearly introduced a cross-station leak, which
showed the 96-route sweep covers *route authorisation* and cannot see a handler
the caller is legitimately authorised for composing a path into another
tenant's data. The probe for that gap found this instead.

Run 2026-12-29 19:42:24–19:45:43 UTC, `1 failed, 32 passed, 2 xfailed`:

```
test_report_preview_does_not_name_every_station_to_any_caller FAILED
  preview name_map keys: ['StationA', 'StationB']
```

User A holds a per-user key granting **StationA only**. `POST
/ui/product/report/preview` returns a `name_map` naming **StationB**.

Verified on `origin/main` rather than inferred:

* `_auth(x_api_key)` is `verify_and_resolve_api_caller` + `assert_api_caller_can_run`
  + `_require_workspace_api`. **No station argument, no `assert_station_access`.**
* `ReportIn` has no `station_id` field, and `build_report_payload(report)` takes
  no station. The report is an install-level diagnostic.
* `_station_names()` (`report_routes.py:291`) reads
  `get_project_root() / "workspaces"` and `iterdir()`s it — **not `rel()`** — so
  it lists every station whatever the active one is.
* `preview_report` returns `"name_map": name_map` in its response body;
  `send_report` discards it (`payload, _ = build_report_payload(body)`). The
  disclosure is local and in-product, **not egress**.

On this install a station name is a chemical series and a target apiece —
`Coumarin_2OMe_VKOR`, `Coumarin_CA_FXI`, `WJ_Gnina`, `WJ_Vina`.

### What containment *does* hold

Compound names are contained, and the control proves the test can see a breach:

```
test_report_name_map_for_one_station_holds_no_other_stations_compounds PASSED
  A ligand names  : ['canary_a_station_4c1d']       <- only A's own
  A station names : ['StationA', 'StationB']
test_red_control_a_cross_station_scan_is_visible_to_this_probe PASSED
  stems visible to an all-station scan: ['canary_a_station_4c1d', 'canary_b_station_9e2f']
```

`local_names()`'s ligand and receptor kinds go through `rel()`, whose
containment guard raises `UnsafePathError` rather than resolving into a
neighbour. Only the `station` kind bypasses it.

### The fix direction, and what it does not cover

Narrowing `_station_names()` would be the wrong move: those names are exactly
what turns a mention of station B in A's log tail into `<station-n>`, so
narrowing discovery converts a local disclosure into an **egress** one. The dict
has two audiences. The map `pseudonymise()` consumes should keep every station
name; the copy echoed in the preview response should be filtered through
`visible_station_ids(caller, station_ids)` (`api/auth.py:407`), which delegates
to `filter_accessible_stations` (`licensing/rbac.py:186`). `_auth` already
returns the caller and all four `auth_fn(...)` call sites in `report_routes.py`
discard it, so no new parameter is needed.

`visible_station_ids` opens with `if _identity_gate_bypassed(caller): return ids`,
so on **Pro and Academic** — one shared API identity, no grants — the filter
returns everything and the echoed map is unchanged. That is correct rather than
broken: with a single identity there is no second user to disclose to. But it
means a fix here closes nothing for the professor beta, whose exposure is the
shared-key finding, not this one.
