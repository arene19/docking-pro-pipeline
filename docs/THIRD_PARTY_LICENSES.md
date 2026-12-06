# Third-party licenses — Arene Docking 1.0.2

Audit date: 2026-12-06. Scope: everything a customer receives — the CPU Docker
image `docking-pro:1.0.2` (inspected live: Python package metadata, Dockerfile
install steps), the React bundle in `web/dist`, and the Windows desktop shell
(`desktop/src-tauri`, Tauri). The GPU image (`Dockerfile.gpu`) was **not**
inspected live; its extra components are listed from the Dockerfile only.

> This is an engineering inventory, not legal advice. The flagged items need
> review by counsel before selling a closed-source product. Nothing was
> removed or changed as part of this audit.

## Summary of findings

| # | Component | License | How we use it | Risk for a closed commercial product |
|---|-----------|---------|---------------|--------------------------------------|
| 1 | **PLIP 3.0.1** (Python) | **GPL-2.0-only** | **Imported in-process** (`from plip.structure.preparation import PDBComplex` in `pipeline/analysis.py`, `viz/pose_interactions.py`) | **HIGH.** Importing and calling GPL code in the same Python process as our proprietary code, and shipping both in one image, is widely treated (FSF position) as creating a combined/derivative work that must be GPL-licensed as a whole. |
| 2 | **Open Babel 3.1.1** — `openbabel` apt package, `libopenbabel`, Python bindings (`openbabel-wheel 3.1.1.23`, `openbabel 3.2.1`) | **GPL-2.0** | `obabel` CLI via subprocess (`pipeline/protein_prep.py`, `workflow/run_manager.py`, `workflow/results_view.py`); Python bindings loaded in-process **through PLIP** | **HIGH via PLIP** (same in-process issue). CLI-only use is normally "mere aggregation" and acceptable if GPL obligations are met (license text, source offer). |
| 3 | **GNINA 1.3.2** prebuilt binary (`scripts/install_gnina.sh`) | Dual GPL-2.0 / Apache-2.0 upstream, but the release binary links Open Babel, so the binary we ship is **effectively GPL-2.0** | Subprocess (`pipeline/gnina_engine.py`, `workflow/run_manager.py`) | **MEDIUM.** Separate executable = aggregation, so allowed, but we distribute a GPL binary: we must ship the GPL text and provide (or offer) the exact corresponding source. Also bundles libtorch (BSD) and, in the GPU variant, NVIDIA libraries (see 8). |
| 4 | **Meeko 0.7.1** | LGPL-2.1 (or later) | Imported in-process | **LOW–MEDIUM.** Unmodified LGPL library loaded dynamically is normally fine: ship the license and keep it replaceable (it is a separate package in the image). |
| 5 | **fpdf2 2.8.8** | LGPL-3.0-only | Imported in-process (PDF reports) | **LOW–MEDIUM.** Same as Meeko; LGPL-3 "installation information" duties apply to consumer devices, not to this product. |
| 6 | OpenJDK (`default-jre-headless`, for P2Rank) | GPL-2.0 with Classpath Exception | JVM runs P2Rank | LOW. The Classpath Exception exists for this. Ship notices. |
| 7 | MPL-2.0: `certifi`, `gemmi`, `fqdn`; Rust crates `cssparser`, `selectors`, `dtoa-short`, `option-ext` | MPL-2.0 (file-level copyleft) | Unmodified | LOW. Ship notices; only modified MPL files would have to be published. |
| 8 | GPU image: `nvidia/cuda:12.8.1-cudnn-runtime-ubuntu22.04` base, GNINA `cuda12.8` binary | NVIDIA CUDA / cuDNN EULAs | Base image | **REVIEW.** Redistributing CUDA/cuDNN runtime in a container is allowed under NVIDIA's terms with conditions; confirm against the current EULA before shipping GPU packs. |
| 9 | Unknown metadata: `stmol 0.0.9`, `ipyspeck 0.6.1` | Not declared in package metadata | Streamlit 3D viewer (legacy UI) | **VERIFY** upstream license files. They also pull in the whole Jupyter stack (`jupyterlab`, `notebook`, `ipykernel`, `nbconvert`, …), which the product does not use. |
| 10 | OpenMM 8.6.0 | MIT core; some platform plugins LGPL | Imported (via PDBFixer) | LOW. Verify which platform libraries are present; ship notices. |

Everything else found is permissive (MIT, BSD, Apache-2.0, ISC, PSF, Zlib,
Unicode, CDLA-Permissive, Boost, Biopython License Agreement) and needs only
attribution — see the full tables below.

### What this means for the beta

1. **PLIP is the blocker.** As long as PLIP (and through it the Open Babel
   Python bindings) runs inside our Python process, the conservative reading
   is that the shipped server code is a GPL-2.0 combined work. Options to put
   to counsel, from least to most work:
   - run PLIP only as a separate process (its own CLI / a small wrapper
     script, exchanging files), publish that wrapper and ship PLIP/Open
     Babel source — the same arms-length pattern as `obabel` and `gnina`;
   - make interaction analysis an optional component the customer installs
     themselves;
   - replace PLIP with a permissively licensed interaction-fingerprint
     library (for example ProLIF, Apache-2.0 — check its dependencies'
     licenses before adopting).
2. **GPL binaries (obabel, gnina, Open Babel libs)** are acceptable as separate
   programs if every pack and image includes the license texts, a written
   source offer (or the source itself) for the exact versions, and a
   `THIRD_PARTY_NOTICES` file. None of this is shipped today.
3. **Notices are missing in general.** No customer artifact currently ships
   third-party license texts or attributions (Debian keeps
   `/usr/share/doc/*/copyright` inside the image; Python wheels keep theirs
   in `site-packages/*.dist-info`, but nothing customer-visible points to
   them). Add a generated notices file to the pack and the desktop app's
   About/Settings screen.
4. **Trim the image.** The Jupyter stack and Streamlit-only viewers are not
   part of the shipped React product; removing them shrinks both the license
   surface and the attack surface (a separate change; not done here).

## Bundled programs and system libraries (Docker image)

| Component | Version | Source | License | Notes |
|-----------|---------|--------|---------|-------|
| AutoDock Vina (`autodock-vina` apt) | Debian bookworm | apt | Apache-2.0 | subprocess |
| Vina Python bindings (`vina`) | 1.2.7 | pip | Apache-2.0 | in-process |
| GNINA | 1.3.2 | GitHub release binary | GPL-2.0 / Apache-2.0 dual; binary links Open Babel → GPL-2.0 | flagged #3 |
| Open Babel (`openbabel`, `libopenbabel-dev`) | 3.1.1 | apt | GPL-2.0 | flagged #2 |
| fpocket | git HEAD (unpinned) | built from github.com/Discngine/fpocket | MIT | pin a commit for reproducible builds |
| P2Rank | 2.5 | GitHub release | MIT | needs Java |
| OpenJDK (`default-jre-headless`) | Debian bookworm (17) | apt | GPL-2.0 + Classpath Exception | flagged #6 |
| Boost (`libboost-all-dev`) | Debian bookworm | apt | BSL-1.0 | build/runtime libs; `-dev` packages not needed at runtime |
| NetCDF (`libnetcdf-dev`) | Debian bookworm | apt | NetCDF (BSD-style) | |
| curl | Debian bookworm | apt | curl (MIT-style) | |
| Python | 3.11 | `python:3.11-slim-bookworm` | PSF-2.0 | |
| Debian base system | bookworm | base image | mixed (GPL, LGPL, BSD, …) | aggregation; copyright files in `/usr/share/doc` |
| GPU only: CUDA 12.8.1 + cuDNN runtime | 12.8.1 | `nvidia/cuda` base | NVIDIA EULAs | flagged #8 |

## Front end (`web/dist`, shipped in the image)

| Package | Version | License |
|---------|---------|---------|
| react | 19.2.7 | MIT |
| react-dom | 19.2.7 | MIT |
| react-router-dom | 7.18.1 | MIT |
| 3dmol | 2.4.2 | BSD-3-Clause |

(Build-only tooling — Vite, TypeScript, esbuild — is not shipped.)

## Desktop shell (`desktop/src-tauri`, Windows `.exe`)

499 crates in `Cargo.lock`. Licenses resolved from the local cargo registry
for the 282 crates compiled on Windows:

| License | Crates |
|---------|--------|
| MIT OR Apache-2.0 (incl. spelling variants) | 182 |
| MIT | 49 |
| Unicode-3.0 (ICU4X data crates) | 18 |
| MPL-2.0 (`cssparser`, `cssparser-macros`, `selectors`, `dtoa-short`, `option-ext`) | 5 |
| Unlicense OR MIT | 6 |
| BSD-3-Clause and combinations | 6 |
| ISC / Zlib / CC0 / 0BSD combinations | 9 |
| CDLA-Permissive-2.0 (`webpki-roots`) | 2 |

The other 217 crates are Linux/macOS/Android-only (GTK, WebKitGTK, Cocoa, …)
or were not in the local registry; they follow the same MIT/Apache norm but
were not verified. Before shipping Linux builds, run `cargo deny check
licenses` (or `cargo about`) online to confirm all 499. The WebView2 runtime
is Microsoft's and is not bundled in the `.exe`.

## Python packages in the image (176, from installed package metadata)

`License` is the declared license expression/field; `Classifier` is the PyPI
trove classifier when present. Flags: **GPL**, *LGPL*, MPL, ? = undeclared.

| Package | Version | License | Classifier | Flag |
|---------|---------|---------|------------|------|
| adjusttext | 1.4.0 | MIT |  |  |
| altair | 6.2.2 | Copyright (c) 2015-2025, Vega-Altair Developers | BSD License |  |
| annotated-doc | 0.0.5 | MIT |  |  |
| annotated-types | 0.8.0 | MIT | MIT License |  |
| anyio | 4.14.2 | MIT |  |  |
| argon2-cffi | 25.1.0 | MIT |  |  |
| argon2-cffi-bindings | 26.1.0 | MIT |  |  |
| arrow | 1.4.0 |  | Apache Software License |  |
| asttokens | 3.0.2 | Apache 2.0 |  |  |
| async-lru | 2.3.0 | MIT License | MIT License |  |
| attrs | 26.1.0 | MIT |  |  |
| authlib | 1.8.0 | BSD-3-Clause | BSD License |  |
| babel | 2.18.0 | BSD-3-Clause | BSD License |  |
| beautifulsoup4 | 4.15.0 | MIT License | MIT License |  |
| biopython | 1.87 | LicenseRef-Biopython-License-Agreement |  |  |
| bleach | 6.4.0 | Apache Software License |  |  |
| blinker | 1.9.0 |  | MIT License |  |
| boto3 | 1.43.86 | Apache-2.0 |  |  |
| botocore | 1.43.86 | Apache-2.0 |  |  |
| cachetools | 7.1.8 | MIT |  |  |
| certifi | 2026.7.22 | MPL-2.0 | Mozilla Public License 2.0 (MPL 2.0) | MPL |
| cffi | 2.1.1 | MIT-0 |  |  |
| charset-normalizer | 3.5.1 | MIT |  |  |
| click | 8.5.0 | BSD-3-Clause |  |  |
| cloudpickle | 3.1.2 | BSD-3-Clause | BSD License |  |
| comm | 0.2.3 | BSD 3-Clause License | BSD License |  |
| contourpy | 1.3.3 | BSD 3-Clause License | BSD License |  |
| cryptography | 50.0.1 | Apache-2.0 OR BSD-3-Clause |  |  |
| cycler | 0.12.1 | Copyright (c) 2015, matplotlib project | BSD License |  |
| debugpy | 1.8.21 | MIT | MIT License |  |
| defusedxml | 0.7.1 | PSFL | Python Software Foundation License |  |
| deprecation | 2.1.0 | Apache 2 | Apache Software License |  |
| dimorphite_dl | 2.0.2 | Apache-2.0 |  |  |
| et_xmlfile | 2.0.0 | MIT | MIT License |  |
| executing | 2.2.1 | MIT | MIT License |  |
| fastapi | 0.141.1 | MIT |  |  |
| fastjsonschema | 2.22.2 | BSD-3-Clause | BSD License |  |
| fonttools | 4.64.0 | MIT |  |  |
| fpdf2 | 2.8.8 | LGPL-3.0-only |  | *LGPL* |
| fqdn | 1.5.1 | MPL 2.0 | Mozilla Public License 2.0 (MPL 2.0) | MPL |
| gemmi | 0.7.5 | MPL-2.0 | Mozilla Public License 2.0 (MPL 2.0) | MPL |
| gitdb | 4.0.12 | BSD License | BSD License |  |
| gitpython | 3.1.61 | BSD-3-Clause |  |  |
| h11 | 0.16.0 | MIT | MIT License |  |
| httpcore | 1.0.9 | BSD-3-Clause | BSD License |  |
| httptools | 0.8.0 | MIT |  |  |
| httpx | 0.28.1 | BSD-3-Clause | BSD License |  |
| idna | 3.19 | BSD-3-Clause |  |  |
| iniconfig | 2.3.0 | MIT |  |  |
| ipykernel | 7.3.0 | BSD-3-Clause |  |  |
| ipyspeck | 0.6.1 |  |  | ? |
| ipython | 9.17.1 | BSD-3-Clause |  |  |
| ipython_pygments_lexers | 1.1.1 |  | BSD License |  |
| ipywidgets | 7.6.3 | BSD | BSD License |  |
| isoduration | 20.11.0 | UNKNOWN | ISC License (ISCL) |  |
| itsdangerous | 2.2.0 |  | BSD License |  |
| jedi | 0.20.0 | MIT | MIT License |  |
| jinja2 | 3.1.6 |  | BSD License |  |
| jmespath | 1.1.0 | MIT | MIT License |  |
| joblib | 1.6.0 | BSD-3-Clause |  |  |
| joserfc | 1.7.5 | BSD-3-Clause | BSD License |  |
| json5 | 0.15.0 | Files: Everything except for the benchmarks/*.json files. | Apache Software License |  |
| jsonpointer | 3.1.1 | Modified BSD License | BSD License |  |
| jsonschema | 4.26.0 | MIT |  |  |
| jsonschema-specifications | 2025.9.1 | MIT |  |  |
| jupyter-events | 0.12.1 | BSD 3-Clause License | BSD License |  |
| jupyter-lsp | 2.3.1 | BSD-3-Clause | BSD License |  |
| jupyter_builder | 1.2.2 | BSD-3-Clause AND MIT AND ISC | BSD License |  |
| jupyter_client | 8.10.0 | BSD 3-Clause License | BSD License |  |
| jupyter_core | 5.9.1 | BSD-3-Clause |  |  |
| jupyter_packaging | 0.12.3 | BSD 3-Clause License | BSD License |  |
| jupyter_server | 2.21.0 | BSD 3-Clause License | BSD License |  |
| jupyter_server_terminals | 0.5.4 | BSD 3-Clause License | BSD License |  |
| jupyterlab | 4.6.3 | Copyright (c) 2015-2025 Project Jupyter Contributors | BSD License |  |
| jupyterlab_pygments | 0.3.0 | Copyright (c) 2015 Project Jupyter Contributors | BSD License |  |
| jupyterlab_server | 2.28.0 | Copyright (c) 2015-2017, Project Jupyter Contributors | BSD License |  |
| jupyterlab_widgets | 3.0.17 | Copyright (c) 2015 Project Jupyter Contributors | BSD License |  |
| kiwisolver | 1.5.1 | ========================= | BSD License |  |
| lark | 1.3.1 | MIT | MIT License |  |
| loguru | 0.7.3 |  | MIT License |  |
| lxml | 6.1.3 | BSD-3-Clause |  |  |
| markupsafe | 3.0.3 | BSD-3-Clause |  |  |
| matplotlib | 3.10.9 | License agreement for matplotlib versions 1.3.0 and later | Python Software Foundation License |  |
| matplotlib-inline | 0.2.2 | BSD-3-Clause |  |  |
| meeko | 0.7.1 | LGPL-2.1 | GNU Lesser General Public License v2 or later (LGPLv2+) | *LGPL* |
| mistune | 3.3.4 | BSD-3-Clause | BSD License |  |
| narwhals | 2.25.0 | MIT |  |  |
| nbclient | 0.11.0 | BSD 3-Clause License | BSD License |  |
| nbconvert | 7.17.1 | BSD 3-Clause License | BSD License |  |
| nbformat | 5.11.1 | BSD 3-Clause License | BSD License |  |
| nest-asyncio2 | 1.7.2 | BSD | BSD License |  |
| notebook | 7.6.2 | BSD 3-Clause License | BSD License |  |
| notebook_shim | 0.2.4 | BSD 3-Clause License | BSD License |  |
| numpy | 2.4.4 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |  |  |
| openbabel | 3.2.1 | GPL-2.0-only | GNU General Public License (GPL) | **GPL** |
| openbabel-wheel | 3.1.1.23 | GNU GENERAL PUBLIC LICENSE | GNU General Public License (GPL) | **GPL** |
| openmm | 8.6.0 | Python Software Foundation License (BSD-like) |  |  |
| openpyxl | 3.1.5 | MIT | MIT License |  |
| overrides | 7.7.0 | Apache License, Version 2.0 |  |  |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause |  |  |
| pandas | 3.0.2 | BSD 3-Clause License | BSD License |  |
| pandocfilters | 1.5.1 | BSD-3-Clause | BSD License |  |
| parso | 0.8.7 | MIT | MIT License |  |
| pdbfixer | 1.12.0 | MIT | MIT License |  |
| pexpect | 4.9.0 | ISC license | ISC License (ISCL) |  |
| pillow | 12.3.0 | MIT-CMU |  |  |
| pip | 26.2.1 | MIT |  |  |
| platformdirs | 4.11.7 | MIT | MIT License |  |
| plip | 3.0.1 | GPL-2.0-only |  | **GPL** |
| pluggy | 1.6.0 | MIT | MIT License |  |
| prody | 2.6.1 | MIT License | MIT License |  |
| prometheus_client | 0.26.0 | Apache-2.0 AND BSD-2-Clause |  |  |
| prompt_toolkit | 3.0.53 |  | BSD License |  |
| protobuf | 7.36.1 | 3-Clause BSD License |  |  |
| psutil | 7.2.2 | BSD-3-Clause |  |  |
| ptyprocess | 0.7.0 | UNKNOWN | ISC License (ISCL) |  |
| pure_eval | 0.2.3 | MIT | MIT License |  |
| py3dmol | 2.5.5 | MIT | MIT License |  |
| pyarrow | 24.0.0 | Apache-2.0 |  |  |
| pycparser | 3.0 | BSD-3-Clause |  |  |
| pydantic | 2.13.5 | MIT |  |  |
| pydantic_core | 2.46.5 | MIT |  |  |
| pydeck | 0.9.3 | Apache License 2.0 |  |  |
| pygments | 2.21.0 | BSD-2-Clause |  |  |
| pyparsing | 3.1.1 |  | MIT License |  |
| pypdf | 6.16.2 | BSD-3-Clause |  |  |
| pytest | 9.1.1 | MIT |  |  |
| python-dateutil | 2.9.0.post0 | Dual License | BSD License; Apache Software License |  |
| python-json-logger | 4.2.0 | BSD-2-Clause |  |  |
| python-multipart | 0.0.32 | Apache-2.0 | Apache Software License |  |
| pyyaml | 6.0.3 | MIT | MIT License |  |
| pyzmq | 27.2.0 | BSD-3-Clause |  |  |
| rdkit | 2025.9.6 | BSD-3-Clause |  |  |
| referencing | 0.37.0 | MIT |  |  |
| requests | 2.33.1 | Apache-2.0 | Apache Software License |  |
| rfc3339-validator | 0.1.4 | MIT license | MIT License |  |
| rfc3986-validator | 0.1.1 | MIT license | MIT License |  |
| rfc3987-syntax | 1.1.0 | MIT | Apache Software License |  |
| rpds-py | 2026.6.3 | MIT |  |  |
| s3transfer | 0.19.2 | Apache License 2.0 | Apache Software License |  |
| scikit-learn | 1.9.0 | BSD-3-Clause |  |  |
| scipy | 1.17.1 | Copyright (c) 2001-2002 Enthought, Inc. 2003, SciPy Develope | BSD License |  |
| seaborn | 0.13.2 |  | BSD License |  |
| send2trash | 2.1.0 | BSD-3-Clause |  |  |
| setuptools | 84.0.0 | MIT |  |  |
| six | 1.17.0 | MIT | MIT License |  |
| smmap | 5.0.3 | BSD-3-Clause | BSD License |  |
| soupsieve | 2.9.2 | MIT | MIT License |  |
| stack-data | 0.6.3 | MIT | MIT License |  |
| starlette | 1.6.0 | BSD-3-Clause |  |  |
| stmol | 0.0.9 |  |  | ? |
| streamlit | 1.59.2 | Apache-2.0 |  |  |
| tenacity | 9.1.4 | Apache 2.0 | Apache Software License |  |
| terminado | 0.18.1 | BSD 2-Clause License | BSD License |  |
| threadpoolctl | 3.6.0 | BSD-3-Clause | BSD License |  |
| tinycss2 | 1.5.1 |  | BSD License |  |
| toml | 0.10.2 | MIT | MIT License |  |
| tomlkit | 0.15.1 | MIT | MIT License |  |
| tornado | 6.5.8 | Apache-2.0 | Apache Software License |  |
| traitlets | 5.16.1 | BSD 3-Clause License | BSD License |  |
| typing-inspection | 0.4.4 | MIT |  |  |
| typing_extensions | 4.16.0 | PSF-2.0 |  |  |
| tzdata | 2026.3 | Apache-2.0 |  |  |
| uri-template | 1.3.0 | MIT License | MIT License |  |
| urllib3 | 2.7.0 | MIT |  |  |
| uvicorn | 0.52.4 | BSD-3-Clause |  |  |
| vina | 1.2.7 | Apache-2.0 | Apache Software License |  |
| watchdog | 6.0.0 | Apache-2.0 | Apache Software License |  |
| wcwidth | 0.8.3 | MIT |  |  |
| webcolors | 25.10.0 | BSD-3-Clause | BSD License |  |
| webencodings | 0.6.1 |  | BSD License |  |
| websocket-client | 1.9.2 | Apache-2.0 |  |  |
| websockets | 17.1 | BSD-3-Clause |  |  |
| wheel | 0.48.0 | MIT |  |  |
| widgetsnbextension | 3.5.2 | BSD | BSD License |  |

`docking-pro` (this product) omitted. Regenerate with `docker exec docking-pro-api python` + `importlib.metadata` (see git history of this file).
