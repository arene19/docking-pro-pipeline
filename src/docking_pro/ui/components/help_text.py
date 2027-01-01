"""Centralized help text for Streamlit widget tooltips and glossary."""

HELP = {
    "station": (
        "A Docking Station is an isolated project folder. Each station keeps its own "
        "proteins, ligands, and results separate from other projects."
    ),
    "target_name": (
        "Short label for this protein target (e.g. VKORC1_Human). Used to name results "
        "folders and CSV files — pick something you will recognize later."
    ),
    "exhaustiveness": (
        "AutoDock Vina search depth. Higher values explore more poses but take longer. "
        "8 is a fast screening default; use 16–20 for routine work and 32+ for publication-grade scores."
    ),
    "num_modes": (
        "Maximum number of docked poses saved per ligand. More poses help compare "
        "binding modes but increase file size."
    ),
    "enable_plip": (
        "Run the Protein-Ligand Interaction Profiler after docking to record hydrogen "
        "bonds, hydrophobic contacts, and pi-stacking with receptor residues. "
        "Defaults off for faster runs — turn on for the interaction heatmap and PLIP cards, "
        "or use **Analyze missing PLIP interactions** on the Results tab after docking."
    ),
    "input_mode": (
        "Dock one compound at a time with a SMILES string, or upload a CSV file "
        "to screen many ligands sequentially. (Used on the Ligands tab.)"
    ),
    "receptor_source": (
        "Download a structure from RCSB using a 4-character PDB ID, or upload your "
        "own prepared PDB file."
    ),
    "pdb_id": (
        "Four-character RCSB Protein Data Bank identifier (e.g. 6WV3). "
        "Pre-stage PDB files in `proteins/raw/` for offline/air-gapped labs; use Dry-run validation to verify."
    ),
    "upload_pdb": (
        "Upload a receptor structure in PDB format. Waters and co-solvents are removed "
        "automatically during preparation."
    ),
    "reference_pdb_id": (
        "Optional label used for file naming when you upload a custom PDB. Does not "
        "trigger a download."
    ),
    "chain_mode": (
        "Which PDB chains to include in the receptor for docking. "
        "Single chain: one chain (most common, e.g. A only). "
        "Multiple chains: keep specific chains together (e.g. A, B) when the binding site "
        "spans an interface or a heterodimer. "
        "All chains: entire structure minus waters. "
        "Configure below under Grid box override → Advanced receptor fields, then Apply."
    ),
    "protein_chain": (
        "Chain letter from the PDB file (usually A, B, C). Used in Single chain mode only. "
        "For two chains together, switch Chain selection to Multiple chains."
    ),
    "protein_chains": (
        "Comma-separated chain IDs to keep together, e.g. A, B (no quotes). "
        "Use when the pocket spans two chains or a partner chain shapes the site. "
        "Select Multiple chains mode above, enter chains here, then click Apply grid & receptor overrides."
    ),
    "receptor_chain_column": (
        "Primary chain for quick edits in this table (Single chain mode). "
        "To dock with multiple chains (e.g. A and B), open Grid box override below → "
        "Advanced receptor fields → Chain selection → Multiple chains."
    ),
    "native_ligand_resname": (
        "Three-letter residue name of the co-crystal ligand in the PDB (e.g. SWF for "
        "warfarin in 6WV3). Used to auto-define the docking search box."
    ),
    "padding": (
        "Extra space (Angstroms) added around the co-crystal ligand when defining "
        "the docking search box."
    ),
    "flexible_residues": (
        "Receptor side-chains allowed to move during flexible docking, written as "
        "chain:residue (e.g. A:217, A:276). Leave empty for rigid receptor docking."
    ),
    "strip_disulfides": (
        "VKORC1 only: remove SSBOND records from 6WV3 to model the reduced enzyme "
        "(Cys185–Cys277 disulfide open). Use when comparing oxidized vs reduced VKORC1."
    ),
    "relax_sterics": (
        "VKORC1 only: short Open Babel UFF minimization after disulfide strip to relieve "
        "clashing sulfurs. Requires strip disulfides to be enabled first."
    ),
    "ligand_id": "Short unique name for this compound in results tables and exports.",
    "smiles": (
        "SMILES text describing the ligand structure. Example: aspirin is "
        "CC(=O)OC1=CC=CC=C1C(=O)O."
    ),
    "csv_upload": (
        "UTF-8 CSV with columns ligand_id and smiles (aliases: name/id for ligand_id). "
        "One compound per row; ligand_id must be unique. Duplicate SMILES with different "
        "IDs are allowed but flagged as warnings."
    ),
    "pose_selector": "Choose which docked pose to inspect in the 3D viewer.",
    "export_csv": "Download all docking scores, PLIP interactions, and ADMET flags as CSV.",
    "export_excel": "Download the same report as a formatted Excel spreadsheet.",
    "energy_range": "Energy window (kcal/mol) for reported Vina poses — poses within this range of the best score are kept.",
    "min_rmsd": "Minimum RMSD between saved poses (Angstroms) — removes redundant binding modes.",
    "num_conformers": "Number of 3D conformers generated per ligand before PDBQT conversion.",
    "n_cpu": "CPU cores for Vina (0 = use all available cores).",
    "dock_timeout_s": "Maximum seconds per ligand docking run (rigid receptors).",
    "enable_flexible": "When off, all receptors dock rigidly this run (faster; enables map reuse).",
    "docking_mode": (
        "Standard: non-covalent docking with the selected scoring engine. GNINA plus standard runs "
        "GNINA, not Vina. Covalent (TCI) is not available in this build — the shipped engine "
        "cannot search the tethered conjugate, so a covalent run is refused."
    ),
    "covalent_residue": (
        "Reactive site on the receptor for covalent docking, as chain:resnum (e.g. A:797 for EGFR Cys797). "
        "Saved for later: covalent runs are refused in this build."
    ),
    "warhead": (
        "Reactive warhead on the ligand for covalent (TCI) docking only — e.g. acrylamide for "
        "cysteine-targeted inhibitors. Leave blank for standard non-covalent docking."
    ),
    "ensemble_enabled": (
        "Dock each ligand against multiple receptor conformers (e.g. MD snapshots) and keep the best score."
    ),
    "ensemble_zip": (
        "ZIP archive containing 2–20 PDB files (.pdb or .ent) of the same protein in different conformations. "
        "Typical use: 5–10 frames from a short MD simulation."
    ),
    "force_reprotonation": "Clear cached protonated receptors and PDBQT files before the next run.",
    "protonation_dominant_only": (
        "When physiological protonation is on, dock only the major ionization form at the set pH "
        "(e.g. warfarin enolate O− at pH 7.4). Off allows up to max protonation states per compound."
    ),
    "report_current_only": "Limit summary report and heatmaps to ligands docked in this run only.",
    "docking_score": (
        "Docking score used to rank poses in this table (kcal/mol). More negative values rank "
        "higher within one protein. Docking scores are computational estimates, not binding "
        "affinities. Demo S-warfarin on VKORC1 with flex side-chains and exhaustiveness "
        "20 should score ~−10.9 kcal/mol. ~−11.3 kcal/mol is R-warfarin, not S. Rigid-only runs "
        "or the wrong tautomer can score ~2–3 kcal/mol weaker."
    ),
    "results_policy": "Additive merges new runs into campaign totals. Replace clears current run scope first. Fresh archives everything before docking.",
    "project_name": "Study label used in reports and config files.",
    "save_run_settings": (
        "**Save when** you changed exhaustiveness, poses, GNINA mode, results policy, filters, "
        "or other sidebar options and want them remembered next time you open this station — "
        "without running a docking job.\n\n"
        "**Skip when** you are about to click **Start Docking** or **Dry-run validation** — "
        "those actions save run settings automatically.\n\n"
        "**Use Save target/ligand library** (Setup/Ligands tabs) if you only edited proteins or "
        "compounds — not this button.\n\n"
        "**Tip:** If you changed both libraries and run settings, click **Save run settings** after "
        "saving libraries (or run once with Start Docking to persist everything)."
    ),
    "save_target_library": (
        "Writes only the target protein table to disk. Does not change run settings "
        "(exhaustiveness, GNINA, filters, etc.)."
    ),
    "save_ligand_library": (
        "Writes only the ligand library table to disk. Does not change run settings "
        "(exhaustiveness, GNINA, filters, etc.)."
    ),
    "results_scope": (
        "All campaign results merges every completed run in this station. "
        "Latest run only shows the most recent docking job. "
        "Selected run lets you inspect one run folder from history."
    ),
    "dry_run_validation": (
        "Checks configuration, PDB files, grid boxes, and flex residues without running Vina. "
        "Settings are saved automatically when validation passes."
    ),
    "start_docking": (
        "Runs the full pipeline for all active targets and ligands. "
        "Run settings are saved to disk before docking starts."
    ),
}

GLOSSARY_MARKDOWN = """
| Term | Meaning |
|------|---------|
| **Docking Station** | Isolated project workspace with its own proteins, ligands, and results |
| **Target name** | Folder label for one receptor's results (not a PDB code) |
| **PDB ID** | 4-letter code to download a structure from RCSB (e.g. 6WV3) |
| **Chain** | Protein chain letter in a PDB file (A, B, C…) |
| **Multi-chain docking** | Include two or more chains (e.g. A, B) when the binding site spans an interface — set in Setup → Grid box override → Advanced receptor fields |
| **SMILES** | Text encoding of a molecule's structure |
| **Exhaustiveness** | How thoroughly Vina searches for binding poses |
| **PLIP** | Tool that lists hydrogen bonds and contacts with the protein |
| **ADMET** | Absorption, distribution, metabolism, excretion, toxicity flags |
| **Docking box** | 3D region where the ligand is allowed to bind |
"""
