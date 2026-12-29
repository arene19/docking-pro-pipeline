/**
 * Display metadata for the derived ranking columns.
 *
 * Mirrored by hand from the registry in
 * `src/docking_pro/export/derived_columns.py` - that module is the source of
 * truth; this file only carries what the browser needs (label, units, sort
 * direction, caption). `tests/test_derived_columns.py` asserts the two stay in
 * sync, so a new registry entry fails the Python suite until it is added here.
 */

export type SortDirection = "higher_is_better" | "lower_is_better" | "none";

export interface DerivedColumnMeta {
  /** Export column name, as it arrives in the API results payload. */
  name: string;
  label: string;
  shortLabel: string;
  units: string;
  sort: SortDirection;
  /** The honest caption this column must carry wherever it is shown. */
  caption: string;
  numeric: boolean;
}

export const DERIVED_COLUMNS_TITLE =
  "Derived ranking columns";

export const DERIVED_COLUMNS_SUMMARY =
  "Derived columns are computed from the docking score and from the exported structures, never measured. Size-normalised scores correct for the heavy-atom bias in raw docking scores; they do not make a score an affinity.";

export const DERIVED_COLUMNS: DerivedColumnMeta[] = [
  {
    name: "Heavy_Atom_Count",
    label: "Heavy atoms",
    shortLabel: "HA",
    units: "atoms",
    sort: "none",
    caption:
      "Heavy_Atom_Count is the number of non-hydrogen atoms in the exported SMILES. It is the denominator of ligand efficiency and the variable raw docking scores scale with \u2014 a hit list sorted on score alone is largely sorted on this column.",
    numeric: true,
  },
  {
    name: "Score_Derived_LE_kcal_per_HA",
    label: "Ligand efficiency (score-derived)",
    shortLabel: "LE (score)",
    units: "kcal/mol per heavy atom",
    sort: "higher_is_better",
    caption:
      "Score_Derived_LE_kcal_per_HA = -(docking score) / Heavy_Atom_Count. This is a size-normalised DOCKING SCORE, not a measured ligand efficiency: a Vina or Vinardo score is a ranking proxy, not an experimental binding free energy, so this number is not assay-derived and must not be compared with published LE values from measured affinities. Comparable only within one scoring engine (see Efficiency_Basis).",
    numeric: true,
  },
  {
    name: "Pose_Valid",
    label: "Pose physically valid",
    shortLabel: "Pose OK",
    units: "",
    sort: "none",
    caption:
      "Pose_Valid is False when the top-ranked pose failed a physical-validity check (ligand geometry, internal or receptor steric clash, stereochemistry, or search-box containment), True when every check that ran passed, and BLANK when the pose was not checked \u2014 blank is not a pass. A physically valid pose can still be the wrong pose: these checks say the geometry is possible, not that the binding mode is right. Failing poses are marked, never removed from the results.",
    numeric: false,
  },
  {
    name: "Pose_Validity_Failures",
    label: "Pose validity failures",
    shortLabel: "Pose fails",
    units: "",
    sort: "none",
    caption:
      "Pose_Validity_Failures names the checks the top-ranked pose failed, semicolon-separated as 'failed: <name>', and is blank when none failed. Where a check could not be run it is listed as 'not checked: <name>' rather than omitted, so a gap in what was verified is visible on the row itself.",
    numeric: false,
  },
  {
    name: "Pose_Strain_kcal_mol",
    label: "Pose strain (heuristic)",
    shortLabel: "Strain",
    units: "kcal/mol (heuristic)",
    sort: "lower_is_better",
    caption:
      "Pose_Strain_kcal_mol is a HEURISTIC force-field estimate, not a measurement: the MMFF94s (or UFF) energy of the docked conformer minus the energy of the same conformer after local relaxation. It is a lower bound on true torsional strain (the relaxed reference is the nearest local minimum, not the global one), it is not comparable between ligands of different size, and it is deliberately NOT part of the Pose_Valid verdict. High strain is a reason to look at a pose, not a reason to reject it.",
    numeric: true,
  },
  {
    name: "Score_Derived_LipE",
    label: "LipE / LLE (score-derived)",
    shortLabel: "LipE (score)",
    units: "log units (score-derived)",
    sort: "higher_is_better",
    caption:
      "Score_Derived_LipE = -(docking score) - LogP. Score-derived lipophilic efficiency, not an assay-derived LipE/LLE: the potency term is a docking score rather than a measured pIC50, and LogP is RDKit's computed Crippen cLogP, not a measured logD. The cLogP is computed on the parent compound as supplied, not on the pH-7.4 species that was docked; Efficiency_Basis names the molecule on every row, because ranking on a cLogP taken from the ionised form raises the LipE of every ionisable compound and leaves neutral ones alone. Blank when the export carries no LogP \u2014 the Academic tier does not export the ADMET profile \u2014 and Efficiency_Basis says so on the row.",
    numeric: true,
  },
  {
    name: "Score_Derived_BEI",
    label: "BEI (score-derived)",
    shortLabel: "BEI (score)",
    units: "per kDa (score-derived)",
    sort: "higher_is_better",
    caption:
      "Score_Derived_BEI = 1000 x pKd_proxy / MW, where pKd_proxy = -(docking score) / 1.3642 (dG = -1.3642 x pKd at 298.15 K). Conventional BEI uses a MEASURED pIC50/pKd; this column substitutes the docking score for it and therefore inherits every limitation of that score. It is not a measured BEI and cannot be compared with published BEI values. The MW is the parent compound's as supplied, not the docked species' \u2014 Efficiency_Basis names the molecule on every row. Blank when the export carries no MW \u2014 the Academic tier does not export the ADMET profile \u2014 and Efficiency_Basis says so on the row.",
    numeric: true,
  },
  {
    name: "Efficiency_Basis",
    label: "Efficiency basis",
    shortLabel: "Basis",
    units: "",
    sort: "none",
    caption:
      "Efficiency_Basis names the score the efficiency columns on this row were computed from, the descriptors they were missing, and the molecule MW and LogP describe \u2014 the parent compound as supplied, the prepared species as docked, or unrecorded. Vina, Vinardo and GNINA scores sit on different scales, so efficiency values from different engines are not comparable. Blank efficiency cells mean either that the row is ranked on a score that is not in kcal/mol (GNINA CNN affinity) or that the export carries no MW/LogP for it; this column says which.",
    numeric: false,
  },
  {
    name: "Murcko_Scaffold",
    label: "Murcko scaffold",
    shortLabel: "Scaffold",
    units: "",
    sort: "none",
    caption:
      "Murcko_Scaffold is the Bemis-Murcko scaffold (ring systems plus the linkers between them, side chains removed) computed by RDKit from the compound's parent SMILES, so protomers, tautomers and stereoisomers inherit the parent's scaffold. It is a STRUCTURAL GROUPING, not a medicinal-chemistry series definition: compounds a chemist would call one series can carry different scaffolds, and unrelated compounds can share one. 'ACYCLIC (no ring system)' means the ligand has no ring at all; a blank cell means the SMILES could not be read.",
    numeric: false,
  },
  {
    name: "Scaffold_Cluster_ID",
    label: "Scaffold cluster",
    shortLabel: "Cluster",
    units: "",
    sort: "none",
    caption:
      "Scaffold_Cluster_ID groups the exported rows by Butina clustering of Morgan fingerprints (radius 2, 2048 bits) at Tanimoto 0.6. That cutoff is a CONVENTION, not a threshold of biological meaning, and Tanimoto similarity is fingerprint-dependent: a different fingerprint or radius gives different clusters. Cluster 1 is the largest, and IDs are assigned by size then canonical SMILES so re-exporting the same compounds gives the same IDs. Blank when the SMILES could not be read, when the row is not part of an exported list, or when the library exceeds the clustering size cap.",
    numeric: true,
  },
  {
    name: "Cluster_Size",
    label: "Cluster size",
    shortLabel: "Cl. size",
    units: "rows",
    sort: "none",
    caption:
      "Cluster_Size is how many of THE EXPORTED ROWS share this row's fingerprint cluster - a property of the list in front of you, not of the compound. A large value means the hit list is repeating one chemotype, so it changes when the export scope or the filters change. Blank wherever Scaffold_Cluster_ID is blank.",
    numeric: true,
  },
  {
    name: "Tanimoto_To_Reference",
    label: "Tanimoto to reference ligand",
    shortLabel: "Tc ref",
    units: "Tanimoto (0-1)",
    sort: "none",
    caption:
      "Tanimoto_To_Reference is Morgan (radius 2, 2048 bits) Tanimoto similarity to the target's reference / co-crystal ligand: 1.0 is that ligand itself, so a high value means the hit rediscovers the known binder rather than finding a novel chemotype. Neither direction is 'better' - it is a novelty readout, not a ranking metric. Similarity is fingerprint-dependent and says nothing about shared activity. Blank when no reference ligand is configured for the target (receptors.<target>.reference_ligand_smiles, or a native_ligand_resname this app ships a structure for).",
    numeric: true,
  },
];

const BY_NAME = new Map(DERIVED_COLUMNS.map((c) => [c.name, c]));

/** Registry metadata for one export column, or undefined when it is not derived. */
export function derivedColumn(name: string): DerivedColumnMeta | undefined {
  return BY_NAME.get(name);
}

export const LIGAND_EFFICIENCY_COLUMN = "Score_Derived_LE_kcal_per_HA";
export const POSE_VALID_COLUMN = "Pose_Valid";
export const POSE_VALIDITY_FAILURES_COLUMN = "Pose_Validity_Failures";
export const POSE_STRAIN_COLUMN = "Pose_Strain_kcal_mol";
export const HEAVY_ATOM_COLUMN = "Heavy_Atom_Count";
export const SCORE_COLUMN = "Docking_Score_kcal_mol";
export const SCORING_ENGINE_COLUMN = "Scoring_Engine";
/**
 * Columns computed FROM the docking score carry this prefix, which is why it
 * also marks the columns whose values are only comparable within one scoring
 * function. A derived column without it (a pose RMSD, a scaffold id) is
 * engine-independent and may be sorted across engines freely.
 */
export const SCORE_DERIVED_PREFIX = "Score_Derived_";

/** GNINA's CNN affinity, which `Docking_Score_kcal_mol` also holds when the run ranks on it. */
export const CNN_AFFINITY_COLUMN = "CNN_Affinity_pK";

/** The derived columns a chemist should see in the hit table, in registry order. */
export function derivedColumnNames(): string[] {
  return DERIVED_COLUMNS.map((c) => c.name);
}
