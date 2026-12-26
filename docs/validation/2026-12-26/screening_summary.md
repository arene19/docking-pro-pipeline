# Screening-power benchmark — pdb_ccd_screen_v1

- Completed: 2026-12-26T21:37:25.995738+00:00
- Targets: 3
- Engines: vina
- Score column: auto (first of best_affinity, score, Docking_Score_kcal_mol, consensus_score, best_cnn_affinity present)
- Wall clock: 86117.1 s

## Per target

| Target | Engine | Scored | Actives | ROC-AUC | EF@1% | EF@5% | BEDROC(a=20) | random BEDROC | s/compound |
|---|---|---|---|---|---|---|---|---|---|
| ca2 | vina | 456/457 | 20 | 0.481 | 0.00 | 0.00 | 0.035 | 0.075 | 23.8 |
| cdk2 | vina | 483/484 | 20 | 0.633 | 0.00 | 0.97 | 0.066 | 0.074 | 21.9 |
| thrombin | vina | 475/475 | 20 | 0.660 | 4.75 | 0.99 | 0.159 | 0.074 | 42.4 |

## Across targets

| Engine | Targets | Mean AUC | Worst AUC | Mean EF@1% | Worst EF@1% | Mean EF@5% | Mean BEDROC |
|---|---|---|---|---|---|---|---|
| vina | 3/3 | 0.591 | 0.481 | 1.58 | 0.00 | 0.65 | 0.087 |

## Compounds that never produced a score

| Target | Engine | Unscored actives | Unscored decoys |
|---|---|---|---|
| ca2 | vina | 0 | 1 |
| cdk2 | vina | 0 | 1 |

These are counted, not dropped: the metrics above are over scored compounds, and an actives-biased failure rate would flatter them.

## What 'active' and 'decoy' mean here

- **active**: A drug-like chemical component observed co-crystallised with this target in at least one PDB entry. Demonstrated binder; NO affinity threshold is applied, and the set is biased towards ligands that crystallise well.
- **decoy**: A drug-like chemical component never observed with this target nor with any protein in the target's EC class, property-matched to an active and below ECFP4 Tanimoto 0.35 to every active. PRESUMED inactive, not measured inactive: unlabelled true binders depress the measured enrichment, so the number is conservative.
- **property_matching**: Each decoy matches its active within MW +/-25.0 Da, cLogP +/-1.0, rotatable bonds +/-2, HBD +/-1, HBA +/-2, and net formal charge exactly equal. RDKit descriptors (Descriptors.MolWt, Crippen.MolLogP, rdMolDescriptors.CalcNumRotatableBonds/CalcNumHBD/CalcNumHBA, Chem.GetFormalCharge).
- **not_dude**: This is NOT DUD-E and NOT LIT-PCBA. It is smaller, its decoys come from the PDB rather than from purchasable chemical space, and its numbers must not be compared with published DUD-E numbers.

Set licence: CC0 1.0 Universal (public domain dedication). wwPDB released all PDB data, the Chemical Component Dictionary included, under CC0 in 2023: https://www.wwpdb.org/about/usage-policies
