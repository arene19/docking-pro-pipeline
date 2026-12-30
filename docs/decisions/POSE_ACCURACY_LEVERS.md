# What raises pose-prediction accuracy, and in what order it is safe to find out

Date: 2026-12-28. Set and split: `casf2013_pose_v1`. Harness:
`src/docking_pro/validation/pose_levers.py`, driven by
`scripts/run_pose_levers.py`.

**Nothing here changes a shipped default, and no number here belongs in
[VALIDATION.md](../VALIDATION.md).** Every figure below was measured on a
*tuning* subset chosen for exactly that purpose. Adopting a lever is a
separate change, verified separately.

> ## ⚠ Outside section 4.6, every RMSD on this page used a superimposing metric
>
> **Read this before using any number below.** This page was written on
> 2026-12-28, when `calculate_docking_rmsd` used `AllChem.GetBestRMS`, which
> superimposes the pose onto the crystal ligand before measuring and therefore
> scores conformational similarity with position discarded. PR #281 replaced it
> with the symmetry-aware `rdMolAlign.CalcRMS`, which moves neither molecule,
> and the published figure was re-measured on 2026-12-30: **52.6 % (10/19),
> median 1.65 Å**, not 78.9 % / 1.07 Å.
>
> **Section 4.6 re-measures the top-1 and oracle rates under `CalcRMS`, on the
> same poses. Nothing else on this page has been re-measured, and none of it is
> being restated.** The older numbers were real measurements of the quantity the
> harness computed at the time, and rewriting them from a different run would be
> fabrication; 4.6 does not touch them, it measures the same 296 poses a second
> way and prints both columns side by side. For everything outside 4.6:
>
> * Every absolute RMSD and every pass/fail verdict below understates how far a
>   pose sits from the crystal pose, and a lever's measured gain may be a gain
>   in shape agreement rather than in placement.
> * **The argument of this section — that 19 complexes are too few to tune
>   against — is unaffected**, because it turns on the width of a binomial
>   interval at n = 19, not on the value of any RMSD. It is, if anything,
>   stronger: the interval on 10/19 is 28.9–75.6 %, wider still.
> * Any lever adopted on the strength of a figure below needs re-measuring
>   under `CalcRMS` before it is credited with anything.
> * **The one thing that has been re-measured is the selection headroom** -
>   4.1's top-1 and oracle rates and 4.2's four-complex gap. Under `CalcRMS` the
>   same poses give **48.6 % top-1 and 71.4 % oracle, a gap of eight complexes,
>   not four**, and it is not the same four complexes. See 4.6, which is the only
>   section of this page whose RMSDs are the quantity the product reports.

## The problem with tuning against the 19

The published docking-power figure **was** 78.9 % (15/19), median RMSD 1.07 Å,
measured 2026-12-06 — withdrawn on 2026-12-30 and replaced by 52.6 % (10/19),
median 1.65 Å; see
[Why 52.6 % replaces 78.9 %](../VALIDATION.md#why-526--replaces-789--the-change-separated).
Both were real measurements of what the harness computed at the time, and this
page does not dispute either. The 2026-12-06 figure is the one every number
below is comparable with. It is also too small to tune against:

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

**The seal is enforced in code, not remembered.** `refuse_held_out` raises on
any held-out id and is **not skippable**: it runs at docking time regardless of
`skip_split_guard`, which exists only to let a stubbed run skip tuning-membership
bookkeeping, and again inside `summarize_arm`, because a *rate* is what leaks and
an arm file can arrive from another machine, an older harness or a hand edit that
the docking-time guard never sees. Three tests pin it. The reason it is a
mechanism rather than a sentence: the property being protected is destroyed
quietly - one exploratory run, or one lever chosen because it looked better
there, and the subset stops being held out while still being called held out,
with nothing visible from the outside.

**Held-out is UNMEASURED and stays that way.** Running it is the benchmark
itself: it is a single run, it is the owner's machine time to spend, and a
held-out set measured twice is a tuning set. `assert_tuning_only()` raises on
a held-out id rather than warning, and `tests/test_pose_levers.py` asserts the
halves' disjointness, the system disjointness and the placement of all 19
published complexes against the committed files.

> **Citations in this document name a heading or quote a phrase, never a line
> number.** Two citations here read `VALIDATION.md:443-460` until the batch of
> 2026-12-28 added 68 lines above that passage and moved it to 461. A line
> number is an assertion about a file somebody else edits, and it goes stale
> silently and looks precise while doing it - the same coupling that put a
> false sentence about `DOCKING_PRO_TIER` into a message in PR #168. A quoted
> phrase survives the edit or fails loudly when the text itself changes, which
> is the failure you want.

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

## 4. Results: the `baseline` arm

The first measured arm. 36 tuning complexes, shipped defaults, run 2026-12-28
12:54:47-13:47:03 UTC in `docking-pro:1.0.4-dev` with the tree mounted at
`/app`. **Alone on the machine**: the suite lock was held throughout and
`docker ps` showed only this arm's container and `docking-pro-api`, which was
also up during the published 2026-12-06 run, so the comparison below is
like-for-like. Commands:

```
sh workspaces/arms.sh baseline            # dock -> rescore -> validity
python scripts/run_pose_levers.py report --workspace workspaces/_pose_levers
```

### 4.1 What the arm measured, and what it did not

**Withdrawn metric.** Every RMSD in this table is `GetBestRMS`; 4.6 re-measures
the first two columns on the identical poses under `CalcRMS` and gets 48.6 % and
71.4 %.

| | Top-1 (Vina) | Oracle ceiling | Consensus | Validity-filtered |
|---|---|---|---|---|
| Success (RMSD < 2.0 A) | **82.9 % (29/35)** | **94.3 % (33/35)** | not measured | not measured |
| 95 % CI (Clopper-Pearson) | 66.4-93.4 % | 80.8-99.3 % | - | - |
| Median RMSD | 1.08 A | 0.78 A | - | - |
| Best / worst | 0.07 / 5.57 A | 0.07 / 5.00 A | - | - |

The two right-hand columns were measured after this arm, under the shipped
metric rather than this table's withdrawn one, and the answer is negative:
consensus rescoring and validity filtering each convert no complex, and Vinardo
alone loses two. See `docs/validation/2026-12-30-selection-levers/` (PR #298).
They are not a backfill of this table, whose metric is withdrawn.

Denominator 35, not 36: **1Q8U** docked but its RMSD could not be computed
("RMSD could not be computed for the redocked pose"), so it is excluded and
named rather than scored as a failure.

**35 complexes, but 13 proteins — and the interval assumes 35 independent
trials.** A binomial interval, Clopper-Pearson included, treats each complex as
an independent test. The same binding site with a different ligand is
substantially the same test, so **66.4–93.4 % is narrower than the evidence
supports**, by an amount this document does not know. Twelve of the thirteen
proteins appear more than once — ten of them three times — and exactly **one** of
the 35 complexes is a singleton:

| Protein | Complexes | Top-1 verdicts |
|---|---|---|
| Acetylcholinesterase | 1E66, 1GPK, 1H23 | pass, pass, **fail** |
| Thermolysin | 1OS0, 3FCQ, 4TMN | **fail**, pass, pass |
| Chk1 | 1NVQ, 2BRB, 3JVS | pass, pass, **fail** |
| Stromelysin-1 | 1HFS, 1SLN, 2D1O | pass, **fail**, **fail** |
| Orotidine 5'-monophosphate decarboxylase | 1LOL, 1LOQ, 1LOR | pass, pass, pass |
| α-Thrombin | 1BCU, 1OYT, 3UTU | pass, pass, pass |
| Neuraminidase | 1F8B, 1F8C, 1F8D | pass, pass, pass |
| HSP 90-α | 1YC1, 2XDL, 2YKI | pass, pass, pass |
| Phenylethanolamine N-methyltransferase | 1HNN, 2G70, 2OBF | pass, pass, pass |
| α-Mannosidase II | 1PS3, 3D4Z, 3EJR | pass, pass, pass |
| cAMP-dependent protein kinase | 1Q8T, 3AG9 | pass, **fail** |
| Glutathione S-transferase P1-1 | 10GS, 2GSS | pass, pass |
| β-Trypsin | 1O3F | pass |

1O3F is the only complex in the subset that tests a protein nothing else tests.
The excluded 1Q8U belongs to the cAMP-dependent protein kinase group with 1Q8T
and 3AG9, which is why dropping it leaves the protein count at 13 rather than
12.

**Every one of the six misses has a passing sibling in the same protein.** That
is a stronger version of the same problem the published 19 has, where three of
four misses did: here it is six of six. Whatever is failing on 1H23, 1OS0, 1SLN,
2D1O, 3AG9 and 3JVS, it is not that the pipeline cannot dock those proteins.

The grouping is the set file's `protein_system`: connected components over shared
UniProt accessions, so two entries are one protein if they share *any* accession.
That is the **looser** grouping — it merges multi-chain entries that grouping by
the exact accession set would split, as thrombin's 1BCU and 1OYT were during
construction — and therefore gives the lower, more conservative protein count. A
stricter grouping by binding site or ligand chemotype could reduce it further;
13 is a ceiling on independence, not an estimate of it.

**No cluster-corrected interval is computed here, deliberately.** That is a
statistics decision with assumptions of its own, and it would build a more
authoritative-looking number on top of a result that does not yet reproduce
run-to-run (4.3). Stating the limitation is honest and sufficient; correcting it
numerically would not be.

One consequence in the split's favour, and it is the only good news in this
section: because the split was drawn to keep whole protein systems on one side,
the repeats are concentrated **here**, in tuning, while **the held-out 58 are 58
complexes across 58 proteins — one per system**. The subset that will carry any
published figure does not inherit this defect; the subset used for tuning does,
which is the right way round.

**The consensus and validity-filtered columns say "not measured", and that
matters more than any number in the table.** The arm reported 82.9 % for them
too - identical to plain Vina, which reads as "these levers do nothing". They
did not run. `_find_receptor_pdbqt` searched `rel("proteins")`, which holds
downloaded PDB input, while the pipeline writes prepared receptors to
`rel("pdbqt_receptors")`. It returned `None` for all 36 complexes; `None` is
also the honest answer when preparation failed, so nothing looked wrong.
`rescore_arm` skips a run with no receptor, so the Vinardo leg scored **zero**
poses while the CLI printed "rescored 36 complexes"; and PoseBusters was handed
no receptor, so all 36 complexes were checked with `receptor_clash` disabled -
the one check that needs it. Fixed in `6a3c7b4`, which also makes a dead
rescore exit non-zero and say so. **Re-running those two passes needs no
re-docking** - the poses are on disk - so it costs seconds for the rescore and
about 20 minutes for validity, not another window.

### 4.2 The finding: the search already finds the pose, the ranking buries it

**Withdrawn metric, and the finding is weakened rather than overturned - see
4.6.** Re-measured under `CalcRMS` the gap is eight complexes rather than four,
so selection headroom is larger in absolute terms; but the complexes where no
acceptable pose exists at all go from two to ten, so selection reaches 44 % of
the misses where this section had it reaching 67 %. The mode-9 claim below does
not survive as stated, and 3JVS is not a selection miss under the shipped
metric. The four complexes named here are not the four 4.6 names.

Top-1 82.9 % against an oracle ceiling of 94.3 % is a gap of **four complexes**
on this subset: 1H23, 1SLN, 2D1O and 3JVS each have a sub-2.0 A pose among the
nine Vina returned, and in each case the top-ranked pose is wrong. Where those
good poses sit is the part worth acting on:

| Complex | Top-1 RMSD | Best pose | At mode |
|---|---|---|---|
| 1H23 | 3.91 A | 1.10 A | **9** |
| 2D1O | 2.48 A | 1.00 A | **9** |
| 3JVS | 2.25 A | 1.68 A | **9** |
| 1SLN | 2.02 A | 1.35 A | 7 |

Three of the four sit at **mode 9 - the last pose Vina reports**, and none is
in the top three. Only 1OS0 (best 2.58 A) and 3AG9 (best 5.00 A) are genuine
search failures where no acceptable pose was generated at all.

So on this subset the headroom is in **selection, not generation**: re-ranking
could in principle recover four of the six misses, while a better search can
only reach two. That is the strongest available argument for measuring
consensus rescoring and validity filtering properly - and precisely the pair
this arm failed to measure. It also sets the order of the remaining work:
selection levers before exhaustiveness.

A caution against over-reading it: the oracle ceiling is not an achievable
accuracy. It is what a perfect selector would reach on poses already generated,
so it bounds the selection levers from above and says nothing about whether any
real scoring function can tell those poses apart.

### 4.3 The finding that constrains every lever number: run-to-run variance

The 19 published complexes are all in the tuning subset, so this arm re-ran
them under settings identical to the 2026-12-06 run - same `docking_params`,
same seed 42, verified by comparing the stored settings blocks field by field.
They did not reproduce.

| | 2026-12-06 | this arm |
|---|---|---|
| Pass (of the same 19) | 15 | **17** |
| Identical RMSD to 0.05 A | - | 11 of 19 |
| Differ by more than 1 A | - | 3 of 19 |

4TMN moved 3.481 -> 0.702 A (a miss became a pass), 10GS 2.929 -> 1.884 (ditto),
and 1H23 went the other way, 2.570 -> 3.910. Median absolute difference across
the 19 is 0.023 A, so most complexes are stable and a few are not.

**The pass count on the published 19 therefore moves by two complexes between
runs of the same code on the same inputs - about ten percentage points at
n=19.** Any lever whose effect is smaller than that cannot be distinguished
from noise on this subset, however carefully it is measured.

> **[Annotated 2026-12-30, after PR #298.]** The sentence above overstates what
> was compared. These two runs are three weeks and a differently-shaped tree
> apart (2026-12-06 against 2026-12-28), so they are not a repeat and they do not
> isolate run-to-run variance. A controlled repeat has since been run on the
> 36-complex subset and moves the pass count by **zero**: baseline and repeat at
> seed 42 give 17/35 each, with no complex differing in top-1 RMSD at all.
> Changing only `random_seed` to 7 moves it by **five of 35** (17/35 to 12/35,
> flipping 1GPK, 1LOR, 2G70, 3UTU and 4TMN, with 35 of the 36 getting a different
> top-1). So the noise floor this section describes is real but misattributed:
> at a fixed seed this harness is reproducible, and the seed is the variable,
> by more than this section reported. Re-derived here from the arm files in
> `docs/validation/2026-12-30-selection-levers/`, not taken from the report.

#### What the December repeat actually shows, which is less than it looks

`docs/validation/2026-12-06/default_results.json` and
`default_repeat_results.json` are two runs of the same 19, eleven minutes apart
on the same box (15:51:48Z and 16:02:44Z). Compared outcome by outcome: same 20
ids, `settings` equal, `environment` equal, and **every RMSD agrees to three
decimals** - 4TMN at 3.481 and 1H23 at 2.570 included. Both ran `n_cpu: null`,
so both took `cpu_count()` on one machine: the same count.

**An earlier draft of this section read that as "the pipeline was
bit-reproducible in December". That is withdrawn.** The benchmark wrapper had
no cleaning step when those two runs ran - `--fresh` landed about an hour
afterwards - so the repeat **docked the first run's receptors**. Preparation
ran once and was never repeated. What those two runs establish is narrower and
still useful: **Vina is deterministic at a fixed receptor and a fixed thread
count.** They say nothing about whether preparing the same receptor twice gives
the same receptor.

Two consequences, and the second is a flaw in these arms rather than in the
document:

1. A repeat at a fixed thread count still cannot discriminate for the *docking*
   step - that part already agreed. The informative axis is *varying* the count.
2. **Preparation has never been tested twice, and these arms re-run it.**
   `target_name` is `f"lever_{arm}_{pdb_id}"`, so every arm prepares its own
   receptor from scratch, PDBFixer protonation and loop rebuilding included
   (`prep_rebuild_missing_loops` is true in the shipped workflow). If
   preparation is not byte-deterministic then `ncpu16_rep` differs from
   `ncpu16` for reasons that have nothing to do with threads, the calibration
   gate fails for the wrong reason, and no arm isolates anything. So the window
   runs a prep-determinism check **before** any arm - two preparations of one
   complex, byte-compared - and if they differ the arms do not run and the
   difference is the result.

   That check, and every arm, **refuses to run without PDBFixer**, and the
   scripts enforce it rather than relying on the operator. On this host neither
   PDBFixer nor OpenMM imports, so preparation would take the OpenBabel
   fallback: a pipeline the product does not ship, where
   `prep_rebuild_missing_loops` silently does nothing. For the gate that is
   worse than wrong numbers, because unseeded hydrogen placement and loop
   rebuilding are exactly what the fallback skips - a host gate could come back
   byte-identical, prove nothing, and license arms that then differ for the one
   reason it was built to exclude. **A gate that passes because the thing it
   tests was not running is the worst failure available here**, so the guard
   exits 4 and names the reason.

This also narrows a claim made further up. 4TMN and 10GS were Meeko in both
runs, which is established; "same tool, **same inputs**, different answer" was
not. Same tool and same policy are verified. Whether the two preparations
produced the same receptor is exactly what was never tested, and December's
receptors are gone, so it cannot be tested backwards - only forwards.

#### And it is not the receptor-preparation path either - measured, not assumed

`VALIDATION.md` (the "Meeko receptor preparation failed on 5 of 19 receptors" bullet and the "**This has since changed.**" paragraph under it), written before any of this, records that Meeko prep
failed on five of the nineteen receptors (1BCU, 1E66, 1GPK, 1H23, 1HNN) and
fell back to OpenBabel because ADFR was absent from the image, and concludes
that "the 2026-12-06 docking-power figures were measured on a weaker
preparation path than the product now ships" - so 78.9 % should be read as a
floor. 1H23 is on that list and is one of the three complexes that moved, which
makes prep drift the obvious explanation.

It is not the explanation, and the pipeline's own records say so. Receptor prep
writes `<receptor>.prep_tool.json` beside every PDBQT naming the tool that won
the three-tier fallback. Read back for this arm (now recorded per complex in
the arm file itself, `prep_tool_tally`):

| | Dec 2026-12-06 | this arm | top-pose RMSD |
|---|---|---|---|
| 1BCU | OpenBabel | **Meeko** | 0.067 -> 0.067 |
| 1GPK | OpenBabel | **ADFR** | 0.188 -> 0.188 |
| 1E66 | OpenBabel | **ADFR** | 0.226 -> 0.225 |
| 1HNN | OpenBabel | **ADFR** | 1.125 -> 1.134 |
| 1H23 | OpenBabel | **ADFR** | 2.570 -> 3.910 |
| the other 14 | Meeko | Meeko | 11 of 14 within 0.05 |

**All five receptors that fell back to OpenBabel were prepared by a better tool
this time - exactly as `VALIDATION.md` predicted - and four of the five did not
move at all**, three of them agreeing to three decimals. An identical RMSD to
three decimals from a differently-prepared receptor is the strongest form the
answer can take: the prep upgrade reached these complexes and changed nothing
about where the ligand lands.

Two consequences, and they point opposite ways:

1. **The prep upgrade bought no accuracy on this set.** Not one of the five
   changed its pass/fail verdict. The two complexes that flipped a miss into a
   pass, 4TMN and 10GS, were prepared by **Meeko in both runs** - same tool,
   same inputs, different answer. So the upgrade cannot explain the improvement
   it would have been credited with. `VALIDATION.md`'s "floor" reading is
   sound as caution and wrong as prediction, at least here; that is worth
   recording where it was written, once this arm is not the only evidence.
2. **The movement still needs a cause, and prep is no longer a candidate for
   it.** `rdkit 2025.09.6`, `meeko 0.7.1`, `vina 1.2.7` and `obabel 3.2.1` are
   identical between the two runs' `environment` blocks, so chemistry-library
   drift is out. What is left unrecorded in both runs is the thread count - and
   the three that moved were December's three worst poses (3.481, 2.929,
   2.570), which is where a changed random stream would show and nowhere else.

   Two things that are **not** identical, stated because an earlier draft of
   this section said "byte-identical" and that was too strong: `python` moved
   3.11.16 -> 3.11.18, and `gnina` is recorded in December and absent here.

   The prep *policy* is identical, 26 of 26 workflow fields and
   `receptor_prep_overrides` equal. Those 26 are **workflow configuration** -
   `physiological_protonation`, `max_protonation_states` and the like - so they
   record what was asked for, which is all a config block can record. That is a
   limit of the comparison, not a defect in it.

   An earlier draft of this paragraph went further and said
   `protonation_engine` is the engine *asked for*, with the engine that ran
   reaching no published artefact. **That is withdrawn: it is the engine that
   ran.** Checked in `prep_policy.py` on `origin/main` rather than taken:
   `ReceptorPrepPolicy`, the frozen request, contains **no**
   `protonation_engine`; `ReceptorPrepRecord` carries it, under the docstring
   "What receptor preparation actually did to one structure", and
   `protein_prep` overwrites it with `openbabel` on `ImportError`. The field
   never appears among the 26 either. So this arm's sidecars reporting
   `"protonation_engine": "pdbfixer"` **is** the outcome, directly recorded.

   The pH note corroborates it independently, and was the route here first:
   `protein_prep` appends the note only *after* the command succeeds -
   "so the manifest cannot claim a protonation that never ran" - and the two
   notes are distinguishable, "hydrogens added by PDBFixer at pH 7.40
   (deterministic, seed 20250101)" against "PDBFixer unavailable - hydrogens
   added by OpenBabel at pH ...". Two independent records agreeing that
   PDBFixer ran. For **December** no sidecar survives, so neither question can
   be asked: measured on one side, narrated on the other.

   The PDBFixer note also contains the claim gate zero exists to test -
   *deterministic, seed 20250101*. It is a claim in the code, not a
   measurement, and no run has ever prepared the same receptor twice to check
   it.

   **Where December's receptors went, and what is recorded about it.** Searched
   by content rather than by date, because git operations reset mtimes: of the
   39 `.prep_tool.json` files under the project tree, 29 are this arm's Meeko
   receptors, 7 this arm's ADFR ones, and 3 belong to other sessions'
   workspaces - **none records `"tool": "openbabel"`**, against a December run
   that by `VALIDATION.md`'s account produced five. A wider sweep of the
   scratchpad trees does find 27 OpenBabel sidecars, and **every one of them is
   inside a `pytest-of-*` temp directory** - host test runs, where PDBFixer is
   absent and the fallback is the normal path, not a validation run. So an
   earlier phrasing of this, "no OpenBabel-prepared receptor survives
   anywhere", was too broad; the accurate claim is that none survives outside a
   test fixture, and none from the 2026-12-06 run.

   They cannot be located from the record either: `scripts/run_validation_benchmark.py`
   writes **no manifest at all**, and December's results JSON has nine
   top-level keys, enumerated rather than guessed, not one of them naming a
   directory, host or root. `build_run_manifest` does record `artifact_dir` -
   but its only caller is `run_manager` itself, and neither
   `receptor_validation` nor `benchmark_redocking` reaches it. **So the runs
   that produce the published accuracy figures are precisely the ones with no
   recorded location**, then and now. These arms record a `run_location`
   fingerprint for that reason: a hash of root and hostname, which answers
   whether two arms shared a machine and a tree without putting either into a
   committed file.

#### The one loose end in the above, and the recording gap it exposes

1BCU went OpenBabel -> **Meeko**, not -> ADFR. The other four went to ADFR.
`VALIDATION.md`'s "Meeko receptor preparation failed on 5 of 19 receptors"
bullet says Meeko was installed and *failed per receptor* on all five - eight RDKit `AtomValenceException`s and two "no template matched",
after PDBFixer - while ADFR was absent. Filling an empty middle tier should
therefore have given meeko 14 / adfr 5 among the nineteen, because nothing in
that account fixed a Meeko failure. The measurement says meeko 15 / adfr 4: one
of the five Meeko failures went away.

**It cannot be settled from the artefacts, and the reason is a gap worth more
than the answer.** The prep policy was identical (26/26). RDKit was identical.
No `.prep_tool.json` from the 2026-12-06 run survives and that run's JSON has no
per-receptor prep field, so December's tool assignment rests on the document's
prose rather than on an artefact. And `snapshot_environment_versions` records
python, platform, rdkit, meeko, vina, gnina and obabel - **not PDBFixer, not
OpenMM, and not the ADFR `prepare_receptor` binary**. The documented failures
happened *after PDBFixer prep*; whether PDBFixer changed between the two runs is
unknowable from either run, because neither recorded it.

So the honest statement is: one Meeko failure recovered, nothing in the recorded
environment explains it, and the most likely cause is the one tool the snapshot
omits. Arms now record `prep_path_versions` beside the product's snapshot -
PDBFixer, OpenMM and `prepare_receptor`, each as `absent` rather than a missing
key, because a field that vanishes when the tool is missing reads in a diff as a
field that was never collected. That is how December's missing ADFR became
invisible instead of recorded. **The same gap in
`workflow/run_manager.py:snapshot_environment_versions` affects every manifest
the product writes and is not fixed here** - it is not this branch's file and
belongs with whoever owns provenance.

None of this touches the refutation above: that pairs per-receptor tools with
per-receptor RMSDs, so an ADFR-versus-Meeko distinction on 1BCU cannot reach
it. Four of five got a better tool and did not move; 4TMN and 10GS were Meeko
in both runs.

That is a hypothesis, not a finding, and it is named as one. The test is
**different** counts, not repeats: 4TMN, 10GS and 1H23 against two stable
controls, at `n_cpu` 1, 4 and 16, plus one repeat at a fixed count to confirm
in this container what December showed in that one. Arms now record
`effective_n_cpu` - what the configuration asked for *and* what the process can
actually see - because with the shipped `n_cpu: null` the two differ and only
the second one reaches Vina.

It is also a product question in its own right: a published accuracy figure
that a customer cannot reproduce on their own machine is a support problem, not
just a statistical one.

**Why this reorders the whole study.** Every lever number on this set is, until
the floor is measured, *unfalsifiable*: a lever that moves the count by one
complex cannot be told from the thread count moving it by one. Ten points of
run-to-run movement is wider than most of the levers this study was set up to
evaluate - box padding, conformer count, `num_modes` - so measuring them first
would produce numbers that look like findings and are not, which is worse than
having none. The noise floor therefore goes first, and the replicate is cheap:
six complexes, twice at `n_cpu=1` and twice at the shipped default, about ten
minutes.

Two consequences follow, and neither is this branch's to take:

* **What the product may claim is a separate decision that follows the number.**
  `docs/VALIDATION.md` is untouched by this branch and stays that way. A lab
  that cannot reproduce a figure we publish - on its own machine, from our pack,
  with our seed - is the same class of defect as a claim the software does not
  support, except that it is a number rather than a sentence. It is not fixed by
  editing the number.
* **If pinning `n_cpu` turns out to be the fix, it is a shipped-default change
  and gets its own PR.** A default that changes reproducibility for every
  customer should not ride in on a benchmark branch, where it would be reviewed
  as part of a measurement rather than as the product change it is.

### 4.4 Cost

| Phase | Total | Per complex |
|---|---|---|
| Docking (36) | 1870.6 s | median **23.8 s**, mean 52.0 s |
| Vinardo rescore | 0 s | did not run (4.1) |
| PoseBusters validity | 1199.7 s | mean **33.3 s** |
| Whole arm | 3136 s (52 min) | |

Two things stand out. **The validity pass costs more than the docking it
validates** - and that figure is a floor, measured with `receptor_clash`
switched off by the bug above. Within it, one ligand's conformer generation
fails inside PoseBusters' `energy_ratio` module at about 60 s per pose; eleven
consecutive failures accounted for seventeen of the twenty minutes.
`pose_validity.py`'s module docstring ("PoseBusters' own `internal_energy`
ratio check is excluded from the verdict") says the column is deliberately
excluded from the checks we read, but PoseBusters' `mol` config computes it
regardless, so the shipped checker spends about a minute per pose on a number
it then discards. Restricting the config is a product fix, not a harness one,
and it is on the user-facing path.

And the long tail is steep: 3AG9, at 67 heavy atoms, took **628 s** by itself -
a third of the docking phase for one complex, against a 23.8 s median. A
per-compound time quoted to a lab has to be a distribution, not a mean.

### 4.5 Per-complex detail

Every complex, the mode each policy picked, and the oracle gap. The consensus
and `valid_consensus` columns are the unmeasured ones from 4.1 and are kept
only so the table is not silently reshaped when they are measured; today they
are copies of the top-1 column by construction, not findings.

**Withdrawn metric.** Every RMSD in this table is `GetBestRMS`. The same 35
complexes under `CalcRMS`, with the mode each best pose sits at and a
metric-independent centroid gap, are in 4.6.

| PDB | Ligand | Heavy | Metal | Poses | vina_top RMSD (mode) | consensus RMSD (mode) | valid_consensus RMSD (mode) | oracle RMSD (mode) | oracle gap | s |
|---|---|---|---|---|---|---|---|---|---|---|
| `10GS` | VWW | 33 |  | 9 | 1.88 (1) | 1.88 (1) | 1.88 (1) | 0.97 (9) | 0.91 | 54 |
| `1BCU` | PRL | 16 |  | 9 | 0.07 (1) | 0.07 (1) | 0.07 (1) | 0.07 (1) | 0.00 | 12 |
| `1E66` | HUX | 21 |  | 1 | 0.23 (1) | 0.23 (1) | 0.23 (1) | 0.23 (1) | 0.00 | 22 |
| `1F8B` | DAN | 20 |  | 9 | 1.08 (1) | 1.08 (1) | 1.08 (1) | 0.49 (9) | 0.60 | 21 |
| `1F8C` | 4AM | 20 |  | 9 | 1.95 (1) | 1.95 (1) | 1.95 (1) | 1.54 (8) | 0.40 | 24 |
| `1F8D` | 9AM | 20 |  | 9 | 1.07 (1) | 1.07 (1) | 1.07 (1) | 0.56 (4) | 0.52 | 24 |
| `1GPK` | HUP | 18 |  | 8 | 0.19 (1) | 0.19 (1) | 0.19 (1) | 0.19 (1) | 0.00 | 14 |
| `1H23` | E12 | 36 |  | 9 | 3.91 (1) | 3.91 (1) | 3.91 (1) | 1.10 (9) | 2.81 | 64 |
| `1HFS` | L04 | 52 | yes | 9 | 1.21 (1) | 1.21 (1) | 1.21 (1) | 0.78 (4) | 0.43 | 127 |
| `1HNN` | SAH | 26 |  | 8 | 1.13 (1) | 1.13 (1) | 1.13 (1) | 1.13 (1) | 0.00 | 36 |
| `1LOL` | XMP | 24 |  | 9 | 1.20 (1) | 1.20 (1) | 1.20 (1) | 1.00 (4) | 0.20 | 22 |
| `1LOQ` | U5P | 21 |  | 9 | 1.56 (1) | 1.56 (1) | 1.56 (1) | 1.37 (8) | 0.19 | 18 |
| `1LOR` | BMP | 22 |  | 9 | 0.52 (1) | 0.52 (1) | 0.52 (1) | 0.52 (1) | 0.00 | 18 |
| `1NVQ` | UCN | 36 |  | 3 | 0.13 (1) | 0.13 (1) | 0.13 (1) | 0.13 (1) | 0.00 | 16 |
| `1O3F` | 696 | 25 |  | 9 | 0.59 (1) | 0.59 (1) | 0.59 (1) | 0.33 (2) | 0.26 | 16 |
| `1OS0` | 0PQ | 35 | yes | 9 | 2.86 (1) | 2.86 (1) | 2.86 (1) | 2.58 (3) | 0.29 | 54 |
| `1OYT` | FSN | 30 |  | 9 | 1.20 (1) | 1.20 (1) | 1.20 (1) | 1.20 (1) | 0.00 | 20 |
| `1PS3` | KIF | 16 | yes | 9 | 1.06 (1) | 1.06 (1) | 1.06 (1) | 0.86 (5) | 0.20 | 30 |
| `1Q8T` | Y27 | 18 |  | 9 | 1.08 (1) | 1.08 (1) | 1.08 (1) | 0.75 (6) | 0.33 | 15 |
| `1Q8U` | H52 | 22 |  | 9 | — (error) | — (error) | — (error) | — (error) | — | 26 |
| `1SLN` | 8MI | 35 | yes | 9 | 2.02 (1) | 2.02 (1) | 2.02 (1) | 1.35 (7) | 0.67 | 54 |
| `1YC1` | 4BC | 27 |  | 9 | 0.34 (1) | 0.34 (1) | 0.34 (1) | 0.34 (1) | 0.00 | 20 |
| `2BRB` | PFQ | 25 |  | 8 | 0.98 (1) | 0.98 (1) | 0.98 (1) | 0.38 (2) | 0.60 | 20 |
| `2D1O` | FA4 | 33 | yes | 9 | 2.48 (1) | 2.48 (1) | 2.48 (1) | 1.00 (9) | 1.48 | 81 |
| `2G70` | SAM | 27 |  | 9 | 0.93 (1) | 0.93 (1) | 0.93 (1) | 0.93 (1) | 0.00 | 35 |
| `2GSS` | EAA | 19 |  | 9 | 1.84 (1) | 1.84 (1) | 1.84 (1) | 0.68 (5) | 1.16 | 19 |
| `2OBF` | SAH | 26 |  | 6 | 1.33 (1) | 1.33 (1) | 1.33 (1) | 1.33 (1) | 0.00 | 39 |
| `2XDL` | 2DL | 16 |  | 9 | 0.62 (1) | 0.62 (1) | 0.62 (1) | 0.56 (4) | 0.06 | 16 |
| `2YKI` | YKI | 34 |  | 2 | 0.48 (1) | 0.48 (1) | 0.48 (1) | 0.48 (1) | 0.00 | 22 |
| `3AG9` | A02 | 67 |  | 9 | 5.57 (1) | 5.57 (1) | 5.57 (1) | 5.00 (5) | 0.57 | 628 |
| `3D4Z` | GIM | 14 | yes | 9 | 1.05 (1) | 1.05 (1) | 1.05 (1) | 0.94 (6) | 0.10 | 29 |
| `3EJR` | HN4 | 25 | yes | 9 | 1.67 (1) | 1.67 (1) | 1.67 (1) | 0.86 (9) | 0.81 | 30 |
| `3FCQ` | M3S | 14 | yes | 9 | 0.52 (1) | 0.52 (1) | 0.52 (1) | 0.27 (4) | 0.24 | 14 |
| `3JVS` | AGY | 30 |  | 9 | 2.25 (1) | 2.25 (1) | 2.25 (1) | 1.68 (9) | 0.58 | 27 |
| `3UTU` | 1TS | 47 |  | 8 | 0.68 (1) | 0.68 (1) | 0.68 (1) | 0.68 (1) | 0.00 | 131 |
| `4TMN` | 0PK | 36 | yes | 9 | 0.70 (1) | 0.70 (1) | 0.70 (1) | 0.70 (1) | 0.00 | 72 |


### 4.6 Re-measured under `CalcRMS`: the headroom is larger, and a smaller share of the problem

Everything in 4.1 to 4.5 was measured with `AllChem.GetBestRMS`, withdrawn on
2026-12-30. This section re-measures **the same poses** under the metric the
product reports today, and it is the only part of this page that has been
re-measured.

**Nothing was re-docked.** The 2026-12-28 arm's 296 poses were still on disk, and
holding them fixed attributes any change to the metric rather than to the pose
ensemble, and it cost 50 seconds against roughly 52 minutes for a fresh arm.

An earlier version of this paragraph justified that by citing 4.3 for "the
ensemble alone moving the pass count by two complexes between runs of the same
code on the same inputs". That was wrong, and the annotation in 4.3 says why: its
two runs are three weeks apart, not a repeat. The controlled repeat run since
(PR #298) moves the pass count by **zero** at a fixed seed, so a fresh arm would
in fact have reproduced this ensemble and served equally well. Holding the poses
fixed was still the better choice - it is cheaper, and it makes the comparison
independent of whether the harness is deterministic, which was not established
when the choice was made and is now measured.

Measured 2026-12-30 14:23:15-14:24:06 UTC in `docking-pro:1.0.4-dev` with this
tree mounted at `/app`. The suite lock was held throughout and `docker ps` showed
only this probe's container and `docking-pro-api`, which was also up during the
2026-12-28 arm. The container reported `rdkit 2025.09.6` and Python 3.11.18 -
**both exactly what the arm's own `environment` block records**, so the library
that perceives the symmetry is not a variable here. The whole pass took about
**50 seconds**: re-measuring an RMSD is not docking, which is why this costs a
lock window of under a minute rather than another hour.

Three columns, each computed for every one of the 296 poses:

| | Metric | Bond orders | What it is |
|---|---|---|---|
| **B** | `GetBestRMS` | perceived from coordinates | the withdrawn quantity, and therefore the number this arm stored |
| **C** | `CalcRMS` | perceived from coordinates | the same molecules as B, so `B <= C` is forced |
| **D** | `CalcRMS` | assigned from the native SMILES | **what `calculate_docking_rmsd` returns today** |

Plus `centroid gap`, the heavy-atom centroid separation between pose and crystal
ligand. It is **metric-independent**, so it arbitrates the one thing the two
metrics disagree about: a pose with a large RMSD and a small centroid gap is in
the right place and turned the wrong way, which is exactly what `GetBestRMS`
rotated into agreement.

#### The numbers

| | Top-1 (Vina's own best) | Oracle ceiling | Gap |
|---|---|---|---|
| **B - the withdrawn metric** | 82.9 % (29/35) | 94.3 % (33/35) | **4 complexes** (11.4 points) |
| **D - the shipped metric** | **48.6 % (17/35)** | **71.4 % (25/35)** | **8 complexes** (22.8 points) |
| 95 % CI on D (Clopper-Pearson) | 31.4 - 66.0 % | 53.7 - 85.4 % | |
| Median RMSD on D | 2.81 A | 1.28 A | |
| Best / worst on D | 0.23 / 9.26 A | 0.23 / 8.93 A | |

Every rate above is out of **35, not the subset's 36**. 1Q8U is excluded: its
nine poses carry no RMSD in any column. The exclusion is inherited rather than
introduced here - the 2026-12-28 arm already records it as
`status: "error"`, `detail: "RMSD could not be computed for the redocked pose."`
- but a reader of this page alone could not tell 35 from 36, so it is stated
here. PR #298 reports the mechanism as `Chem.MolFromPDBFile` raising
`Element 'Cg' not found` on the PDBQT round-trip, which would explain why all
nine poses are null under every metric; that is their finding, reported without
diagnosis and not verified here.

C is identical to D on every aggregate and on all 287 poses that carry a value;
see *The bond-order template* below.

**So the selection headroom the old numbers implied survives the metric change,
and in complexes it is twice the size: eight, not four.** Twice as many
complexes have a sub-2.0 A pose somewhere among the nine Vina returned while the
top-ranked pose is wrong. Read as a rate it is larger still - 22.8 points of
headroom against 11.4 - though a rate on 35 correlated complexes is the weaker
reading of the two, which is why the page quotes complexes.

**And it is a smaller share of the problem, which is the part that changes what
to do next.** The misses went from 6 to 18, and the complexes where *no*
acceptable pose exists at all went from 2 to 10:

| | Misses | Selection misses (a sub-2 A pose exists, ranking missed it) | Search failures (no sub-2 A pose was generated) |
|---|---:|---:|---:|
| **B - withdrawn** | 6 | 4 — 67 % of misses | 2 |
| **D - shipped** | 18 | **8 — 44 % of misses** | **10** |

Under the withdrawn metric, better ranking could in principle have fixed two
thirds of what was wrong. Under the metric the product reports, it can reach
fewer than half. **"The search already finds the pose, the ranking buries it" is
no longer the whole story: the ranking buries more poses than it appeared to,
and the search fails more often than it appeared to, and the second grew
faster.** Selection levers remain the larger single lever and remain worth
measuring first - 8 complexes against the 10 a perfect search would have to
find - but they are no longer most of the gap.

#### It is not the same four complexes, either

4.2 named 1H23, 1SLN, 2D1O and 3JVS as the four recoverable misses, and 1OS0 and
3AG9 as the only genuine search failures. Under `CalcRMS`:

* **Three of the four survive as selection misses**: 1H23, 1SLN, 2D1O.
* **3JVS is not a selection miss at all.** Its best pose is 2.75 A, so nothing
  could have selected a pass; it is a search failure now.
* **Five complexes that passed under the withdrawn metric are selection misses
  under this one**: 10GS, 1LOL, 1LOQ, 1Q8T, 2BRB. They were never in 4.2's list
  because their top pose was scored as a pass.
* The search failures grew from {1OS0, 3AG9} to {1F8B, 1F8C, 1F8D, 1OS0, 1PS3,
  2GSS, 3AG9, 3D4Z, 3EJR, 3JVS}.

**4.2's mode claim does not survive as stated.** "Three of the four sit at mode 9
- the last pose Vina reports - and none is in the top three" becomes: three of
the **eight** sit at mode 9 (10GS, 1H23, 2D1O), and one **is** in the top three
(2BRB, at mode 2). The eight best poses sit at modes 9, 9, 9, 7, 7, 6, 4 and 2.

Mode 1 is already the best pose of the ensemble on 14 of the 35. **Of the 21
where it is not, the better pose sits in the top three exactly as often as in
modes 7 to 9 - seven each - so the ranking is not simply back-loaded.** It is
only among the eight *selection misses* that the back of the list dominates:
three at mode 9, two at mode 7, one in the top three.

#### Rotation or displacement: the metric-independent read

Eight of the eighteen misses have a top-1 centroid gap under 1.5 A - the ligand
centre is close to right and the pose is turned the wrong way:

| Miss | top-1 RMSD | centroid gap | verdict |
|---|---:|---:|---|
| 1F8D | 4.76 | 0.56 | search failure |
| 1F8B | 4.77 | 0.60 | search failure |
| 1H23 | 4.52 | 0.61 | selection miss |
| 1Q8T | 7.64 | 1.05 | selection miss |
| 1F8C | 4.75 | 1.08 | search failure |
| 2D1O | 3.02 | 1.30 | selection miss |
| 10GS | 2.92 | 1.47 | selection miss |
| 3JVS | 3.96 | 1.47 | search failure |

The other ten are genuinely displaced, out to 5.76 A (3D4Z). 1Q8T is the
clearest single case on the page: 7.64 A from the crystal pose with its centroid
1.05 A away, and `GetBestRMS` called it 1.08 A. The three neuraminidase
complexes 1F8B/1F8C/1F8D are the same failure three times over, and all three
passed under the withdrawn metric - 1F8B at 1.08 A and 1F8D at 1.07 A
comfortably, 1F8C at 1.95 A by five hundredths of an angstrom.

This also qualifies the labels. "Search failure" means no pose cleared 2.0 A, not
that selection would not help: 1F8C, 3D4Z and 3EJR each have an oracle gap over
2 A while still failing, and the oracle median (1.28 A) is less than half the
top-1 median (2.81 A). Better ranking lowers the RMSD on 21 of the 35; it moves
8 of them across the threshold.

#### The bond-order template: measured on all 36, not inferred from 19

PR #293 fixed the product path so the SMILES template branch can execute, and
#294 measured its effect as exactly zero - on the 19 published complexes.
**That was a measured fact about 19 specific complexes, not a property of the
metric**, and the other 17 of this subset had no such evidence. They do now:

**C and D agree to within 0.001 A on every one of the 287 poses that carry a
value.** The remaining 9 of the 296 are 1Q8U's and are null in all three columns,
so they are counted and not quietly folded into the agreement. Every complex had
a resolved `native_smiles`, so none fell through to the perceived path for want
of a template - shown able to report a gap, since a doctored copy with two
entries nulled flags exactly those two.

**But agreement alone cannot establish that the template changes nothing.**
`calculate_docking_rmsd` reaches `CalcRMS(docked_mol, native_mol)` - column C by
construction - on two paths other than success: it catches any exception from
`AssignBondOrdersFromTemplate`, logs *template-assigned path failed*, and falls
through; and when `Chem.MolFromSmiles(ref_smiles)` returns `None` the guarded
`if template is not None` has no `else`, so it falls through **with nothing
logged at all**. A wholly dead template branch would therefore produce exactly
the 287/287 agreement reported above, and the B-vs-C/D comparator does not
separate the two, because B differs for the metric reason whichever branch ran.

What is established is that the branch **does** execute: the probe run's captured
output carries 510 RDKit *"More than one matching pattern found - picking one"*
messages, which RDKit emits from inside `AssignBondOrdersFromTemplate` itself.
That is a lower bound, not a call count - the message fires only where the
template matches more than one way, so a call whose direct match succeeds emits
nothing. 510 is out of at most 574, being 287 poses times the native and the
docked molecule.

**For those 510 calls the assignment did complete.** The message is emitted past
the substructure match, inside the branch where a match was found, and the path
from it to `return mol2` contains no `raise` - the function's only `raise` is the
sibling `else` that fires when no match is found at all. Read on host rdkit
2026.09.1 (`Chem/AllChem.py`, the warning at line 457, the `raise ValueError("No
matching found")` at 477, `return mol2` at 478); the container's 2025.09.6 was not
read, so treat the structure as host-verified. One thing those 510 do say that is
not reassuring: each is an **ambiguous** assignment, where RDKit picks one mapping
of several arbitrarily. Whether it can pick differently for the native and the
docked molecule of the same pose is an open question raised in review, not a
finding - nothing shows it moves any RMSD here.

What is **not** established is that the assignment completed for the poses that
logged nothing.
No `docking_pro` logger output reached that capture at all, so the run cannot
report a template failure either way: on this question the log is a probe that
cannot fail. The control that would close it is to re-run the probe with
`docking_pro`'s logger at WARNING and count *template-assigned path failed*, or
to assert that the assigned and perceived molecules differ in bond orders on at
least one complex. It has not been run.

**No figure on this page moves either way.** Column D calls the function the
product calls, so it reports what the product reports whichever branch wins. It
is the narrower sentence - that the bond-order fix is what changes nothing -
that is unfounded, and the heading above should be read as a claim about
coverage of the subset, not about the template's effect.

#### Controls, and which direction each was shown to go

A check that cannot fail is a false green and a check that cannot pass argues
against a correct result, so each of these is stated with the direction it was
demonstrated in.

* **These are the published pose files.** The arm predates PR #281, so the RMSD
  it stored *is* column B. Recomputing B from the pose files reproduces every
  stored value to three decimals: **287 of 287 that carry a value**; 1Q8U's 9 are
  null in the arm and in the recomputation alike, so they are excluded rather
  than counted as agreements. *Able to fail:* the same
  comparator flags 287 of the 296 when run as B against C or B against D, and a
  re-docked or hand-edited workspace is exactly what a mismatch would look like.
* **The scorer reproduces the published claim before being asked anything new.**
  Scoring column B gives 82.9 % and 94.3 %, medians 1.08 and 0.78, best/worst
  0.07/5.57 and 0.07/5.00, a four-complex gap, selection misses exactly
  {1H23, 1SLN, 2D1O, 3JVS} and search failures exactly {1OS0, 3AG9} - 4.1 and
  4.2 as printed, from the pose files rather than from the stored summary.
* **`B <= C` holds on all 287 poses that carry a value**, zero violations. It is forced for a fixed
  molecule pair, so a violation would have been a bug in this harness. It does
  **not** police B against D, whose molecules differ.
* **PR #298 derived the same figures independently** - 48.6 % (17/35), 71.4 %
  (25/35), the same two intervals, medians 2.81 and 1.28 A, best/worst
  0.23/9.26 A - with its own scorer, as did `accuracy-oversight` with a third and
  with SciPy's inverse beta in place of the house estimator. That rules out an
  arithmetic or symmetry-perception error in any one implementation. It is **not**
  three measurements: all three read the same stored 2026-12-28 ensemble, so it
  is one measurement read three times, and a fault in the ensemble would be
  invisible to all of them.
* **The interval is the house estimator itself**, `pose_levers.clopper_pearson_interval`,
  not a second implementation of it; cross-checked on nine counts including the
  three this page already prints (54.4-93.9 at 15/19, 66.4-93.4 at 29/35,
  80.8-99.3 at 33/35) and the edges 0/35 and 35/35.
* **Every complex has a template.** Shown able to report a gap: a doctored copy
  with two entries nulled flags exactly those two.
* **Not demonstrated, and so not claimed:** nothing here tests whether preparing
  the same receptor twice gives the same receptor (4.3's gate zero), and nothing
  here is a second *sample*. Two readings of one stored ensemble are one
  measurement read twice, however the second reading is coded.

#### What this section is not

* **It is a tuning number twice over.** The 36 are the tuning subset, and **19 of
  them are the complexes the published figure is measured on** - verified against
  `casf2013_pose_v1_split.json` and the published set file, where the only
  published id outside the tuning half is 1A30, which carries no drug-like ligand
  and is unscored. So this headroom is not independent evidence about the
  published accuracy; it is the same complexes seen a second way. 1A30 aside,
  every pass and every miss below has already influenced this code.
* 35 complexes of 36, across **13 protein systems**. 1Q8U produced no RMSD under
  any of the three paths and is named rather than scored as a failure, exactly as
  in 4.1. The interval treats 35 correlated complexes as 35 independent trials
  and is therefore narrower than the evidence supports, by an amount this page
  does not know - the same caveat 4.1 states, unchanged.
* **The oracle is not an achievable accuracy.** It reads the answer. It bounds
  selection from above and says nothing about whether any real scoring function
  can tell those poses apart.
* **No lever is adopted and no shipped default changes here.** Consensus
  rescoring and validity filtering are still the two policies that would have to
  recover some part of those eight complexes, and they were measured separately
  from this page.
* The held-out 58 remain **UNMEASURED**.

#### Per-complex, under `CalcRMS` with template bond orders

RMSDs in angstrom; centroid gap in brackets; `top-1 under B` and `best under B`
are the withdrawn metric on the identical pose, for comparison. Rows are
generated from the committed JSON, not transcribed.

| PDB | Ligand | Heavy | Poses | top-1 RMSD (centroid gap) | best pose RMSD, at mode (centroid gap) | oracle gap | top-1 under B | best under B | verdict |
|---|---|---|---:|---|---|---:|---:|---:|---|
| `10GS` | VWW | 33 | 9 | 2.92 (1.47) | 1.29 at **9** (0.34) | 1.64 | 1.88 | 0.97 | selection miss |
| `1BCU` | PRL | 16 | 9 | 0.50 (0.41) | 0.49 at **2** (0.40) | 0.02 | 0.07 | 0.07 | pass |
| `1E66` | HUX | 21 | 1 | 0.56 (0.29) | 0.56 at **1** (0.29) | 0.00 | 0.23 | 0.23 | pass |
| `1F8B` | DAN | 20 | 9 | 4.77 (0.60) | 4.09 at **3** (0.87) | 0.68 | 1.08 | 0.49 | search failure |
| `1F8C` | 4AM | 20 | 9 | 4.75 (1.08) | 2.66 at **5** (0.12) | 2.08 | 1.95 | 1.54 | search failure |
| `1F8D` | 9AM | 20 | 9 | 4.76 (0.56) | 4.10 at **3** (0.92) | 0.66 | 1.07 | 0.56 | search failure |
| `1GPK` | HUP | 18 | 8 | 0.35 (0.23) | 0.35 at **1** (0.23) | 0.00 | 0.19 | 0.19 | pass |
| `1H23` | E12 | 36 | 9 | 4.52 (0.61) | 1.28 at **9** (0.11) | 3.25 | 3.91 | 1.10 | selection miss |
| `1HFS` | L04 | 52 | 9 | 1.29 (0.26) | 0.83 at **4** (0.20) | 0.46 | 1.21 | 0.78 | pass |
| `1HNN` | SAH | 26 | 8 | 1.24 (0.23) | 1.24 at **1** (0.23) | 0.00 | 1.13 | 1.13 | pass |
| `1LOL` | XMP | 24 | 9 | 2.81 (1.76) | 1.57 at **4** (0.47) | 1.24 | 1.20 | 1.00 | selection miss |
| `1LOQ` | U5P | 21 | 9 | 5.34 (2.22) | 1.99 at **7** (1.14) | 3.35 | 1.56 | 1.37 | selection miss |
| `1LOR` | BMP | 22 | 9 | 1.33 (0.66) | 1.33 at **1** (0.66) | 0.00 | 0.52 | 0.52 | pass |
| `1NVQ` | UCN | 36 | 3 | 0.23 (0.19) | 0.23 at **1** (0.19) | 0.00 | 0.13 | 0.13 | pass |
| `1O3F` | 696 | 25 | 9 | 1.34 (0.65) | 0.51 at **2** (0.30) | 0.83 | 0.59 | 0.33 | pass |
| `1OS0` | 0PQ | 35 | 9 | 6.46 (3.35) | 6.06 at **5** (3.15) | 0.40 | 2.86 | 2.58 | search failure |
| `1OYT` | FSN | 30 | 9 | 1.65 (0.97) | 1.65 at **1** (0.97) | 0.00 | 1.20 | 1.20 | pass |
| `1PS3` | KIF | 16 | 9 | 5.82 (4.56) | 5.22 at **7** (3.55) | 0.60 | 1.06 | 0.86 | search failure |
| `1Q8T` | Y27 | 18 | 9 | 7.64 (1.05) | 1.10 at **6** (0.49) | 6.54 | 1.08 | 0.75 | selection miss |
| `1Q8U` | H52 | 22 | 9 | n/a | n/a | n/a | n/a | n/a | no RMSD on any pose |
| `1SLN` | 8MI | 35 | 9 | 7.82 (3.26) | 1.59 at **7** (0.43) | 6.22 | 2.02 | 1.35 | selection miss |
| `1YC1` | 4BC | 27 | 9 | 0.48 (0.24) | 0.48 at **1** (0.24) | 0.00 | 0.34 | 0.34 | pass |
| `2BRB` | PFQ | 25 | 8 | 5.66 (3.31) | 1.19 at **2** (1.09) | 4.47 | 0.98 | 0.38 | selection miss |
| `2D1O` | FA4 | 33 | 9 | 3.02 (1.30) | 1.19 at **9** (0.55) | 1.83 | 2.48 | 1.00 | selection miss |
| `2G70` | SAM | 27 | 9 | 1.07 (0.54) | 1.07 at **1** (0.54) | 0.00 | 0.93 | 0.93 | pass |
| `2GSS` | EAA | 19 | 9 | 3.15 (1.89) | 3.04 at **5** (2.13) | 0.11 | 1.84 | 0.68 | search failure |
| `2OBF` | SAH | 26 | 6 | 1.52 (0.42) | 1.52 at **1** (0.42) | 0.00 | 1.33 | 1.33 | pass |
| `2XDL` | 2DL | 16 | 9 | 0.94 (0.40) | 0.94 at **1** (0.40) | 0.00 | 0.62 | 0.56 | pass |
| `2YKI` | YKI | 34 | 2 | 0.95 (0.57) | 0.95 at **1** (0.57) | 0.00 | 0.48 | 0.48 | pass |
| `3AG9` | A02 | 67 | 9 | 9.26 (4.92) | 8.93 at **7** (4.11) | 0.33 | 5.57 | 5.00 | search failure |
| `3D4Z` | GIM | 14 | 9 | 7.14 (5.76) | 4.69 at **2** (3.13) | 2.45 | 1.05 | 0.94 | search failure |
| `3EJR` | HN4 | 25 | 9 | 8.10 (3.75) | 5.15 at **2** (3.96) | 2.95 | 1.67 | 0.86 | search failure |
| `3FCQ` | M3S | 14 | 9 | 0.75 (0.51) | 0.75 at **1** (0.51) | 0.00 | 0.52 | 0.27 | pass |
| `3JVS` | AGY | 30 | 9 | 3.96 (1.47) | 2.75 at **4** (1.05) | 1.21 | 2.25 | 1.68 | search failure |
| `3UTU` | 1TS | 47 | 8 | 1.08 (0.63) | 1.08 at **1** (0.63) | 0.00 | 0.68 | 0.68 | pass |
| `4TMN` | 0PK | 36 | 9 | 0.81 (0.15) | 0.81 at **1** (0.15) | 0.00 | 0.70 | 0.70 | pass |

Raw per-pose data for all three columns, the centroid gaps, the two probes and
the scored output are committed at
[`docs/validation/2026-12-30-levers-metric/`](../validation/2026-12-30-levers-metric/).

### 4.7 What this arm does not say

* Nothing here is a held-out number. The held-out 58 remain **UNMEASURED**.
* No lever has been adopted and no shipped default is changed by this branch.
* Consensus rescoring and validity filtering were measured after this arm, in
  PR #298, and convert nothing; what follows describes this arm only. They are
  **unmeasured on this arm**, not
  ineffective (4.1).
* The published figure is untouched by this arm. But the subsets are **not
  disjoint**: 19 of these 36 complexes are the ones the published figure is
  measured on (4.6 verifies this against the split file), so nothing here is
  independent evidence about it. The 17/19 in 4.3 is a reproduction check on
  those complexes, not a new published figure.
* The earlier wording of this bullet said "36 complexes, 29 protein systems".
  **The 29 is withdrawn as a slip**: the split file and 4.1 both give the tuning
  half as 13 protein systems, which is the number that makes 4.1's independence
  caveat read correctly. 29 appears nowhere else and nothing was derived from it.

<!-- RESULTS:END -->
