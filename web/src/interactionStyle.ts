import type { PoseInteractionType } from "./api";

/** One look per contact type, shared by the 3D viewer and the 2D diagram. */
export const INTERACTION_STYLE: Record<
  PoseInteractionType,
  { label: string; color: string; dash: string; help: string }
> = {
  hbond: {
    label: "Hydrogen bond",
    color: "#2563eb",
    dash: "5 4",
    help: "Donor–acceptor pair within 4.1 Å (PLIP) with an acceptable angle.",
  },
  hydrophobic: {
    label: "Hydrophobic contact",
    color: "#65a30d",
    dash: "2 4",
    help: "Ligand carbon near a hydrophobic side-chain carbon (≤ 4.0 Å).",
  },
  pi_stacking: {
    label: "π-stacking",
    color: "#9333ea",
    dash: "8 3 2 3",
    help: "Aromatic ring centroids ≤ 5.5 Å, parallel or T-shaped.",
  },
  salt_bridge: {
    label: "Salt bridge",
    color: "#ea580c",
    dash: "10 4",
    help: "Oppositely charged groups ≤ 5.5 Å.",
  },
  halogen: {
    label: "Halogen bond",
    color: "#0891b2",
    dash: "3 3",
    help: "C–X···O/N contact (X = Cl, Br, I) ≤ 4.0 Å.",
  },
};

/** Always listed in the legend, present or not, so an absence is visible. */
export const CORE_INTERACTION_TYPES: PoseInteractionType[] = [
  "hbond",
  "hydrophobic",
  "pi_stacking",
  "salt_bridge",
];

export const ENGINE_LABEL: Record<string, string> = {
  plip: "Contacts computed by PLIP for this pose (same engine as the interaction table).",
  geometric:
    "Contacts computed by the built-in geometric rules (PLIP was not available for this pose). Distances follow PLIP's default limits.",
  none: "Contacts could not be computed for this pose.",
};

export const BOND_SOURCE_NOTE: Record<string, string | null> = {
  pdbqt_smiles: null,
  smiles_template: "Bond orders were matched to the ligand's SMILES from the project.",
  connectivity_only:
    "Bond orders were not stored with this pose, so the drawing shows connectivity only.",
};
