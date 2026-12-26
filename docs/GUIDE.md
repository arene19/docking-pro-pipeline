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
| `Efficiency_Basis` | which engine the row's metrics came from | — |

`Heavy_Atom_Count` and `Score_Derived_LE_kcal_per_HA` need only the docking
score and the SMILES, so they are filled on **every tier**, including Academic.
`Score_Derived_LipE` and `Score_Derived_BEI` additionally need LogP and MW,
which come from the ADMET profile (Pro+); on Academic those two cells are
blank rather than guessed.

These are **size-normalised docking scores, not measured ligand efficiencies**
— the potency term is a docking score, not an assay result, so they cannot be
compared with published LE/LipE/BEI values. They are computed only for kcal/mol
engines (Vina, Vinardo) and never across engines; GNINA rows leave them blank
and say so in `Efficiency_Basis`.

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
fitted trend and the run's Pearson r. When score tracks size strongly (r ≤
−0.5) the Hits tab shows a banner with a one-click **Sort by ligand
efficiency**. The default order is still the engine-aware score order the API
sends; clicking a sorted header a third time, or **Back to score order**,
restores it.

Practical reading: shortlist on raw score, then re-read the same rows by LE.
A compound that is top-10 on both is worth more of your attention than one that
is top-10 on score alone.
