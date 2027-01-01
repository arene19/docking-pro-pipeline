# Arene Docking Pipeline

Commercial-grade molecular docking for wet-lab researchers — **no Python required for customers.**

Everything (RDKit, AutoDock Vina, PLIP, Open Babel, Meeko, Streamlit) runs inside Docker. Optional GNINA AI rescoring ships **only in the GPU edition** — see [GPU edition](#gpu-edition).

---

## Product tiers

Granted by a **vendor-signed `DOCKING_PRO_LICENSE_KEY`** and nothing else. `DOCKING_PRO_TIER` names the tier an install is *set up for*; on its own it unlocks nothing, in a customer pack or in a development tree. No key means Academic. Gate logic: [`src/docking_pro/licensing/tier_manager.py`](src/docking_pro/licensing/tier_manager.py).

Licences are **perpetual with paid annual updates**: a key's tier never expires, and its date ends the *update period* — releases built after it need a maintenance renewal to install (security and data-loss patch releases excepted). See `docs/VENDOR_LICENSE_KEYS.md`.

| Value | Tier | Unlocks |
|-------|------|---------|
| unset / `academic` | Academic | Core Vina docking, basic UI |
| `pro`, `biotech`, `premium` | Pro | Vinardo + consensus ranking (CPU), GNINA AI rescoring (GPU edition only), P2Rank pockets, tautomers, ADMET dashboard, stereoisomer enum, run comparison, REST API |
| `enterprise` | Enterprise | Slurm/AWS Batch cloud, audit trail PDF, compliance sidebar |

Generate a key with `./scripts/generate-customer-license.sh pro [update-period-end]` (vendor only).

The sidebar shows an **Academic / Pro / Enterprise** badge, and an install with no verified key says so on its first screen. If Pro features appear locked, check that `DOCKING_PRO_LICENSE_KEY` is in `.env` and restart — changing env vars after start has no effect.

**Developers** get a paid tier without any shipped secret through the development launcher, which mints an in-process key the real verifier checks (exports made under it are marked *DEVELOPMENT LICENCE*):

```bash
python tests/dev_licensed_run.py pro -m streamlit run src/docking_pro/ui/app.py
```

---

## Quick start (admin / developer)

```bash
cd ~/docking_pro_pipeline

# Pro/Enterprise need DOCKING_PRO_LICENSE_KEY in .env; DOCKING_PRO_TIER alone stays Academic.
# Standard CPU stack (Vina + Vinardo on CPU; carries no GNINA)
DOCKING_PRO_TIER=pro ./start.sh

# Force rebuild (slow first time — the CPU image is ~5 GB)
DOCKING_PRO_TIER=pro ./start.sh --build

# NVIDIA GPU edition (required for GNINA) — requires NVIDIA Container Toolkit
docker compose down
DOCKING_PRO_TIER=pro ./start.sh --gpu

# Stop
docker compose down
```

Open **http://localhost:8000/app** (React UI; API health at **http://localhost:8000/health**).

For optional Streamlit rollback: `DOCKING_PRO_UI=streamlit ./start.sh` then open **http://localhost:8501**.

**WSL Docker permission issues:** `sg docker -c './start.sh'` or open Docker Desktop first.

Without Docker (local dev only):

```bash
./run_local.sh          # FastAPI + React on :8000/app
# DOCKING_PRO_UI=streamlit ./run_local.sh   # Streamlit rollback on :8501
```

After code updates with a running container (source is volume-mounted):

```bash
./refresh.sh
```

---

## Quick start (customers)

See **[`CUSTOMER_INSTALL.md`](CUSTOMER_INSTALL.md)**.

| Mode | Launch |
|------|--------|
| **Desktop (recommended)** | Windows customer pack: `open.bat` · Linux/WSL: `./start-desktop.sh` |
| **Browser** | Windows: run `open.bat`, then open **http://127.0.0.1:8000/app** · Mac/Linux/WSL: `./start.sh` |

The desktop app starts Docker, waits for the REST API on **:8000**, then opens a native window at `/app`.

Optional: install [ChimeraX](https://www.cgl.ucsf.edu/chimerax/) on the host for ray-traced structure renders from the Results tab.

---

## Feature highlights

- **Docking Stations** — isolated workspaces per project (`workspaces/{name}/`)
- **Receptor & ligand libraries** — editable tables, R/S enantiomer pairs, validation wizard
- **AutoDock Vina** — full parameter control, flex residues, batch CSV docking
- **Vinardo + consensus ranking (Pro, no GPU)** — a second physics-based scoring function, plus a rank consensus across both (`Consensus_Rank`, `Consensus_Engines`, `Rank_Disagreement`). Ranks are aggregated, never scores. Off by default; roughly doubles dock time. Where the consensus columns live: the run's `*_screening_results.csv` and the Python API — they are not in the exported CSV/Excel/PDF or the results table, see [docs/decisions/DERIVED_COLUMN_SURFACES.md](docs/decisions/DERIVED_COLUMN_SURFACES.md). What it has and has not been measured to do: [docs/VALIDATION.md](docs/VALIDATION.md)
- **GNINA AI rescoring (Pro, GPU edition only)** — Classic Vina vs GNINA; CNN affinity rescoring. **GNINA does not run on CPU.** Every GNINA build links NVIDIA CUDA/cuDNN, so the standard CPU image ships no GNINA binary at all ([`Dockerfile`](Dockerfile) sets `GNINA_GPU=0`) and a GNINA run on it is refused before it starts, with a message telling you to use Vina. It ships in the GPU edition ([`Dockerfile.gpu`](Dockerfile.gpu)) — [decision record](docs/decisions/GNINA_CPU_AND_ADFR.md)
- **Pocket detection (Pro)** — fpocket + P2Rank binding site suggestions
- **Scientific filters** — Dimorphite protonation (pH 7.4), tautomer enumeration (Pro), PAINS + Ertl SA pre-dock filter, pharmacophore H-bond filter (Results + optional post-dock enforcement)
- **PLIP + ADMET** — interaction profiling, physicochemical flags, ADMET dashboard (Pro)
- **Post-dock suite** — publication figures, ChimeraX export, affinity plots, 3D viewer (py3Dmol)
- **Size-normalised ranking** — heavy-atom count and ligand efficiency (`Score_Derived_LE_kcal_per_HA`) on **every tier**, plus a score-vs-heavy-atom figure, so a hit list is not ranked by molecular weight. **LipE and BEI are Pro and above:** they need MW and cLogP from the ADMET profile, which Academic does not export, so both are blank on Academic and `Efficiency_Basis` says so on the row ([derived columns](src/docking_pro/export/derived_columns.py), [limitations](docs/SCIENTIFIC_LIMITATIONS.md))
- **Chemotype diversity (all tiers)** — Murcko scaffold and fingerprint-cluster columns, a run-level "your top 10 is really 2 ideas" summary, a diverse top-N results view, and similarity to the target's reference ligand so a hit reads as novel chemotype or rediscovery ([scaffolds](src/docking_pro/chemistry/scaffolds.py), [diversity](src/docking_pro/chemistry/diversity.py)). Cluster-aware export is Pro
- **Pose physical validity (all tiers)** — every top-ranked pose is checked for whether its geometry is *possible*: ligand bond lengths and angles and aromatic planarity via [PoseBusters](https://github.com/maabuu/posebusters), internal and receptor steric clash (metal coordination is not counted as a clash), stereochemistry against the input SMILES, and containment in the search box. A failing pose is **marked, never hidden** — in the hits table, the 3D viewer, the figures, the ChimeraX session and the PDF. A valid pose can still be the wrong pose: [the decision record](docs/decisions/POSE_VALIDITY_POSEBUSTERS.md)
- **Keep metals and cofactors** — one Setup switch to prepare a metalloprotein with its metal in place, instead of the default heterogen strip. Default behaviour is unchanged
- **Export** — CSV, Excel, PDF; run comparison (Pro)
- **Enterprise cloud** — Slurm `sbatch`, AWS Batch via S3, audit certificate PDF

---

## GPU edition

```bash
DOCKING_PRO_TIER=pro ./start.sh --gpu
```

Uses [`Dockerfile.gpu`](Dockerfile.gpu) and [`docker-compose.gpu.yml`](docker-compose.gpu.yml) with `GNINA_GPU=1`. Requires NVIDIA drivers and [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install-guide.html). On WSL, GPU support depends on host driver + toolkit configuration.

---

## Verify pipeline (developer)

```bash
# All tests inside running container (~4,000 tests)
docker exec docking-pro python -m pytest tests/ -q

# Dry-run validation
docker exec docking-pro python -m docking_pro.pipeline.orchestrator \
  --config config/default.yaml --dry-run

# Docker smoke test (integration dry-run + full suite)
bash scripts/smoke_test.sh

# Check active tier
docker exec docking-pro printenv DOCKING_PRO_TIER

# Health check
curl http://127.0.0.1:8000/health
# Optional Streamlit rollback: curl http://127.0.0.1:8501/_stcore/health
```

Local pytest (without Docker):

```bash
PYTHONPATH=src python -m pytest tests/ -q
```

---

## Architecture

```
docking_pro_pipeline/
├── start.sh                    # Launcher (--build, --gpu, --foreground)
├── Dockerfile / Dockerfile.gpu
├── docker-compose.yml / .gpu.yml / .customer.yml
├── config/default.yaml         # Master config template
├── workspaces/                 # Per-station data (Docker volume)
├── scripts/
│   ├── smoke_test.sh
│   └── publish-image.sh        # Vendor: build + save .tar for customers
└── src/docking_pro/
    ├── ui/app.py               # Main Streamlit app
    ├── ui/components/          # batch_run, results_filters, export, etc.
    ├── pipeline/
    │   ├── orchestrator.py     # End-to-end pipeline
    │   ├── docking_engine.py   # Vina / Vinardo + GNINA routing
    │   ├── consensus.py        # Rank aggregation across engines (Pro)
    │   ├── gnina_engine.py     # GNINA CLI (Pro)
    │   └── pocket_detection.py # fpocket + P2Rank (Pro)
    ├── chemistry/              # protonation, tautomers, SA score
    ├── workflow/               # pre_dock_filter, pharmacophore, run_manager
    ├── cloud/                  # Slurm, AWS Batch (Enterprise)
    ├── licensing/tier_manager.py # Tier gates (single source of truth)
    ├── licensing/tier.py         # Backward-compat shim
    ├── export/                 # report, methods, PDF export
    └── api/server.py           # REST API (Pro)
```

**UI tabs:** Setup · Ligands · Run · Results · Export

**Config flow:** Sidebar → `_apply_sidebar_params()` → `save_master_config()` → orchestrator reads station config from `workspaces/.../master.yaml`.

---

## Known limitations

Full detail: **[docs/SCIENTIFIC_LIMITATIONS.md](docs/SCIENTIFIC_LIMITATIONS.md)** (ADMET heuristics, salt SMILES, score interpretation, reproducibility).

| Item | Notes |
|------|-------|
| GNINA binary | GPU edition only (`Dockerfile.gpu`). The CPU image carries no GNINA binary and refuses a GNINA run — it is not slow or degraded there, it cannot start |
| GPU on WSL | Needs NVIDIA drivers + Container Toolkit |
| Slurm / AWS | Require real infrastructure; `sbatch` may be absent in container |
| Pre-built customer image | No source mount — use `docker load` + new image for updates, not `./refresh.sh` |
| Pharmacophore H-bond filter | Requires PLIP data; optional post-dock enforcement in orchestrator |
| Covalent (TCI) docking | **Not available in this build.** The tethered protocol needs an engine that can search a flexible residue with no ligand (AutoDock-GPU); this edition ships AutoDock Vina, which refuses that search. Covalent runs are refused with the reason — see `docs/reviews/COVALENT-VINA-PROTOCOL-2027-01-01.md` |
| Pose validity | Checks whether a pose is physically *possible*, not whether it is *right*; only the top-ranked pose of each row is checked; a blank verdict means unchecked, not valid |

---

## Python SDK (Pro)

For notebook/pipeline automation, use the official `arene-docking` SDK instead of hand-writing
HTTP requests against the [REST API](docs/API_QUICKSTART.md):

```bash
pip install -e sdk/python
```

```python
import arene

client = arene.Client("http://localhost:8000", api_key="...")
job = client.dock(ligands={"aspirin": "CC(=O)Oc1ccccc1C(=O)O"}, receptor_name="EGFR", receptor_info={...})
job.wait()
df = job.screening_results()  # pandas.DataFrame
```

Full walkthrough: **[docs/SDK_QUICKSTART.md](docs/SDK_QUICKSTART.md)**. Source + tests:
[`sdk/python/`](sdk/python/).

---

## Covalent docking (Pro)

For targeted covalent inhibitors (TCIs), set **Docking mode → Covalent (TCI)** in the Run sidebar, then:

1. **Setup tab:** set **Reactive residue** on each target (e.g. `A:797` for EGFR Cys797).
2. **Ligands tab:** choose **Warhead** per compound (acrylamide, chloroacetamide, or custom).
3. Run with **Classic Vina** — GNINA rescoring is disabled for covalent runs.

Example acrylamide inhibitor SMILES ending in `C=CC(=O)N…` against a cysteine nucleophile.

---

## Ensemble docking (Pro)

Proteins move — docking against one crystal structure can miss binders when the pocket is closed in that snapshot. Ensemble mode docks every ligand against **multiple receptor conformers** and reports the **best score** per ligand.

1. **Setup tab:** enable **Ensemble docking** on a target and upload a **ZIP of 2–20 PDB frames** (typically 5–10 MD snapshots).
2. Click **Extract ensemble frames** — paths are saved to `ensemble_members` in config.
3. Run docking as usual (batch CSV inherits ensemble settings automatically).

Run time scales roughly linearly with the number of frames. Ensemble cannot be combined with covalent mode on the same target in v1.

---

## Contributing

CI runs on pull requests: Docker build, full pytest suite (academic/pro/enterprise), customer-deploy boot tests, API smoke, `scripts/verify_pipeline_e2e.py`, SDK tests, React build, desktop launch smoke, and GPU image build smoke. See [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

Local full smoke (optional convenience wrapper — not a separate CI job):

```bash
bash scripts/smoke_test.sh
```

Local CI mirror (WSL/bash):

```bash
docker compose build docking-pro
for tier in academic pro; do
  docker compose run --rm --no-deps -e DOCKING_PRO_TIER=$tier \
    docking-pro python -m pytest tests/ -q --tb=line
done
bash scripts/smoke_test.sh
```

---

## Legacy reference

Read-only warfarin hub copies live under `legacy/` for parity checks during development. Additional scripts, configs, and a research data snapshot were archived from `~/warfarin_project` into `legacy/warfarin_hub/` and `legacy/warfarin_research_data/` (copy-only; source repo untouched).
