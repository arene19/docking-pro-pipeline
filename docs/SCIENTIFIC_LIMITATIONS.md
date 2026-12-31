# Scientific limitations

Arene Docking is designed for **structure-based hit finding and med-chem triage**, not for regulatory submission or clinical decision-making without independent validation. This page summarizes known limitations so you can set appropriate expectations with collaborators and reviewers.

> A condensed version of this page (non-calibrated scores, heuristic ADMET, predicted PLIP contacts, rigid-fallback docking, tier pose limits) is automatically appended to every methods paragraph, PDF report, and CSV export — see `docking_pro.export.limitations`. Keep that module's `LIMITATIONS_BULLETS` in sync with this document.

## Docking scores

- **AutoDock Vina**, **Vinardo** and **GNINA** binding scores are approximate free-energy proxies. They rank poses within a project well but are **not calibrated binding affinities** (Kd, IC50).
- The Strong/Medium/Weak tier derived from the score is a **heuristic band**, not a validated affinity class. Its thresholds were derived for Vina and are suppressed, not reused, wherever the row's score is not on the Vina kcal/mol scale — Vinardo rows, rows ranked on the GNINA CNN affinity, and any unrecognised engine (see the section below). Which rows qualify is decided per row from what the row holds, not from the run's engine label. It is labeled `Heuristic_Binder_Band` in CSV/Excel exports and "Heuristic band" in the PDF report — the same thresholds and values are used in both.
- Cross-target or cross-software score comparisons are unreliable without a reference ligand or benchmarking set. The **redocking validation** check (below) is a built-in, per-target way to establish that reference point instead of relying on an external benchmarking set.
- Flexible side-chain docking **defaults to fail-closed**: if flex receptor prep fails, the run errors unless you explicitly enable **allow rigid fallback** in workflow settings. When that fallback fires, rankings are not comparable to a true flexible run — the run warning and methods text call it out.
- **Raw docking scores scale with heavy-atom count.** Vina's scoring function sums per-atom contact terms, so a bigger ligand picks up a more negative score largely by being bigger. A hit list sorted on `Docking_Score_kcal_mol` alone is, to a first approximation, a hit list sorted by molecular weight. `Heavy_Atom_Count` is exported next to the score so this is checkable, and the Results page plots score against heavy-atom count with the run's Pearson r so it is visible.
- **Size-normalised columns are score-derived, not measured.** `Score_Derived_LE_kcal_per_HA` (= −score / heavy atoms), `Score_Derived_LipE` (= −score − cLogP) and `Score_Derived_BEI` (= 1000 × pKd_proxy / MW, with pKd_proxy = −score / 1.3642 from ΔG = −1.3642·pKd at 298.15 K) are **size-normalised docking scores, not assay-derived ligand efficiencies**. Published LE/LipE/BEI values come from measured affinities; these do not, and the two must not be compared. BEI in particular substitutes a score-implied pKd for the measured pIC50 its conventional definition requires — that substitution is the whole of the caveat, and every export surface prints it.
- **What size normalisation does and does not fix.** It removes the systematic advantage a large compound has in a raw score, which is why an LE sort is worth looking at before choosing what to make. It does **not** calibrate a score into an affinity, does not make scores comparable across targets or engines, and does not rescue a wrong pose, a wrong protonation state or a wrong binding site — a confidently mis-docked compound gets a confident ligand efficiency.
- **Efficiency metrics are per-engine, and decided per row.** They are computed only from a kcal/mol docking score, and are never comparable between engines. Vina and Vinardo rows qualify; so does a GNINA run with CNN scoring off (`cnn_scoring: none`, and any tier without the GNINA feature), because such a run ranks on the Vina affinity GNINA still reports. Only rows actually ranked on the CNN affinity — a predicted pK rather than an energy — get blank efficiency cells. `Efficiency_Basis` names, on every row, which score the metrics came from and which descriptors were missing.
- **Academic gets ligand efficiency, not LipE or BEI.** `Heavy_Atom_Count` and `Score_Derived_LE_kcal_per_HA` need only the docking score and the SMILES, so they are filled in **every tier** — shipping a knowingly size-biased hit list to Academic users would be a correctness defect, not a feature gate. `Score_Derived_LipE` and `Score_Derived_BEI` need MW and cLogP, which come from the ADMET profile that Academic does not export, so they are blank there and `Efficiency_Basis` says so on the row. The export layer does **not** recompute those descriptors from the SMILES: that would put two differently-sourced numbers under one column header, and re-implement a licensed feature in another module to get around its own gate. BEI is in any case near-collinear with LE (molecular weight is roughly 13–14 × heavy-atom count across drug-like space), so the tier that is missing it is not missing ranking information LE does not already carry.
- **Derived columns are a registry.** They are declared once in `src/docking_pro/export/derived_columns.py` and flow from there into CSV, Excel, the PDF report, the API results payload and the Results table, each carrying the caption above. A column added there without a caption does not ship.
- **Pre-dock PAINS / SA filters** run on the **parent SMILES before** protonation or tautomer expansion. Expanded protomers/tautomers inherit the parent pass/fail decision; they are not re-checked as separate ionization states.

## Second scoring function and consensus rank (Pro+)

- **Vinardo** is a second physics-based scoring function, shipped by the same pinned `vina==1.2.7` module as Vina and running on CPU — no GPU and no extra binary. It is selected as `docking_params.scoring_engine: vinardo`.
- **Vinardo scores are not Vina scores.** Vinardo re-weights the terms, and on this app's own probe (docs/VALIDATION.md, 1HSG, 14 ligands) it scored every ligand 0.86–3.22 kcal/mol *less* negative than Vina. Never average, pool or compare the two, and never put both in one ranking table. The `Scoring_Engine` column on every result row says which function produced that score.
- The Vina-derived **`Heuristic_Binder_Band`** thresholds (−8.0 / −6.0 kcal/mol) are **suppressed for Vinardo rows**, which read `n/a — heuristic Vina band only`. They have not been re-derived for the Vinardo scale and reusing them would relabel the same molecule.
- **The band is withheld per row, not per engine name.** A row is banded when its score is on the Vina kcal/mol scale, which is read off the row rather than off its `Scoring_Engine` label. So a GNINA run with `cnn_scoring: none`, and GNINA results read on a tier without the GNINA feature, **are** banded — their score column holds the genuine Vina affinity GNINA still reports — while a row ranked on the CNN affinity (a predicted pK, not an energy), Vinardo rows and any unrecognised engine read `n/a — heuristic Vina band only`. This is the same per-row test `Efficiency_Basis` uses, with Vinardo additionally excluded because the thresholds, not merely the units, are Vina-specific.
- **Consensus scoring** (`docking_params.consensus_scoring: true`) docks every ligand with both functions and computes `Consensus_Rank`, `Consensus_Engines` and `Rank_Disagreement`. It aggregates **ranks, never scores** — by mean rank (Borda, default) or reciprocal rank (RRF).
- **What consensus does not buy you.** Rank aggregation across scoring functions improves enrichment *on average over many targets* in the literature. That average has **not** been measured for this app, and on the single target this app has probed it did **not** improve on Vina alone (AUC 1.000 for Vina, 0.980 for Vinardo, 1.000 for the consensus; Spearman ρ between the two orderings 0.956). It does not calibrate affinity: a consensus rank of 1 is not a Kd, and the consensus of two bad rankings is still a bad ranking.
- **`Rank_Disagreement` is the honest output.** It is the spread of a ligand's per-engine ranks. A ligand both functions place 3rd is a different proposition from one they rank 1st and 40th, even when both land near the top of the consensus. Read it next to the rank, not after it.
- A ligand scored by only one engine (prep failure, timeout) is aggregated over the engines that did score it; `Consensus_Engines` names them per ligand, and `Rank_Disagreement` is **empty, not 0** — one engine cannot agree with itself.
- **Where the consensus columns live:** `Consensus_Rank`, `Consensus_Engines`, `Rank_Disagreement`, `Consensus_Score` and `Consensus_Method` are written to the run's `results/docked_poses/<target>/<target>_screening_results.csv` and are reachable through the Python API (`docking_pro.pipeline.consensus`). They are **not** in the exported CSV, the Excel workbook, the PDF report, the `/results/export` payload or the results table. Every exported column is filled on every row, blank where the run produced no value, and consensus is **off by default** - exporting these would ship five permanently-empty columns to nearly every run. They will be promoted once consensus has earned a customer surface; see the derived-column-surfaces decision note in the vendor's repository.
- Consensus is **off by default** and doubles the number of docking tasks; the measured wall-clock cost was higher still (Vinardo ran 1.8× slower than Vina on the probe above, so a consensus run cost ~2.8× a Vina-only run). The pre-run complexity estimate reports the task multiplier, which is a task count and not wall clock.
- **Covalent docking does not support Vinardo** (and therefore not consensus). Vinardo's weights were fitted on non-covalent complexes, and the covalent path scores a receptor-ligand conjugate, which is already a different quantity. The run is refused rather than scored with an unvalidated function.
- **AutoDock4 scoring (`ad4`) is not offered.** The module instantiates it, but AD4 scoring needs precomputed affinity maps rather than the on-the-fly `compute_vina_maps` path this app uses, so it is not a free third engine.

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

- **Ligands → Load screening preset** offers tiny built-in mini-libraries (fragment-like, drug-like mini, diversity POC) so demos and first screens can start without hunting for a CSV. See the Library screening presets guide included with the Pro and Enterprise packs.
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

- **Which molecule the descriptors describe: the parent compound as supplied.** `MW`, `LogP`, `HBD`, `HBA`, `TPSA`, `QED`, `SA_Score`, `PAINS_Alert`, `Lipinski_Pass`, `Egan_Pass` and the three heuristics are computed on the SMILES the user supplied, because that is the molecule the published rules are defined on (Lipinski counts donors on the drawn structure, Egan's thresholds are the neutral form's cLogP and TPSA, QED was fitted to it, PAINS are substructure alerts on drawn structures) and the one a reviewer recomputing the row will use. Ligands are **protonated at pH 7.4 before docking** by default (`workflow.physiological_protonation`), so the species that was docked is usually **not** the one the descriptors describe: it is recorded per row as `Docked_SMILES` in the run's `results/admet_profile.csv`, alongside `Descriptor_Basis`, and `Efficiency_Basis` names the descriptor molecule on every exported row. Computing them on the pH-7.4 species instead — which is what happened up to and including `09837dc` — biases the score-derived LipE ranking: ionisation of either sign lowers Crippen cLogP, so every ionisable compound's LipE rises while neutral compounds are unchanged. Measured for aspirin: cLogP −0.025 against 1.31 neutral (~1.2 experimental), `HBD` 0 against 1, and `Score_Derived_LipE` 7.025 against 5.690.
- **Lipinski, QED, SA, PAINS** are rule-based filters suitable for early triage. Pre-dock PAINS/SA apply to parent SMILES only (see Docking scores / prep notes above), which is the same basis the exported columns now use, so the gate and the column cannot disagree.
- **hERG risk**, **CYP inhibition risk**, and **logS estimate** are **simple heuristics**, not validated QSAR or DMPK models. Flagged compounds need experimental follow-up.
- In the Results **Developability dashboard**, **“Triage OK” / “Triage concern”** are early filter flags for med-chem review — **not** clinical risk classes or assay outcomes.
- No BBB, metabolism, or toxicity predictions are implied beyond the listed fields.
- UI and PDF/CSV surfaces reuse the shared caption in `docking_pro.export.limitations.ADMET_HEURISTIC_CAPTION`.

## Interactions (PLIP)

- PLIP reports **predicted** non-covalent contacts for docked poses. Crystallography or MD may disagree.
- PLIP is **Pro/Enterprise only**. Pro/Enterprise analyze up to **three ranked poses** per ligand; Academic does not run PLIP.
- **PLIP is off by default on every tier** (`workflow.run_enable_plip` is `False`), so a Pro or Enterprise run that did not ask for it has no interaction profile either. Holding the feature is not the same as having run it, and the bullet above is about that run too.
- **An empty interaction cell is not a finding of "no contacts."** `Key_Interactions_PLIP` and `H_Bond_Residues` are left empty whenever nothing was measured, and `PLIP_Status` on the same row says which case it is:

  | `PLIP_Status` | What it means | Are the interaction cells a measurement? |
  |---|---|---|
  | `ok` | Profiling ran and reported on this pose | **Yes** — residues, or `none detected` where it found none |
  | `failed` | Profiling ran and errored (`PLIP_Error` in the profile) | No — nothing was measured |
  | `not measured` | No interaction profile exists for this run at all: nobody asked for one (the default), or the tier refused the one that was asked for, or profiling was enabled — by request, or automatically because an H-bond pharmacophore filter needs it — and produced none (no PLIP package, no pose to profile, or no result for any pose). Every case but the default names itself in this run's warnings | No — nothing was measured |
  | `no profile` | Profiling produced profiles, but none for this pose | No — a gap, worth chasing |
  | `not recorded` | The run predates the flag that would say | Unknown — stated rather than guessed |

  Only `none detected` is a measured absence. The status is read from what the run **recorded** (`manifest.workflow.plip_profiled`, written after the tier gate), never from what its config **asked for** — the same rule the methods paragraph's PLIP clause follows. It says `not measured` rather than `not run` on purpose: a run can enable profiling and still produce none, on any install without the PLIP package, and telling that user "not run" would send them to look for a switch they had already set. What the record guarantees is that nothing was measured; the run warnings say why.

  Setting a post-dock H-bond pharmacophore filter enables PLIP on its own, so a run that never asked for interaction profiling can still carry one of these warnings. That is not a mistake in your configuration: the filter needs contacts to enforce, so asking for the filter asks for the profiling.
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

## Chemotype diversity (scaffolds, clusters, diverse top-N)

- **A Murcko scaffold is a structural grouping, not a medicinal-chemistry series
  definition.** `Murcko_Scaffold` is RDKit's Bemis–Murcko scaffold: the ring
  systems of the molecule plus the linkers between them, with terminal side
  chains removed. Two compounds a chemist would call one series can carry
  different scaffolds (one has an extra ring), and two compounds nobody would
  call a series can share one (the scaffold is a benzene). It is a cheap,
  checkable index into the hit list — not a claim about SAR, and not a
  substitute for looking at the structures.
- **Ring perception is RDKit's**, via `rdkit.Chem.Scaffolds.MurckoScaffold`.
  This app writes none of its own.
- **Awkward cases carry a defined label, never a blank.** An acyclic ligand has
  no Murcko scaffold at all and reads `ACYCLIC (no ring system)`; a fragment
  whose scaffold is a single ring keeps that ring as its scaffold, which is
  defined but a weak grouping, and the diversity summary says how many groups
  are bare rings. A **blank** cell means only one thing: the SMILES could not be
  parsed.
- **Enumerants inherit the parent's scaffold**, the same convention the pre-dock
  PAINS/SA filters use. Scaffolds are computed from the parent SMILES after
  desalting, charge neutralisation and removal of stereochemistry, so a
  protomer, a stereoisomer and their parent group together. Ring tautomers can
  legitimately give different scaffolds (keto/enol shifts a ring bond order);
  those are reconciled by resolving the parent compound in the station library,
  so an enumerant exported without its parent in the library can still differ.
- **Tanimoto similarity is fingerprint-dependent, and the cutoff is a
  convention.** `Scaffold_Cluster_ID` comes from Butina clustering of Morgan
  fingerprints (radius 2, 2048 bits, chirality ignored) at **Tanimoto 0.6**.
  That number is the common screening convention, **not a threshold above which
  two compounds are biologically the same**; a different radius, bit count or
  fingerprint family gives different clusters, and the cutoff is exposed so it
  can be changed deliberately.
- **Cluster IDs are stable, and `Cluster_Size` is not.** IDs are assigned by
  descending cluster size then canonical SMILES, so re-exporting the same
  compounds yields the same IDs (an export that gets cited must not renumber
  itself). `Cluster_Size`, by contrast, counts the **exported rows** in that
  cluster — it is a property of the list in front of you and changes with the
  export scope and the filters.
- **Clustering is capped.** Above 5,000 distinct compounds the pairwise distance
  matrix is skipped and the cluster columns stay blank with a logged reason;
  scaffold grouping and the diversity summary still apply.
- **`Tanimoto_To_Reference` is a novelty readout, not a ranking metric.** It is
  the Morgan Tanimoto between the compound and the target's reference /
  co-crystal ligand: 1.0 is that ligand itself, so a high value means the hit
  rediscovers the known binder. Neither direction is "better", and similarity
  says nothing about shared activity. The reference comes from
  `receptors.<target>.reference_ligand_smiles`, or from a `native_ligand_resname`
  this app ships a structure for; with neither, the column is blank. Nothing
  infers a SMILES from the coordinates — a PDB het group's bond orders are not
  reliable enough to guess from.
- **The diversity summary is descriptive.** "Your top 10 is really 2 ideas"
  counts distinct scaffolds in the slice you are looking at. It does not say the
  list is wrong, and a genuinely strong series legitimately fills a top-10.
- **A diverse top-N is a selection, not a ranking.** It re-orders and thins; it
  never re-scores. The cluster-aware export (Pro+) states in its CSV comment
  header how many rows it left out, and the full ranking remains the ordinary
  export. The scaffold/cluster columns and the diversity summary are in **every
  tier** — a hit list that is secretly three ideas is a correctness problem with
  the ranking, not a premium view of it.

## Compound registry (cross-run compound view)

- Compounds are keyed on the **standard InChIKey of the parent structure**,
  computed after salts and counter-ions are reduced to the largest organic
  fragment (the same desalting the docking pipeline applies) and the ionisation
  the counter-ion left behind is neutralised, so a sodium salt and its free acid
  are one compound. The normalisation used is stored on every compound row.
- An InChIKey match therefore means **the same parent structure, not the same
  assay-relevant species**. Protomer, tautomer and salt-form differences are
  collapsed on purpose so that "have we docked this before?" is answerable at
  all; that is a convenience for triage, **not a chemical identity claim**, and
  it is not a statement that two entries would behave the same in an assay.
- Stereoisomers and protomers that InChI *does* distinguish are registered as
  **separate compounds** that share a *skeleton* (the first InChIKey block), so
  related structures are grouped without being merged.
- Ligands RDKit cannot parse, and inorganics with no standard InChI, are not
  registered. The backfill counts them and names them; it does not guess.
- The registry is an **index over results that already exist**. It never
  re-scores anything, and `best score per target` is the best number already
  recorded for that compound — subject to every docking-score caveat above.
- A registry that is missing or out of date can be rebuilt in full from the run
  artefacts; nothing scientific depends on it.

## Pose physical validity

- Every top-ranked pose is checked for whether its geometry is **physically
  possible**: ligand bond lengths and angles, aromatic-ring planarity,
  double-bond planarity, saturated-ring puckering, internal steric clash,
  steric clash with the receptor, stereochemistry against the input SMILES, and
  containment in the search box. Ligand geometry is checked with
  [PoseBusters](https://github.com/maabuu/posebusters) (Buttenschoen, Morris &
  Deane, *Chem. Sci.* 2024); the receptor-clash, search-box and stereochemistry
  checks are this app's own, because none of the three is knowable without the
  app's receptor prep, box parameters and input SMILES. See
  the pose-validity decision note `docs/decisions/POSE_VALIDITY_POSEBUSTERS.md`
  in the vendor's repository.
- **A physically valid pose can still be the wrong pose.** These checks say the
  geometry is possible, not that the binding mode is right, not that the ligand
  binds at all, and not that it binds in this site. `Pose_Valid` is a floor, not
  a result, and it is independent of the docking score: a pose can pass every
  check and score well and still be nothing like the crystallographic binding
  mode. Redocking validation (above) is the check that speaks to pose accuracy,
  and it is per-target and optional.
- **A failing pose is marked, never hidden.** It stays in the hit list, in the
  export, in the figures and in the report, carrying the marker
  `PHYSICALLY IMPLAUSIBLE POSE` and the names of the checks it failed, on every
  surface that renders it — the 3D viewer, the publication figures, the
  ChimeraX session and the PDF. Results are never dropped or reordered because
  of a validity failure.
- **Blank is not a pass.** `Pose_Valid` is empty when the pose was not checked,
  which happens for results produced before this check existed, for a ligand
  whose input SMILES the run did not record (bond orders cannot be recovered
  from a PDB file, and without them ring planarity and bond orders are
  meaningless), and when a pose file could not be read. An unchecked pose is
  reported as unchecked, never as valid. `Pose_Validity_Failures` names the
  checks a pose failed, each as `failed: <name>`, and lists a check that could
  not be run as `not checked: <name>` rather than omitting it, so a gap in what
  was verified shows on the row instead of reading as a clean bill of health.
- `Pose_Strain_kcal_mol` is a **heuristic**, not a measurement: the MMFF94s (or
  UFF) energy of the docked conformer minus the energy of the same conformer
  after local relaxation. The relaxed reference is the nearest local minimum,
  not the global one, so the number is a **lower bound** on true torsional
  strain; it is not comparable between ligands of different size; and it is
  deliberately **not** part of the `Pose_Valid` verdict. High strain is a reason
  to look at a pose, not a reason to reject it.
- The receptor-clash check is **metal-aware**: a receptor metal within 1.7-3.0 A
  of a ligand N/O/S/Se/P/halogen is treated as coordination rather than a clash,
  because a correct metalloprotein pose would otherwise be rejected (a
  Zn-carboxylate contact at 2.0 A is far inside the generic clash limit).
  Closer than 1.7 A it is a clash regardless. Note that receptor prep **removes
  metals and cofactors by default** (see "Ligand preparation" and the
  "Keep metals and cofactors" option in Setup): a metalloprotein docked without
  its metal is wrong before any pose is checked, and no pose check can fix that.
- The receptor-clash check uses **heavy atoms only**. Receptor protonation is
  model-dependent, and a clash test built on predicted hydrogen positions would
  flag hydrogen bonds as clashes.
- Only the **top-ranked pose** of each row is checked — the one every surface
  renders and the one the row's score belongs to. Lower-ranked poses in the same
  PDBQT are not checked.

## Not in scope (v1)

- MM-GBSA, FEP, or absolute binding free energy
- Covalent warhead–residue pairing is **CYS-only** in v1 (acrylamide/chloroacetamide presets)
- Full mobile UI or accessibility certification
- RMSD validation uses the docked pose PDBQT and native co-crystal ligand — report empty/wrong RMSD if inputs are misaligned
- GNINA CNN-sorted poses are trimmed to the Vina energy window; scores refer to the surviving top pose
- Multi-protomer protonation collapses to the **best-scoring protomer** per parent ligand (GNINA CNN affinity preferred when present)
- Multi-tautomer runs collapse to the **best-scoring tautomer** per parent ligand (same scoring preference)
- Ensemble docking (Pro tier) collapses each ligand across receptor frames by **mean** by default, and the mode is exposed as `docking_params.ensemble_scoring` in station YAML and as **Ensemble frame score** in Run settings: `mean` (the average across frames; the retained pose is the frame nearest it, kept in `ensemble_frame_score`), `best` (the best-scoring frame — optimistic, the reported score improves as frames are added whether or not the ligand binds better) or `worst` (a conservative lower bound, not a prediction). Every mode reports `ensemble_score_spread`, `ensemble_frames_docked` and `ensemble_aggregation` on the collapsed row, next to the headline score. None of the three is a consensus average over frames
- Pharmacophore H-bond filters require **every** listed residue (AND semantics). Tokens may be chain-qualified (`A:217`) or PLIP-style (`ASP217`); `A:217` matches any PLIP contact at residue number 217 (chain is not present in PLIP cells)
- PLIP export profiles reflect **docking pose 1**; highest interaction-score pose is noted separately
- Receptor prep removes heterogens (metals, cofactors) by default — use a custom receptor for metalloproteins

For a one-page "trust it / re-prep it / assay it" decision guide, see
[VALIDATION_CHECKLIST.md](VALIDATION_CHECKLIST.md). For installation and tier
capabilities, see [CUSTOMER_INSTALL.md](../CUSTOMER_INSTALL.md).
