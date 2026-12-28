# What raises pose-prediction accuracy, and in what order it is safe to find out

Date: 2026-12-28. Set and split: `casf2013_pose_v1`. Harness:
`src/docking_pro/validation/pose_levers.py`, driven by
`scripts/run_pose_levers.py`.

**Nothing here changes a shipped default, and no number here belongs in
[VALIDATION.md](../VALIDATION.md).** Every figure below was measured on a
*tuning* subset chosen for exactly that purpose. Adopting a lever is a
separate change, verified separately.

## The problem with tuning against the 19

The published docking-power figure is 78.9 % (15/19), median RMSD 1.07 Å,
measured 2026-12-06 — see
[Results — docking power](../VALIDATION.md#results--docking-power-2026-12-06).
It is a real measurement and this page does not dispute it. It is also too
small to tune against:

* On 15/19 the 95 % Wilson interval is **56–92 %**. Any lever worth a single
  complex moves the headline 5.3 points and is invisible inside that interval.
* Tuning a setting until those 19 improve, and then reporting those same 19,
  measures how well the settings were fitted to the test set. A professor who
  asks "how many complexes, and were they the ones you tuned on?" gets an
  answer that ends the conversation.
* The 19 are not even 19 independent systems. Grouped by shared UniProt
  accession they are **13**: 1E66/1GPK/1H23 are one acetylcholinesterase,
  10GS/2GSS one glutathione S-transferase, 1HFS/1SLN one stromelysin-1,
  1BCU/1OYT one thrombin, 1NVQ/2BRB one Chk1. A set of near-duplicates
  flatters whatever is tuned on it, because one good pose generalises to its
  own duplicates for free.

So the set came first, the split came second, and only then the levers.

## 1. The expanded set

`src/docking_pro/validation/benchmark_sets/casf2013_pose_v1.json` —
**94 complexes across 71 protein systems**, rebuildable from primary sources
with `python scripts/build_pose_benchmark_set.py`.

### Where it comes from, and the licence of each part

| Part | Source | Licence |
|---|---|---|
| The PDB id list | The 195-entry PDBbind v2013 core set (the CASF-2013 docking-power set), read at build time from the public `gmmsb-lncc/dockthor_coreset` directory listing — the same mirror `casf2013_core_subset20.json` already cites | A list of four-character identifiers read from a public listing. No curated third-party file is redistributed. |
| Structures | Fetched from RCSB PDB at run time; **no coordinates are vendored** | **CC0 1.0 Universal** (public domain dedication). The wwPDB released all PDB data under CC0 in 2023 — <https://www.wwpdb.org/about/usage-policies>. Recorded in [`THIRD_PARTY_NOTICES.txt`](../../THIRD_PARTY_NOTICES.txt) Part 7. |
| Entry metadata (resolution, method, UniProt accessions) | RCSB data API (GraphQL) at build time | CC0 1.0, as above |
| Chemical components | wwPDB Chemical Component Dictionary, via the app's existing chemistry resolution | CC0 1.0, as above |

This is the same licence position as the shipped screening set
`pdb_ccd_screen_v1`, and for the same reason: identifiers and public-domain
coordinates, taken from the PDB directly.

**What it is not.** It is not CASF-2016 — that set's composition is behind the
registered PDBbind download and has still never been run here. It is not
DUD-E or LIT-PCBA. It is not a cross-docking set: like the published figure,
every complex is self-docking, which is the easier task.

### Selection criteria, stated because an unstated one is how a benchmark flatters itself

Applied in `scripts/build_pose_benchmark_set.py`, with every exclusion and its
reason written into the set file so the selection can be audited rather than
trusted.

| Criterion | Value | Excluded |
|---|---|---|
| Experimental method | X-ray diffraction only | 0 (all 195 are X-ray) |
| Resolution | ≤ 2.50 Å | 0 — PDBbind already applies this bound to the core set. The cut is stated anyway so it binds on any future source instead of being silently inherited. |
| Ligand size, lower | ≥ 12 heavy atoms — the harness's own `MIN_LIGAND_HEAVY_ATOMS`, not a second rule | **12.** Below it the largest HETATM residue is a buffer component. 1A30 is one of these, which is why the published figure is 19/20 and not 20/20. |
| Ligand size, upper | **none** | **0.** An upper bound would remove the largest, floppiest ligands — the ones most likely to fail. The heavy-atom count is recorded per complex instead so a reader can subset after the fact. The largest ligand in the set has 67 heavy atoms (3AG9) and is expected to be hard. |
| Covalent ligands | excluded | **5.** A `LINK` record joins the ligand to a polymer residue. Vina cannot form that bond, so the RMSD would measure the absence of a restraint, not the search. |
| Multi-residue ligands | excluded | **7.** The deposited ligand spans more than one residue (a `LINK` to another ligand residue — a disaccharide, a capped peptide). The harness docks one residue, so the reference pose would be a fragment of the real ligand. |
| Metal-coordinated ligands | **kept and flagged** | **0.** A metal ion within 3.0 Å of a ligand heavy atom. Excluding these would drop every metalloenzyme and make the headline better than the product is. 17 of the 94 are flagged. |

A `LINK` record in the PDB marks metal coordination as well as covalent
bonding, so the partner residue's name decides which it is. Treating every
`LINK` as covalent would have excluded 44 entries instead of 5 — every
metalloenzyme in the set, thermolysin and stromelysin among them, both of
which are in the published 19.

### One complex per protein system

Protein systems are **connected components over shared UniProt accessions**,
not identical accession sets. Grouping on the set of accessions is not enough:
1OYT (thrombin plus a hirudin peptide) and 1BCU (thrombin alone) carry
different accession sets and would land in different systems. Three such
splits existed in this set before the fix — thrombin, cAMP-dependent protein
kinase, and PPAR-γ.

## 2. The split, frozen before any result was looked at

`src/docking_pro/validation/benchmark_sets/casf2013_pose_v1_split.json`.

| | Complexes | Protein systems | Metal-coordinated | Median ligand heavy atoms | Median resolution |
|---|---|---|---|---|---|
| **Tuning** | 36 | 13 | 9 (25.0 %) | 25 | 1.90 Å |
| **Held out** | 58 | 58 | 8 (13.8 %) | 21 | 1.85 Å |

The rule, in one sentence: **every protein system that contains one of the
published 19 goes wholly to tuning, and each remaining system contributes
exactly one complex to held-out.** No protein system is in both halves, so
nothing tuned on one side can leak into the other through a near-duplicate
receptor. The published 19 are all on the tuning side because they have
already influenced the code; so has every near-duplicate of them, which is why
their 13 systems go across whole rather than one complex each.

That also means the tuning subset costs the benchmark nothing: its 17 extra
complexes come from systems the published 19 had already spent.

**A known asymmetry, reported rather than fixed.** Tuning is 25.0 %
metal-coordinated against held-out's 13.8 %, so tuning is the harder half and
a future held-out figure may read a little high for reasons that have nothing
to do with any lever. Redrawing the split after seeing that would be worse
than saying it.

**Held-out is UNMEASURED and stays that way.** Running it is the benchmark
itself: it is a single run, it is the owner's machine time to spend, and a
held-out set measured twice is a tuning set. `assert_tuning_only()` raises on
a held-out id rather than warning, and `tests/test_pose_levers.py` asserts the
halves' disjointness, the system disjointness and the placement of all 19
published complexes against the committed files.

## 3. How a lever is measured

Each **generation arm** is one docking pass over all 36 tuning complexes
through `validate_target_redocking()` — the production path, the same one the
Setup tab's "Validate this target" button and the published benchmark use.
Nothing about prep, box derivation, docking or RMSD is re-implemented here.

Each arm keeps **every pose**, not just the top one, and records for each:

* its Vina affinity, from the `REMARK VINA RESULT` line;
* its symmetry-aware RMSD to the crystal pose, from the shipped
  `calculate_docking_rmsd` — the same function behind the published figure, so
  these numbers are comparable to it by construction and not by assertion.

**Pose-selection levers then cost no docking at all.** Consensus rescoring and
pose-validity filtering do not generate poses, they re-select among poses a
run has already produced, so the whole family is scored against one arm's
stored ensemble:

| Policy | What it does |
|---|---|
| `vina_top` | The shipped behaviour: Vina's own best pose. |
| `vinardo_top` | Best Vinardo rescore. Coordinates unchanged; only the energy function differs. Not minimised. |
| `consensus` | Mean of the Vina and Vinardo **ranks** within one complex. Ranks, never an average of two incompatible energy scales — the principle `pipeline/consensus.py` already applies to ligands. |
| `valid_vina_top` | First pose in Vina order whose pose-validity verdict is not `False`. A pose that was *not checked* is not treated as invalid. |
| `valid_consensus` | Consensus restricted to poses that pass validity. |
| `oracle` | The lowest-RMSD pose in the ensemble. **Not a usable policy** — it reads the answer. It is the ceiling the others work towards, and the gap to it is what says whether selection or search is the binding constraint. |

### Protocol

| | |
|---|---|
| Task | Self-docking of the co-crystal ligand into its own receptor |
| Ligand input | Regenerated in 3D from SMILES (ETKDGv3 + MMFF94s) — **not** the crystal coordinates |
| Success | Top-selected pose RMSD **< 2.0 Å**, symmetry-corrected — the CASF criterion, the same constant the published figure uses |
| Denominator | Complexes that produced an RMSD. Errors and missing ligands are counted and named, never dropped. |
| Baseline settings | Exactly the published protocol: 6.0 Å padding, exhaustiveness 16, 9 modes, 20 conformers, seed 42, `n_cpu` at the app default, ions removed |
| Interval | 95 % Wilson, reported with every success rate |

Deltas against the baseline are quoted **in complexes**, not in percentage
points: on 36 complexes one complex is 2.8 points, and a reader shown
"+2.8 %" will believe something a reader shown "+1 complex" will not.

### Running it

The machine is shared, so each arm runs under
`C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock`, taken with `mkdir`
and released in a shell trap, in a private container with this tree mounted
at `/app`.

```bash
python scripts/run_pose_levers.py dock     --arm baseline
python scripts/run_pose_levers.py rescore  --arm baseline --engines vinardo
python scripts/run_pose_levers.py validity --arm baseline
python scripts/run_pose_levers.py report   --out docs/validation/<date>/levers.json
```

<!-- RESULTS:BEGIN -->
<!-- RESULTS:END -->
