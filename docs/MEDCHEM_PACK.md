# Medchem / investor pack (Pro+)

One-click download from **Results** for tomorrow’s medchem or investor meeting:
a **landscape PDF** plus loose **PNGs** in a **ZIP**, built from the current run’s
artifacts — top poses, a short methods line, and 2D interaction maps when they
already exist.

Requires `Feature.MEDCHEM_PACK` (**Pro and Enterprise**). Academic sees an
upgrade teaser only (“Pro: one-click medchem pack”) — no silent mid-flow 403.

> Honest positioning: this pack is a **communication aid** for slide decks.
> Docking scores are ranking proxies, **not** calibrated Kd/IC50, **not**
> clinical validation, and **not** a substitute for crystal structures. See
> [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md).

## Distinct from

| Feature | What it answers |
| --- | --- |
| **This pack** | “What do I show in tomorrow’s meeting?” (poses + methods + maps) |
| [Benchmark / enrichment](BENCHMARK_PACK.md) | “Does this setup recover known actives?” (AUC / EF) |
| Benchling / ELN push | Enterprise notebook handoff |
| First-run guided flow | First paid hour onboarding |

## Where to find it

| Surface | Path |
| --- | --- |
| **Primary** | **Results → Analysis → Medchem pack → Download medchem pack** |
| Academic | Teaser caption only |

Downloads respect the current Results view scope (all / latest / selected run),
same family as report.pdf / methods exports (`export_data` permission).

## What chemists get

| Output | Notes |
| --- | --- |
| `*_medchem_pack.zip` (primary) | Landscape PDF + `png/` assets named for PPT insertion |
| `*_medchem_pack.pdf` (optional) | Same PDF alone |
| Cover | Station, run id, target(s), date, engine the run recorded (Vina/GNINA; "Multiple scoring functions" when more than one ran), docking mode if set |
| Methods line | Engine, grid box (or auto from native ligand), exhaustiveness/modes when cheap, **redock RMSD** when `results/redocking_validation.json` has it, one-line score disclaimer |
| Top hits table | Default top **10** (configurable **5–20**): name, affinity (+ CNN if GNINA), target |
| 2D interaction maps | Best-effort embed of existing PLIP/heatmap PNGs; calm note if missing — pack still succeeds |
| Pose / ligand visuals | Best-effort publication/affinity PNGs; optional RDKit 2D from SMILES when 3D screenshots are missing. **ChimeraX not required** |
| Appendix | Pointer to full CSV / Excel / report under Results exports |

## API

```
GET /stations/{id}/exports/medchem-pack.zip?view_scope=all|latest|selected&selected_run_id=…&top_n=10
GET /stations/{id}/exports/medchem-pack.pdf?…
```

`top_n` is clamped to 5–20. No new docking is run — the pack only composes
existing scores and figures under the station workspace.
