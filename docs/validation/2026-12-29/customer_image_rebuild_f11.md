# Customer image rebuilt so a pack stops calling every pose implausible

**2026-12-29. Built on WSL Ubuntu from worktree `dazzling-grothendieck-a3ff17`, base
`dba8586` (`origin/main` at build time).** Nothing was saved, pushed, uploaded or minted:
no `docker save`, no tar, no licence key, `vendor.env` untouched.

## Result

| | |
|---|---|
| image | `docking-pro:1.0.4` |
| id | `sha256:c759e795fb398de9d57208041a61f2c95491824c3e7c845664095ee29c77c0e4` |
| superseded id | `sha256:589eb414cf600d7b1b36cea8979d379b47d7d9c38c2623c34afb1677c0c493c5`, kept as `docking-pro:1.0.4-pre-f11` |
| `scripts/smoke-test-image.sh` | **PASS** (71 passed; customer build of 1.0.4; API boots in the customer env) |
| F11 acceptance | **PASS** (`prove_in_image.py` rc 0) |

The old tag was kept under a name rather than left addressable only by id, so the control
below can be re-run and so a bad rebuild is recoverable without a registry.

## Why the artefact needed rebuilding

`docking-pro:1.0.4` was created **2026-12-29T00:33:41Z**. The two fixes a lab would see
merged after it:

- #266 (`dff3a76`, merged **12:58:32Z**) — a flexible-docked pose is the ligand, not the
  ligand plus moved side-chains.
- #271 (merged **13:37:27Z**) — a failed pose check printed as a failure, in the report PDF
  too.

So the code was fixed and the artefact was not: a customer installing from that image still
met a red *"2 of 2 top poses fail physical validity"*.

## What was built

`web/dist` is gitignored (`.gitignore:85 dist/`) and exists in no worktree, so it was built
first, as `scripts/publish-image.sh` does: `npm ci && npm run build` in WSL under Node
22.22.1 (the script's floor is 22.19.0 for `undici`). Then
`docker build --build-arg DOCKING_PRO_BUILD_MODE=customer -t docking-pro:1.0.4 .`

`main` advanced to `50a1835` (#274) during this work. Its two commits touch only
`.claude/hooks/` and `.claude/settings.json` — nothing the Dockerfile copies — so the image
is content-identical to one built from `50a1835`:
`git diff --name-only dba8586 origin/main -- src config data .streamlit web pyproject.toml VERSION requirements-docker.txt requirements.txt Dockerfile`
is empty.

## The proof: a real flexible docking run inside the image

`docs/reviews/a5-pose-validity-repro/prove_in_image.py`. Nothing from a checkout's `src/` is
mounted; `[where] docking_pro package: /app/src/docking_pro` and the build-mode marker reads
`customer`. HIV protease (`test_data/smoke_test/1HSG.pdb`, staged into the station so the run
needs no network) plus aspirin, flexible residues `A:29`/`A:30`, through `run_pipeline(
enable_flexible=True)` — which is the Run page's default.

```
[run]    1 row(s); best_affinity=-4.472 mode_used=FLEX
[guard]  aspirin_HIV_Protease_docked.pdbqt: 6 BEGIN_RES block(s), docking_mode_used=FLEX
[checks] pose_parsed=True; bond_lengths=True; bond_angles=True; internal_clash=True;
         aromatic_ring_flatness=True; non_aromatic_ring_puckering=True;
         double_bond_flatness=True; stereochemistry=None; receptor_clash=True;
         inside_grid_box=True
[export] Pose_Valid=True  Pose_Validity_Failures='not checked: stereochemistry preserved from input'
PASS: a flexible-docked pose (6 BEGIN_RES block(s)) reached 9 of 10 checks -- every one a
      rigid run reaches -- and is reported valid.
```

**The assertion is the exact SET of checks that ran, not the verdict** — the shape of
`tests/test_pose_validity.py::test_a_flexible_pose_reaches_every_check_a_rigid_one_does`.
A verdict that flipped to valid while `receptor_clash` and `inside_grid_box` stayed unrun
would be a pass the product never earned, so those two are also named individually.
`stereochemistry` is the one skip and it is chemical, not plumbing: aspirin has no
stereocentre.

**Two guards keep the proof from being vacuous.** A rigid pose passes these checks and
always did, so the run is rejected unless the pose carries `BEGIN_RES` blocks **and**
`docking_mode_used == FLEX`; `allow_flexible_rigid_fallback` is false, so a failed flexible
prep raises instead of silently docking rigid.

### Able to fail: the same pose against the pre-fix image

`recheck_pose.py` replays the check step alone, same pose file, same receptor, same box.

| image | checks that ran | verdict |
|---|---|---|
| `docking-pro:1.0.4` (`c759e795fb39`) | 9 of 10 | `valid=True`, `failures=()` — **rc 0** |
| `docking-pro:1.0.4-pre-f11` (`589eb414cf60`) | **1 of 10** (`pose_parsed=False`) | `valid=False`, `failures=('pose_parsed',)` — **rc 1** |

The pre-fix note is the defect verbatim: *"PoseBusters could not make chemical sense of the
pose: all_atoms_connected"*. The fixed note says what changed: *"flexible side-chain docking:
10 moved receptor atom(s) in 2 residue(s) (ASP A29, ASP A30) were read as receptor, not
ligand, and replaced 10 atom(s) of the input rotamer for the clash check"*. Inputs identical,
images different: the artefact is what moved.

The pose, the receptor and the context are committed in `f11-image-proof/` beside this note
so the control can be replayed without docking again (paths in the JSON are the container's
`/out`; mount that directory there).

## Caveats — what this does NOT establish

- **No pack was cut.** No `docker save`, no tar, no `update-customer.sh`, no
  `assert-customer-pack`. This is an image, gated; it is not a verified Academic pack.
- **The GPU image is still stale.** `docking-pro-gpu:1.0.4` dates from
  2026-12-28T07:48:16Z, also before both fixes. It was not rebuilt.
- **PLIP was off** in the proof run (`enable_plip=False`), to keep the locked window short.
  The pose-validity path does not depend on it, but the run therefore says nothing about
  interaction profiling.
- **One ligand, one target, one pose.** `receptor_clash=True` here is a passing geometry on
  this pose; it is not a claim about clash detection across targets.
- **The report PDF was not rendered.** `Pose_Valid` is asserted on the frame
  `add_derived_columns()` produces, which is the source the CSV and PDF read, not on a
  rendered PDF.
- **No CI.** CI is off until 2027-01-01, so nothing here was checked by CI.
- **Not a timing measurement.** `docking-pro-api` was up throughout; the runs were not alone
  on the box.

## Two things worth someone's attention

1. **`scripts/smoke-test-image.sh` names none of its containers.** Its three `docker run`
   calls (lines 39, 62, 72) pass no `--name`, so Docker invents one. The lock protocol's
   staleness test needs a `<job>-<session tag>` prefix to look for, and these containers tie
   to no lock and no chat. Short-lived and `--rm`, so the window is small; the gate is still
   a release script that runs under the lock.
2. **`Pose_Validity_Failures` carries skips as well as failures**, prefixed
   `not checked: `, which is what this run's cell shows on a **valid** pose. That is
   deliberate and documented in `_compute_pose_validity_failures` — *"we checked and it
   passed" and "we could not check" are different statements*. **Already being fixed in
   #275** (`claude/pose-failures-cell`), which prefixes real failures with `failed: ` and
   leaves the skip prefix alone; raised here only because this record quotes the cell.

   **#275 and this PR are coupled through that string, not through a file.** Both touch
   `Pose_Validity_Failures`: #275 changes what it says, this record quotes what it said.
   The quote above stays accurate after #275, because only the *failure* entries change.
   `prove_in_image.py` is forward-compatible with it by construction — it treats any entry
   NOT prefixed `not checked: ` as a real failure, so a `failed: <label>` entry is still
   caught and the assertion cannot go falsely green. Verified against
   `origin/claude/pose-failures-cell` at the time of writing, not inferred.
