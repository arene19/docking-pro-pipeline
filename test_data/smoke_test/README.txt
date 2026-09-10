Arene Docking — Beta smoke test (HIV protease + aspirin)
=====================================================

Files in this folder
--------------------
  1HSG.pdb     — HIV-1 protease (classic docking benchmark, RCSB)
  aspirin.sdf  — Small drug-like ligand (~2–5 min dock on CPU)

Why this pair?
  Already validated in this repo (e2e_test_station). Expect score ~ -4.7 kcal/mol,
  H-bonds to ASP29/ASP30, PLIP interaction score ~8.

Launch
------
  Windows: double-click "Arene Docking" on Desktop (or open http://localhost:8501)
  Keep Docker Desktop running.

Quick settings (Pro tier — tests most features, ~10–15 min)
---------------------------------------------------------
  Sidebar → Run settings:
    Scoring engine:     GNINA (AI rescoring)
    AI scoring mode:    Rescore
    Pocket detection:   fpocket (or P2Rank to test Pro pocket engine)
    Exhaustiveness:     8
    Poses saved:        3
    Enable PLIP:        ON
    Physiological pH:   ON (optional)
    PAINS filter:       ON

  Tab 2 Targets:
    Target name:        HIV_Protease
    Receptor source:    Upload PDB file → 1HSG.pdb
    Chain selection:    Single chain → A
    Native ligand:      MK1 (auto-filled from structure)
    Click "Apply grid & receptor overrides"

  Tab 3 Ligands:
    Upload aspirin.sdf (or paste SMILES: CC(=O)OC1=CC=CC=C1C(=O)O)
    Ligand ID:          aspirin

  Tab 3 or sidebar:
    Run Dry-run → must pass
    Start docking

After docking (Tab 4 Results)
-----------------------------
  1. Disclaimer banner on first visit
  2. Results table: aspirin row, score ~ -4 to -5 kcal/mol
  3. Interactions tab: H-bond residues ASP29, ASP30
  4. ADMET section (Pro): MW, LogP, QED, Lipinski
  5. Export → CSV and PDF
  6. 3D viewer: click aspirin row

Quit test
---------
  Close app → choose "Stop services" or "Leave running"

Fast settings (Vina only, ~3–5 min)
-----------------------------------
  Scoring engine: Classic Vina, PLIP ON, exhaustiveness 8, rest same as above.
