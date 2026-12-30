# First paid hour — Pro guided docking

Chemist path for the first hour on **Pro** (Enterprise inherits). Goal: dock a small set on your target and download figures for tomorrow’s medchem meeting — without reading Setup docs.

**Install first:** pack-root `START_HERE.md`, or `CUSTOMER_INSTALL.md` if your pack has no `START_HERE.md` (Docker load → open the app and check the tier badge), then return here for the guided clicks.

**Academic** gets a separate **Academic quick start** at the same `/app/first-run` route (CSV export path) — not this Pro guided wizard. Library presets / medchem pack / benchmark pack remain Pro teasers on Academic.

## What you click

1. **Stations** → create or select a station → choose demo or empty if prompted.
2. Soft prompt (once per session if not completed/skipped): **Start my first docking (guided)** — or use the permanent card / Settings → **Replay first-run guide**.
3. Opens **`/app/first-run`** (New docking) with five steps:

| Step | Chemist words | What happens |
| --- | --- | --- |
| 1 | Protein structure | Fetch a PDB ID from the internet, or upload a PDB |
| 2 | Binding area | Auto pocket (optional “Check pocket” if co-crystal ligand exists) |
| 3 | Test compounds | Paste SMILES, PubChem name/CID, small CSV, or a tiny preset |
| 4 | Review & dock | Pro uses **GNINA CNN + PLIP** in the GPU edition (slower) or **Vina + PLIP** in the standard CPU edition (no GNINA there); both produce ranking plots and contacts. Academic uses Vina only |
| 5 | Download figures / CSV | Figures generate automatically on Pro when docking finishes |

4. **Skip guided setup** anytime → normal Setup / Run / Results. Completion or skip is saved on the project so it does not nag every launch.

## Honest limits

- Guided defaults (lower exhaustiveness, small library) are for **quick feedback**, not a publication-quality screen.
- CNN affinity ranks ligands **within one protein only**. Do not compare raw CNN scores across different targets, and do not treat them as measured Kd / IC50.
- Full production campaigns use the **Run** tab (higher exhaustiveness, larger libraries).
- Score interpretation: [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md).

## What is reused

Existing Setup / Run / Results APIs only (receptor upload, pocket detect, grid apply, redock, ligand CSV/SMILES/presets, job submit, publication figures, methods/report export). No second docking engine.

## API (thin)

- `GET /stations/{id}/first-run/status` — completed / skipped / suggested step / readiness flags
- `POST /stations/{id}/first-run/status` with `{ "action": "complete" | "skip" | "reset" }`

## Replay

Stations card **Replay first-run guide** or Settings → **Replay first-run guide** (resets flags, opens the guide).
