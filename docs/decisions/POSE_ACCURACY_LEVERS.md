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

* On 15/19 the 95 % interval is **54.4–93.9 %** (Clopper-Pearson; 56.7–91.5 %
  by Wilson). Any lever worth a single complex moves the headline 5.3 points
  and is invisible inside either of them.
* Tuning a setting until those 19 improve, and then reporting those same 19,
  measures how well the settings were fitted to the test set. A professor who
  asks "how many complexes, and were they the ones you tuned on?" gets an
  answer that ends the conversation.
* The 19 are not even 19 independent systems — see the finding below. A set
  of near-duplicates flatters whatever is tuned on it, because one good pose
  generalises to its own duplicates for free.

So the set came first, the split came second, and only then the levers.

## Finding: the published 78.9 % rests on 13 protein systems, not 19

**This is a claims finding, not an accuracy finding.** The measurement is
correct and this page does not dispute a single one of its RMSDs. What is
wrong is how strong the figure reads: a reader who sees "19 complexes" counts
19 independent chances to be wrong, and there are 13.

Grouping the 19 by connected components over shared UniProt accessions — the
same rule the expanded set uses, and the one the existing 20-complex set file
already gestures at when it says "one complex per cluster where the source
list contains near-duplicates":

| Protein system | Complexes in the published 19 | UniProt |
|---|---|---|
| Acetylcholinesterase | **1E66, 1GPK, 1H23** | P04058 |
| Glutathione S-transferase P1-1 | **10GS, 2GSS** | P09211 |
| Stromelysin-1 (MMP-3) | **1HFS, 1SLN** | P08254 |
| α-Thrombin | **1BCU, 1OYT** | P00734 (+P01050, P28506 on 1OYT) |
| Serine/threonine-protein kinase Chk1 | **1NVQ, 2BRB** | O14757 |
| Neuraminidase | 1F8D | P03472 |
| Phenylethanolamine N-methyltransferase | 1HNN | P11086 |
| Orotidine 5′-monophosphate decarboxylase | 1LOL | O26232 |
| β-Trypsin | 1O3F | P00760 |
| Thermolysin | 4TMN | P00800 |
| α-Mannosidase II | 1PS3 | Q24451 |
| cAMP-dependent protein kinase | 1Q8T | P00517, P61925, P63249 |
| Heat shock protein HSP 90-α | 1YC1 | P07900 |

Five systems contribute two or three complexes each; eight contribute one.
1BCU and 1OYT are the case that is easy to miss: 1OYT is thrombin plus a
hirudin peptide and 1BCU is thrombin alone, so their accession *sets* differ
and only a connected-component grouping joins them.

Three consequences worth stating plainly.

1. **The effective denominator is smaller than the printed one.** The four
   misses are 10GS, 1H23, 1SLN and 4TMN, and three of them sit in a system
   that also contributed a pass — 10GS with 2GSS, 1H23 with 1E66 and 1GPK,
   1SLN with 1HFS. Per-system the picture is coarser than per-complex, in both
   directions. (Those outcomes are the 2026-12-06 run's, not a measurement of
   mine; read back from the committed record
   [`docs/validation/2026-12-06/default_results.json`](../validation/2026-12-06/default_results.json),
   whose `failed_complexes` is exactly `["10GS", "1H23", "1SLN", "4TMN"]`.)
2. **It makes the interval worse, not better.** 15/19 already carries a 95 %
   interval of 54.4–93.9 % (Clopper-Pearson) or 56.7–91.5 % (Wilson).
   Treating correlated complexes as independent draws is the direction that
   *understates* an interval, so the true uncertainty on this protocol is at
   least as wide as the wider of those two.
3. **It is the reason the expanded set groups by system at all.** The held-out
   subset takes exactly one complex per system precisely so that its n and its
   number of independent systems are the same number, and nobody has to do
   this arithmetic again.

### Recommended disclosure: a caveat beside the figure, not a footnote

The denominator is part of the claim, so it belongs wherever the claim is
printed, not in a note that a slide or a one-page labs summary can quote the
headline without. A footnote is what lets the strong reading travel
unaccompanied, which is the whole problem. The figure itself needs no change
and no re-run — that is the argument *for* a caveat rather than against one:
one parenthesis changes, nothing is withdrawn and nothing is re-measured.

> **78.9 % (15/19 complexes, 13 protein systems; 95 % CI 54.4–93.9 %,
> Clopper-Pearson)**

**That interval is binomial, and it does not absorb the 13-systems problem.**
Its extra width over Wilson's is the discreteness of the binomial and nothing
else — it is not a clustering correction and must never be offered as one. No
binomial interval knows that **three of the four misses share a protein system
with a pass**: 10GS with 2GSS, 1H23 with 1E66 and 1GPK, 1SLN with 1HFS. That
is the part a reader cannot reconstruct alone, it makes the per-system picture
coarser than the per-complex table in both directions, and it has to be said
in words beside the number or it is not said at all.

What should *not* change: the figure is a correct measurement of a real
protocol and must keep reading as one. Do not retitle it, and do not call it
provisional. The correction is to the denominator's apparent weight, not to
the number.

#### Name the estimator, and why this one

| | 15/19, the published figure | 26/36, a tuning-subset rate | 46/58, a held-out rate |
|---|---|---|---|
| Wilson score | 56.7 – 91.5 % | 56.0 – 84.2 % | 67.2 – 87.7 % |
| Clopper-Pearson ("exact") | **54.4 – 93.9 %** | **54.8 – 85.8 %** | **66.6 – 88.8 %** |

(The middle and right columns use illustrative pass counts at those two set
sizes; neither has been measured.)

Both computed by `pose_levers.wilson_interval` and
`pose_levers.clopper_pearson_interval`, the second by bisection on the
binomial CDF so the harness needs no SciPy. `tests/test_pose_levers.py` pins
both numbers and, where SciPy is installed, cross-checks the bisection against
`scipy.stats.beta.ppf`'s exact quantiles, so this claim stays true rather than
staying written down. An **unlabelled** interval is the
thing to avoid: the two disagree by more than two points at each end on n = 19,
so a reader who recomputes the other one reads the difference as a thumb on
the scale.

Clopper-Pearson is the house estimator for every published rate — not a
concession made once for this figure. Two reasons:

* **It is the bound that cannot be argued with.** A reader who recomputes
  Wilson lands *inside* it, so the recompute confirms the claim instead of
  catching it out. Printing the narrower of two intervals while saying in the
  same breath that the true interval is wider than both is internally awkward
  in a way a label blunts but does not remove; printing the wider one removes
  it.
* **It costs almost nothing where it will matter.** The bounds move by 2.2 and
  2.5 points at n = 19, but by only 0.6 and 1.1 at n = 58 — the held-out size,
  and so the size of the figure actually intended for publication. (Those are
  differences of the unrounded bounds; subtracting the one-decimal endpoints
  printed above gives 2.3 and 2.4.) A conservative convention that costs under
  a point where it is going to be used is a convention, not a concession.

What it is **not** is a clustering correction — see the paragraph under the
boxed caveat above, which is where that sentence belongs.

Where that disclosure lands is not decided here. `VALIDATION.md` and the labs
guide were being edited by another chat when this was written, and this page
deliberately leaves them alone, so the assignment needs no interpretation
beyond the box above.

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
| Interval | 95 % **Clopper-Pearson**, the house estimator, named wherever it is printed. Wilson is computed and stored alongside it (`success_rate_ci95_wilson_pct`, `success_rate_ci95_clopper_pearson_pct`) so either can be quoted without a re-run |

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
