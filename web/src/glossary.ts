/** Compact glossary for the sidebar (mirrors Streamlit GLOSSARY_MARKDOWN; kept for rollback parity). */

export const GLOSSARY_ROWS: Array<{ term: string; meaning: string }> = [
  {
    term: "Docking Station",
    meaning: "Isolated project workspace with its own proteins, ligands, and results",
  },
  {
    term: "Target name",
    meaning: "Folder label for one receptor's results (not a PDB code)",
  },
  {
    term: "PDB ID",
    meaning: "4-letter code to download a structure from RCSB (e.g. 6WV3)",
  },
  {
    term: "Chain",
    meaning: "Protein chain letter in a PDB file (A, B, C…)",
  },
  {
    term: "Multi-chain docking",
    meaning:
      "Include two or more chains when the binding site spans an interface — set in Setup → Grid & pockets → Advanced",
  },
  {
    term: "SMILES",
    meaning: "Text encoding of a molecule's structure",
  },
  {
    term: "Exhaustiveness",
    meaning: "How thoroughly Vina searches for binding poses",
  },
  {
    term: "PLIP",
    meaning: "Tool that lists hydrogen bonds and contacts with the protein",
  },
  {
    term: "ADMET",
    meaning: "Absorption, distribution, metabolism, excretion, toxicity flags",
  },
  {
    term: "Docking box",
    meaning: "3D region where the ligand is allowed to bind",
  },
];

export type OnboardingFlags = {
  has_ligands: boolean;
  has_active_ligands: boolean;
  has_targets: boolean;
  has_active_targets: boolean;
  dry_run_ok: boolean;
  has_summary: boolean;
  has_export: boolean;
};

export type ChecklistItem = {
  label: string;
  done: boolean;
  hint: string;
  section: "setup" | "after";
};

export function buildOnboardingChecklist(
  flags: OnboardingFlags,
  hasStation: boolean,
): ChecklistItem[] {
  return [
    {
      label: "Create a project",
      done: hasStation,
      hint: "Projects → Create",
      section: "setup",
    },
    {
      label: "Add at least one ligand",
      done: flags.has_ligands,
      hint: "Ligands",
      section: "setup",
    },
    {
      label: "Enable an active ligand",
      done: flags.has_active_ligands,
      hint: "Check Active in ligand table",
      section: "setup",
    },
    {
      label: "Configure a target protein",
      done: flags.has_targets,
      hint: "Setup",
      section: "setup",
    },
    {
      label: "Enable an active target",
      done: flags.has_active_targets,
      hint: "Check Active in receptor table",
      section: "setup",
    },
    {
      label: "Run validation or dry-run",
      done: flags.dry_run_ok,
      hint: "Run → Dry-run",
      section: "setup",
    },
    {
      label: "Complete a docking run",
      done: flags.has_summary,
      hint: "Run",
      section: "after",
    },
    {
      label: "Export CSV or PDF report",
      done: flags.has_export,
      hint: "Download & reports",
      section: "after",
    },
  ];
}
