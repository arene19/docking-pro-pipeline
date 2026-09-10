# Library screening presets (Pro+)

One-click (or two-click) way to load a **named, curated mini-library** into the
ligand library — e.g. Fragment-like demo, Drug-like mini set, Diversity POC set —
without hunting for a CSV. Speeds demos, POCs, and first screens.

Requires `Feature.LIBRARY_PRESETS` (**Pro and Enterprise**). Academic sees a
teaser / upgrade CTA only — no preset load.

> Honest positioning: these are **example / demo libraries for workflow setup**.
> They are **not** validated screening collections, **not** DUD-E/LIT-PCBA
> downloads, and **not** therapeutic claims. See
> [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md).

## Where to find it

| Surface | Path |
| --- | --- |
| **Primary** | **Ligands → Load screening preset** (expander next to CSV / SDF import) |
| **Batch tip** | Short caption only when batch is on: load presets on Ligands first — **no** auto-queue in v1 |

**Academic:** teaser caption + upgrade CTA (`render_upgrade_panel`) — no chooser, no load.  
**Pro / Enterprise:** chooser → confirm count + disclaimer → add to station library.

## Built-in presets (v1)

| `preset_id` | Title | Rows | ID prefix | Packaged CSV |
| --- | --- | --- | --- | --- |
| `fragment_like_demo` | Fragment-like demo | 24 | `PRESET_FRAG_` | `src/docking_pro/library_presets/data/fragment_like_demo.csv` |
| `drug_like_mini` | Drug-like mini set | 24 | `PRESET_DRUG_` | `src/docking_pro/library_presets/data/drug_like_mini.csv` |
| `diversity_poc` | Diversity POC set | 24 | `PRESET_DIV_` | `src/docking_pro/library_presets/data/diversity_poc.csv` |

CSVs use the same columns as batch import: `ligand_id,smiles`. Ligand IDs are
synthetic so they are never confused with assay compounds. Filenames and catalog
metadata mark these as **demo** sets.

### API

```python
from docking_pro.library_presets import list_presets, load_preset_ligands

list_presets()  # -> list[LibraryPresetMeta]
load_preset_ligands("fragment_like_demo")  # -> list[{"ligand_id", "smiles"}, ...]
```

`load_preset_ligands` raises `PermissionError` when `Feature.LIBRARY_PRESETS` is
off, and `KeyError` for an unknown `preset_id`. Optional helper:
`load_preset_ligands_df` returns a DataFrame with the same columns.

## UI path (Ligands)

1. Open **Ligands → Load screening preset**.
2. Choose a named preset (title + ligand count), e.g. **Fragment-like demo (24)**.
3. Read the disclaimer, then click **Add N ligands to library**.
4. Ligands are **added to the current station library** as
   `{id: {smiles, active: True}}` (same shape as CSV import).
5. **Duplicate IDs** already in the library are **skipped** (not overwritten);
   the success message reports how many were added vs skipped.

Batch screening shows a short tip caption only — load presets on Ligands first;
there is no auto-queue from the preset loader.

## Non-claims

- Not a commercial vendor catalog or customer IP.
- Not calibrated potency / clinical screening validation.
- Not a substitute for your own assay-ready library.
- Not DUD-E, LIT-PCBA, or any external marketplace download.

## Env / install

No new secrets or env vars. The pack is license-gated via Pro+
`Feature.LIBRARY_PRESETS` (same image; tier from license / `DOCKING_PRO_TIER`).
See `CUSTOMER_INSTALL.md` and `.env.customer.pro.example` /
`.env.customer.enterprise.example`.
