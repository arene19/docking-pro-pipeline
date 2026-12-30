# Redocking benchmark — casf2013_core_subset20

- Completed: 2026-12-30T10:11:33.818280+00:00
- Complexes in set: 20
- Engines: vina
- Success criterion: top-ranked pose RMSD < 2.0 A vs. the crystal pose
- Wall clock: 835.2 s
- Receptor prep: meeko 15, adfr 4
  - **This figure mixes receptor-preparation toolchains.** They are not equivalent: OpenBabel does not assign AutoDock atom types the way Meeko does, so a complex prepared by the fallback is not measuring the same pipeline as one prepared by Meeko.
- Protonation: pdbfixer 19

## Docking power

| Engine | Evaluated | Pass (<2 A) | Success rate | Median RMSD | Mean RMSD | Worst RMSD | Errors | No ligand |
|---|---|---|---|---|---|---|---|---|
| vina | 19/20 | 10 | 52.6% | 1.65 | 2.82 | 7.82 | 0 | 1 |

## Per-complex results

| PDB | Ligand | Engine | Prep | Status | RMSD (A) | Note |
|---|---|---|---|---|---|---|
| 10GS | VWW | vina | meeko | marginal | 2.92 | 2.92 Å vs. crystal VWW (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 1A30 | - | vina | - | no_native_ligand | - | No drug-like co-crystal ligand found (>= 12 heavy atoms, excluding solvent/buffer) |
| 1BCU | PRL | vina | meeko | pass | 0.50 | 0.50 Å vs. crystal PRL (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 1E66 | HUX | vina | adfr | pass | 0.56 | 0.57 Å vs. crystal HUX (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 1F8D | 9AM | vina | meeko | fail | 4.76 | 4.76 Å vs. crystal 9AM (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 1GPK | HUP | vina | adfr | pass | 0.35 | 0.35 Å vs. crystal HUP (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 1H23 | E12 | vina | adfr | fail | 4.52 | 4.52 Å vs. crystal E12 (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 1HFS | L04 | vina | meeko | pass | 1.29 | 1.29 Å vs. crystal L04 (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 1HNN | SAH | vina | adfr | pass | 1.24 | 1.24 Å vs. crystal SAH (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 1LOL | XMP | vina | meeko | marginal | 2.81 | 2.81 Å vs. crystal XMP (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 1NVQ | UCN | vina | meeko | pass | 0.23 | 0.23 Å vs. crystal UCN (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 1O3F | 696 | vina | meeko | pass | 1.34 | 1.34 Å vs. crystal 696 (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 1OYT | FSN | vina | meeko | pass | 1.65 | 1.65 Å vs. crystal FSN (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 1PS3 | KIF | vina | meeko | fail | 5.82 | 5.82 Å vs. crystal KIF (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 1Q8T | Y27 | vina | meeko | fail | 7.64 | 7.64 Å vs. crystal Y27 (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 1SLN | 8MI | vina | meeko | fail | 7.82 | 7.82 Å vs. crystal 8MI (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 1YC1 | 4BC | vina | meeko | pass | 0.48 | 0.48 Å vs. crystal 4BC (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 2BRB | PFQ | vina | meeko | fail | 5.66 | 5.66 Å vs. crystal PFQ (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 2GSS | EAA | vina | meeko | fail | 3.15 | 3.15 Å vs. crystal EAA (pass < 2.0 Å, marginal ≤ 3.0 Å) |
| 4TMN | 0PK | vina | meeko | pass | 0.81 | 0.81 Å vs. crystal 0PK (pass < 2.0 Å, marginal ≤ 3.0 Å) |
