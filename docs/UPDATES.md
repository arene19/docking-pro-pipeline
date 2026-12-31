# Updating Arene Docking

Most updates are a **new Docker image only**. The desktop launcher (`.exe` / `.app`) changes rarely.

**One image, three tiers:** Academic, Pro, and Enterprise share the same `docking-pro` Docker image. Tier is controlled by `.env` (`DOCKING_PRO_TIER` + license key). Bug fixes in the Python pipeline apply to **all tiers** once the image is rebuilt — no separate codebases.

---

## Unreleased — two exported column names change (Pro and Enterprise)

**If you have a script that reads an exported CSV, this will break it, on purpose.**

| Old name | New name |
|---|---|
| `CNN_Affinity_kcal_mol` | `CNN_Affinity_pK` |
| `GNINA_Ranking_Score_kcal_mol` | `GNINA_Ranking_Score_pK` |

Both columns hold GNINA's CNN affinity, which is a **predicted pK**, not an
energy in kcal/mol. The two differ in which direction is better: for a pK a
**larger** number is the better compound, and for kcal/mol a **more negative**
one is. So anyone who sorted either column the way its old name implied — most
negative first — was reading the *worst* compounds as the best.

There is deliberately **no column under the old name**. An alias would leave the
false name readable and in use; a rename breaks a script now, while someone who
can fix it is watching. The exported row order was always correct: the product
ranked these rows on the right direction even while the header said otherwise.
Only a reader re-sorting the file themselves was misled.

These columns appear in Pro and Enterprise exports only. Academic exports never
carried either name.

---

## v1.0.4 (Enterprise security fix)

| Change | Academic | Pro | Enterprise |
|--------|----------|-----|------------|
| Station access is deny-by-default with SSO: Managers and Chemists see only stations granted to them, even before any grant exists (UI, REST API, station ZIP export). Admins unchanged. | N/A | N/A | Yes |
| Admin API routes follow the same station rule: run history, team runs, audit trail, e-sign and legal holds return 403 for a station the caller isn't granted. Unscoped team runs, legal holds and the usage dashboard (run counts, cloud queue) show only granted stations. Run history needs the view-reports permission, and non-admins must name a station. | N/A | N/A | Yes |
| Desktop Linux (.deb/AppImage) + Windows `.exe` rebuilt to 1.0.4 | Yes | Yes | Yes |
| Upgrades run the new image: `update-from-pack.bat` (fixed) and the new `update-from-pack.sh` set `DOCKING_PRO_IMAGE` in `.env` to the pack's version (backup kept, keys untouched). `open.bat`, `start.sh` and `start-desktop.sh` do the same on start and replace a still-running older container. `DOCKING_PRO_IMAGE_PIN=1` keeps a rolled-back install pinned. | Yes | Yes | Yes |

Enterprise upgrade note: on an install whose stations existed before SSO was enabled, Managers and Chemists see no stations after the update until an Admin grants access in **User Management → Station access**. Images 1.0.2 and 1.0.3 instead showed every station to approved users until the first grant existed. See `SSO_SETUP.md` §9.

Customer upgrade: from your existing install, run `update-from-pack.bat <new pack folder>` (Windows: drag the folder onto it) or `./update-from-pack.sh <new pack folder>` (Linux; from 1.0.3 run the new pack's copy from inside your install, see below), then open the app. It loads `docking-pro:1.0.4`, keeps `.env`, and sets `DOCKING_PRO_IMAGE=docking-pro:1.0.4` for you. Do **not** overwrite `.env`. The 1.0.4 launchers (`open.bat`, `start.sh`, `start-desktop.sh`) also update an older `DOCKING_PRO_IMAGE` tag and replace a still-running 1.0.3 container. Academic and Pro installs gain nothing functional from 1.0.4 and may stay on 1.0.3.

---

## v1.0.3

| Change | Academic | Pro | Enterprise |
|--------|----------|-----|------------|
| ADFR `prepare_receptor` installed in the CPU image | Yes | Yes | Yes |
| GNINA removed from the CPU image; GPU edition only (`GNINA_GPU=0` on CPU) | Yes | Yes | Yes |
| Deterministic receptor prep (`PREP_RANDOM_SEED`) | Yes | Yes | Yes |
| `start.sh` sets `.env` to mode 600; packs ship `THIRD_PARTY_NOTICES.txt` | Yes | Yes | Yes |
| Support/sales contact: arene.docking.support@gmail.com | Yes | Yes | Yes |
| Desktop Linux (.deb/AppImage) + Windows `.exe` rebuilt to 1.0.3 | Yes | Yes | Yes |

Customer upgrade: load new image tar, edit **only** `DOCKING_PRO_IMAGE=docking-pro:1.0.3` in existing `.env`, restart. Do **not** overwrite `.env`.

---

## v1.0.2 (beta readiness)

| Fix | Academic | Pro | Enterprise |
|-----|----------|-----|------------|
| `--gpu` forces `docking-pro-gpu:<VERSION>` even when `.env` has CPU tag | N/A | Yes | Yes |
| Launcher/compose defaults read `VERSION` (no stale 1.0.1 fallbacks) | Yes | Yes | Yes |
| Production reject of `DOCKING_PRO_LICENSE_PRIVATE_KEY` | Yes | Yes | Yes |
| PLIP Feature gate on API / CLI / H-bond auto-enable | Yes | Yes | Yes |
| ELN base-URL SSRF controls + webhook empty-DNS fail-closed | N/A | N/A | Yes |
| Enterprise pack `.env` includes `AUDIT_STRICT` + `API_REDACT_JOBS` | N/A | N/A | Yes |
| Desktop Linux (.deb/AppImage) + Windows `.exe` rebuilt to 1.0.2 | Yes | Yes | Yes |

Customer upgrade (same as below): load new image tar, edit **only** `DOCKING_PRO_IMAGE=docking-pro:1.0.2` in existing `.env`, restart. Do **not** overwrite `.env`.

GPU: `docker load -i docking-pro-gpu-image.tar` then `./start.sh --gpu` (auto-switches image tag).

---

## v1.0.1 (critical/high audit fixes)

| Fix | Academic | Pro | Enterprise |
|-----|----------|-----|------------|
| Screening CSV merge safety (Vina/GNINA/covalent) | Vina only | All engines | All engines |
| Shell-injection hardening (prep/docking commands) | Yes | Yes | Yes |
| Prep fallback warnings surfaced in UI | Yes | Yes | Yes |
| P2Rank pocket box sizing | N/A | Yes | Yes |
| REST API job ownership enforcement | N/A | Yes | Yes |
| Results preview scoped to run/view | Yes | Yes | Yes |
| PDF figures scoped to export target/run | Basic PDF | Embedded figures | Embedded figures |
| Receptor prep quality badge (Meeko/ADFR/OpenBabel) on Run + Results tabs | Yes | Yes | Yes |
| PDB structure quality gate (resolution/R-free/experimental method) on Setup tab | Yes | Yes | Yes |
| Redocking (self-docking RMSD) validation button on Setup tab | Yes | Yes | Yes |
| Benchmark / enrichment pack (AUC, EF, optional redock report) | Teaser only | Yes | Yes |
| Library screening presets (demo mini-libraries on Ligands) | Teaser only | Yes | Yes |
| Guided first docking / first paid hour (Stations → guided path) | Academic quick start | Yes | Yes |
| Medchem / investor pack (Results → one ZIP for slide decks) | Teaser only | Yes | Yes |
| Clearer ADMET caveats (dashboard, Results table, exports) | N/A | Yes | Yes |
| Benchling live dry-run wizard (Admin → ELN) | No | No | Yes |
| GPU offline image tar (`docking-pro-gpu-image.tar`) when assembled with `--with-gpu` | No (CPU pack only) | Yes | Yes |

The Benchmark / enrichment pack (Pro+) adds a Results wizard for ROC-AUC /
enrichment-factor reports from labeled actives/decoys or a built-in demo set,
with optional redock summary and Markdown/PDF export — see
[BENCHMARK_PACK.md](BENCHMARK_PACK.md). Academic shows an upgrade teaser only.

The **Medchem / investor pack** (Pro+) is a separate Results download: one ZIP
with a landscape PDF + PNGs (top poses, methods line, interaction maps when
present) for PowerPoint / Google Slides — see
[MEDCHEM_PACK.md](MEDCHEM_PACK.md). Not Benchmark AUC/EF and not ELN push.
Academic shows a teaser only.

Library screening presets (Pro+) add **Ligands → Load screening preset** for
tiny demo mini-libraries (fragment-like, drug-like, diversity POC) — see
[LIBRARY_PRESETS.md](LIBRARY_PRESETS.md). Academic shows an upgrade teaser only.

Pro **guided first docking** (first paid hour) walks structure → binding site →
test compounds → Review (Pro: GNINA CNN + PLIP so ranking plots and contact
figures generate automatically) → download figures — see
[FIRST_PAID_HOUR.md](FIRST_PAID_HOUR.md). Academic uses the same `/app/first-run`
route as **Academic quick start** (Vina + CSV export path), not the Pro wizard.

ADMET UI/export copy now stresses early triage only (not experimental DMPK);
“Triage OK / concern” are filter flags, not clinical risk classes — see
[SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md).

Enterprise Admins can prove Benchling wiring via **Admin → ELN → Benchling
dry-run wizard** (ping + optional confirmed live sample push) — see
[ELN_CONNECTORS.md](ELN_CONNECTORS.md).

The receptor prep badge (🟢 Meeko / 🟡 ADFR / 🟠 OpenBabel) shows which toolchain
actually produced each receptor's PDBQT, with heterogen-stripped warnings inline —
see [VALIDATION_CHECKLIST.md](VALIDATION_CHECKLIST.md) for what to do when it shows
a non-Meeko fallback.

The Setup tab now also surfaces two target-level trust signals: a **structure
quality check** (parsed from the downloaded PDB's own header — resolution, R-free,
X-ray/NMR/cryo-EM) that warns when resolution is coarser than 2.5 Å, and an optional
**"Validate this target"** button that redocks the native co-crystal ligand into its
own pocket and reports RMSD to the crystal pose (the standard PDBbind/CASF
self-docking check — <2.0 Å pass, 2.0–3.0 Å marginal, >3.0 Å fail). Both are
informational only and never block a docking run. See
[VALIDATION_CHECKLIST.md](VALIDATION_CHECKLIST.md) for how to interpret the results.

Vendor rebuild (all tiers from one image):

```bash
./scripts/rebuild-all-tiers.sh
# Current product version (see VERSION): e.g. release/docking-pro-*-v1.0.3/
# Historical v1.0.1 packs remain under release/docking-pro-*-v1.0.1/ if kept.
```

Dev installs with `./start.sh` (bind-mounted `src/`) already include these fixes for every tier — restart the container after pulling code.

---

## For vendors (release checklist)

1. Run full tests: `docker compose up -d docking-pro && docker exec docking-pro python -m pytest tests/ -q`
2. Run desktop smoke: `bash scripts/verify_desktop_launch.sh`
3. Build all tier bundles: `./scripts/rebuild-all-tiers.sh`
4. Verify Windows desktop binary exists in each `release/docking-pro-*-v<VERSION>/bin/`
5. Verify `.env.example` documents `DOCKING_PRO_API_KEY`, `DOCKING_PRO_LICENSE_SECRET`, `DOCKING_PRO_LICENSE_KEY`, and tier notes
6. Run `./scripts/generate-customer-license.sh pro 2027-12-31` when assembling Pro bundles (`./scripts/update-customer.sh VERSION --tier=pro --maintenance-end=2027-12-31`) — the update-window date is required, with no default, and must be a real future calendar date
7. Customer smoke (optional): `docker compose -f docker-compose.customer.yml up -d` then `curl -s http://localhost:8000/health`
8. Bump [`VERSION`](../VERSION), publish image, zip each `release/docking-pro-{tier}-v{VERSION}/`, ship to customer

`update-customer.sh` / `rebuild-all-tiers.sh` assemble per tier:

- `docking-pro-image.tar` (same image for all tiers)
- `docker-compose.customer.yml`, `.env`, `.env.example`, `CUSTOMER_INSTALL.md`
- `start-desktop.*`, `docs/`
- Optional `bin/` desktop artifacts if built locally

---

## For customers (upgrade)

The app finds updates for you but does not install them. **Settings → Check
for updates** reads the vendor's signed notice (a notice it cannot verify is
refused) and, when a newer version exists, shows it with a link to the new
pack. Installing is two deliberate steps: download and unzip the new pack,
then run `update-from-pack` from your existing install as below. A Docker
install cannot swap its own image from inside the running app, and a
one-click button that half-worked would be worse than two steps that do.

Snapshot first (`cp .env .env.pre-upgrade.$(date +%Y%m%d)`), then run the
update from your **existing** install folder, pointing it at the new pack:

```bash
./update-from-pack.sh /path/to/docking-pro-enterprise-v1.0.4
# Installs older than 1.0.4 have no ./update-from-pack.sh yet: from inside
# your install, run the new pack's copy instead:
#   /path/to/docking-pro-enterprise-v1.0.4/update-from-pack.sh /path/to/docking-pro-enterprise-v1.0.4
# Windows: drag the new pack folder onto update-from-pack.bat in your install.
```

It loads the new image (if that fails, nothing changes and the old version
keeps running), copies the new files without touching `.env`, `workspaces/`,
`runs/`, `results/` or `backups/`, and sets `DOCKING_PRO_IMAGE` in `.env` to
the new version, keeping a backup (`.env.pre-upgrade.<old tag>.<time>`). Your
API and license keys are kept. Then open the app and check health:

```bash
./start-desktop.sh    # Windows: double-click open.bat
# Mac: use ./start.sh then open http://127.0.0.1:8000/app (no native .dmg yet)
curl -sf http://localhost:8000/health
```

The launchers apply the same rule on every start: an older
`docking-pro:<tag>` (or `docking-pro-gpu:<tag>`) in `.env` is moved to the
pack's `VERSION`; newer tags, custom images and pinned installs are left alone.
They also recreate this install's API container when it still runs another
image. **Manual upgrade (fallback):** `docker compose -f docker-compose.customer.yml down`,
`docker load -i docking-pro-image.tar` (GPU installs: also
`docker load -i docking-pro-gpu-image.tar`), copy the new files over your
install except `.env`, `config/` and `data/` (add only files you do not have
there), then start the launcher; it updates `DOCKING_PRO_IMAGE` for you.

**No new desktop binary needed** if only the Python/Docker stack changed.

---

## Your licence and updates

Arene Docking licences are **perpetual with paid annual updates**. Your edition's
features never stop working on a version you have installed. The date in your licence
key ends your **update period**: a release built after it is outside your licence, and
the in-app update check says so (error **E5004**) until you renew maintenance.

**What enforces that today, stated plainly.** The in-app updater refuses such a release.
A Docker-pack install, which is every install shipped so far, updates with
`update-from-pack`, and that script does not check the licence: on that route the date
is reported, not enforced.

**Security and data-loss fixes** are meant to reach an install outside its update
period, as patch releases of the version you have (1.0.5 → 1.0.6, never 1.0 → 1.1).
A release is marked as such a fix only for error codes our catalogue tags as security or
data-loss, and no code is tagged yet. Until one is, no release carries the mark, and the
rule above applies to every release. Each one is
recorded on your install (`python -m docking_pro.updates.maintenance events`) with the
error codes it fixes. **Not guaranteed: that the claim is true.** Whether a release is a
security or data-loss fix is our signed statement; your install records it and cannot
verify it. The error catalogue of the release that makes the claim lists the severity of
each code it fixes, so you can read what was claimed.

If your computer's clock is set earlier than a date this install trusts, the update is
refused (**E5005**). There are two such dates and the message says which one it was: a
date this install had already recorded, or the signed date the release you are installing
was built on — a fresh install has no record of its own, so on a first update it is
always the second. **Correcting the clock clears both.** Only the first can also be
re-anchored, which an administrator does once, after the clock is right:
`python -m docking_pro.updates.maintenance reanchor --reason "why"` inside the app
container. Every re-anchor is recorded. A security or data-loss fix is the exception to
the refusal: a clock problem never holds one back, and the record notes that the clock
was behind.

## Rollback

Keep the previous image tar. To roll back:

```bash
cp .env.pre-upgrade.<old tag>.<time> .env   # restore the backup
echo 'DOCKING_PRO_IMAGE_PIN=1' >> .env       # or the launcher upgrades it again
docker compose -f docker-compose.customer.yml down
docker load -i docking-pro-image.tar   # previous vendor tar, if the image was removed
./start-desktop.sh                     # Windows: double-click open.bat
```

To undo the rollback later, delete the `DOCKING_PRO_IMAGE_PIN=1` line.

Data in `workspaces/`, `runs/`, and `results/` is on host volumes — upgrades do not wipe projects.

---

## Online registry option (Enterprise)

If your vendor provides a private registry:

```bash
docker compose -f docker-compose.customer.yml down
docker pull yourregistry/docking-pro:1.0.3
# Update DOCKING_PRO_IMAGE in .env
docker compose -f docker-compose.customer.yml up -d
```

---

## Support

Use **Download diagnostics** in the sidebar and include:

- Tier from `.env`
- `DOCKING_PRO_IMAGE` tag
- Contents of `docking_pro_diagnostics.txt`

See [DUAL_TRACK.md](DUAL_TRACK.md) for interface-specific notes.
