# GNINA in the CPU image, and the ADFR receptor-prep tier

Date: 2026-12-06. Follows the validation run in `docs/VALIDATION.md`
(`docs/validation/2026-12-06/`), which found GNINA at 0/20 in the CPU image
and ADFR `prepare_receptor` missing.

This is a reading of licence text, not legal advice.

## 1. GNINA on CPU: blocked by NVIDIA's licence scope, not shipped

### What the binary needs

`ldd /usr/local/bin/gnina` in `docking-pro:1.0.2` (GNINA 1.3.2 release binary,
1.43 GB) shows eight missing libraries, not just cuDNN:

```
libcudnn.so.9  libcudart.so.12  libcusparse.so.12  libcufft.so.11
libnvToolsExt.so.1  libcublas.so.12  libcublasLt.so.12  libcusolver.so.11
```

### There is no GNINA build without NVIDIA code

- GNINA 1.3.2 `CMakeLists.txt` starts with `project (gnina C CXX CUDA)` and
  `find_package(CUDA 12.0 REQUIRED)`, and sets `CAFFE2_USE_CUDNN 1`. It pulls
  the CUDA 12.1 libtorch build. No CPU-only build option exists, so a source
  build would still link CUDA and cuDNN.
- The 1.3.2 release notes say "Release build now requires cudnn9". Earlier
  release binaries linked CUDA/cuDNN statically. They still contain NVIDIA code,
  so swapping in an older binary doesn't change the licence question.

So either way, GNINA on CPU means shipping NVIDIA CUDA and cuDNN runtime
code in the CPU image.

### NVIDIA terms (read 2026-12-06)

Sources: cuDNN Software License Agreement and Supplement
(https://docs.nvidia.com/deeplearning/cudnn/latest/reference/eula.html, page
updated 2026-09-02, supplement dated 2022-02-22); CUDA Toolkit EULA
(https://docs.nvidia.com/cuda/eula/index.html, v13.5, updated 2026-01-26).

What the terms allow:

- Redistribution is allowed for the files they mark as distributable. cuDNN
  Supplement §2 says "the runtime files .so and .dll". CUDA EULA Attachment A
  lists cudart, cuBLAS/cuBLASLt, cuFFT, cuSPARSE, cuSOLVER, NVTX (libnvToolsExt)
  and nvJitLink, including versioned file names. Every library GNINA needs is
  distributable.
- Conditions: the application must have material additional functionality.
  The libraries may only be accessed by that application. Object code only,
  and the files must not be modified (CUDA §2.3). Our end-user terms must be
  consistent with NVIDIA's. NVIDIA's notices must be kept, NVIDIA's name may
  not be used to suggest endorsement, the SDK may not be redistributed as a
  stand-alone product, and nothing may make it subject to an open-source
  licence.

**The blocker** is the licence scope clause, which is in both agreements
(cuDNN Supplement §4.1, CUDA EULA §2.1):

> "The SDK is licensed for you to develop applications only for use in
> systems with NVIDIA GPUs."

The CPU image exists for systems that do not have, or do not pass through,
an NVIDIA GPU. Bundling these libraries so GNINA runs on CPU is the use the
scope clause leaves out. The CPU image would be a distribution of NVIDIA
runtime libraries for non-NVIDIA systems. Read literally, the distribution
grant does not cover that. This is a blocker under the task's rule ("if
either licence blocks redistribution, stop and report"), so **no NVIDIA
libraries were added to the CPU image**.

A side issue: the GNINA binary that the CPU image already ships (no NVIDIA
libraries in it, dynamically linked) is unusable there. It is dead weight
(1.4 GB), and the UI offers an engine that can't start.

### Options (product decision, not taken here)

1. **GNINA in the GPU edition only.** Remove the binary from `Dockerfile`, or
   keep it and hide GNINA in CPU deployments (`GNINA_GPU=0`). Fail fast or
   fall back to Vina instead of failing the run. Update the tier comparison and
   docs to match.
2. **Ask NVIDIA** (nvidia-compute-license-questions@nvidia.com) for written
   permission to ship the CUDA/cuDNN runtime in a CPU-only image so GNINA can
   run its CPU path. With that, the change is roughly 1.5–2 GB of pip wheels
   (`nvidia-cudnn-cu12`, `nvidia-cublas-cu12`, `nvidia-cufft-cu12`,
   `nvidia-cusparse-cu12`, `nvidia-cusolver-cu12`, `nvidia-cuda-runtime-cu12`,
   `nvidia-nvtx-cu12`, `nvidia-nvjitlink-cu12`) on `LD_LIBRARY_PATH`. It was
   not tested here, because testing it means building exactly the image the
   licence question is about.
3. **A CPU-only GNINA-compatible scorer** (for example a CPU port of the GNINA
   CNN models through libtorch-cpu). This is engineering work, not a
   packaging change.

## 2. ADFR `prepare_receptor`: allowed, installed with two components removed

### Licence (read from the tarball itself, 2026-12-06)

Tarball: `ADFRsuite_x86_64Linux_1.0.tar.gz` from
`github.com/sannerlab/downloads/releases/download/adfrsuite-1.0/`, 103,535,757
bytes, sha256 `b7754d348cdcd0ba257583b7ff8a348463c9f079300d442ff87068c453379c02`
(pinned in `Dockerfile`). It carries `LICENSE.md`, `LICENSE-MSMS.md`,
`THIRD_PARTY_NOTICES.md` and `COPYING.LESSER`.

- **Main licence: Sannerlab MIT-like Source-Available License v1.0**
  (© 2026 Michel F. Sanner and Scripps Research).
  - §1 grants use, modification, distribution, sublicensing and sale "without
    restriction on commercial, academic, educational, scientific, or other
    fields of use", except for Excluded Persons and Organizations.
  - The licence states that it replaces any older notice on Sanner-lab files
    (LGPL, BSD, MIT, MPL or the MGLTools agreement). The non-commercial
    MGLTools wording on old MolKit/AutoDockTools copies therefore doesn't apply
    to the files in this tarball.
- **Exclusion (§2, §4):** no rights for Schrödinger, Inc., its parents,
  subsidiaries or controlled affiliates, their employees, or anyone acting for
  them. §4.7: "A licensee may not knowingly distribute, sublicense, or provide
  copies of the Software to an Excluded Person or Excluded Organization".
  **This is a sales-side condition for us. Don't sell or supply a pack that
  contains ADFR to Schrödinger or its affiliates without written authorisation
  from Sanner (§9).**
- **Notice duty (§5):** the copyright notice, the licence and the exclusion
  clauses must be included in every copy. A modified version must keep the
  notices, and its changes must be identified.
- **Third-party parts** (from `THIRD_PARTY_NOTICES.md`):
  - **MSMS / MSLIB:** closed-source. Academic use only; commercial use needs a
    licence from Sanner. Not used by prepare_receptor. → **Removed.**
  - **UTpackages** (University of Texas at Austin): free only for
    non-commercial use. → **Removed.**
  - **STRIDE:** academic-only, but the program is *not* in the tarball. Only
    ProDy's wrapper is, so there's nothing to remove.
  - **CrankiteAD/ADCP engine:** LGPL-2.0. Unmodified separate program, so the
    licence text ships.
  - **PDB2PQR/PROPKA:** GPL-2.0+. **Open Babel 2:** GPL. Unmodified, covered by
    our existing GPL source offer.
  - PIL, munkres (BSD), Python 2.7, matplotlib fonts: permissive.

Verdict: **redistribution in the commercial image is allowed**, provided we
(a) ship the licence and notices, (b) remove MSMS/MSLIB and UTpackages,
(c) record the removal, and (d) observe the Schrödinger exclusion.

### What the image build does

- A new `adfr-builder` stage downloads the pinned tarball (resumable, with
  retries and a sha256 check). For slow or offline builds you can pass
  `--build-context adfr-src=<dir holding the tarball>`. It then runs
  `echo N | install.sh -d /opt/adfrsuite`. The installer asks "ACADEMIC
  INSTALLATION (Y/N)?" and N selects the **commercial** variant, which uses
  the MSMS-free `mslib` stub (`mslibCOM`).
- It copies `LICENSE.md`, `THIRD_PARTY_NOTICES.md` and `COPYING.LESSER` to
  `/opt/adfrsuite/licenses/`.
- Even the commercial install leaves three paths that aren't licensed for
  commercial use: `bin/msms`, `CCSBpckgs/mslibACA` (MSMS) and
  `CCSBpckgs/UTpackages`. The build deletes them, fails if any is missing,
  and records the change in `/opt/adfrsuite/licenses/MODIFICATIONS.txt`.
  Open Babel's `msmsformat.so` (a GPL file-format reader, not MSMS code)
  and PmvApp's `msms*.py` wrappers (Sanner-lab code under the main licence)
  stay.
- The runtime stage copies `/opt/adfrsuite` and symlinks **only**
  `prepare_receptor` into `/usr/local/bin`. The suite's `bin/` also wraps
  its own Python 2.7 and Open Babel 2, which must not shadow the image's
  Open Babel 3.1.1.
- `scripts/generate_third_party_notices.py` lists ADFR in Part 1 and
  reproduces the four licence files in a new Part 6.

### Verification (2026-12-06)

On this connection the full `Dockerfile` build didn't get past the
`fpocket` `git clone` (the network dropped after 9 minutes). The ADFR stage
itself built cleanly, including the removal checks. To test ADFR in a shipped
runtime, the ADFR stages and runtime lines were extracted word for word from
`Dockerfile` and layered on `docking-pro:1.0.2`, tagged `docking-pro:adfr-test`
(image `sha256:e6b6e11a…`). Results in that image:

- `prepare_receptor` is on PATH (`/usr/local/bin/prepare_receptor` →
  `/opt/adfrsuite/bin/prepare_receptor`). `obabel` and `python` still
  resolve to the image's own (`/opt/venv/bin`, Open Babel 3.2.1, Python
  3.11), so the suite's Python 2.7 and Open Babel 2 shadow nothing.
- `/opt/adfrsuite/licenses/` holds LICENSE.md, THIRD_PARTY_NOTICES.md,
  COPYING.LESSER and MODIFICATIONS.txt. `bin/msms`, `CCSBpckgs/mslibACA`
  and `CCSBpckgs/UTpackages` are gone. The install is 397 MB.
- `prepare_receptor -r 1HSG(protein) -A hydrogens -U nphs_lps_waters_deleteAltB`
  (the app's exact flags) exits 0 and writes 1,846 typed atoms (C, HD, OA, N,
  A, SA).
- App path: `protein_prep.protein_to_pdbqt()` with Meeko made unavailable
  logs "fell back to ADFR prepare_receptor" and returns `tool='adfr'`. The
  three-tier chain now has its middle tier.
- Redock on the ADFR-prepared receptor: Vina 1HSG/MK1, exhaustiveness 4,
  seed 42 gives a top pose at −11.14 kcal/mol, heavy-atom RMSD 0.43 Å to the
  crystal ligand.
- `gnina --version` still fails (`libcudnn.so.9` missing), as expected given
  §1. **No GNINA redock was possible in the CPU image.**

`THIRD_PARTY_NOTICES.txt` was regenerated from `docking-pro:adfr-test`, so its
header names that image. Next to the 1.0.2 notices, the only other changes are
the ADFR entry in Part 1 and the new Part 6. Regenerate it from the real
release image when the packs are next built.
