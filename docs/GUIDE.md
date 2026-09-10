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
