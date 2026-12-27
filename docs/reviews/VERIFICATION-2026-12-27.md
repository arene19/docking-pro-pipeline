# Verification audit — the six-workstream feature wave

**Date:** 2026-12-27
**Tree audited:** merged `main` at `597e40a` (Merge PR #106), confirmed with
`git log --oneline -1`.
**Worktree:** `.claude/worktrees/q7-verification-2ccdfc`, cut from that commit.
**Scope:** #97 Vinardo + consensus + ensemble, #98 compound registry, #99 worker
payload via file, #100/#102 ligand efficiency, #101 Murcko scaffolds + diversity,
#103 pose validity + strain, #104 CI Node pin, #106 screening-power benchmark.

Everything below was run, not read. Where a fix was claimed, it was reverted in
place and the failure reproduced. Commands and their output are quoted.

---

## 0. Environment, and why its numbers are trustworthy

Container: `docking-pro:runtime-verify`, this worktree mounted at `/app`
(`-v <worktree>:/app -w /app`), `python` = `/opt/venv/bin/python`.

> **Trap, recorded for whoever repeats this.** `docker exec … sh -lc` loads
> `/etc/profile`, which **resets `PATH`** and drops `/opt/venv/bin`. The first
> `import posebusters` under `sh -lc` failed with `ModuleNotFoundError` purely
> for that reason. Use `sh -c`, not `sh -lc`.

Mount sanity, before trusting any suite number:

```
$ docker exec q7verify python -c "...is_production_deploy()..."
is_production_deploy : False
tier                 : ProductTier.ACADEMIC
```

No inherited `DOCKING_PRO_TIER`, not a production deploy. This is the control the
brief demands: a mis-mount leaves the image's `/app` build marker visible and
silently runs the suite as a customer production deployment.

### Full Python suite, merged main

```
$ docker exec -e TMPDIR=/tmp/q7a q7verify sh -c 'cd /app && python -m pytest tests/ -q -p no:cacheprovider'
3562 passed, 61 skipped, 3 warnings in 439.47s (0:07:19)
EXIT=0

$ docker exec q7verify sh -c 'cd /app && python -m pytest tests/ -q --collect-only'
3623 tests collected in 14.11s
```

3562 + 61 = 3623 collected. **0 failed, 0 errors.**

**61 skipped is the load-bearing figure, not the pass count.** 61 is the
posebusters-image number; stock `docking-pro:1.0.4` skips 101 because the 40
pose-validity tests cannot run there. 61 therefore says PoseBusters is active and
those 40 ran. (See §Q5 for the two-directional proof.)

**Caveat on the wall clock, stated rather than buried.** 7:19 is faster than the
~13:41 the handover records as "doing real work". It is *not* a mis-mount: a
mis-mount produces a large failure count and this run had none, the skip count is
the posebusters-image one, and `is_production_deploy()` is False. The difference
is this host (16 cores, otherwise idle for the run). I could not reconcile it
against the machine that produced 13:41 and am not going to pretend to.

### React suite

```
$ cd web && npm ci && npm test
> vitest run
 Test Files  14 passed (14)
      Tests  129 passed (129)
   Duration  8.44s
```

0 failed, 0 skipped. `web/node_modules` is absent from a fresh worktree and
`npm ci` is required first — related to, but distinct from, the `web/dist`
`.gitignore:85` trap.

### Not verified here

GitHub Actions was **not** triggered on this branch and no CI log was read. Every
number above is local.

---

## 1. Per-feature verdicts

### #97 — Vinardo, consensus rank, ensemble aggregation — **PARTIAL**

Engines and maths: correct. Delivery of the consensus columns to any surface a
customer reads: **missing**.

Two real pipeline runs over the same 8 ligands against 1HSG, one `vina`, one
`vinardo` (`exhaustiveness 8, seed 42`):

```
        Ligand_ID   vina band_vina  vinardo                   band_vinardo  delta
     indomethacin -6.703    Medium   -5.019 n/a — heuristic Vina band only  1.684
 sulfamethoxazole -6.212    Medium   -4.698 n/a — heuristic Vina band only  1.514
        ibuprofen -5.783      Weak   -4.915 n/a — heuristic Vina band only  0.868
   aminosalicylic -4.836      Weak   -3.890 n/a — heuristic Vina band only  0.946
   salicylic_acid -4.781      Weak   -4.102 n/a — heuristic Vina band only  0.679
methyl_salicylate -4.692      Weak   -4.028 n/a — heuristic Vina band only  0.664
         caffeine -4.589      Weak   -2.811 n/a — heuristic Vina band only  1.778
          aspirin -4.583      Weak   -4.193 n/a — heuristic Vina band only  0.390

any score differs : True
vina order    : [indomethacin, sulfamethoxazole, ibuprofen, aminosalicylic, salicylic_acid, methyl_salicylate, caffeine, aspirin]
vinardo order : [indomethacin, ibuprofen, sulfamethoxazole, aspirin, salicylic_acid, methyl_salicylate, aminosalicylic, caffeine]
orderings differ  : True
```

Every ligand scores differently and Vinardo is **less negative on all eight**
(+0.39 to +1.78), the same direction and rough magnitude `docs/VALIDATION.md`
publishes (0.86–3.22, mean 2.03). The orderings differ. `Heuristic_Binder_Band`
is suppressed for Vinardo rows, which `docs/SCIENTIFIC_LIMITATIONS.md:25`
documents and which is right — the −8/−6 thresholds were derived for Vina.

The product's own `consensus_from_scores` over those two score sets:

```
      ligand_name  Consensus_Rank Consensus_Engines  Rank_Disagreement  Rank_vina  Rank_vinardo
     indomethacin               1      vina,vinardo                0.0        1.0           1.0
 sulfamethoxazole               2      vina,vinardo                1.0        2.0           3.0
        ibuprofen               2      vina,vinardo                1.0        3.0           2.0
   salicylic_acid               4      vina,vinardo                0.0        5.0           5.0
   aminosalicylic               5      vina,vinardo                3.0        4.0           7.0
methyl_salicylate               6      vina,vinardo                0.0        6.0           6.0
          aspirin               6      vina,vinardo                4.0        8.0           4.0
         caffeine               8      vina,vinardo                1.0        7.0           8.0

consensus != vina order    : True
consensus != vinardo order : True
```

Consensus reorders against **both** engines. `Rank_Disagreement` behaves exactly
as `docs/VALIDATION.md` describes it: 0.0 where the functions agree, 4.0 on
aspirin (Vina 8th, Vinardo 4th) and 3.0 on aminosalicylic — it points at the
compounds the two functions argue about.

A real consensus *pipeline* run (`consensus_scoring: true`, Pro) docked with both
engines (`results/docked_poses/HIV_Protease/engines/{vina,vinardo}/…` both
written) and produced the columns in
`HIV_Protease_screening_results.csv`. **But:**

```
$ docker exec … python -c "...build_export_dataframe()..."
CONSENSUS COLUMNS IN EXPORT: []
```

See defect **D2**.

Ensemble `best` / `mean` / `worst`, through
`collapse_ensemble_screening_results` on a three-frame frame:

```
--- best ---  lig_A -9.4 (spread 2.3, frame A_f2)   lig_B -8.9 (spread 0.2)
--- mean ---  lig_B -8.800000                        lig_A -8.233333 (frame A_f3, score -8.2)
--- worst --- lig_B -8.7                             lig_A -7.1

best != mean : True   mean != worst: True   best != worst: True
ORDERING best : [lig_A, lig_B]
ORDERING worst: [lig_B, lig_A]
```

All three modes differ in score **and** in ordering; best-of-N promotes the
high-spread ligand (2.3) over the steady one (0.2), which is precisely the
optimism the caption warns about; `mean` retains a real docked frame (A_f3) next
to the computed mean. `ensemble_score_spread`, `ensemble_frames_docked` and
`ensemble_aggregation` all travel on the collapsed row.

Vinardo availability in the CPU image, checked rather than assumed:

```
$ docker exec q7verify sh -c 'which vina; vina --help | grep -i scoring'
/usr/bin/vina
  --scoring arg (=vina)      scoring function (ad4, vina or vinardo)
```

Headline-proof test, broken in place — replacing the rank aggregation with a
score average:

```
FAILED tests/test_consensus.py::test_consensus_from_screening_frames_uses_each_engine_own_direction
1 failed, 27 passed
```

### #99 — worker payload in a file, not argv — **WORKS**

Re-proved by reverting it, through the product's own `_run_python_worker`, with a
payload the size a real batch produces:

```
ligands=1200  payload bytes=236533
MAX_ARG_STRLEN (32 pages) = 131072

A shipped (payload file) : rc=0 stdout='1200'
B reverted (payload argv): RAISED OSError errno=7: [Errno 7] Argument list too long: '/opt/venv/bin/python'
```

At 600 ligands (118 333 bytes) **both** arms succeed — the limit is the payload's
byte count, not a ligand count, and my synthetic rows are smaller per ligand than
the real ones. The "~480 ligands" in the handover is a property of one payload
shape, not a constant. Both arms demonstrated on one tree.

### #98 — compound registry — **WORKS**

Pre-Q3 schema with real data in it, rolled back and re-migrated:

```
pre-Q3 rollback -> user_version: 1
compound_station_index present before: False
post-migration user_version: 2 (code says 2 )
NOTHING LOST: True
compound_station_index created: True
tables dropped by the migration: []
```

8 run rows, byte-identical before and after.

Same compound, three spellings:

```
  kekule     CC(=O)OC1=CC=CC=C1C(=O)O     -> BSYNRYMUTXBXSQ-UHFFFAOYSA-N
  aromatic   CC(=O)Oc1ccccc1C(=O)O        -> BSYNRYMUTXBXSQ-UHFFFAOYSA-N
  reordered  OC(=O)c1ccccc1OC(C)=O        -> BSYNRYMUTXBXSQ-UHFFFAOYSA-N
ONE identity for all three: True
```

Append-only decisions — two decisions, first survives:

```
decision history rows: 2
    {'state': 'shortlisted', 'reason': 'first call',  'decided_by': 'chem-a@example.test', …}
    {'state': 'rejected',    'reason': 'second call…', 'decided_by': 'chem-b@example.test', …}
FIRST DECISION SURVIVED: True
BOTH PRESENT          : True
```

Seen-before on a re-upload written differently:

```
{"input_smiles": "OC(=O)c1ccccc1OC(C)=O", "known": true,
 "inchikey": "BSYNRYMUTXBXSQ-UHFFFAOYSA-N", "first_seen_at": …, "last_seen_at": …,
 "previous_decision": {"state": "rejected", "decided_by": "chem-b@example.test", …}}
{"input_smiles": "Cn1cnc2c1c(=O)n(C)c(=O)n2C", "known": false, …}
```

Headline-proof test, broken in place (identity keyed on the raw SMILES):
`21 failed, 1 passed in tests/test_compound_registry.py`.

### #100 / #102 — ligand efficiency, LipE, BEI, HAC-bias — **WORKS**

Real 8-ligand export. Raw-score order against LE order:

| rank | by raw score | by LE (score-derived) |
|---|---|---|
| 1 | indomethacin −6.703 | salicylic_acid 0.478 |
| 2 | sulfamethoxazole −6.212 | aminosalicylic 0.440 |
| … | … | … |
| 8 | aspirin −4.583 | **indomethacin 0.268** |

The raw #1 is LE **last**. The orderings are near-inverted, which is the whole
point of the feature and is exactly what the size-bias bullet claims.

Honest labelling reaches the real artefacts. The exported CSV carries 45 comment
lines, including verbatim:

```
# - Score_Derived_LE_kcal_per_HA, Score_Derived_LipE and Score_Derived_BEI are computed FROM the
#   docking score, not from measured affinity. They are size-normalised scores, not assay-derived
#   ligand efficiencies, and Score_Derived_BEI substitutes a score-implied pKd for the measured
#   pIC50 the conventional definition uses. …
# - Efficiency metrics are computed only from a kcal/mol docking score … Which rows qualify is
#   decided per row, not per engine name …
```

The same text is in the PDF (`Derived column definitions`, page 4).

#102's row-level gate, checked on the configuration it was written for — a
`gnina` label carrying a genuine Vina kcal/mol score with no CNN affinity:

```
row_has_kcal_score      : True
Efficiency_Basis        : Vina score (kcal/mol) from a GNINA run with CNN scoring off — compare efficiency values only within one engine
Score_Derived_LE        : 0.646
```

The number is computed and the basis says in words why. Broken in place
(`row_has_kcal_score` forced back to engine-label gating):

```
FAILED tests/test_derived_columns.py::test_gnina_run_with_cnn_scoring_off_gets_efficiency
FAILED tests/test_derived_columns.py::test_score_size_correlation_keeps_gnina_runs_scored_by_vina
2 failed, 3 passed
```

BEI maths, broken in place (`KCAL_PER_LOG_UNIT` 1.3642 → 9.9999):
`FAILED tests/test_derived_columns.py::test_bei_hand_computed`.

### #101 — Murcko scaffolds, clustering, diverse top-N — **PARTIAL**

The feature itself works. One of its six surfaces was never built (**D3**).

A hit list dominated by one chemotype — five benzimidazole analogues above three
different scaffolds:

```
Ligand_ID              Murcko_Scaffold Scaffold_Cluster_ID Cluster_Size
   anlg_1  c1ccc(-c2nc3ccccc3[nH]2)cc1                   1            5
   …(anlg_2..anlg_5 identical)…
    quino               c1ccc2ncccc2c1                   4            1
    sulfa    O=S(=O)(Nc1ccon1)c1ccccc1                   2            1
   purine O=c1[nH]c(=O)c2[nH]cnc2[nH]1                   3            1

RAW top-4                  : ['anlg_1', 'anlg_2', 'anlg_3', 'anlg_4']
DIVERSE top-4 (per_cluster): ['anlg_1', 'quino', 'sulfa', 'purine']
DIVERSE top-4 (per_scaffold): ['anlg_1', 'quino', 'sulfa', 'purine']
   note: Cluster-aware export: rows re-ordered and thinned to at most 1 per fingerprint cluster,
   capped at 4 rows — 4 of 8 rows kept. The ranking itself is unchanged; this is a selection, and
   the full list is the same export with diversity_mode=off.
```

Raw top-4 is four analogues of one idea; diverse top-4 is four distinct
chemotypes; the note states what was dropped. Cluster-ID stability across two
runs with the row order shuffled:

```
IDENTICAL: True   (anlg_* → 1, sulfa → 2, purine → 3, quino → 4, both runs)
```

**A near-miss worth recording.** My first real 8-ligand run produced eight
singleton clusters even though five compounds share the benzene Murcko scaffold,
which looked like broken clustering. It is not — measured pairwise Morgan
(r=2, 2048) Tanimoto for those five is 0.175–0.538, all below the 0.6 cutoff:

```
salicylic  methylsal  Tc=0.538      aspirin  salicylic  Tc=0.448
salicylic  aminosal   Tc=0.481      aspirin  methylsal  Tc=0.353
```

Butina at 0.6 is behaving correctly; small molecules simply do not reach it. This
is the registry caption's "the cutoff is a CONVENTION, not a threshold of
biological meaning" being true in practice, and my test ligands were the bad
choice, not the code.

`Tanimoto_To_Reference` was blank on every row despite `native_ligand_resname:
MK1`. **That is correct and deliberate**, and it is the direct answer to q5's
1GPK enantiomer concern. `src/docking_pro/chemistry/reference_ligands.py:16-19`:

> "A PDB het group's bond orders cannot be read reliably out of the coordinate
> file, so nothing here infers a SMILES from the structure: an unknown het code
> resolves to `None` and the similarity column stays blank. Blank is honest; a
> similarity against a guessed structure would not be."

`RESNAME_SMILES` holds exactly two codes (`SWF`, `RWF`). **Nothing in the wave
sources a SMILES from the chemical-component dictionary.** The 1GPK class of
error cannot occur through this path.

Headline-proof test, broken in place (`diverse_top_n` returns the raw head):
`5 failed, 42 passed in tests/test_scaffold_diversity.py`.

### #103 — pose validity and torsional strain — **WORKS**

PoseBusters is the active checker in the shipped image, proved in **both**
directions on this one tree:

```
--- posebusters present ---
posebusters_available: True
checker : posebusters
checks  : {'pose_parsed': True, 'bond_lengths': True, 'bond_angles': True, 'internal_clash': True,
           'aromatic_ring_flatness': True, 'non_aromatic_ring_puckering': True,
           'double_bond_flatness': True, 'stereochemistry': None, 'receptor_clash': None,
           'inside_grid_box': None}
$ python -m pytest tests/test_pose_validity.py -q
40 passed in 6.06s

--- site-packages/posebusters renamed away ---
posebusters_available: False
checker : builtin
notes   : ('ligand geometry checked by the built-in fallback, not PoseBusters',
           'saturated-ring puckering and double-bond flatness were not checked (PoseBusters unavailable)', …)
$ python -m pytest tests/test_pose_validity.py -q
40 skipped in 1.88s
```

The negative half is the load-bearing half: the tests **can** skip, they **do**
skip when PoseBusters is gone, and in the shipped image they run and pass.

A deliberately broken pose, built from a real docked pose with the bond graph
left intact (one atom moved onto another):

```
CONTROL valid=True  checker=posebusters failures=()
CLASHED valid=False checker=posebusters failures=('bond_lengths', 'bond_angles', 'internal_clash', 'aromatic_ring_flatness')
notes: ('PoseBusters: bond lengths within tolerance — failed', …, 'PoseBusters: no internal steric clash — failed', …)
```

A coarser break (atoms superimposed so the molecule no longer matches its SMILES)
is caught too, as `pose_parsed: False` with `checker="none"` — unreadable is
reported as unreadable, not as valid.

Marked on every surface, with the markers actually emitted:

```
--- ChimeraX export marking ---
    2dlabels text "PHYSICALLY IMPLAUSIBLE POSE" xpos 0.03 ypos 0.94 size 22 color red
    2dlabels text "Failed: pose readable and matches the docked ligand" …
    2dlabels text "This pose failed one or more physical-validity checks … It is shown, not hidden,
      so the failure can be inspected — but it should not be presented as a binding mode." …
marker present in cxc : True      explanation in cxc    : True

--- publication figure marking ---
    glyph   : *
    caption : PHYSICALLY IMPLAUSIBLE POSE — * marks compounds whose top-ranked pose failed a
              physical-validity check: indomethacin* (…)
```

PDF: the generated report carries a `Pose physical validity` section (page 3).
React: `PoseValidityPanel` is rendered from
`web/src/components/LigandDetailDrawer.tsx:144`, the pose detail drawer.

Stereochemistry against the input SMILES, on a **real docked pose** of
(S)-naproxen:

```
  CORRECT (S)    stereochemistry_matches -> (True, '1 defined stereo element(s) preserved')
  CORRECT (S)    checker=posebusters stereochemistry=True
  INVERTED (R)   stereochemistry_matches -> (False, 'stereochemistry differs from the input:
                   pose is COc1ccc2cc([C@@H](C)C(=O)O)ccc2c1, input is COc1ccc2cc([C@H](C)C(=O)O)ccc2c1')
  INVERTED (R)   checker=posebusters stereochemistry=False
```

> **A wrong finding of mine, recorded because the method matters.** I first
> reported this check as non-functional: a hand-built `Chem.AddHs(...)` mol
> canonicalises to `[H]OC(=O)c1c([H])…` while the reference SMILES does not, so
> `_stripped_smiles` (`pose_validity.py:673`, which strips stereo but not
> hydrogens) never matched and every verdict came back `None`. On the **real**
> path `pose_mol_from_pdbqt` returns a mol with **0 explicit H atoms**, the
> constitution matches, and the check runs — as the naproxen result above shows.
> My test harness was the artefact, not the code. There is no defect here.

Default receptor prep is unchanged for anyone who did not opt in:
`run_defaults.py:38` is `"prep_ions": "remove"`, and the real 1HSG run logged
`Removed crystallographic heterogens (water/ions only) from 1HSG_chainA.pdb.`

Headline-proof test, broken in place (geometry checks forced to pass):

```
FAILED tests/test_pose_validity.py::test_each_invalid_pose_is_caught_and_named[non-planar aromatic ring]
FAILED tests/test_pose_validity.py::test_annotating_a_screening_frame_marks_the_bad_row
4 failed, 36 passed
```

### #106 — screening-power benchmark, floors and gate — **WORKS**

**The preflight fires before any docking.** `require_benchmark_pack()`
(`screening_power.py:456`) is called at `screening_power.py:868`, the first
statement of `run_screening_benchmark` after its imports:

```
$ docker exec -e DOCKING_PRO_TIER=academic q7verify sh -c '… run_screening_benchmark.py --engines vina --targets cdk2 --limit 4 …'
EXIT=1 ELAPSED=2s
  File "/app/src/docking_pro/validation/screening_power.py", line 868, in run_screening_benchmark
    require_benchmark_pack()
PermissionError: The screening-power benchmark needs the benchmark/enrichment pack
(Feature.BENCHMARK_PACK, Pro or Enterprise), … Checked now, before any docking, so a long
run cannot be lost at the summarise step.
```

Two seconds, not twenty-four hours. Broken in place (the feature test made a
no-op):

```
FAILED tests/test_screening_power.py::test_the_benchmark_refuses_up_front_without_the_enrichment_pack
FAILED tests/test_screening_power.py::test_the_preflight_runs_before_a_single_compound_is_docked
2 failed, 52 passed
```

`test_the_preflight_runs_before_a_single_compound_is_docked` is the assertion the
brief asked me to check, and it is real.

**The gate asserts the boundary, not only the route around it** (`67e4aeb`).
Breaking the `Feature.BENCHMARK_PACK` check in `benchmark/pipeline.py:40`:

```
FAILED tests/test_screening_power.py::test_summarize_target_itself_refuses_on_an_academic_tier
```

The test pins a *refusal* with a message and then the same call succeeding on
Pro, so it cannot pass against a merely broken summariser.

**The tier-inheritance fix (`7b4cb15`) is real, proved in both directions:**

```
tier=(unset)      54 passed in 3.88s
tier=academic     54 passed in 3.91s
tier=pro          54 passed in 3.82s
tier=enterprise   54 passed in 4.03s

# with the autouse fixture disabled:
fixture OFF, tier=academic    14 failed, 40 passed
fixture OFF, tier=enterprise  54 passed
```

That 14-vs-0 split is the exact bug the commit message describes. With the
fixture on, the verdict no longer depends on who ran it.

**The published numbers reproduce from the committed record, and the gate holds
them.**

```
$ python scripts/check_release_gates.py --screening docs/validation/2026-12-26/screening_results.json
[PASS] screening.vina.mean_roc_auc    vina mean per-target ROC-AUC 0.5912 >= floor 0.5
[PASS] screening.vina.worst_roc_auc   … 0.4807 >= floor 0.4
[SKIP] screening.vina.mean_ef_1pct    No floor set for vina mean EF@1%. Nothing is being guarded here.
[PASS] screening.vina.scored_fraction (1414/1416) 0.998588 >= floor 0.9
[SKIP] screening.performance.seconds_per_compound  No ceiling set …
All gates passed.   EXIT=0
```

`results.json` → `0.5912 / 0.4807 / 1.58 / 0.65`, `release_floors.json`
`measured_2026_12_26` → the same four numbers, `docs/VALIDATION.md` table →
`0.591 / 1.58 / 0.65` with per-target `0.481 / 0.633 / 0.660`. Consistent
end to end.

**The gate fails when broken — twice over.** Floors raised above the measured
value:

```
EXIT=1
[FAIL] screening.vina.mean_roc_auc   vina mean per-target ROC-AUC 0.5912 < floor 0.7
[FAIL] screening.vina.worst_roc_auc  … 0.4807 < floor 0.6
2 gate(s) FAILED
```

And drift injected into the *results* rather than the floor — 0.004 Å on one
complex of the redocking repeat run:

```
before: 10GS 2.929   after: 2.933
EXIT=1
[FAIL] redocking.determinism.rmsd_drift: 1 of 19 complex/engine pairs differ at 3 decimals
  (allowed: 0; largest raw difference 0.004000 A). Drifted: 10GS/vina: 2.929 vs 2.933
```

Breaking the comparison operators themselves reddens the suite:
`passed = measured_value >= floor_value` → `True` gives `10 failed, 33 passed`;
`passed = len(drifted) <= max_drift` → `True` gives `3 failed, 40 passed`,
including `test_large_injected_drift_fails_and_names_every_complex`. Both floors
in the repo were restored; `git diff --quiet` confirmed clean after each.

Redocking gates likewise reproduce the published figures:

```
[PASS] redocking.vina.success_rate        78.9 % >= floor 70 %
[PASS] redocking.vina.median_rmsd         1.07 A <= ceiling 1.6 A
[PASS] redocking.vina.evaluated_fraction  (19/20) 0.95 >= floor 0.9
[PASS] redocking.performance.seconds_per_complex  31.915 s <= ceiling 165 s
[PASS] redocking.determinism.rmsd_drift   0 of 19 … (largest raw difference 0.000000 A)
```

**Is the negative result reported honestly, and are the floors derived rather
than chosen?** Yes, and it is the best writing in the repository.
`docs/VALIDATION.md:479` leads with *"on this set AutoDock Vina ranks actives
barely better than chance, and on one of the three targets worse than chance"*,
prints the random-BEDROC expectation (~0.075) beside the measured BEDROC so a
reader can see ca2 (0.035) and cdk2 (0.066) are *below* random early enrichment,
and refuses a pooled across-target AUC on stated grounds. `release_floors.json`
says of its own screening floors: *"two of them are deliberately low because the
measured result is poor: a floor has to sit below what we actually measured or it
fires on day one … that is a statement about where this product is today, not
about what is acceptable."* `min_mean_ef_1pct` is left `null` with a reason
(1.58 is the mean of 0.00, 0.00 and 4.75, and one compound moving one rank takes
it to zero) and the gate reports it as **SKIP**, never as pass. Every floor is a
margin below a measured number, with the measurement and the date recorded. No
threshold was filled with an invented figure.

### #104 — CI Node pin 20 → 24 — **NOT VERIFIED HERE**

Local Node is 24.18.0 and `npm ci` + `vitest` pass on it. The pin's purpose is
CI, and no Actions run was triggered from this audit. See §4.

---

## 2. Ranked defects, worst first

### D1 — the methods paragraph asserts CNN rescoring on every GNINA path

`src/docking_pro/export/methods_export.py:101-109`

The full input matrix, on a tier where GNINA is licensed:

```
$ DOCKING_PRO_TIER=enterprise python d1matrix.py
GNINA enabled: True
cnn_scoring='none'     claims_rescoring=True   …GNINA with CNN scoring mode 'none' (AI-augmented rescoring of Vina-generated poses).
cnn_scoring=None       claims_rescoring=True   …GNINA (AI-augmented rescoring of Vina-generated poses).
cnn_scoring absent     claims_rescoring=True   …GNINA (AI-augmented rescoring of Vina-generated poses).
cnn_scoring=''         claims_rescoring=True   …GNINA (AI-augmented rescoring of Vina-generated poses).
cnn_scoring='rescore'  claims_rescoring=True   …GNINA with CNN scoring mode 'rescore' (AI-augmented rescoring of Vina-generated poses).
cnn_scoring='all'      claims_rescoring=True   …GNINA with CNN scoring mode 'all' (AI-augmented rescoring of Vina-generated poses).
engine=vina            claims_rescoring=False  Molecular docking was performed with AutoDock Vina using the Arene Docking pipeline.
no engine key          claims_rescoring=False  Molecular docking was performed with the Arene Docking pipeline.
GNINA inputs asserting AI-augmented rescoring: 6 of 6
```

**The cause is the parenthetical, not the truthy test.** `"(AI-augmented
rescoring of Vina-generated poses)"` is written twice — once in the `if cnn_mode`
branch at `:105-106` and once in the bare return at `:109` — and neither
occurrence is conditional on anything. `None`, an absent key and `""` are falsy,
so they fall through to `:109` and assert it anyway. A repair that merely
excludes the string `"none"` from the truthy test would still leave **four of the
six** claiming rescoring that did not happen. Whoever writes the fix should aim
at the parenthetical.

With CNN scoring off there is no AI-augmented rescoring: the pose and the score
are Vina's, which `row_has_kcal_score` already knows (§#102 above).

**Exposure is the GPU edition only, and it is narrower than the other three
label defects.** `methods_export.py:100-101` rewrites `gnina` to `vina` when
`Feature.GNINA` is off, so on a tier without it the clause is correct —
confirmed by re-running the same matrix:

```
$ DOCKING_PRO_TIER=academic python d1matrix.py
GNINA enabled: False
cnn_scoring='none'  claims_rescoring=False  Molecular docking was performed with AutoDock Vina using the Arene Docking pipeline.
```

And `docs/VALIDATION.md:321-326` makes GNINA a GPU-edition feature outright: the
CPU image no longer ships the binary, the app hides GNINA and defaults to Vina
on CPU, and a CPU run asking for GNINA is rejected at validation. So this fires
on GPU-edition deployments, **not on every paid tier**.

**Why it is still the worst of the eight.** `docs/VALIDATION.md:299-319` is the
product's own published finding: *"Every GNINA run failed"*, *"GNINA is
non-functional in any CPU-only deployment"*, *"There is therefore no GNINA
accuracy number for this app."* The project has never shown GNINA working here
and says so in print — while this paragraph, built to be pasted into a paper,
states that it performed AI-augmented rescoring. A false positive claim in the
methods section is worse than a withheld number, and it contradicts the
document the project is proudest of.

**Limit of this evidence.** Verified at the function, on a GNINA-enabled tier,
not in a real GPU run: no CUDA image was built for this audit (§4.1), and the
CPU image ships no `gnina` binary, so no end-to-end GPU run stands behind this.
The clause is reached on the shipped path and the inputs are the ones a real run
supplies, but nobody has yet watched a GPU-edition run emit it.

Secondary, same function: Vinardo falls through to the generic
`"Molecular docking was performed with scoring engine 'vinardo'."`, and the
methods text describes neither Vinardo nor consensus nor pose validity nor
scaffolds (only ligand efficiency, at `methods_export.py:273`). Four features
shipped in this wave are invisible to the document that states the methods.

### D2 — the consensus columns never reach any surface a customer reads

`src/docking_pro/export/report_export.py:193-239` (`EXPORT_COLUMNS`)

```
$ grep -n "Consensus\|Rank_Disagreement" src/docking_pro/export/report_export.py
(no match)
$ grep -rn "Consensus_Rank\|Rank_Disagreement" src/docking_pro/api/ web/src/components web/src/pages/ResultsPage.tsx
(no match)
```

Reproduction: run with `consensus_scoring: true` on Pro. The pipeline docks both
engines and writes `Consensus_Rank`, `Consensus_Engines`, `Rank_Disagreement`,
`Consensus_Score`, `Consensus_Method`, `Rank_vina`, `Rank_vinardo` into
`results/docked_poses/<target>/<target>_screening_results.csv` — verified, values
correct. Then:

```
CONSENSUS COLUMNS IN EXPORT: []
```

They are absent from the customer CSV, the Excel workbook, the PDF, the
`/results/export` API payload and the React results table, because
`EXPORT_COLUMNS` does not name them and nothing splices them in.

What makes this a defect rather than a design choice is that four places tell the
user the columns are there:

- `docs/TIER_COMPARISON.md:25` — "reports `Consensus_Rank`, `Consensus_Engines` and `Rank_Disagreement`"
- `src/docking_pro/export/limitations.py:45` — "`Rank_Disagreement` … is the uncertainty signal"
- `docs/VALIDATION.md` — "it is why the column is reported next to the rank rather than in a sidecar"
- `web/src/pages/RunPage.tsx:927` — a caption explaining `Rank_Disagreement` on the run-setup form, beside a column that never arrives

`docs/VALIDATION.md` names `Rank_Disagreement` as the single honest thing
consensus bought this product. A user who reads that, enables consensus, and
opens the CSV will not find it.

The contrast is instructive: Q4's registry splices `*derived_column_names()` into
`EXPORT_COLUMNS` at line 203, so one registry entry reaches six surfaces
automatically. Q1's columns bypass the registry and reach none.

### D3 — four scaffold-diversity columns are defined in the PDF but never valued

`src/docking_pro/export/pdf_export.py:100-111` (`_DERIVED_TABLE_COLUMNS`)

Generated PDF from a real run (5 pages, 16 901 characters of text):

```
Heavy_Atom_Count              CAPTION-OK      Murcko_Scaffold         CAPTION-OK
Score_Derived_LE_kcal_per_HA  CAPTION-OK      Scaffold_Cluster_ID     CAPTION-OK
… all twelve captions present …

$ grep -c "c1ccccc1" report.txt        # any actual Murcko scaffold value
0
```

Section list: `Top docking results`, `Pose physical validity`, `Size-normalised
ranking (score-derived)`, `ADMET heuristics`, `Derived column definitions`,
`Limitations`. There is no diversity or scaffold table. The PDF explains at
length what `Scaffold_Cluster_ID` means — "Cluster 1 is the largest, and IDs are
assigned by size then canonical SMILES" — and never shows one.

`_DERIVED_TABLE_COLUMNS` is hand-maintained and holds only Q4's five columns plus
the score. `Murcko_Scaffold`, `Scaffold_Cluster_ID`, `Cluster_Size` and
`Tanimoto_To_Reference` have values in the CSV (8/8), the Excel sheet (8/8) and
the API payload, and none in the PDF.

**This is not merge damage.** `git log 69c4600..597e40a -- src/docking_pro/export/pdf_export.py`
returns only `5622836` (Q5's pose section); `git log -L 100,112:…pdf_export.py`
returns only `1211720` (Q4 creating the table). **#101 never touched
`pdf_export.py` at all** — the columns were never rendered, rather than dropped
by a conflict resolution. NOT DONE, not BROKEN.

### D4 — `Heuristic_Binder_Band` is withheld with a false explanation

`src/docking_pro/export/report_export.py:410-413`

```python
def _binder_band(score, scoring_engine=None):
    engine = str(scoring_engine or "vina").lower().strip()
    if engine not in {"", "vina"}:
        return "n/a — heuristic Vina band only"
```

On the same row where #102's gate correctly computes efficiency:

```
row_has_kcal_score      : True
Efficiency_Basis        : Vina score (kcal/mol) from a GNINA run with CNN scoring off — …
Score_Derived_LE        : 0.646
Heuristic_Binder_Band   : 'n/a — heuristic Vina band only'
```

The score this band is withheld from **is** a Vina kcal/mol score. It reproduces
on any `gnina` row whose `CNN_Affinity_kcal_mol` is absent. Two reachable
configurations, stated precisely rather than broadly:

- a `cnn_scoring: "none"` run, where GNINA reports the Vina affinity and no CNN
  affinity at all — the case measured above;
- GNINA results read on a tier without `Feature.GNINA`, where
  `report_export.py:497-502` drops every `*cnn*` column and
  `tier_manager.py:302-305` strips them from the stored screening CSVs, while
  **nothing rewrites the stored `scoring_engine` label** (`report_export.py:567`
  reads it straight through).

Both need a GNINA run to exist, so both are GPU-edition situations: on the CPU
edition a run that asks for GNINA is rejected at validation
(`docs/VALIDATION.md:324`) and the label never reaches the export. I have **not**
claimed this fires on a plain CPU Academic run — it does not.

The function is handed `(score, engine)` and nothing else, so it cannot see what
the row contains; #102 introduced `row_has_kcal_score(record)` for exactly this
and `_binder_band` was not migrated to it.

Withholding is fail-safe — no wrong band is ever printed. The defect is the
explanation printed beside the blank, which is #102's "withheld number PLUS a
false explanation" verbatim.

The Vinardo half of this is **correct and deliberate**: the −8/−6 thresholds were
derived for Vina and `docs/SCIENTIFIC_LIMITATIONS.md:25` says so.

Documentation mismatch, same line: both `SCIENTIFIC_LIMITATIONS.md:25` and
`limitations.py:41` say the band is suppressed "**for Vinardo rows**". The code
suppresses it for *anything* not `vina`/`""` — GNINA rows included. The
documented scope is narrower than the behaviour.

### D5 — a false score label in the Streamlit results table and filter

`src/docking_pro/export/report_export.py:329-339`

```
$ python -c "…docking_score_column_label(pd.DataFrame([{'Scoring_Engine':'gnina'}]))"
'Docking score — GNINA CNN affinity (kcal/mol)'
```

Keyed purely on the set of engine labels in the frame. In the same two
configurations as D4, the column holds a genuine **Vina** kcal/mol score and the
header calls it CNN affinity. The string is also self-contradictory: CNN affinity is a
predicted pK, not kcal/mol — `shared/score_direction.py:6` and
`limitations.py:38` both say so.

Scope is narrower than D1/D4: used only by
`src/docking_pro/ui/components/results_table.py:104` and
`results_filters.py:10`, i.e. the Streamlit UI, not the CSV or PDF.

### D6 — `Dockerfile.gpu` has no PoseBusters build guard

`Dockerfile:107-112` carries a deliberate, documented guard with no `|| true`:

```
# Prove PoseBusters works, not merely that pip said it installed. No "|| true":
# a pose-validity checker that silently degrades to "nothing was checked" is
# the GNINA failure again (docs/VALIDATION.md) …
COPY docker/verify_posebusters.py /tmp/verify_posebusters.py
RUN python /tmp/verify_posebusters.py && rm /tmp/verify_posebusters.py
```

```
$ grep -n "posebusters\|verify_" Dockerfile.gpu
(no match)
```

`Dockerfile.gpu:68` does install `-r requirements-docker.txt`, which pins
`posebusters==0.6.5` at line 23, so the package should be present. But the GPU
edition — the one sold *with* GNINA — has no build-time proof. A pip resolution
that drops or breaks PoseBusters would ship an image whose pose checker silently
degrades to `checker="builtin"`, which is the failure mode the CPU guard exists
to prevent.

I could not build the CUDA image here, so "posebusters is present in the GPU
edition" is **inferred from the Dockerfile and requirements file, not observed**.

### D7 — an Academic run silently drops H-bond enforcement it was asked for

Pre-existing, outside this wave, but squarely in this project's core claim.

`src/docking_pro/pipeline/orchestrator.py:694-698`,
`src/docking_pro/pipeline/run_defaults.py:108-110`

Reproduction: a real Academic run with
`post_dock_enforce_hbond: true, required_hbond_residues: "ASP25,ASP29"`:

```
EXIT=0
manifest warnings: []
PLIP/H-bond downgrade recorded in the manifest: False
run caveat lines:
downgrade visible in the export caveats: False
```

The run reports success. The pharmacophore filter the user asked for never ran.
`manifest.json`'s `warnings` list is empty, the export's Run Caveats are empty,
and **nothing in the delivered artefact says so** — the only record is a
`logger.warning` on stderr, which is gone the moment the process exits.

`effective_enable_plip` returning `False` is a reasonable tier policy. Returning
it without a line on the artefact is not, in a product whose credibility rests on
publishing what it did not do.

### D8 — the limitations "lockstep" is maintained by hand, not mechanically

`src/docking_pro/export/limitations.py:4-5` says "Keep this list in sync with
that document". `docs/SCIENTIFIC_LIMITATIONS.md` says the same. The only
mechanical link is `tests/test_derived_columns.py:708`
(`test_limitations_bullets_cover_the_size_bias`), whose name promises agreement
and whose body asserts six substrings, three per file, independently:

```python
assert "scale with heavy-atom count" in blob
assert "Score_Derived_LE_kcal_per_HA" in blob
assert "Efficiency_Basis" in blob
doc = " ".join((REPO_ROOT / "docs" / "SCIENTIFIC_LIMITATIONS.md").read_text(…).split())
assert "heavy-atom count" in doc
assert "Score_Derived_LE_kcal_per_HA" in doc
assert "not assay-derived ligand efficiencies" in doc
```

Measured coverage: of the 21 bullets, **21** have no verbatim counterpart in the
document (it is prose with markdown emphasis, so verbatim matching was never the
contract — stated here so nobody reads it as a sync failure). Checking instead
that every new column is *named* in the document, 17 of 18 terms were present;
only `Pose_Validity_Failures` was absent. Fixed below.

`tests/test_pose_validity_docs.py` is the better pattern — it exists precisely
because `LIMITATIONS_BULLETS` is append-at-the-end — but it covers Q5 only.

Low severity today: I read all 21 bullets against the behaviour I measured and
found no false claim. The finding is the absent mechanism, not a present lie.

---

## 3. The sweeps the brief asked for by name

### Can a long-running entry point burn hours before finding it lacks a feature or a data pack?

Every driver of real work, named, including the harmless ones.

| Entry point | Gate | When it fires | Cost of a wrong tier |
|---|---|---|---|
| `scripts/run_screening_benchmark.py` → `run_screening_benchmark` | `require_benchmark_pack()` at `screening_power.py:868` | before any docking — **measured at 2 s** | 2 s |
| `summarize_target` reached directly (e.g. the publisher) | `Feature.BENCHMARK_PACK` at `benchmark/pipeline.py:40` | at the call | none — refuses, never degrades. Pinned by `test_summarize_target_itself_refuses_on_an_academic_tier` |
| `run_pipeline()` as a library call, consensus or Vinardo requested | `tier_manager.require_pro` at `orchestrator.py:872-876` | **measured at 4 s**; `results/ligands` empty, nothing docked | 4 s |
| `run_pipeline()`, any other engine off-tier | `PermissionError` at `orchestrator.py:882` | same place | seconds |
| `python -m docking_pro.pipeline.orchestrator` (CLI) | `validate_pipeline_config_file` at `orchestrator.py:1743` | before the run (OPEN-P4-012) | seconds |
| `POST /jobs` | `_validate_job_payload` at `server.py:1510`, `run_validation` **default True** (`server.py:213`) | at submission | seconds |
| `POST /jobs` with `{"validate": false}` | falls through to the orchestrator gates above | start of the run | seconds |
| `batch/queue_runner.py:337` | `validate_pipeline_config` per job | before each job | seconds |
| Streamlit Run form | `validate_pipeline_config` at `ui/app.py:1400` | before the run | seconds |
| `scripts/run_validation_benchmark.py` → `benchmark_redocking` | **none needed** — RMSD, not enrichment; no `is_feature_enabled` anywhere in `validation/benchmark_redocking.py` | n/a | n/a |
| `scripts/build_screening_set.py` | none; it *builds* the pack | n/a | n/a |
| `scripts/check_release_gates.py` | none; reads JSON | n/a | n/a |
| `scripts/campaign_coumarin_ca_fxi.py` | inherits the `run_pipeline` gates | start of each run | seconds |
| PLIP on an unlicensed tier | `effective_enable_plip` at `run_defaults.py:108`, resolved at `orchestrator.py:682` | before docking — **downgrades silently** | no compute lost, but see **D7** |

**No entry point can burn hours before discovering a missing licensed feature.**
`require_benchmark_pack` closes the one case that could, and the orchestrator's
own `require_pro` covers the library path that `validate_pipeline_config` does
not (that function runs inside `run_pipeline` only when `dry_run` is True —
`orchestrator.py:756` — which looked like a hole until the 4 s measurement showed
`require_pro` catching it first).

Residual, named but not a defect: `POST /jobs` lets a caller opt out of the
preflight with `validate: false`. The default is True and the orchestrator gates
still fire, so the opt-out costs seconds, not hours.

### Label-vs-contents: every place behaviour, a caption, a blank or a gate keys off a name

| Site | Keys off | Verdict |
|---|---|---|
| `methods_export.py:101-109` | engine label; the rescoring parenthetical is then unconditional on **both** GNINA returns | **D1 — live, false claim on 6 of 6 GNINA inputs.** Correctly tier-rewritten to Vina at `:100-101` when `Feature.GNINA` is off, so GPU-edition only |
| `report_export.py:410` `_binder_band` | engine label only | **D4 — live, false explanation** |
| `report_export.py:329` `docking_score_column_label` | set of engine labels in the frame | **D5 — live, false label (Streamlit only)** |
| `derived_columns.py:254` `row_has_kcal_score` | the row's score and CNN affinity | correct — this is the fixed reference |
| `derived_columns.py:236` `ranks_on_cnn_affinity` | row contents (`score == cnn`) | correct |
| `report_export.py:319` `_row_primary_score` | label **then** checks the CNN value is present | correct |
| `score_direction.py:55` `primary_score_column` | label **and** `_has_values(df, CNN_SCORE_COLUMN)` | correct |
| `run_manager.py:290` `manifest_score_column` | the recorded `ligand_score_column` first, labels only as fallback, and tests `cnn_mode != "none"` | correct |
| `report_export.py:497` drop every `*cnn*` column when `Feature.GNINA` is off | tier label | correct in itself — consistent with `_row_primary_score`, so the exported score really is Vina's. It is what makes D4 and D5 reachable, because the `scoring_engine` label is *not* stripped with the columns |
| `medchem_pack.py:256` `_engine_label` | config engine label | harmless today — a display name for a run-level fact. Would become D1's twin if the pack ever printed "CNN affinity" |
| `ui/app.py:3427/3434/3482` | the engine the user just picked in the form | not an instance — pre-run help text about a choice, not a claim about a row |
| `derived_columns.py:288/300` `_efficiency_basis` | label, but only *after* `row_has_kcal_score` has decided | correct |

### The 1GPK / CCD-enantiomer class

Closed, and closed in the right direction. `chemistry/reference_ligands.py`
resolves a target's reference ligand from `reference_ligand_smiles` or from a
two-entry `RESNAME_SMILES` map, and its docstring states that nothing infers a
SMILES from coordinates. Confirmed empirically: `Tanimoto_To_Reference` was blank
on all 8 rows of a real 1HSG/MK1 run because MK1 is not in that map — blank, not
a similarity against a guessed structure. The redocking benchmark still discovers
its ligand from the deposited structure at run time. **Nothing new in this wave
sources a SMILES from the chemical-component dictionary.**

### Part 1 — the merge-damage check

Six surfaces per column, on a real 8-ligand run against 1HSG:

| column | registry | `EXPORT_COLUMNS` | CSV | Excel | API payload | React | PDF value |
|---|---|---|---|---|---|---|---|
| `Heavy_Atom_Count` | ✓ | ✓ | 8/8 | 8/8 | ✓ | ✓ | ✓ |
| `Score_Derived_LE_kcal_per_HA` | ✓ | ✓ | 8/8 | 8/8 | ✓ | ✓ | ✓ |
| `Score_Derived_LipE` | ✓ | ✓ | 8/8 | 8/8 | ✓ | ✓ | ✓ |
| `Score_Derived_BEI` | ✓ | ✓ | 8/8 | 8/8 | ✓ | ✓ | ✓ |
| `Efficiency_Basis` | ✓ | ✓ | 8/8 | 8/8 | ✓ | ✓ | ✓ |
| `Pose_Valid` | ✓ | ✓ | 8/8 | 8/8 | ✓ | ✓ | ✓ (own section) |
| `Pose_Validity_Failures` | ✓ | ✓ | 8/8 | 8/8 | ✓ | ✓ | ✓ (own section) |
| `Pose_Strain_kcal_mol` | ✓ | ✓ | 8/8 | 8/8 | ✓ | ✓ | ✓ (own section) |
| `Murcko_Scaffold` | ✓ | ✓ | 8/8 | 8/8 | ✓ | ✓ | **caption only — D3** |
| `Scaffold_Cluster_ID` | ✓ | ✓ | 8/8 | 8/8 | ✓ | ✓ | **caption only — D3** |
| `Cluster_Size` | ✓ | ✓ | 8/8 | 8/8 | ✓ | ✓ | **caption only — D3** |
| `Tanimoto_To_Reference` | ✓ | ✓ | 0/8 ✓ | 0/8 ✓ | ✓ | ✓ | **caption only — D3** |

(`Tanimoto_To_Reference` 0/8 is correct — no reference ligand for MK1, see above.)

**No column was dropped, duplicated or renamed by a conflict resolution.** The
reason the failure the brief feared did not happen is structural rather than
lucky: `EXPORT_COLUMNS` splices `*derived_column_names()` at
`report_export.py:203`, the Excel "Derived Columns" sheet is generated from
`DERIVED_COLUMNS`, the API payload is `build_export_dataframe`, and the PDF's
`_render_derived_definitions_section` prints every registry caption. The one
hand-maintained list is the PDF's `_DERIVED_TABLE_COLUMNS` — which is exactly
where the gap is.

The React mirror is a second source of truth (`web/src/derivedColumns.ts`), kept
honest by `test_typescript_mirror_matches_the_registry`. Broken in place:

```
$ sed -i 's/shortLabel: "HA",/shortLabel: "HAX",/' web/src/derivedColumns.ts && pytest …
E             - HA
E             + HAX
FAILED tests/test_derived_columns.py::test_typescript_mirror_matches_the_registry
1 failed in 2.35s
$ (reverted) → 1 passed in 2.34s
```

Both `Feature` enum members from parallel branches survived
(`tier_manager.py:45` `CONSENSUS_SCORING`, `:49` `COMPOUND_REGISTRY`, plus `:54`
`DIVERSITY_EXPORT`) and both gates fire — consensus measured at 4 s on Academic,
registry exercised on Pro throughout §#98.

### Part 4 — performance, duplication, dead code

**Performance.** Pre-wave baseline `847f544` (Merge PR #96, the commit before
#99) in its own worktree and its own container, same mount, same 8 ligands,
same `exhaustiveness 8, seed 42`, run serially, nothing else on the box:

```
PRE-WAVE  (847f544)  EXIT=0 ELAPSED_MS=30372
POST-WAVE (597e40a)  EXIT=0 ELAPSED_MS=29384
```

No slowdown in the docking path; the 1 s difference is noise and the wrong sign
for a regression. The new per-ligand work happens at **export** time, measured
with 5 repetitions each:

| | pre-wave | post-wave | delta |
|---|---|---|---|
| `build_export_dataframe` | 71.6 ms | 75.7 ms | +4 ms |
| `export_csv_bytes` | 84.2 ms | 103.0 ms | +19 ms (4 164 → 18 997 bytes, mostly the comment header) |
| `export_pdf_bytes` | 332.0 ms | 404.6 ms | +73 ms |

Scaling, the thing that actually matters for a 500-compound screen:

```
n=  50  per-row derived     37.7 ms ( 0.75 ms/row)   clustering     17.2 ms
n= 200  per-row derived     25.8 ms ( 0.13 ms/row)   clustering     14.3 ms
n= 500  per-row derived     13.5 ms ( 0.03 ms/row)   clustering     17.1 ms
```

~31 ms of post-processing for 500 compounds, against roughly 3.5 s per ligand of
docking. **The five new per-ligand computations are not a material cost.**
`diversity.py:86` caps clustering at `MAX_CLUSTER_COMPOUNDS = 5000` with the
O(n²) reason stated and a caption that says so.

**Duplication.** None of the named helpers was forked.
`pose_validity.py:410` imports `analysis._pdbqt_model_to_pdb`;
`benchmark/pipeline.py:26` imports `chemistry.vs_metrics`;
`shared/vs_metrics.py:9` is a thin adapter over the same module, not a second
copy of the maths. `diversity.py:103` builds its own Morgan generator at the
documented radius/bits; `sa_score/ertl_sascorer.py:28` builds a different one for
a different purpose — not a fork.
(`results_export_routes.py:359` `_pdbqt_model_to_pdb_text` partly duplicates
`analysis.py:267`, but it predates this wave.)

**Dead code and leftovers.** `git diff 847f544..597e40a` over `src/`, `web/src`,
`scripts/` and `tests/` adds **no** TODO/FIXME/XXX/HACK, no debug prints (the one
added `print(json.dumps(...))` is a CLI emitting its report), and no files
outside the expected trees. `git ls-files | grep -c "__pycache__\|\.pyc$"` → `0`.

---

## 4. What I could not verify, and why

1. **The GPU edition.** No NVIDIA hardware here, so `Dockerfile.gpu` was never
   built. "PoseBusters is present in the GPU image" is inferred from
   `Dockerfile.gpu:68` installing `requirements-docker.txt`, which pins it at
   line 23 — not observed. D6 stands on the absent guard, which is a textual
   fact, not on the package being missing.
2. **Nothing was re-measured from a fresh benchmark run.** The screening set is
   23.9 h and the redocking set 20 complexes. I verified that
   `docs/VALIDATION.md`, `docs/validation/2026-12-26/screening_results.json`,
   `docs/validation/latest.json` and `release_floors.json` agree to the digit and
   that the gate reproduces every published figure from the committed record, and
   that the gate fails on a raised floor and on injected drift. That is internal
   consistency plus a working tripwire. It is **not** independent reproduction of
   the measurement.
3. **CI.** No GitHub Actions run was triggered from this audit and no log read.
   #104's Node pin is unverified in the environment it exists for. Every number
   in this document is local, on one 16-core Windows host via Docker.
4. **Every GNINA claim was constructed, not run.** The CPU image ships no `gnina`
   binary (`which gnina` → nothing), which is correct per
   `docs/decisions/GNINA_CPU_AND_ADFR.md`. So #102's subject — a GNINA run with
   CNN scoring off — and defects D1, D4 and D5 were all demonstrated by building
   the rows and calling the functions, never by a real GNINA run. The functions
   are the ones the product calls and the inputs are the ones a real run
   produces, but a GNINA end-to-end run would be stronger evidence and is
   impossible on CPU.
5. **Ensemble was verified at the aggregation function, not through a real
   multi-frame docking run.** `collapse_ensemble_screening_results` was driven
   with a three-frame frame; a real run needs a multi-frame receptor set I did
   not build.
6. **The React results table was not driven in a browser.** 129 vitest tests pass
   and the column bindings were read from source; no runtime rendering was
   observed.
7. **The 7:19 suite time** could not be reconciled against the 13:41 the handover
   records. The environment controls all say the mount is correct; I cannot
   explain the remainder and have not tried to argue it away.
8. **Whether D3 was intended.** I established that #101 never touched
   `pdf_export.py`, which settles that it is not merge damage. Whether the owner
   wants scaffold values in the PDF is a product decision, not a verification
   result.
9. **The sibling notes named in my brief were not at the path I was given.**
   `side-session-notes/local_daca0331-…/` is empty; the files
   (`NOTE-baseline-main-69c4600-is-clean.md`, `FINDING-ca2-1G52-…`,
   `q5-pose-validity-full-suite-baseline.md` and the Q1/Q3–Q6 findings) are in
   `side-session-notes/local_399a704b-6551-432c-9362-72a0cdcb342f/`. Nothing in
   this audit was inherited from them in any case — every verdict above has its
   own command and output.

---

## 5. Fixed here vs. needs its own PR

**Fixed in this PR** (documentation only, no behaviour, no schema):

- `docs/SCIENTIFIC_LIMITATIONS.md` — document `Pose_Validity_Failures`, the one
  wave column the document never named, including the `not checked: <name>`
  convention. Closes the measurable half of D8.
- `docs/TIER_COMPARISON.md` — the Pro prose paragraph listed "GNINA CNN
  rescoring" without the GPU-edition caveat that lines 17, 23, 84 and 104 all
  carry, and omitted Vinardo and consensus entirely. Both corrected.

`pytest tests/test_derived_columns.py tests/test_pose_validity_docs.py
tests/test_pose_validity.py` → `99 passed`; the tier-doc tests → `31 passed,
2 skipped`.

**Needs its own PR** — all of D1–D7 touch behaviour, a published document's
claims, or another workstream's feature, and the brief is explicit that I must
not quietly redesign those:

| | what | why not here |
|---|---|---|
| D1 | make the rescoring parenthetical conditional on CNN scoring having actually run — at **both** returns, `:106` and `:109`, since excluding `"none"` from the truthy test alone fixes only 2 of the 6 failing inputs; and describe Vinardo, consensus, pose validity and scaffolds | changes published methods text |
| D2 | splice the consensus columns into `EXPORT_COLUMNS` (or retract the four claims that they are there) | changes the export schema on six surfaces |
| D3 | add the four Q6 columns to the PDF, or a diversity section | changes a shipped report's layout |
| D4 | migrate `_binder_band` to `row_has_kcal_score(record)`; widen the documented suppression scope | a band appears where one did not — a behaviour change |
| D5 | derive the label from frame contents | changes a user-visible header |
| D6 | add the `verify_posebusters.py` guard to `Dockerfile.gpu` | one line, but unverifiable without a CUDA build; I will not ship a change I cannot test |
| D7 | record the PLIP / H-bond downgrade on the manifest and in Run Caveats | pre-existing, touches the orchestrator |

Suggested order: **D1, D2, D4, D5** together (one PR, one root cause — gate on
contents, never on a label — with D2's four documentation claims resolved either
way), then **D3**, then **D6**, then **D7**.

## 6. On the `is_production_deploy()` conftest guard

Not mine to implement, and I am not proposing it. One observation that may be
useful: the predicate as described is the right one. `is_production_deploy()`
lives in `licensing/license_manager.py`, not `tier_manager`, and in this
correctly-mounted container it returns `False` while `get_tier_manager().tier` is
`ProductTier.ACADEMIC`. Those are two independent facts, and a guard asserting
only the tier would have passed every mis-mounted run in this wave's history —
the mis-mount sets the *build marker*, not the tier. Asserting
`is_production_deploy() is False` is the assertion that discriminates, and the
rejected root-based version would indeed have reported health during arm A.

