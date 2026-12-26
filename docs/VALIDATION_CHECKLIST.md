# Validation checklist

A one-page decision guide for what to do with a docking run's results. For the full
detail behind each point, see [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md) —
this page is the quick version, not a replacement. For measured redocking accuracy on
a standard benchmark set, and the command that reproduces it, see
[VALIDATION.md](VALIDATION.md).

If the Run/Results tab shows a receptor prep badge (🟢 Meeko / 🟡 ADFR / 🟠 OpenBabel),
use it as your entry point into this checklist: green means proceed as usual, yellow or
orange means read "When to re-prep the receptor" before trusting scores for that target.

The Setup tab also shows a **structural quality note** (resolution / R-free / experimental
method) and a **redocking validation** result (pass/marginal/fail) for each target — see
"Structure quality and redocking validation" below for how to use those.

## ✅ When to trust scores as-is

- Ranking compounds **within one project and target** — that's what the scores are
  tuned for.
- The run used the **same prep tool, same seed, and the same score type** (Vina vs.
  GNINA) across the compounds you're comparing.
- The receptor shows a **🟢 Meeko** prep badge (or `"tool": "meeko"` in the manifest /
  `results/receptor_prep.json`) — the primary toolchain, best atom typing and charges.
- **No heterogens were stripped** that matter for the binding site (check the badge's
  "Cofactors/heterogens removed" line, if present).
- You're using scores to **prioritize a shortlist**, not to claim a compound's absolute
  potency.
- The pose-validity card on the Results overview says **all top poses pass** — i.e. the
  geometry a chemist is about to look at is at least physically possible. Note what that
  does *not* say: a valid pose can still be the wrong binding mode (see "When to send
  compounds to the assay bench" below).

## 🔁 When to re-prep the receptor

- The target is a **metalloprotein or cofactor-dependent site** (the docked pocket
  includes a metal ion, heme, or cofactor that PDBFixer would strip by default).
  **Fix first:** tick **"Keep metals and cofactors"** in Setup → the receptor's advanced
  fields and re-prep. Without it the pocket is missing its metal, and no amount of pose
  checking can repair a result docked into the wrong site.
- The prep badge shows **🟠 OpenBabel** — this is a last-resort fallback with
  lower-fidelity charges and atom typing; treat scores from it with extra caution.
- The heterogens-stripped warning lists a **cofactor near the binding site** (e.g.
  `CRO`, `OLC`, `SWF` for VKORC1) — pocket geometry may differ from the crystal
  structure without it.
- **Fix:** prepare the receptor yourself (retain the cofactor/metal, add hydrogens with
  your tool of choice) and upload it via the custom receptor path
  (`proteins/custom/`, using the same upload flow as `save_uploaded_receptor()`) instead
  of relying on automatic prep from a public PDB.

## 🔬 Structure quality and redocking validation

- **Check resolution/R-free on the Setup tab** before trusting a new target. Coarser than
  2.5 Å (or an NMR ensemble) means side-chain and water positions are less certain — see
  [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md#receptor-structure-quality).
- **Run "Validate this target (redock native ligand)" on the Setup tab** for any target
  you plan to trust rankings from — especially before a publication, hand-off, or
  cross-target comparison. This is the single most trusted sanity check available: it
  redocks the crystal ligand into its own pocket and reports RMSD to the crystal pose.
  - ✅ **Pass (< 2.0 Å)** — the grid box/pocket/prep setup for this target recovers the
    known binding pose. Trust scores for this target as usual.
  - ⚠️ **Marginal (2.0–3.0 Å)** — borderline recovery. Treat rankings for this target with
    reduced confidence; consider re-checking the grid box or chain selection.
  - ❌ **Fail (> 3.0 Å)** — the current setup does not recover the known pose. Re-prep the
    receptor, re-check chain selection/padding, or re-detect the binding pocket before
    trusting any scores for this target.
  - ℹ️ **No native ligand available** — expected for apo structures or entries with only
    buffer/crystallization-additive HETATMs. This is not a failure; it just means this
    particular sanity check can't run for this target — fall back to the other checks on
    this page.
- See [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md#redocking-validation-validate-this-target)
  for the full detail behind the pass/marginal/fail thresholds.

- A compound is marked **`PHYSICALLY IMPLAUSIBLE POSE`** in the hits table, the viewer,
  a figure or the report. Which check failed tells you what to do:
  - **no steric clash with the receptor** — most often a prep problem. Re-prep (check
    the metal/cofactor case above) before concluding anything about the compound.
  - **ligand inside the search box** — the box is too small or mis-centred for this
    ligand. Re-detect the pocket or widen the box, then re-dock.
  - **stereochemistry preserved from input** — the pose is a different stereoisomer from
    the one you supplied. Check the input SMILES and the stereo-enumeration settings.
  - **bond lengths / bond angles / aromatic rings planar / no internal steric clash** —
    the ligand's own geometry is distorted. Re-prep the *ligand* (embedding and MMFF
    optimisation) and re-dock; if it recurs, the input structure is the problem.
  - **blank, "Pose not checked"** — nothing is known either way. Usually a run that
    predates pose checking, or a ligand with no recorded SMILES. Re-run to get a verdict.
- A high **`Pose_Strain_kcal_mol`** on an otherwise-valid pose. It is a heuristic, so it
  is not grounds to reject the compound — but it is grounds to open the pose and look
  before putting it in a deck.

## 🧪 When to send compounds to the assay bench regardless of score

- **Top-N triage** — a docking score is a filter, not a verdict. Send your top hits to
  assay even if the absolute scores look modest.
- **Cross-target comparisons** — scores are not calibrated across different targets or
  software; don't rank compounds against each other across targets by score alone.
- **Any publication, regulatory, or clinical-adjacent use** — docking scores are
  approximate free-energy proxies, not validated binding affinities (Kd, IC50). See
  [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md#docking-scores) for the full
  caveat.
- **Any hERG/CYP/logS flag** — these are heuristics, not validated ADMET models;
  flagged compounds need experimental follow-up regardless of docking score.
- **A compound whose pose passes every validity check.** Passing means the geometry is
  possible, not that the binding mode is right: the app has no way to tell a correct
  pose from a physically plausible but wrong one. `Pose_Valid` is a floor, not evidence.

---

For installation, tiers, and support, see [CUSTOMER_INSTALL.md](../CUSTOMER_INSTALL.md).
For the complete list of known limitations, see
[SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md).
