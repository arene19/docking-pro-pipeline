# First-run guide

Start with a **holo** structure that has a drug-like co-crystal ligand.

## Recommended first target

Use **VKORC1 / 6WV3** (native ligand `SWF`, S-warfarin). That pocket is the
teaching example for grid, redock, and pharmacophore checks.

**Do not start with 1MBN myoglobin.** Myoglobin has a heme cofactor and no
drug-like native ligand. A Vina score near −7 kcal/mol on that protein is not
evidence that a compound binds.

Physiological pH is configured as `workflow.physiological_ph` (default 7.4).
There is no v1 pH slider in the UI.

## Resource limits

Customer compose caps the API container at **4G RAM**. GPU compose uses an
**8G** cap when enabled. Large libraries or ensemble screens may need those
limits raised on the host.

## Ranking honesty

Default Results/export scope is **Comparable setup**. All runs is inspection
only. Docking scores are ranking scores, not measured affinities or ΔG.

### Do not rank on raw score alone

A Vina or Vinardo score grows more negative as a ligand grows, so the top of a
list sorted on **Docking score** is largely the library's largest compounds.
Every export and the Results table therefore carry size-normalised columns
beside the score, in all tiers:

| Column | Definition | Better |
| --- | --- | --- |
| `Heavy_Atom_Count` | non-hydrogen atoms in the exported SMILES | — |
| `Score_Derived_LE_kcal_per_HA` | −score / heavy atoms | higher |
| `Score_Derived_LipE` | −score − cLogP | higher |
| `Score_Derived_BEI` | 1000 × (−score / 1.3642) / MW | higher |
| `Efficiency_Basis` | which score the row's metrics came from, and which descriptors were missing | — |

`Heavy_Atom_Count` and `Score_Derived_LE_kcal_per_HA` need only the docking
score and the SMILES, so they are filled on **every tier**, including Academic.
`Score_Derived_LipE` and `Score_Derived_BEI` additionally need LogP and MW,
which come from the ADMET profile (Pro+); on Academic those two cells are blank
rather than guessed, and `Efficiency_Basis` says so on the row. The export layer
does not recompute those descriptors from the SMILES: that would put two
differently-sourced numbers under one header and re-implement a licensed feature
to get around its own gate. Little ranking information is lost either way — BEI
is close to collinear with LE, since molecular weight runs at roughly 13–14 ×
heavy-atom count across drug-like space.

These are **size-normalised docking scores, not measured ligand efficiencies**
— the potency term is a docking score, not an assay result, so they cannot be
compared with published LE/LipE/BEI values. They are computed only from a
kcal/mol score, and never compared across engines.

Which rows qualify is decided **per row, not per engine**. Vina and Vinardo rows
qualify. So does a GNINA run with CNN scoring off (**Vina only — classic
scoring, no AI**, and any tier without the GNINA feature): such a run ranks on
the Vina affinity GNINA still reports, which is a genuine kcal/mol score, so its
efficiency columns are filled and `Efficiency_Basis` names it. Only rows actually
ranked on the CNN affinity — a predicted pK, not an energy — are left blank,
with the reason on the row.

### Do not order five compounds that are one idea

A 5,000-compound screen ranked on score routinely returns a top-50 that is
twenty analogues of one chemotype. Every export and the Results table carry two
grouping columns beside the score, in all tiers:

| Column | Definition | Read it as |
| --- | --- | --- |
| `Murcko_Scaffold` | RDKit Bemis–Murcko scaffold of the **parent** SMILES | a structural grouping, not a series |
| `Scaffold_Cluster_ID` | Butina cluster of Morgan r2/2048 fingerprints at Tanimoto 0.6 | cluster 1 is the largest; IDs are stable across re-exports |
| `Cluster_Size` | how many **exported rows** share that cluster | changes with the export scope |
| `Tanimoto_To_Reference` | similarity to the target's reference / co-crystal ligand | 1.0 is that ligand itself — a novelty readout, not a score |

**Results → Overview** opens with the chemotype diversity card: distinct
scaffolds overall and in the top 1% and 5%, the size of the largest cluster,
and — when the top 10 collapses to three scaffolds or fewer — the line "your
top 10 is really N ideas", with a button that switches the Hits tab to the
diverse top-N view.

**Results → Hits → Chemotype diversity** sets what the table shows: every
ranked row, or a diverse top-N taking at most N rows per scaffold (or per
cluster) before a second comes from any. It re-selects and never re-ranks, so
the order you sorted on is kept inside each group. The same panel lists the
chemotypes themselves, biggest group first, with the best-scoring member of
each.

Pro adds the **cluster-aware export**: the same selection as a CSV, so the
purchasing list is diversified before it reaches a spreadsheet. The file's
comment header says how many rows the selection left out; the full ranking is
the ordinary results CSV. The columns and the summary are not gated — a hit
list that is secretly three ideas is a correctness problem with the ranking,
not a premium view of it.

A ligand with no ring system reads `ACYCLIC (no ring system)` rather than a
blank, and an unparseable SMILES is the only thing that leaves these cells
empty. Above 5,000 distinct compounds the clustering layer is skipped (the
pairwise distance matrix is O(n²)) and the scaffold column carries the grouping
on its own.

**Results → Analysis** plots docking score against heavy-atom count with a
fitted trend and the run's Pearson r.

**When score tracks size strongly in your run (r ≤ −0.5), the Hits tab opens
sorted by ligand efficiency**, and says so in a banner with **Back to score
order** beside it. That is a measurement of your run, not a blanket preference:
where score does not track size, the table opens in the API's own engine-aware
score order as before. Clicking a sorted header a third time also restores it,
and once you have picked an order yourself it stays picked.

**Exports are not re-ordered.** The CSV, Excel, PDF, medchem pack and the API's
first page all still come back in score order. That order is what customers
order compounds off, and the same ranking also decides which pose represents a
compound in hit counts and which compounds reach PLIP analysis — so it is left
alone, and the size-normalised columns travel beside it.

Sorting a table that holds rows from two engines by an efficiency column is
warned about in place: Vina and Vinardo scores sit on different scales, so the
top of such a list mixes values that are not comparable. The sort is not
blocked — comparing within one engine is still fine — but it is never silent.

Practical reading: read both orders. A compound that is top-10 on raw score and
on LE is worth more of your attention than one that is top-10 on either alone.
An efficiency sort tilts the other way from a score sort: it favours small
compounds, and a fragment at the top of it is not automatically what to make
next.

### Is the pose even possible?

A score says nothing about whether the geometry it scored can exist. Vina will
return a ligand folded through itself, with a distorted bond, a buckled
aromatic ring, an inverted stereocentre, overlapping the protein, or sitting
half outside the search box — and score it respectably. So every top-ranked
pose is checked, on every tier:

| Column | What it says |
| --- | --- |
| `Pose_Valid` | `True` when every check that ran passed, `False` when one failed, **blank when the pose was not checked** |
| `Pose_Validity_Failures` | which checks failed (`failed: <name>`), and which could not be run (`not checked: <name>`) |
| `Pose_Strain_kcal_mol` | heuristic torsional strain — reported, never part of the verdict |

The checks are: bond lengths, bond angles, aromatic-ring planarity, double-bond
planarity, saturated-ring puckering and internal steric clash (all from
PoseBusters); steric clash with the receptor; stereochemistry against the input
SMILES; and containment in the search box.

Three things to know about how to read them.

**A failing pose is marked, not removed.** It stays in the hit list, the export,
the figures and the report, carrying `PHYSICALLY IMPLAUSIBLE POSE` and the names
of the checks it failed. You may well want to look at *why* it failed, and a
result silently dropped is worse than a bad one shown. The **Results → Overview**
card says how many failed ("3 of 50 top poses fail physical validity") and names
them; the hits table, the ligand drawer and the 3D viewer badge each row; the
figures glyph the compound and say so in the caption; the ChimeraX script draws
the marker over the scene and colours the ligand red; the PDF has its own
section.

**A valid pose can still be the wrong pose.** Passing means the geometry is
possible — not that the binding mode is right, not that the ligand binds at all,
and not that it binds in this site. `Pose_Valid` is a floor, not evidence.
[docs/VALIDATION_CHECKLIST.md](VALIDATION_CHECKLIST.md) says what to do about
each failure.

**Blank is not a pass.** An empty `Pose_Valid` means nothing was checked: a run
that predates this feature, a ligand whose SMILES the run did not record (bond
orders cannot be recovered from a PDB file, and the geometry checks need them),
or a pose file that could not be read. It is drawn in grey and says "Pose not
checked" rather than looking like a tick.

### Metalloproteins: keep the metal

Receptor prep removes metals and cofactors **by default**. For a metalloprotein
that is the wrong pocket before any pose is scored, and no pose check can repair
it. Tick **"Keep metals and cofactors"** in Setup → the receptor's advanced
fields (equivalent to setting both *Ions / metals* and *Other heteroatoms* to
*Keep*; those dropdowns still win where you set them explicitly). Waters are a
separate choice, and buffers and cryoprotectants are always removed.

The receptor-clash check is metal-aware, so a genuine coordination contact
(1.7-3.0 A from a receptor metal to a ligand N/O/S/P/halogen) is not reported as
a clash. Closer than 1.7 A it is a clash regardless.
