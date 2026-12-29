# A5 — the professor's first hour

What a lab meets between downloading an Academic pack and holding a CSV and a PDF.
Walked 2026-12-29 by session `local_2c4e2e0b`, on the machine under the suite lock
(`A5 pack build + first-hour walk`, taken 11:08:42Z). The only other container running
throughout was the owner's idle `docking-pro-api` on port 8010, which this walk never
touched; every timing below is therefore "machine otherwise idle", not "machine alone".

**Commit walked: `5a71f6c`** (this branch), which is `origin/main` `544960e` plus the
test-only fix in §1. Each step below names the directory it ran from, because three of
the findings only appear from one of them.

## What this is not

- **No paid-tier mint was attempted, and no key was copied anywhere.** Owner decision,
  reaffirmed 2026-12-29: paid-tier packs are not built or verified on this machine. **[Corrected 2026-12-29: the decision is real — the Windows box is not the release box — but the description is false. `docs/validation/2026-12-28/install_update_e2e.md` records a Pro pack installed and run here, a second Pro pack built here on WSL with smoke and `assert-customer-pack` passing, and a manifest signed with the real vendor key. A5's own conduct was right regardless: it attempted no mint and copied no key.]** The
  Academic path needs nothing from the owner, and Academic is what the professor beta
  ships, so nothing below is blocked by it. Saying "the key is missing" or "it is
  owner-only" would both be false.
- **`scripts/update-customer.sh pro`, `generate-customer-license.sh` and #219's `+12m`
  window were not exercised.** Not covered here; do not read any line below as covering
  them.
- **The host-vs-container split does not apply.** Every run below is inside the shipped
  image, not on the Windows host.

---

## 1. Before the pack: no pack could be built at all

*Ran from `~/a5-2c4e2e0b/src` (WSL Ubuntu, ext4 — `/mnt/c` reports fake 777 modes, so
mode questions cannot be asked there).*

```
$ ./scripts/update-customer.sh 1.0.4 --tier=academic      # at d43473d, origin/main
[smoke-test-image] docking-pro:1.0.4: running the pytest smoke suite inside the image
3 failed, 71 passed in 2.18s
[publish-image] ERROR: docking-pro:1.0.4 failed scripts/smoke-test-image.sh; not saving or pushing it.
```

**F1 — `main` could not produce a customer pack, and had not been able to since
2026-12-28 23:29 +0300.** `scripts/smoke-test-image.sh` runs
`tests/test_license_manager.py` *inside the shipped image*, which has no launchers, no
`scripts/`, no Dockerfiles and no `.env.example`. #172 put two tests that read those
files into that module and #187 added a third. Every checkout stayed green; the release
gate refused every image; no `release/` directory and no tar were produced. Nothing
reported it, because nothing runs the gate except cutting a pack.

Fixed in this PR, test-only: the three move unchanged to
`tests/test_license_repo_files.py`, which the gate does not run, and
`test_smoke_list_passes_without_a_checkout` runs the gate's own list in a tree holding
only what the Dockerfile's runtime stage copies. Verified able to fail and able to pass,
in `docking-pro:1.0.4-dev`:

| guard run against | result |
|---|---|
| the module as `origin/main` has it | `1 failed` — and its captured output is the gate's own `3 failed, 71 passed` |
| the module as this PR has it | `1 passed` |
| all three touched test files | `62 passed` |

**The mechanism is worse than a wrong list, and it is what the guard is for.** The gate
reaches the suite through the image publish, not from `update-customer.sh`:
`update-customer.sh` calls `./scripts/publish-image.sh`, which runs
`bash scripts/smoke-test-image.sh` and on failure says *"not saving or pushing it"* and
exits 1. A reader grepping `update-customer.sh` for the gate finds nothing — it names it
zero times.

And `SMOKE_TESTS` **pins node ids where it cares and names a whole file where it does
not**: four named tests from `test_customer_deploy_boot.py`, against bare
`tests/test_license_manager.py` and `tests/test_tier_manager.py`. So every test later added
to either of those two files joins the release gate silently. The invariant that is supposed
to prevent this is a comment above the list — *"read nothing from the repo root (no
launchers, docs or Dockerfiles)"* — written on **2026-12-14** in `0f4bfd0`, true when
written, and never enforced by anything. The three violators arrived afterwards, into a list
that accepted them without a word: `42ec8b2` and `6a7c69d` on **2026-12-28**, `bc8d980` on
**2026-12-29**. The first of them globs `Dockerfile*` from `parents[1]`, which is precisely
what that comment forbids.

So: **the guard is the fix, and moving the three tests is the cleanup.** Moving them
unblocks today's pack; only the guard stops the next test added to those two files from
doing it again. `test_tier_manager.py` is globbed on the same terms and reads nothing from
the repo root today — it is the next one to break this way, and nothing but the guard is
watching it. *Chain, dating and the node-id/whole-file split put to this line by MASTER 6
and verified here against `origin/main`; the `test_tier_manager.py` exposure found here.*

**Negative result.** This is a release-gate defect, not a product defect: a customer who
already has a pack is unaffected, and nothing a professor sees changes. It blocks the
beta only in that no new pack can be cut. It is also not what blocked the rest of this
walk — everything below ran on a pack built after the fix.

### The pack that was then built

```
$ ./scripts/update-customer.sh 1.0.4 --tier=academic      # at 5a71f6c
[smoke-test-image] PASS docking-pro:1.0.4: ... smoke suite green, API boots in the customer env.
[assert-customer-pack] PASS release/docking-pro-academic-v1.0.4
[check-release-secrets] OK: release/docking-pro-academic-v1.0.4 (0 known secret values checked)
```

11:18:35Z → 11:19:57Z, **82 s**, machine otherwise idle, with every Docker layer cached
from the failed attempt; the first attempt, which resolved the pip layer fresh, took
~7 min before it hit the gate. A cold build is the second number, not the first.

**Not a finding, recorded because it looks like one:** the build leaves a clean checkout
dirty — nine `desktop/*.sh` files go 644 → 755, mode only, no content change.

---

## 2. The pack, before anything is installed

*Ran from `~/a5-2c4e2e0b/src/release` (WSL, ext4), read-only, before the first install.*

**#225's exec bits do survive, and the pack step is what sets them.**
`stat -c '%a %n' <pack>/scripts/*` on the freshly assembled pack:

```
755 scripts/assert-customer-pack.sh   755 scripts/verify-release.sh
755 scripts/docking-pro-run.sh        755 scripts/verify-release-offline.sh
755 scripts/install-docker-wsl.sh     755 scripts/lib/compose-file.sh
755 scripts/resolve-compose-file.py   644 scripts/*.ps1   (PowerShell, correctly not +x)
```

`verify-release-offline.sh` lands **755**. That alone does not prove #225 fixed anything,
because its source file in the tree is already 755 — a correct result from the wrong
instrument. Isolated instead by forcing *every* source script to 644 and running only the
copy/chmod segment of `update-customer.sh`, current version against its parent at
`5a88384^1`: **new → 755, old → 644.** So the ordering fix is doing the work, and it is
the pack step, not the source mode, that decides.

**The zip a lab actually downloads keeps the modes.** `release/` is assembled, not zipped,
by `update-customer.sh`; zipping is a manual step. A stored zip of the pack records
`create_system=3` and carries `0755` on `start.sh`, `start-desktop.sh`, `stop-desktop.sh`,
`update-from-pack.sh`, `backup-projects.sh` and all five shipped `.sh` under `scripts/`,
and `0600` on `.env`.

**F2 — two of the pack's own verification scripts cannot run from a pack.**
`scripts/verify-release-offline.sh` runs
`python3 -m pytest tests/test_compose_resolver.py tests/test_license_manager.py …`, and a
customer pack ships no `tests/` directory. `scripts/verify-release.sh` is a vendor script
whose checks expect a checkout. They are shipped to customers at 755, so they look like
something to run; both fail immediately on a pack. Nothing in the pack says they are
vendor-only.

**F3 — the Academic pack has no `START_HERE.md`, and two shipped pages tell the reader to
open it first.** `docs/BETA_SUPPORT.md:5` — *"Customers: open pack-root `START_HERE.md`
first"*; `docs/FIRST_PAID_HOUR.md:5` — *"Install first: pack-root `START_HERE.md`"*.
`update-customer.sh:301` copies `docs/START_HERE_PRO.md` to `START_HERE.md` for paid tiers
only. The Academic reader's named first step does not exist.

**F4 — `docs/FIRST_PAID_HOUR.md` is a Pro guide shipped to Academic.** Title: *"First paid
hour — Pro guided docking"*; it tells the reader to open the app *"with Pro badge"*. One
line inside it redirects Academic readers elsewhere, which is the only thing that keeps
this from being a dead end.

**F5 — `docs/BETA_SUPPORT.md` is an internal rollout playbook, and `docs/DUAL_TRACK.md`
carries a "For maintainers" section on licence enforcement.** Both ship to customers.

**F6 — 19 links in shipped docs do not resolve inside the pack.** Four point outside it
entirely (`../Dockerfile`, `../Dockerfile.gpu`, `../scripts/publish-image.sh`,
`../src/docking_pro/licensing/license_manager.py`, from `DUAL_TRACK.md`); the rest name
pages the tier does not ship — `VALIDATION.md` (from `TIER_COMPARISON.md` and
`VALIDATION_CHECKLIST.md`), `API_QUICKSTART.md`, `BENCHMARK_PACK.md`, `MEDCHEM_PACK.md`,
`LIBRARY_PRESETS.md`, `ELN_CONNECTORS.md`, `BETA_PRO_INVITE.md`, `BETA_PRO_SMOKE.md`,
`VENDOR_LICENSE_KEYS.md`, `ENTERPRISE_SHARED_LAB_CHECKLIST.md`,
`decisions/DERIVED_COLUMN_SURFACES.md`, `../README.md`.
`VALIDATION_CHECKLIST.md` is the page `CUSTOMER_INSTALL.md:298` offers to a reader asking
*"not sure whether to trust a docking score?"*, and its own link is one of the dead ones.

**F7 — six scripts are named by the pack's own files but are not in it:** `./run_local.sh`
(twice — and `start.sh` offers it as the Docker-free escape in two separate error paths),
`./refresh.sh`, `./scripts/rebuild-all-tiers.sh`, `./scripts/generate-customer-license.sh`,
`./scripts/publish-image.sh`, `./scripts/verify_desktop_launch.sh`.

---

## 3. Install, the documented Windows way

*Ran from `C:\AreneDocking\docking-pro-academic-v1.0.4` (Windows, NTFS).*

The pack was zipped (1,356,663,120 bytes), marked as downloaded from the internet
(`Zone.Identifier`, `ZoneId=3`) the way a browser marks it, and extracted with Explorer's
own extractor — 10 s, 43 files. **Every extracted file keeps the mark of the web**,
including `bin\Arene Docking.exe`, which is what `CUSTOMER_INSTALL.md:58` and the
`scripts/unblock-desktop-exe.ps1` helper exist for. Good: the launcher handles it.

Then, exactly as the quick start says, `open.bat` was double-clicked. It worked, first
time, with no prompts, from a cold Docker image set:

```
[14:21:38.85] Starting Arene Docking
[14:21:41.66] Loading docking-pro-image.tar.
[14:22:40.79] Running docker compose up.
[14:22:44.28] API healthy; opening http://127.0.0.1:8000/app
Desktop shortcut ready: C:\Users\Admin\Desktop\Arene Docking.lnk
```

**65 s total, machine otherwise idle**: 59 s of that is `docker load` of the 1.2 GB tar,
3.5 s is compose-up to healthy. `CUSTOMER_INSTALL.md:275` says "seconds after
`docker load`", which is right, and says nothing about the minute `docker load` itself
takes on first launch. A professor watching a console with one line on it for 59 s is the
whole first impression; `open.bat` does print *"Loading the bundled CPU image. This
first-time step may take a few minutes…"* first, so this is covered — recorded as a
non-finding because it looked like one.

**The tier is what it should be, read from the running product, not from compose.** Inside
the container: `DOCKING_PRO_TIER=academic`, `DOCKING_PRO_DEPLOY=customer`,
`DOCKING_PRO_LICENSE_KEY` **0 characters**, build marker `customer`;
`TierManager.resolve_tier()` → `ProductTier.ACADEMIC`, `production=True`; and
`/ui/client-config` reports `tier: academic`, `license.state: missing`,
`effective_tier: academic`, `customer_build: true`, `build_marker_tampered: false`. The
sidebar shows *"Academic · v1.0.4"*. No tier confusion anywhere.

### F8 — in browser mode on Windows, the API key is required, auto-injection cannot work, and no shipped page says where the key is

`CUSTOMER_INSTALL.md:119`: *"The desktop/SPA on loopback receives the key automatically
via `/ui/client-config` — you do not paste it by hand."* That holds only when the TCP peer
**the container sees** is loopback. `workspace_routes.py:_client_is_local` is deliberately
strict about this (NEW-015, and `tests/test_workspace_routes.py:34` pins it): a Docker
bridge peer is never local, because on a customer deploy every browser on the published
port arrives that way.

On Docker Desktop for Windows, a host browser hitting `127.0.0.1:8000` arrives at the
container from the bridge gateway. Observed, same server, same moment:

| client | peer the container logged | `local_api_key` |
|---|---|---|
| browser on the Windows host | `172.24.0.1` | absent |
| `curl` inside the container | `127.0.0.1` | present (48 chars) |

So the first screen is **"Enter your license API key to continue"**, and
`CUSTOMER_INSTALL.md` offers browser mode on Windows as a supported alternative
(lines 71–78). Grepped the whole pack: no shipped page tells the reader the key is the
`DOCKING_PRO_API_KEY` line in the install folder's `.env`. `RELEASE_NOTES.txt` mentions
the variable twice, both times about not overwriting `.env` on upgrade.

**Negative result, and it narrows this a lot.** This is *browser mode*, not the
recommended path. The desktop app is a Tauri window on the same host, so by this mechanism
it would hit the same wall — but that was **not exercised here** (the walk drove the SPA
in a controlled browser rather than the `.exe`; see §7). Do not record this as "the
desktop app is blocked": it is "browser mode on Windows is blocked, and the desktop app
was not tested." The 2026-08-03 `BETA_PRO_SMOKE.md` browser-fallback PASS was run on WSL,
where the peer is loopback, so it would not have seen this.

Getting past it needed the key out of `.env` — knowledge no shipped page provides.

### F9 — the first screen after login is a draft legal agreement

*"DRAFT — needs lawyer review. This text is a placeholder for the beta."*, over an EULA
with `[Vendor legal entity name, registered address]` and twelve `[Counsel to confirm…]`
placeholders, and a tick-box reading *"I have read and accept the license agreement"*.
Likely intended for the beta, recorded because it is minute two of the first hour and a
professor at an institution may not be able to tick it.

---

## 4. The guided path stops at step 2, on the demo it ships

The app opens on **New docking**, the project `My_first_docking` is already created, and
the guide is at step 2 of 5 with VKORC1_Human loaded. Everything up to here is smooth.

**"Find the binding area"** → `fpocket detected 3 pocket(s)`, 4 s, and the page says:
*"Found 3 candidate site(s). 1 overlaps the native ligand or key residues — apply it
below; nothing is selected automatically."*

Applying the recommended pocket #1:

> VKORC1_Human: box edge **32.2 Å** — docking box edge exceeds 28 Å. Confirm a forced grid
> (forced_grid_confirmed) before running; a protein-sized box is not a binding site.

`PATCH …/receptors/VKORC1_Human/grid → 400`. **Continue** stays disabled. The other two
detected pockets are refused the same way: **#2 → 40.7 Å, #3 → 35.0 Å**, against the
28 Å limit in `pipeline/grid_box.py:MAX_SAFE_BOX_EDGE_A`.

### F10 — every pocket the guide offers on its own demo structure is rejected, and the guide cannot continue

All three. The only route past step 2 is `entryHasBindingSite()`
(`web/src/pages/FirstRunPage.tsx:89`), which needs `force_center`+`force_size` or
`selected_pocket`; the PATCH that would set `selected_pocket` is the one returning 400.
The error names `forced_grid_confirmed`, an internal config key: `git grep` finds it in
`api/setup_ligands_routes.py`, `pipeline/dry_run.py` and `pipeline/grid_box.py` and
**nowhere in `web/src`** — no screen in the product can set it. The message tells the
reader to confirm something the UI gives them no way to confirm.

This is not the app being broken, which is what makes it worse to meet: the station is
*ready to run*. `/stations/My_first_docking/run/preflight` reports no blockers, and
**Dry-run validation passes** ("Dry-run OK — ready to start docking"), because the pipeline
derives its box from the native ligand SWF (`native_ligand_resname: SWF`, `padding: 6.0`
in the shipped `config/default.yaml`) and never needs a detected pocket. The guide's own
status endpoint says `has_binding_site: false` while the run path says ready.

So the professor is stopped by the one screen built for them, on the one structure the
product ships, with an error naming a key they cannot set — and the way out is to abandon
the guide and use the **Run** tab, which no shipped page tells them.

**Negative result.** Not caused by the §1 fix (test-only) and not specific to Academic:
the guard, the limit and the guide are tier-independent. Not a pack-assembly problem —
`config/default.yaml` in the pack is byte-identical to the repo's. Reproduced three times,
once per pocket, in one session; not re-checked after a container restart.

### F10, corrected and fixed 2026-12-29 by `local_132711f7` — the wording above stands as written

Two things in F10 are not right, found while fixing it. Reproduced through the real API
on `origin/main` `47e1338`, in `docking-pro:1.0.4-dev`.

1. **The box limit is the second half of the cause, not the whole of it.** The first half
   is that `shared/onboarding.py::_has_binding_site` knew only two of the three sources
   `resolve_docking_box` tries and omitted the co-crystal ligand — the one that is an
   observation rather than a prediction. That is why the demo, whose site its own
   structure shows, was sent to pocket detection at all. `has_binding_site` read
   **false** on a station whose dry run passed with a **19.5 × 17.3 × 20.3 Å** box
   from SWF, and whose Site line already read *"Search box from the bound molecule SWF."*
2. **`forced_grid_confirmed` is reachable, under another name.** The grep was for the
   server's key; the client's name is `use_forced_grid`. The grid PATCH route maps one
   to the other — `if body.use_forced_grid is True or body.forced_grid_confirmed is
   True:` in `api/setup_ligands_routes.py` — and the control is the checkbox
   *"Use forced grid for this target"*, in Setup → Grid & pockets and in the
   Streamlit UI. What is true, and
   worse, is that it rides **only on the typed-box branch**: `applyGrid({fromPocket:
   true})` never sends it, so no path in the product forces an **applied pocket**.

**And the limit itself is not wrong.** fpocket's pocket #1 is the *same site* as SWF —
centres **3.45 Å** apart, `contains_native_ligand: true` — yet its box is 32.2 Å against
the co-crystal box's 20.3 Å. The detected box is too generous for the site it describes:
`parse_fpocket_output` sizes it from the cavity's **lining atoms** and then adds
2 × padding on top of a bound that already encloses the site. On the alpha-sphere centres
(`pocketN_vert.pqr`) the same padding gives 26.4 / 38.0 / 27.8 Å — two of three inside the
limit. **Not changed**: it fixes two of three here, moves the search volume for every
target and tier, and `tests/test_pocket_detection.py` pins the lining basis on purpose
(H-05). Reproduction: `docs/reviews/f10-wizard-step2-repro/`.

#### The padding is the shorter lever, and it is in the wizard's own file

The guided wizard asks for the padding itself: `findBindingSite()` sends
`padding: 6` on `api.detectPockets`. Since the box is the lining extent plus
2 × padding — 20.2 + 12 = 32.2 for pocket #1, which is the shipped number — the wizard
is choosing a box the product will then refuse. From that extent: **padding 3 → 26.2 Å**
and **padding 1 → 22.2 Å**, both inside the limit. `local_576da365` measured exactly those
two numbers live through the API on a hand-driven customer install, which is a second
source for them, not a second reading of mine.

**Not changed here, and the reason is that one structure cannot choose the number.**
6WV3 is the only case in hand where an *observed* answer exists to compare against, and
it does not settle it: at padding 0 pocket #1 would be 20.2 × 17.5 × 16.2 against the
co-crystal box's 19.5 × 17.3 × **20.3** — narrower than the observed box on the third
axis, so 0 is too tight. Padding 3 gives 26.2 × 23.5 × 22.2, which covers the observed box
on every axis and fits. That is a basis from **n = 1**. Choosing a default wants the same
comparison over several co-crystal complexes, which is a piece of work with a result, not
a line edit.

**One thing in the relayed note is wrong, corrected here so nobody hunts for it:** there
is no second *detect* call at a different padding. `FirstRunPage.tsx` has two hard-coded
paddings, and they are different quantities — `padding: 6` on `api.detectPockets` (the
pocket box) and `padding: 8` on `api.fetchProtein` (the receptor entry's own `padding`,
which sizes the **co-crystal** box). Read in the tree at the branch tip.

---

## 5. The run, and the result it prints

Taking the Run tab, as a stuck user would:

- **Dry-run validation** → passed.
- **Start docking** → `run_20261229_112804`, 2 ligands × 1 target, Vina, exhaustiveness 16.
- Finished in **82 s** (11:28:04Z → 11:29:26Z), machine otherwise idle.

**Not a finding, worth saying:** the page predicts *"~15–60 min"* for this run. It is
labelled a rough band and is honest about its formula, but a first-time user is told to
expect up to an hour for 82 s of work.

Results arrive complete: 2 hit rows, affinity histogram, top-hits bars, scaffold diversity,
receptor-prep provenance (Meeko), PDB quality (*6WV3 — 2.20 Å, R-free 0.223*), and a
prominent run warning that receptor prep removed `CRO, OLC, SWF` under the current policy.
warfarin_S −10.97, aspirin −6.90 kcal/mol — the expected ordering.

And then, across the Results page, the CSV and the PDF:

> **2 of 2 top poses fail physical validity.** … *PHYSICALLY IMPLAUSIBLE POSE*
> This pose failed one or more physical-validity checks … it should not be presented as a
> binding mode.

### F11 — with the Run tab's defaults, every pose is reported physically implausible, and the reason is that the receptor's own flexible side-chains are being read as part of the ligand

This is the finding of the first hour. The professor's first result is a report that
discredits its own poses.

The exported row says the verdict and the mechanism at once:

```
Pose_Valid = False
Pose_Validity_Checks = pose_parsed=fail;bond_lengths=skip;bond_angles=skip;
                       internal_clash=skip;aromatic_ring_flatness=skip;
                       non_aromatic_ring_puckering=skip;double_bond_flatness=skip
```

Not one geometry check ran. `pose_parsed` failed, and everything downstream is skipped.
Reproduced inside the shipped image on the run's own pose files, all three of them:

```
notes: ["PoseBusters could not make chemical sense of the pose: all_atoms_connected"]
```

**PoseBusters is present and working** (0.6.5 in the shipped image; so are RDKit, Open
Babel, PLIP, PDBFixer and OpenMM) — this is not a missing-tool story. Loading the docked
aspirin pose the way the pipeline does gives a molecule with **27 atoms in 3 fragments**:

```
CC(=O)Oc1ccccc1C(=O)O . CCC(N)O . CCC1CCC(O)CC1
   aspirin, correct      ASN 217   TYR 276  ← receptor side-chains
```

The docked PDBQT carries them by design — `grep -c '^BEGIN_RES'` → 36 across the file,
`BEGIN_RES ASN A 217` and `BEGIN_RES TYR A 276` inside model 1 — because **flexible
side-chain docking was on**. `pose_validity.py` has no `BEGIN_RES`/`END_RES` handling at
all, so it reads the flexible receptor residues as part of the ligand, PoseBusters
correctly says the atoms are not all connected, and the pose is marked unreadable.

**Control, same file, same checker, flexible-residue blocks removed:**

| input | verdict |
|---|---|
| as docked | `valid=False`, `pose_parsed=fail`, every check skipped |
| ligand atoms only | `valid=True`, every geometry check **pass** |

**End-to-end control**, same install, same two ligands, 7 minutes later, the only change
being the *Flexible side-chain docking* checkbox turned off — `run_20261229_113531`:

```
warfarin_S  -10.817  Pose_Valid=True   pose_parsed=pass;…;receptor_clash=pass;inside_grid_box=pass
aspirin      -6.646  Pose_Valid=True   pose_parsed=pass;…;receptor_clash=pass;inside_grid_box=pass
```

The rigid run even reaches `receptor_clash` and `inside_grid_box`, which the flexible run
never got to.

**Which defaults put a professor here.** `run_enable_flexible` defaults to **True**
(`pipeline/run_defaults.py:59`, `web/src/runConfig.ts:120`), and the shipped
`config/default.yaml` lists `flexible_residues: A:217, A:276, A:269, A:272` for the demo
receptor, so the Run tab's defaults are flexible-on. The guided wizard sets
`run_enable_flexible: false` (`web/src/pages/FirstRunPage.tsx:77`) and would have docked
rigidly — **so F10 and F11 compound: the guide that would have produced valid poses is the
one that cannot continue, and the escape route is the one that discredits its results.**

**Why the suite is green.** No test feeds a flexible-docked PDBQT to the pose checker:
`tests/test_pose_validity.py` and `tests/test_pose_levers.py` are the only files that call
it, and neither contains `BEGIN_RES`. The fixtures model the rigid layout only — one of
two real layouts.

**Negative result, and it bounds the claim.** Not tier-specific: `pose_validity.py`,
`run_defaults.py` and the PDF template are shared, and nothing in this path is gated.
Not caused by the §1 fix. Not the oversized-box issue of F10 — different code, different
run, and the rigid control used the same SWF-derived box. **Not shown:** that the *poses
themselves* are wrong — the scores and poses look sane and the rigid control reproduces
them within 0.2 kcal/mol; what is wrong is the verdict printed beside them. **Not
investigated:** whether `Pose_Valid` feeds any filtering, ranking or gating elsewhere, or
what a Pro/GNINA/PLIP run reports. Fixing it is not this chat's to do —
`src/docking_pro/pipeline/` is out of scope for A5 by instruction.

### The exports

Both work, and the content is good.

| export | bytes | content |
|---|---|---|
| `report.csv` | 18,908 | 24 header comment lines of scientific limitations, then the rows — `Pose_Valid`, `Pose_Validity_Failures`, `Pose_Validity_Checks`, size-normalised LE/LipE/BEI, Murcko scaffold, cluster id, Tanimoto to reference |
| `report.pdf` | 14,235 | 5 pages: run provenance + seed, run warnings, executive summary, top results, pose-validity verdicts, size-normalised ranking, scaffold diversity |
| `summary.txt` | 453 | per-target score list and best binder |

The CSV's limitation header is the most careful thing in the product: it says plainly that
scores are ranking proxies and not affinities, that the ADMET columns are heuristics, that
derived efficiency metrics come from a docking score and not an assay, and that an empty
PLIP cell is not a finding of no contacts.

**Mechanical note, not a product defect:** both downloads were triggered from the UI and
both returned `200` (`/exports/report.csv`, `/exports/report.pdf`), but the controlled
browser could not answer its own save dialog, so the bytes above were fetched from the
identical URLs the UI called. The click path is verified; the saved-file path on a real
desktop is not.

---

## 6. The other launcher, and a destructive difference between them

*Ran from `~/a5-2c4e2e0b/lab-linux/docking-pro-academic-v1.0.4` (WSL, ext4 — a copy of the
pack with its modes intact, which `/mnt/c` could not have provided).*

`./start.sh` is the better of the two launchers. **6.7 s** from cold to a healthy stack
(the image was already loaded), and it ends with exactly the right instructions —
including the stop command *with* `-f`, which `CUSTOMER_INSTALL.md` does not give:

```
  DOCKING PRO IS RUNNING        Open this in your web browser:  http://localhost:8000/app
[Arene Docking] Stop:      docker compose -f docker-compose.customer.yml down
```

The launchers were driven through a logging `docker` shim that refused exactly one verb,
`docker rm`, because this machine also runs an unrelated container of the owner's. The log
is why F12 is stated as fact rather than as a reading of the source:

```
11:39:49Z   ps -aq --filter publish=8000
11:39:49Z   rm -f docking-pro-api docking-pro pro-docking-pro-api-1 academic-docking-pro-api-1 enterprise-docking-pro-api-1
            REFUSED BY A5 GUARD
```

### F12 — `start.sh` force-deletes containers it does not own, including one by a name another install is likely to be using

`reclaim_arene_ports()` runs on every start that is not attaching to its own healthy
container. It does two destructive things:

1. `docker rm -f` **every** container publishing 8000 or 8501, from `docker ps -aq
   --filter publish=…` — not only this pack's. The comment above it says *"Unrelated host
   processes are left alone"*, which is true of host processes and not of containers.
2. `docker rm -f docking-pro-api docking-pro pro-docking-pro-api-1
   academic-docking-pro-api-1 enterprise-docking-pro-api-1` — **unconditionally, by name,
   whatever ports they use.**

On this machine a container named `docking-pro-api` was running on port 8010, belonging to
nobody in this walk. The second command targets it by name; it is on no port `start.sh`
is reclaiming; `./start.sh` from an Academic pack would have deleted it. The guard refused,
so it survived.

`open.bat` refuses to do any of this for the same conflict — it reports
`PORT_8000_IN_USE` with the container's name and ID and says *"Stop that container
yourself"* — and `scripts/assert-customer-pack.sh` enforces that refusal for `open.bat`
only. Two launchers for one pack, opposite behaviours, and the gate checks one of them.

**Negative result.** Not reached when `start.sh` is attaching to its own healthy container
(`ATTACH_RUNNING=1` skips `preflight_ports`), so a lab that only ever restarts a running
install may never hit it. Demonstrated by refusal, not by letting it happen: no container
was deleted, so "it would have deleted it" rests on the logged argument list, which names
the container explicitly.

### F13 — every bare `docker compose` command the install guide gives fails in a customer pack

The pack ships `docker-compose.customer.yml` and no `docker-compose.yml`, so Compose finds
no configuration. Run from `C:\AreneDocking\docking-pro-academic-v1.0.4`:

```
$ docker compose ps                            no configuration file provided: not found   rc=1
$ docker compose logs docking-pro-api --tail 5 no configuration file provided: not found   rc=1
$ docker compose restart docking-pro-api       no configuration file provided: not found   rc=1
$ docker compose down                          no configuration file provided: not found   rc=1
$ docker compose -f docker-compose.customer.yml ps    …docking-pro-api-1  Up (healthy)     rc=0
```

The failing forms are what `CUSTOMER_INSTALL.md` tells a customer to use:
line 272 *"run `docker compose down` manually"*, line 277 *"Restart desktop or
`docker compose restart docking-pro-api`"*, line 109 *"Streamlit is optional via
`docker compose --profile streamlit`"*, line 69 *"choose **Stop services** to run
`docker compose down`"*. Line 239 (rolling back) gets it right with `-f`. After the
documented `docker compose down`, the stack was still up.

### F14 — the documented way to stop the app does not exist on Windows

`CUSTOMER_INSTALL.md:86`: *"Press `Ctrl+C` in the terminal (browser mode) or use the
desktop quit dialog to stop services."* `open.bat` starts the stack detached and exits —
there is no terminal holding it, and `Ctrl+C` stops nothing. The quit dialog belongs to the
desktop app. The pack ships `stop-desktop.sh` and **no Windows stop script**. Line 105
repeats the advice for the Pro tier: *"restart Arene Docking (`Ctrl+C`, then `./start.sh`
again)"* — `./start.sh` on Windows.

### F15 — the Step 3 OS table in `CUSTOMER_INSTALL.md` is broken

Lines 54–63: a table header and the **Windows** row, then two paragraphs, then the
`| **Linux / WSL** |` and `| **Mac** |` rows stranded after the break. Markdown does not
continue a table across intervening paragraphs, so the two rows a Linux or Mac reader needs
render outside the table they belong to.

---

## 7. Smaller things, and things that only looked like findings

**F16 — three code paths now seed a sample report pack that no longer exists.**
`data/examples/sample_report_pack` was deleted on purpose in `9a1f451` ("Ship real aspirin
in the demo…") because it printed molecular weights that did not match the SMILES beside
them. It is gone from `origin/main`, from the image (`/app/data` holds only
`templates/batch_ligand_template.csv` and `examples/demo_ligands.csv`) and from the pack.
Three places still look for it: `update-customer.sh:342`, `start.sh`'s `seed_from_image`
(the Linux leg's shim log shows it starting a container purely to find nothing), and
`demo_loader.load_demo_project`, whose own comment says the pack exists *"so the Results
tab can show content on first open"*. **Deleting it was right** — showing a lab fabricated
numbers would be far worse than showing an empty Results tab — so this is dead code to
retire with the reasoning stated, not a regression to undo.

**Openbabel: two distributions own the same 333 files; it works today, and it is not
pinned by anything that would keep it working.** In the shipped image,
`openbabel-3.2.1` and `openbabel_wheel-3.1.1.23` each claim 333 paths under `openbabel/`,
**141 of them the same path**. On disk the live copies are 3.2.1's, and
`openbabel.OBReleaseVersion` reports 3.2.1 from
`/opt/venv/lib/python3.11/site-packages/openbabel/openbabel.py`; `plip 3.0.2` requires
`openbabel>=3.2.0`, which 3.2.1 satisfies and the wheel's 3.1.1 would not. A format
conversion smoke (`CCO`) passes. So: **works today, by install order, not by a pin.**
Whichever of the two is installed last wins those 141 files, and if the wheel ever wins,
PLIP's requirement is no longer met. Say "works today", never "pinned".

**Not findings, checked and cleared:**

- *The `(unhealthy)` trap does not apply here.* The customer API container reports
  `Up (healthy)` throughout — its healthcheck probes `:8000/health`, which this container
  does serve. The known false alarm is for suite containers running pytest.
- *Tier is not confused anywhere.* Compose config, container env, `TierManager`, `/health`
  and `/ui/client-config` all agree on `academic`, and the licence notice in the UI is
  accurate and friendly.
- *No secret shipped.* `check_release_secrets.py --pack` passed; the pack's `.env` is mode
  600 and carries a 48-character API key and no licence key, which is correct for Academic.
- *`docker load` time is documented.* `open.bat` warns before the 59 s load.
- *A professor cannot reach the oversized-box error through the guided wizard's own run
  path*, because the wizard would have docked rigidly — it is reached by the Run tab, which
  is where F10 sends them.

**Observation, outside A5.** The three packs in the owner's `release/` were built from the
main checkout at `7545a9f`, **465 commits behind `origin/main`**, and all three still carry
the withdrawn `sample_report_pack` with its wrong molecular weights. Not this chat's to
act on; the owner may want to know before any of them is sent anywhere.

**F17 — the main checkout's compose project is `repo`, which is the live
`docking-pro-api`'s project, so a customer-file `up` or `down` there reaches a running
container.** This is not something a lab meets; it is something a chat on this machine
meets, and it is destructive rather than merely confusing. Same `docker-compose.customer.yml`,
two directories, two different answers: from a worktree it resolves tier `academic` with an
empty licence key and image `docking-pro:1.0.4`; from the main checkout it resolves
`enterprise` with a non-empty key and image `docking-pro:1.0.4-dev`, under project `repo`.
Compose takes the project name from the directory, and the owner's container runs under that
same project — so a `down` run from the main checkout to clean up after a test would stop a
container nothing in that command names.

**Ask the project question with the filtered form, never a bare `docker compose config`:**

```bash
docker compose -f docker-compose.customer.yml config | grep '^name:'
```

A bare `docker compose config` renders the **resolved** environment, so run from the main
checkout it prints the enterprise licence key in full. The filtered form answers which
project you are in without rendering any value. *The hazard in the unfiltered command was
found by the `CLAUDE.md` shortening chat and relayed by MASTER 6; verified here, and this
walk's own earlier use of the bare form is why the warning is stated this plainly. Nothing
containing that value was committed — checked across every commit on this branch with a
control proving the search can find it.*

`scripts/check_release_secrets.py` is the check that keeps that value out of a pack, and it
passed on this build — both over the tree and with `--pack` over the assembled directory.
It is the thing to point at whenever a pack is suspected of carrying a secret.

**Operational note.** `C:/…/DockingProBuild/suite.queue/` holds two tickets from
2026-12-28 (`1798467201-f5432fad`, `1798467314-654ffcff`), ~21 h old. They are far past the
3-hour window so they starve nobody, and they are not mine to remove.

---

## What a lab actually gets, in order

1. Download, extract, double-click `open.bat` — **works, 65 s, no prompts.** The install
   half of the first hour is in good shape.
2. In browser mode on Windows, hit a login wall the shipped docs cannot get you past (F8).
3. Accept a legal agreement marked *DRAFT — needs lawyer review* (F9).
4. Follow the guided path to step 2 and **stop there**, on the demo structure the product
   ships, with an error naming a setting the UI cannot set (F10).
5. Find the Run tab unaided, dock in 82 s, and get a CSV and a PDF that tell you **2 of 2
   poses are physically implausible** — because the defaults read the receptor's own
   flexible side-chains as part of the ligand (F11).

Steps 1 and the exports are genuinely good: the limitation header on the CSV and the
provenance in the PDF are better than most commercial tools. Steps 4 and 5 are the beta's
first hour as a professor would meet it, and they compound — the guide that would have
docked rigidly is the one that cannot continue.

### Suggested order of work

| | finding | why first |
|---|---|---|
| 1 | **F11** flexible residues counted as ligand atoms | every run on the Run tab's defaults prints *PHYSICALLY IMPLAUSIBLE* over sound poses; it is in the PDF a professor shows colleagues |
| 2 | **F10** guided path cannot pass step 2 | the one screen built for the beta audience, dead on the shipped demo |
| 3 | **F8** browser-mode login wall with no documented key | blocks a documented path with nothing in the pack to recover; needs the desktop `.exe` tested before scoping |
| 4 | **F13/F14** stop and restart instructions that cannot work | first support emails |
| 5 | **F1** release gate (fixed here), **F12** `start.sh` deleting other containers | one blocks cutting packs, the other is destructive but needs an unlucky machine |
| 6 | F2–F7, F15, F16 docs and pack tidy-ups | cheap, visible, none blocking |

F17 is not in that order because it is not a customer-facing defect: it is a hazard for
whoever next runs compose on this machine, and it is acted on by using the filtered command,
not by changing the product.

## Reproducing any of this

**F11 reproduces from this repository in one command**, so it does not depend on
anything left on this machine. `docs/reviews/a5-pose-validity-repro/` holds the unmodified
flexible-docked pose from `run_20261229_112804` and a script that runs the checker over it
twice, as docked and with the flexible-residue blocks removed:

```bash
docker run --rm -v "$PWD:/w:ro" -w /w docking-pro:1.0.4 \
    python docs/reviews/a5-pose-validity-repro/reproduce.py
```

```
aspirin_flexible_docked.pdbqt: 18 BEGIN_RES blocks
as docked …            valid=False  pose_parsed=False, every other check None
                       notes=('PoseBusters could not make chemical sense of the pose: all_atoms_connected',)
ligand atoms only …    valid=True   bond_lengths/bond_angles/internal_clash/aromatic_ring_flatness/
                                    non_aromatic_ring_puckering/double_bond_flatness all True
```

(The control's `receptor_clash` and `inside_grid_box` read `None` here because the script
passes no receptor or box — those two are what the *rigid end-to-end run* showed passing.)

The pack, both legs and the two runs were on this machine under `~/a5-2c4e2e0b/` (WSL) and
installed to `C:\AreneDocking\…`, all removed at the end of the walk. The rest is
reproducible from `5a71f6c` with `./scripts/update-customer.sh 1.0.4 --tier=academic` on a
Linux filesystem.

---

## What this PR changes

Review, not repair — except for the gate that made the review impossible, and three docs
fixes that this walk verified directly. **No `src/docking_pro/` file is touched**, so F10
and F11 are reported and not fixed.

| change | why it is safe to land here |
|---|---|
| `tests/test_license_repo_files.py` (new), three tests moved out of `tests/test_license_manager.py` | F1. Proven red with the old module and green with the new one, in `docking-pro:1.0.4-dev`; the guard reproduces the gate's own `3 failed, 71 passed` |
| `tests/test_release_gates.py::test_smoke_list_passes_without_a_checkout` (new) | runs the gate's own list in a tree holding only what the Dockerfile's runtime stage copies, so the next such breakage fails in every checkout |
| `CUSTOMER_INSTALL.md` Step 3 table | F15. The Linux and Mac rows moved back inside the table they belong to; the security-warning paragraph now follows it |
| `CUSTOMER_INSTALL.md` stop / restart / Streamlit / troubleshooting commands | F13, F14. Every bare `docker compose …` became `docker compose -f docker-compose.customer.yml …`, verified by running both forms in the install folder: bare → `no configuration file provided: not found` (rc 1), with `-f` → works. `Ctrl+C` replaced with what actually stops a detached stack |
| `CUSTOMER_INSTALL.md` browser-mode note | F8. Says where the key is and why the card appears, matching the peer addresses observed on this install |
| `docs/reviews/AGENDA-2026-12-29.md` | A5 marked walked; the "compose was not run from either directory" item is now reproduced, with what each directory resolves to |

Every test that reads `CUSTOMER_INSTALL.md` was re-run in the container after the edits
(`test_batch26_chat1`, `test_benchmark_pack_docs_or_upgrade`,
`test_compliance_pack_admin_or_docs`, `test_compose_resolver`, `test_customer_deploy_boot`,
`test_gpu_image_switch`, `test_identity_metering_admin_or_docs`,
`test_library_presets_docs_or_upgrade`, `test_maintenance_window_is_chosen_not_inherited`,
`test_release_gates`, plus `test_documented_flags_exist` and
`test_scripts_are_executable_where_documented`): **125 passed, 6 skipped, 0 failed.**

Left alone deliberately: F3 (an Academic `START_HERE.md` is content somebody has to write,
not a mechanical fix), F4–F7 and F16 (pack-contents decisions), F9 (the owner's call),
F12 (`start.sh` is a launcher, and the right fix — stop force-removing by name — wants a
test this walk did not write).
