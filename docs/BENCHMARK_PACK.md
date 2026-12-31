# Benchmark / enrichment pack (Pro+)

One-click (or short wizard) answer to: **“Does this docking setup recover known
actives / enrich vs decoys?”** Chemist-facing report with ROC-AUC, enrichment
factor (EF), optional redock summary, and Markdown/PDF export.

Requires `Feature.BENCHMARK_PACK` (**Pro and Enterprise**). Academic sees a
teaser / upgrade CTA only — no report generation.

> Honest positioning: enrichment metrics support **demo trust and med-chem
> triage**. They are **not** clinical validation, not a full CASF suite, and
> **not** calibrated Kd/IC50. See
> [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md).

## Where to find it

| Surface | Path |
| --- | --- |
| **Primary wizard** | **Results → Overview → Benchmark / enrichment** (next to VS metrics) |
| **Setup link** | Near “Validate this target”: caption points to **Results → Benchmark** — not a second wizard |

**Academic:** teaser caption + upgrade CTA (`render_upgrade_panel`) — no input modes, no export.
**Pro / Enterprise:** full wizard (demo / labeled CSV / screening+labels) + Markdown/PDF download.

## What chemists get

| Output | Notes |
| --- | --- |
| ROC-AUC | From labeled actives/decoys + docking scores |
| EF@1% | Top 1% enrichment vs random |
| EF@5% (`ef_xpct`, `ef_fraction=0.05`) | Second EF fraction (default; overridable) |
| Counts | `n_compounds` / `n_actives` / `n_decoys` |
| Optional redock summary | Latest per-target redock from Setup, if available |
| Markdown export | Download `.md` from the Results wizard |
| PDF export | Download `.pdf` from the Results wizard (FPDF) |

Math reuses existing `chemistry.vs_metrics` via `build_benchmark_report`
(do not fork). JSON artifacts land under `results/benchmark/`
(`save_benchmark_report` / `load_benchmark_report`). Redock comes from the
existing `results/redocking_validation.json` sidecar via `attach_redock`.

## Inputs

| Source | Description |
| --- | --- |
| **Built-in demo** | Tiny synthetic actives/decoys set for one-click POC demos — **clearly labeled as demo data**, not a customer assay |
| **Labeled CSV** | Upload with `ligand_id`, `score`, `label` (1=active, 0=decoy) |
| **Screening + labels** | Scores from a run + user-supplied labels (template from Results) |

### Demo vs real CSV paths

| Path | What it is |
| --- | --- |
| `src/docking_pro/benchmark/data/demo_actives_decoys.csv` | **Demo only** — synthetic `DEMO_ACTIVE_*` / `DEMO_DECOY_*` rows shipped with the package. Load via `load_demo_labels()` or `build_demo_benchmark_report()`. |
| User-uploaded labeled CSV | **Real** assay / screen labels — must include `ligand_id`, `score`, `label`. Prefer a single file with score+label; or use `template_from_scores` + fill labels / `merge_uploaded_labels`. |
| `results/redocking_validation.json` | Per-target redock sidecar from Setup (not enrichment labels). |

**Demo labeling (required for UI/export):**

- Reports from the built-in set set `source="demo"` and `is_demo=True`.
- UI copy must use `DEMO_BANNER` (“DEMO DATA — … Not a customer assay…”).
- Never present demo metrics as a customer assay or real experimental result.

```python
from docking_pro.benchmark import (
    DEMO_BANNER,
    build_demo_benchmark_report,
    load_demo_labels,
)

df = load_demo_labels()  # 30 synthetic rows
report = build_demo_benchmark_report(target_name="MyTarget")  # optional redock attach
assert report.is_demo and DEMO_BANNER
```

### Redock attach

```python
from docking_pro.benchmark import attach_redock, build_benchmark_report

report = build_benchmark_report(labels_df, source="labeled_csv", target_name="CDK2")
attach_redock(report, "CDK2")  # no-op if sidecar has no entry for CDK2
# report.redock → {target_name, status, rmsd_angstrom, detail, checked_at} | unchanged/None
```

## The app's own measured enrichment

The pack computes enrichment for **a customer's own** actives/decoys. Separately,
Arene Docking's enrichment on a fixed public benchmark has been measured and
published: see
[VALIDATION.md — Results, screening power](VALIDATION.md#results--screening-power-2026-12-26),
with the machine-readable form in
`docs/validation/latest.json` (in the vendor's repository) (`screening_power`).
Cite that JSON from a sales or benchmark pack rather than parsing Markdown, and
quote only the per-target figures with their n.

The validation harness (`docking_pro.validation.screening_power`) calls
`build_benchmark_report` for every target, so a number on this page and a
number a customer sees come out of the same code. It adds BEDROC, which lives
beside ROC-AUC and EF in `chemistry.vs_metrics` — still one home for the math.

## Explicit non-claims

- Enrichment ≠ clinical validation or regulatory evidence.
- The shipped `pdb_ccd_screen_v1` benchmark is **not DUD-E and not LIT-PCBA**;
  its figures must not be compared with published DUD-E numbers.
- **Not** a full CASF / PDBbind benchmarking suite.
- Docking scores remain **approximate** — not calibrated binding affinities (Kd, IC50).
- Demo data is for product demos only — never present as real assay results.
- Does **not** claim 21 CFR Part 11 or GxP validation.

## Package layout

```text
docking_pro.benchmark
  report.py      # BenchmarkReport (schema_version=1)
  pipeline.py    # build_benchmark_report, template/redock helpers
  demo_data.py   # load_demo_labels, DEMO_BANNER
  export.py      # to_markdown / to_pdf
  data/
    demo_actives_decoys.csv
```

Preferred imports: `from docking_pro.benchmark import BenchmarkReport, build_benchmark_report, …`

## Environment

No new env vars required. The pack is license-gated via Pro+ `Feature.BENCHMARK_PACK`
(same image; Pro/Enterprise license unlocks it). Report JSON defaults to
`results/benchmark/benchmark_report.json`.

## Related docs

- [TIER_COMPARISON.md](TIER_COMPARISON.md) — Pro+ feature matrix
- [VALIDATION.md](VALIDATION.md) — the app's own measured docking and screening power
- [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md) — score / redock caveats
- [CUSTOMER_INSTALL.md](../CUSTOMER_INSTALL.md) — customer install overview
