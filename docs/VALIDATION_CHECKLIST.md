# Validation checklist

A one-page decision guide for what to do with a docking run's results. For the full
detail behind each point, see [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md) —
this page is the quick version, not a replacement.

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

## 🔁 When to re-prep the receptor

- The target is a **metalloprotein or cofactor-dependent site** (the docked pocket
  includes a metal ion, heme, or cofactor that PDBFixer would strip by default).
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
  - ⚠️ **Stale** — receptor contents, grid, chains, preparation/heterogen policy,
    flexible residues, scoring engine, or docking parameters changed after validation.
    Re-run redocking before treating the old RMSD as evidence.
- If flexible residues were configured, confirm prep actually produced Meeko
  `BEGIN_RES` records for every residue. An authorized rigid fallback is recorded
  as a run warning and must not be compared with a true flexible run.
- See [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md#redocking-validation-validate-this-target)
  for the full detail behind the pass/marginal/fail thresholds.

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

---

For installation, tiers, and support, see [CUSTOMER_INSTALL.md](../CUSTOMER_INSTALL.md).
For the complete list of known limitations, see
[SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md).
