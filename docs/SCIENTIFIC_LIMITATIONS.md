# Scientific limitations

Arene Docking is designed for **structure-based hit finding and med-chem triage**, not for regulatory submission or clinical decision-making without independent validation. This page summarizes known limitations so you can set appropriate expectations with collaborators and reviewers.

> A condensed version of this page (non-calibrated scores, heuristic ADMET, predicted PLIP contacts, rigid-fallback docking, tier pose limits) is automatically appended to every methods paragraph, PDF report, and CSV export — see `docking_pro.export.limitations`. Keep that module's `LIMITATIONS_BULLETS` in sync with this document.

## Docking scores

- **AutoDock Vina** and **GNINA** binding scores are approximate free-energy proxies. They rank poses within a project well but are **not calibrated binding affinities** (Kd, IC50).
- The Strong/Medium/Weak tier derived from the score is a **heuristic band**, not a validated affinity class. It is labeled `Heuristic_Binder_Band` in CSV/Excel exports and "Heuristic band" in the PDF report — the same thresholds and values are used in both.
- Cross-target or cross-software score comparisons are unreliable without a reference ligand or benchmarking set. The **redocking validation** check (below) is a built-in, per-target way to establish that reference point instead of relying on an external benchmarking set.
- Flexible side-chain docking **defaults to fail-closed**: if flex receptor prep fails, the run errors unless you explicitly enable **allow rigid fallback** in workflow settings. When that fallback fires, rankings are not comparable to a true flexible run — the run warning and methods text call it out.
- **Pre-dock PAINS / SA filters** run on the **parent SMILES before** protonation or tautomer expansion. Expanded protomers/tautomers inherit the parent pass/fail decision; they are not re-checked as separate ionization states.

## Receptor structure quality

- The Setup tab shows the co-crystal structure's **resolution, R-free, and experimental method** (X-ray/cryo-EM/NMR), parsed from the RCSB legacy PDB header the first time a structure is fetched. This is purely informational — it never blocks a run.
- Resolution coarser than **2.5 Å** (`RESOLUTION_WARNING_THRESHOLD_ANGSTROM` in `docking_pro.pipeline.pdb_quality`) triggers a warning: side-chain and water positions are less reliable at low resolution, and binding-site geometry may not be as precise as the model suggests.
- **NMR ensembles** have no single resolution value — the UI shows a neutral note instead of a warning, since docking uses one model from a conformational ensemble, not "the" structure.
- Some legacy/obsolete PDB entries have no resolution or R-free recorded at all; the field is simply omitted rather than guessed.

## Redocking validation ("Validate this target")

- Each target's Setup panel offers a **"Validate this target (redock native ligand)"** check: it extracts the structure's co-crystallized ligand, generates a fresh 3D conformer (not the crystal coordinates), and redocks it into the receptor using the exact same grid box, receptor prep, and docking settings the real pipeline uses. This is the standard PDBbind/CASF-style self-docking sanity check for structure-based virtual screening.
- Pass/marginal/fail bands follow the CASF/PDBbind self-docking convention: **< 2.0 Å = pass**, **2.0–3.0 Å = marginal**, **> 3.0 Å = fail** (`REDOCKING_RMSD_PASS_ANGSTROM` / `REDOCKING_RMSD_MARGINAL_ANGSTROM` in `docking_pro.validation.receptor_validation`).
- A **pass** means the grid box/pocket/receptor prep for that target recovers the known binding pose — treat downstream scores for that target with the pipeline's normal confidence. A **marginal or fail** result means the setup does not reliably recover the known pose — review the grid box, chain selection, or receptor prep before trusting rankings for that target.
- Not every PDB entry has a genuine co-crystallized ligand (apo structures, or only crystallization additives/buffer components as HETATMs) — the check reports **"no native ligand"** plainly in that case rather than picking an irrelevant HETATM (e.g. a sulfate ion) or failing silently.
- The result is stored per-target (not per-run) and is only re-run when you click the button again — it does not re-run automatically on every page load or docking run.
- Covalent-docking targets are not supported by this check in v1.

## Ligand preparation

- **Salt and counter-ion SMILES** (e.g. `CC(=O)O.[Na]`) are reduced to the **largest organic fragment** with a logged warning. The counter-ion is not docked.
- **Protonation** uses Dimorphite-DL heuristic rules at **pH 7.4 by default** (`workflow.physiological_ph` in station YAML or API `workflow` overrides). The Streamlit sidebar toggles physiological protonation on/off but does **not** expose pH in v1. Up to two protomers are docked unless **Dock dominant protomer only** is enabled. Unusual chemotypes may need manual SMILES curation.
- **Tautomers and stereoisomers** are enumerated only when enabled (Pro tier) and within configured limits (default max 3 tautomers per ligand).

## Library screening presets (Pro+)

- **Ligands → Load screening preset** offers tiny built-in mini-libraries (fragment-like, drug-like mini, diversity POC) so demos and first screens can start without hunting for a CSV. See [LIBRARY_PRESETS.md](LIBRARY_PRESETS.md).
- These sets are **example / demo compounds for workflow setup** only. They are **not** validated screening collections, **not** DUD-E or LIT-PCBA downloads, **not** customer assay libraries, and carry **no therapeutic claims**.
- Ligand IDs use synthetic prefixes (`PRESET_FRAG_*`, `PRESET_DRUG_*`, `PRESET_DIV_*`) so they are not confused with real project compounds. Replace them with your own library for real triage work.

## Screening power (enrichment of actives over decoys)

- Screening power **has been measured** on the shipped `pdb_ccd_screen_v1` set
  and the numbers, including the poor ones, are published per target in
  [VALIDATION.md](VALIDATION.md#results--screening-power). Read them before
  quoting an enrichment figure for this app.
- **The set is not DUD-E and not LIT-PCBA.** Its actives are drug-like
  components observed co-crystallised with the target in the PDB, and its
  decoys are property-matched components never observed with the target or
  with any protein in the target's EC class. Both come from the PDB Chemical
  Component Dictionary (CC0). Do **not** compare these numbers with published
  DUD-E results — different decoy chemistry, different set size, different
  difficulty.
- **"Active" here means "demonstrated binder", not "potent".** There is no
  affinity threshold: a ligand that crystallised at 100 µM counts the same as
  one at 1 nM. The actives are also biased towards chemotypes that crystallise
  well and towards the targets' most-studied series.
- **"Decoy" means "presumed inactive", not "measured inactive".** A decoy that
  genuinely binds the target is mislabelled, and every such compound pushes the
  measured enrichment *down*. The published number is therefore conservative,
  not flattered.
- **A per-target number is the only honest one.** A mean across targets can
  hide a target at chance, so the published table reports every target
  separately and names any target below random. There is deliberately no
  pooled across-target AUC: docking scores from different receptors are not on
  a common scale, so pooling them measures the receptors rather than the
  method.
- **EF@1% is coarse on a set this size.** With a few hundred compounds per
  target the top 1 % is a handful of molecules, so EF@1% moves in large steps.
  The published table reports the cut size and the ceiling next to the value.
- **BEDROC's random baseline is not 0.5.** It depends on the active fraction
  and on alpha; the published table reports the baseline beside every BEDROC.
- The benchmark runs with the pre-dock **PAINS and synthetic-accessibility
  filters off**, so every compound reaches the engine and the metric's
  denominator is the whole library. A normal run with the shipped defaults
  filters some compounds before docking.

## ADMET and developability

- **Lipinski, QED, SA, PAINS** are rule-based filters suitable for early triage. Pre-dock PAINS/SA apply to parent SMILES only (see Docking scores / prep notes above).
- **hERG risk**, **CYP inhibition risk**, and **logS estimate** are **simple heuristics**, not validated QSAR or DMPK models. Flagged compounds need experimental follow-up.
- In the Results **Developability dashboard**, **“Triage OK” / “Triage concern”** are early filter flags for med-chem review — **not** clinical risk classes or assay outcomes.
- No BBB, metabolism, or toxicity predictions are implied beyond the listed fields.
- UI and PDF/CSV surfaces reuse the shared caption in `docking_pro.export.limitations.ADMET_HEURISTIC_CAPTION`.

## Interactions (PLIP)

- PLIP reports **predicted** non-covalent contacts for docked poses. Crystallography or MD may disagree.
- PLIP is **Pro/Enterprise only**. Pro/Enterprise analyze up to **three ranked poses** per ligand; Academic does not run PLIP.
- Required H-bond pharmacophore filters are **AND across residues** (all listed contacts must be present). Tokens may be `chain:resnum` (`A:217`) or `RESNAME+num` (`ASP217`); `chain:resnum` matches bare resnum against PLIP `RESNAME+num` cells.

## Reproducibility

- Set **random seed** in run settings for reproducible conformer embedding and Vina/GNINA stochastic steps.
- Software versions and seed are recorded in the run **manifest** and PDF export when available.
- Container updates (RDKit, Vina, GNINA) may change numeric results slightly even with the same seed. **This is now gated rather than merely disclosed**: CI runs a redocking subset twice in two clean workspaces on every pull request and fails the build if any RMSD differs at three decimals (`validation-smoke-gate` in `.github/workflows/ci.yml`). A change that moves the numbers has to be a deliberate, reviewed one.
- AutoDock Vina is only bit-reproducible for a given seed when run **single-threaded**. A multi-threaded run at the same seed can differ in the last decimals; the determinism gate therefore pins `--n-cpu 1`.
- Accuracy and wall-clock floors live in `src/docking_pro/validation/release_floors.json`, so loosening one is a reviewable diff with a stated reason rather than an edit inside CI YAML.

## Cloud and API

- **AWS Batch / Slurm** offloading requires correct S3 result paths and network access; partial remote failures may leave local checkpoints for resume.
- The **REST API** runs full pipelines asynchronously; poll job status and verify `run_id` linkage before pulling results.

## Not in scope (v1)

- MM-GBSA, FEP, or absolute binding free energy
- Covalent warhead–residue pairing is **CYS-only** in v1 (acrylamide/chloroacetamide presets)
- Full mobile UI or accessibility certification
- RMSD validation uses the docked pose PDBQT and native co-crystal ligand — report empty/wrong RMSD if inputs are misaligned
- GNINA CNN-sorted poses are trimmed to the Vina energy window; scores refer to the surviving top pose
- Multi-protomer protonation collapses to the **best-scoring protomer** per parent ligand (GNINA CNN affinity preferred when present)
- Multi-tautomer runs collapse to the **best-scoring tautomer** per parent ligand (same scoring preference)
- Ensemble docking (Pro tier) collapses each ligand to the **best-scoring receptor frame** by default; the engine supports a worst-frame mode but it is not exposed in the UI or station YAML in v1. When ensemble mode is used, `ensemble_score_spread` and `ensemble_frames_docked` record the score range across frames — the reported score is optimistic frame selection, not a consensus average
- Pharmacophore H-bond filters require **every** listed residue (AND semantics). Tokens may be chain-qualified (`A:217`) or PLIP-style (`ASP217`); `A:217` matches any PLIP contact at residue number 217 (chain is not present in PLIP cells)
- PLIP export profiles reflect **docking pose 1**; highest interaction-score pose is noted separately
- Receptor prep removes heterogens (metals, cofactors) by default — use a custom receptor for metalloproteins

For a one-page "trust it / re-prep it / assay it" decision guide, see
[VALIDATION_CHECKLIST.md](VALIDATION_CHECKLIST.md). For installation and tier
capabilities, see [README.md](../README.md) and [CUSTOMER_INSTALL.md](../CUSTOMER_INSTALL.md).
