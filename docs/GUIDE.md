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

**Results → Analysis** plots docking score against heavy-atom count with a
fitted trend and the run's Pearson r. When score tracks size strongly (r ≤
−0.5) the Hits tab shows a banner with a one-click **Sort by ligand
efficiency**. The default order is still the engine-aware score order the API
sends; clicking a sorted header a third time, or **Back to score order**,
restores it.

Practical reading: shortlist on raw score, then re-read the same rows by LE.
A compound that is top-10 on both is worth more of your attention than one that
is top-10 on score alone.
