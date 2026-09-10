# Warfarin Hub Legacy Archive (read-only reference)

Archive copy of the original **warfarin_project** molecular docking hub scripts and configs.
These files are **not** used by the production Arene Docking application — see `src/docking_pro/` instead.

## Source

- **Origin:** `/home/amar/warfarin_project`
- **Archived:** 2026-07-02
- **Method:** Copy-only (`cp` / `rsync -a`); no files were removed or modified in the source repo.

## Contents

| Path | Description |
|------|-------------|
| Root `*.py` | Additional docking utilities not already in `../` (parent legacy/) |
| `config/` | `config_master.yaml`, `config.yaml`, and backups |
| `streamlit/` | Original Streamlit theme config |
| `scripts/` | MD pose builder and HSA docking helpers |
| `requirements.txt` | Original warfarin hub Python deps (reference only) |

Parent [`../`](../) holds the first-wave archived modules (`app.py`, `main_pipeline.py`, `docking_engine.py`, etc.).

Runtime snapshots (PDBs, docked poses, validation work) live in [`../warfarin_research_data/`](../warfarin_research_data/).

## Do not edit for product changes

Production development happens in:

- `src/docking_pro/` — refactored package
- `config/default.yaml` — product config template
- `workspaces/` — live Docking Stations
