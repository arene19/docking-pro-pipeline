# A CPU-capable neural rescorer, and a binding-free-energy step: what we may sell

Date: 2026-12-28. Survey against `origin/main` at `09837dc`.
Follows `docs/decisions/GNINA_CPU_AND_ADFR.md`, which established that GNINA's
CNN rescoring cannot run in the CPU image, and that the NVIDIA libraries it
needs may not be shipped to non-NVIDIA systems. CPU-only labs — most of the
target market — therefore have empirical scoring only (Vina, Vinardo, and the
consensus rank across them).

This is a reading of licence text, not legal advice.

**No integration was done.** No scoring code, pipeline default or published
figure was changed. Nothing was added to the image or to `requirements*.txt`;
every measurement below ran in a throwaway container against the unmodified
`docking-pro:1.0.4`.

## The answer

1. **No neural rescorer surveyed here can be shipped in a sold offline pack.**
   The blocker is not the code licence — most are BSD/MIT/Apache — it is the
   **training data**. Every candidate is trained on PDBbind, whose live terms
   forbid passing derivative data to third parties without written
   authorisation from Fudan University and TopScience.
2. **ODDT is the clearest case and should not be shipped.** `pip install oddt`
   does not merely use PDBbind — it **redistributes 4,631 PDBbind binding
   affinities and the PDBbind v2007–v2016 set-membership index** as plain CSV
   inside the wheel. That is the dataset itself, not an arguable claim about
   whether trained weights are derivative.
3. **MM/GBSA via OpenMM is licence-clean, and OpenMM is already in the image.**
   OpenMM's API, Reference and CPU platforms are MIT — exactly the parts a CPU
   rescorer uses — and `docking-pro:1.0.4` already ships OpenMM 8.6.1 with a
   working CPU platform. The free-energy step adds **0 MB** to the pack. The
   ligand force field was the open question, and it now has an answer that also
   costs nothing: RDKit's MMFF94, already in the image, fully typed all three
   test ligands with real partial charges and vdW parameters in under a
   millisecond each (§5). The caveat that survives is scientific, not
   licensing: MMFF94 ligand with Amber14 protein is force-field inconsistent,
   so this ships as a ranking score and never as an affinity.
4. **On a laptop-class box, single-point rescoring is affordable and minimised
   MM/GBSA is not — by a factor of about two hundred.** Measured on 8 physical
   cores: a 40-compound screen costs **14–30 s** single-point, against
   **47–92 minutes** if each pose is minimised for 200 steps. The usable
   product is the single-point score. This is the difference between a feature
   nobody notices and one nobody waits for, and it is the main engineering
   constraint on the work (§5).
5. **`gmx_MMPBSA` is GPL-3.0 and AmberTools is partly GPL-3.0-or-later.**
   Neither can be linked into our process; AmberTools would also add multiple
   GB to every pack, which fails the task's own usability bar.
6. **There is a constructive route to a neural rescorer**, if one is wanted:
   train our own on **CrossDocked2020, which is CC0 1.0** and explicitly allows
   commercial use. Pose ranking — what CPU labs actually lack — is exactly what
   CrossDocked2020 labels, so no affinity data is needed. This is new work, not
   an adoption, and it is not recommended before the pose benchmark lands.

## 1. Why the licence question lands on the training data

For a scorer shipped in an offline pack, four licences have to clear, not one:
the **code**, the **weights**, the **training data** that the weights encode,
and whether **redistribution inside a commercial bundle** is permitted. Code is
usually the permissive one, so checking only the repository badge gives a
false pass.

### The PDBbind terms

PDBbind is the training set for every structure-based ML scoring function in
this survey. Since January 2024 it is distributed through PDBbind+, which is
explicit that this is a commercial product:

> "We have taken a significant step towards the commercialization of the
> PDBbind database starting from version 2021."
> — https://www.pdbbind-plus.org.cn/subscription-benefits (read 2026-12-28)

The operative clause is Article 2.4 of the licence agreement:

> "you may not, in any way, re-distribute, disseminate, lend, or transfer the
> raw data obtained from the PDBbind+ platform to third parties. You may
> generate derivative data based on the raw data obtained from PDBbind+, but
> these derivative data are limited to internal use only by yourself and
> members of your organization at the same site. Without specific written
> authorization from Fudan University and TopScience, you also may not, in any
> way, re-distribute, disseminate, lend, or transfer the derivative data you
> generate to third parties."
> — https://www.pdbbind-plus.org.cn/termofuse, "LICENSE AGREEMENT FOR DEMO
> USERS", Article 2.4 (read 2026-12-28)

Two readings matter to us. Trained weights are plausibly "derivative data
generated from the raw data", in which case redistributing them needs written
authorisation. A table of PDBbind affinities is unambiguously the raw data.

**What I could not establish, and it matters.** The weights in these
repositories were trained between about 2019 and 2023, on PDBbind v2016–v2020,
obtained from the older free PDBbind-CN site — *not* under the PDBbind+
agreement quoted above. PDBbind+ says v2020 and earlier remain free on
`http://www.pdbbind.org.cn/`, which "will not be updated in the future". That
site now serves a self-signed TLS certificate and could not be read, and I did
not obtain an archived copy, so **I have not read the terms under which these
weights were actually made.** Under this task's own rule, a candidate whose
terms cannot be established is not a candidate. That is the position every
weights-only candidate below sits in: not proven fatal, but not clearable
either, and the burden is on us as the redistributor.

### The ODDT case is different, and it is settled

ODDT does not ship trained weights at all. It ships PDBbind-derived descriptor
tables and trains the model on the lab's own machine at first use. Those tables
are declared as package data and are present in the published sdist:

```
# oddt-0.7/setup.py:13-14
package_data={'oddt.scoring.functions': ['NNScore/*.csv',
                                         'RFScore/*.csv',
```

```
$ tar tzf oddt-0.7.tar.gz | grep csv
oddt-0.7/oddt/scoring/functions/RFScore/rfscore_descs_v3.csv
oddt-0.7/oddt/scoring/functions/RFScore/rfscore_descs_v2.csv
oddt-0.7/oddt/scoring/functions/RFScore/rfscore_descs_v1.csv
oddt-0.7/oddt/scoring/functions/NNScore/nnscore_descs.csv
```

The header of `rfscore_descs_v2.csv` is the PDBbind index:

```
pdbid,2016_general,2016_refined,2016_core,2015_general,...,2007_core,act,0,1,2,...,215
```

```
{'pdbid': '10gs', 'act': '6.4',  '2016_general': 'True', '2016_refined': 'True', '2007_core': 'True'}
{'pdbid': '11gs', 'act': '5.82', '2016_general': 'True', '2016_refined': 'False','2007_core': 'False'}
{'pdbid': '184l', 'act': '4.72', '2016_general': 'True', '2016_refined': 'True', '2007_core': 'False'}
```

4,631 rows; `act` runs 0.49–13.96 with mean 6.35, which is PDBbind's
`-logKd/Ki` scale, and `10GS = 6.40` matches the PDBbind index. So the file
carries, per PDB code, **the curated binding affinity and the general/refined/
core set membership for seven PDBbind releases**. Shipping the ODDT wheel in a
pack redistributes that. ODDT's own BSD-3-Clause licence does not help: the
BSD grant is Maciej Wójcikowski's to give over his code, not Fudan's over
PDBbind's affinities.

This is also why the usual mitigation does not work. Running the scorer as a
separate process cures copyleft linking; it does nothing about redistributing
someone else's data.

### For contrast: our own benchmark set is clean

`src/docking_pro/validation/benchmark_sets/casf2013_core_subset20.json` lists
20 PDB codes and nothing else — no affinities — and fetches structures from
RCSB at run time. The ID list was taken from a public third-party mirror, and
PDB coordinates are public domain. Our published redocking figure
(`docs/VALIDATION.md`) therefore carries no PDBbind redistribution exposure,
and no change is needed there. That figure is deliberately not restated here:
it has one home, alongside its own sample size and confidence interval, and a
statistic duplicated across documents is a statistic that drifts.

## 2. Licence table — neural rescorers

Read 2026-12-28. Repositories pinned to the commit read.

| Candidate | Code licence | Weights licence | Training data | Ship in a sold offline pack? |
|---|---|---|---|---|
| **ODDT RFScore v1/v2/v3, NNScore** `oddt/oddt` @ `65fd6410cb2c` | BSD-3-Clause (`LICENSE`, © 2014 Maciej Wójcikowski) | No weights shipped — model is trained on the lab's machine at first `load()` | **PDBbind v2007–v2016, redistributed in the wheel** as `rfscore_descs_v*.csv`, `nnscore_descs.csv` (`setup.py:13-14`) | **No.** Direct redistribution of PDBbind affinities + set index. Not curable by subprocess isolation. |
| **RTMScore** `sc8668/RTMScore` @ `3280de1b1041` | MIT (`LICENSE`, © 2023 sc8668) | Same MIT, no separate weights terms. `trained_models/rtmscore_model{1,2,3}.pth`, 10.8 MB each — pleasingly small | PDBbind (README cites PDBbind + CASF-2016 + PDBbind-CrossDocked-Core) | **No — unestablished.** Weights-only, so it turns on whether weights are "derivative data" and on the pre-2024 terms I could not read. Also pins `mdanalysis==2.0.0`, GPL-2.0+ at that version (current MDAnalysis is LGPLv3+, so this part is fixable). |
| **DeepDock** `OptiMaL-PSE-Lab/DeepDock` @ `ab1e45044c5e` | MIT (`LICENSE`, © 2021 OptiMaL PSE Lab) | Same MIT. `Trained_models/DeepDock_pdbbindv2019_13K_minTestLoss.chk`, 15.3 MB | **PDBbind v2019** — named in the weight filename | **No — unestablished.** Same position as RTMScore. |
| **KarmaDock** `schrojunzhang/KarmaDock` @ `9a35d0cb7caa` | Apache-2.0 (`LICENSE`) | Same Apache-2.0. `trained_models/karmadock_screening.pkl`, 15.6 MB | PDBbind 2020. Repo **also ships `pdbbind2020.csv`, 10.3 MB** — a PDBbind index table, the same problem as ODDT, though it is only needed for training/eval and is separable from inference | **No — unestablished** for the weights; the bundled CSV must not be shipped at all. Built for GPU; CPU inference not assessed, as the licence gate fails first. |
| **SCORCH** `SMVDGroup/SCORCH` @ `9af46257b375` | MIT (`LICENSE.txt`, © 2021 McGibbon, Money-Kyrle, Blay & Houston) | Same MIT. **117.6 MB of weights** of a 118.7 MB repo (495 XGBoost boosters + hundreds of Keras `.hdf5`) | PDBbind-derived poses labelled by RMSD, plus DeepCoy decoys | **No — unestablished**, on the training data. Its MGLTools dependency is *not* a blocker (see note below). 117.6 MB of weights plus a TensorFlow/XGBoost stack would be the largest single addition in the product. |
| **OnionNet** `zhenglz/onionnet` @ `f8dd8440a09c` | **GPL-3.0** (`LICENSE`) | — | PDBbind | **No.** Copyleft, before the data question is even reached. OnionNet-2 is also GPL-3.0. |
| **OnionNet-SFCT** `zhenglz/OnionNet-SFCT` | **No LICENSE file** (GitHub licence API returns 404) | — | — | **No.** No grant at all means all rights reserved. Not a candidate. |
| **PLANet** `ligaili01/PLANet` | **No LICENSE file** (404) | — | — | **No.** Same. Not a candidate. |
| **AEV-PLIG** `isakvals/AEV-PLIG` @ `98a28c515be6` | 3-Clause BSD (`LICENSE.txt`, © Ísak Valsson / OPIG 2024; GitHub reports NOASSERTION only because of the file's formatting) | Same BSD | PDBbind v2020 + BindingNet + BindingDB-DCS (README download steps) | **No — unestablished.** Cleanest code licence of the set, but adds BindingNet's terms on top of PDBbind's. |

Not assessed, because the gate above disposes of them: CarsiDock (Apache-2.0,
GPU-oriented), GenScore, PIGNet. Any of them would face the same PDBbind
question.

**A correction worth recording, because the obvious answer was wrong.** SCORCH's
documented pipeline installs **MGLTools 1.5.6**, which is widely described as
academic-only. It is not. MGLTools is distributed under the **Sannerlab MIT-like
Source-Available License, version 1.0** — the same licence as the ADFR suite this
product already ships (`docs/THIRD_PARTY_LICENSES.md` #11). Its grant is explicit:

> "Distribute or sell copies of the Software, including modified versions"
>
> "This permission is granted without restriction on commercial, academic,
> educational, scientific, or other fields of use, except as expressly provided
> in Sections 2 and 3."
> — https://sannerlab.github.io/software/license.html §1 (read 2026-12-28;
> © 2026 Prof. Michel F. Sanner and Scripps Research)

Section 2 excludes only Schrödinger, Inc. and its personnel — a sales-side
condition the product already carries for ADFR. The academic-only component is
**MSMS**, used for molecular surfaces, which "needs a commercial license" for
any non-academic use; it is not needed to prepare `.pdbqt` files and the image
build already removes it. So MGLTools would have been shippable. SCORCH still
fails, on its training data and its size — but not for the reason that looked
obvious, and the licence table should not carry a blocker that is not real.

## 3. Licence table — binding free energy

| Candidate | Licence | Redistributable in a sold offline pack? |
|---|---|---|
| **OpenMM 8.6.1** (already in the image) | **MIT for the API, Reference Platform and CPU Platform**; LGPL only for the CUDA and OpenCL platforms — `docs-source/licenses/Licenses.txt` §1–2, repo `openmm/openmm` @ `4cdcf2b8ed3c` | **Yes.** A CPU rescorer touches only the MIT parts. Already shipped and already in `docs/THIRD_PARTY_LICENSES.md` (#10). |
| **openmmforcefields** `openmm/openmmforcefields` @ `0edd3bb8111b` | MIT (`LICENSE`) | Wrapper yes — but its GAFF path shells out to AmberTools `antechamber`/`parmchk2`, so it drags AmberTools in. |
| **AmberTools 24** | `GPL-3.0-or-later AND LGPL-3.0-or-later AND BSD-3-Clause AND MIT` — conda-forge `ambertools-feedstock` @ `f79213ab0a8d`, `recipe/meta.yaml:196` | **Not in-process.** As separate binaries it is the same arms-length pattern the product already accepts for `obabel`/`gnina`, needing the GPL text and a source offer — but it is multi-GB, which fails the stated usability bar. |
| **gmx_MMPBSA** `Valdes-Tresanco-MS/gmx_MMPBSA` @ `519c36960fd2` | **GPL-3.0** (`LICENSE.txt`) | **No.** Copyleft, and it needs AmberTools and GROMACS besides. |
| **MM/PBSA via AmberTools `MMPBSA.py`** | Within AmberTools, above | **No**, on size, for a laptop-targeted pack. |

### Datasets, if we ever train our own

| Dataset | Licence | Commercial use / redistribution |
|---|---|---|
| **CrossDocked2020** | **CC0 1.0** — `https://bits.csb.pitt.edu/files/crossdock2020/LICENSE`: "CrossDocked2020 data files are available under the CC0 1.0 Universal (CC0 1.0) Public Domain Dedication", and "You can copy, modify, distribute and perform the work, even for commercial purposes, all without asking permission" | **Yes, unconditionally.** Note `gnina/models` is Apache-2.0 and its data README states no licence; the CC0 file sits with the dataset archives, so reconcile with the rights holders before relying on it. |
| **BindingDB** | Split, per https://www.bindingdb.org/rwd/bind/info.jsp: staff-curated data **CC BY 4.0**; data imported from ChEMBL **CC BY-SA 3.0 Unported** | Curated portion yes, with attribution. **The ChEMBL-derived portion is share-alike and would have to be excluded**, which means filtering by provenance, not taking a bulk download. |
| **PDBbind** | PDBbind+ agreement, Article 2.4 | **No**, without written authorisation from Fudan University and TopScience. |

## 4. The ligand force field, and why it turns out to be free

This was the open question when the survey started, and §5 closes it: RDKit's
MMFF94 typed all three test ligands, with real charges and vdW parameters, at
no size cost. What follows is why the other routes were rejected.

MM/GBSA needs parameters for both sides of the complex. The protein side is
free: `amber14-all.xml` and `implicit/gbn2.xml` ship inside the OpenMM wheel
that is already in the image. The ligand side is the whole problem, because a
docking ligand is an arbitrary small molecule with no residue template.

| Route to ligand parameters | Licence | Size added to every pack | Verdict |
|---|---|---|---|
| **RDKit MMFF94** — `AllChem.MMFFGetMoleculeProperties`, giving real published partial charges and Lennard-Jones parameters | **BSD-3-Clause**, in RDKit's own core (`Code/ForceField/MMFF`), and RDKit 2025.09.6 is already in the image | **0 MB** | **The recommended route.** Real parameters, no new dependency. Caveat below. |
| GAFF via `openmmforcefields` | MIT wrapper, but shells out to AmberTools `antechamber`/`parmchk2` → `GPL-3.0-or-later AND LGPL-3.0-or-later AND …` | **multi-GB** | Rejected on size; fails the task's own "not 2 GB per pack" bar. |
| OpenFF / SMIRNOFF via `openff-toolkit` | MIT toolkit | moderate, **but** AM1-BCC charges still need AmberTools `sqm` or a commercial OpenEye licence | Rejected: the charge model drags AmberTools back in. |
| `openff-nagl` (ML charges) or Espaloma | MIT | CPU PyTorch, ~1–2 GB | Rejected on size. |
| Gasteiger charges + element LJ table | — | 0 MB | **Not acceptable for shipped numbers.** This is what the timing spike used; it is adequate to measure cost, not to produce a score. |

**The caveat, stated plainly.** MMFF94 for the ligand and Amber14 for the
protein is a force-field-inconsistent combination. The vdW combining rules and
the charge derivation differ, so the absolute ΔG is not comparable to a
published MM/GBSA number from a consistent Amber/GAFF setup. For *ranking poses
of one ligand against one receptor*, which is what a rescorer is for, this
matters much less than it would for absolute affinity — but it has not been
validated here and must not be shipped as an affinity.

## 5. Feasibility, measured on this box

All runs: `docking-pro:1.0.4` (5.00 GB), unmodified, in a throwaway container
with the spike mounted read-only. Nothing was installed into the image and
nothing was added to `requirements.txt` or `requirements-docker.txt`.
Host: the shared Windows box. The suite lock
`C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock` was taken with
`mkdir` and released in a shell trap; `docker ps` was recorded before and after
so the timings can be read as runs that were alone on the machine.

What is already present in `docking-pro:1.0.4`:

```
$ docker run --rm --entrypoint sh docking-pro:1.0.4 -c 'python -c "..."'
openmm 8.6.1
openmm.app OK
pdbfixer OK
rdkit 2025.09.6

$ ... Platform.getPlatform(i).getName()
Reference
CPU

$ pip list | grep -iE "openmm|parmed|openff|ambertools|mdtraj|prody|oddt|torch|dgl"
OpenMM                    8.6.1
ProDy                     2.6.1

$ pip list | grep -iE "^(numpy|scipy|scikit-learn|pandas|openmm|pdbfixer|rdkit|torch|xgboost|joblib|threadpoolctl) "
joblib                    1.6.0
numpy                     2.4.4
OpenMM                    8.6.1
pandas                    3.0.2
pdbfixer                  1.12.0
rdkit                     2025.9.6
scikit-learn              1.9.1
scipy                     1.17.1
threadpoolctl             3.8.0
```

So: OpenMM 8.6.1 with a working **CPU** platform, PDBFixer and RDKit are all
there, and there is **no** torch, no DGL, no ODDT, no AmberTools, no ParmEd.
The free-energy route builds entirely on what is already shipped.

The second line of that check corrects something this document asserted on a
narrower grep. The image **already carries the whole classical numeric stack** —
numpy, scipy, scikit-learn, pandas, joblib, threadpoolctl. That is ODDT's
complete declared dependency set (`requirements.txt` of the 0.7 sdist: numpy,
scipy, scikit-learn, joblib, pandas, six, numpydoc). ODDT would therefore add
**about 2.3 MB**, not the ~100 MB stated earlier, and the correction cuts
against the convenient conclusion: **ODDT is the cheapest candidate here by
size, and it is still the one that cannot ship.** Nothing but the licence gate
stops it. The deep-learning candidates are the ones that would add a stack.

### Timings, CPU platform, measured 2026-12-28

Box: AMD Ryzen AI 7 350, **8 physical / 16 logical cores**, 31.2 GB RAM, Windows
11. That matters: this is a laptop-class chip, so it is a fair stand-in for the
hardware the question is about. OpenMM's CPU platform uses every core it is
given, and it was given all 16 threads. A four-core lab laptop will be slower
than everything below, and I did not measure by how much.

`docker ps` immediately before and immediately after the run showed only
`docking-pro-api` (`docking-pro:1.0.4-dev`, up 4 hours, healthy), the
always-present dev API — no foreign container. **These numbers are a run that
was alone on the machine.** Lock taken 11:56:22Z, released 12:04:17Z.

OpenMM reports itself as `8.6.1.dev-b399af4`; GB force resolved to
`CustomGBForce` (the `implicit/gbn2.xml` path), nonbonded
`CutoffNonPeriodic` at 2.0 nm.

| Complex | Atoms (protein + ligand) | Receptor prep, once per target | Single point, per pose | **40-pose screen** | Minimised (200 steps), per pose |
|---|---|---|---|---|---|
| 1OYT / FSN | 4,565 + 30 = 4,595 | 0.98 s | 324 ms | **13.6 s** | 71.1 s |
| 1GPK / HUP | 8,301 + 18 = 8,319 | 1.73 s | 640 ms | **25.6 s** | 130.5 s |
| 1E66 / HUX | 8,356 + 21 = 8,377 | 7.48 s | 763 ms | **30.0 s** | 138.4 s |

**The answer to "what would it cost a lab's laptop" is two different answers,
and the gap between them is the design decision.**

- **Single-point rescoring is cheap and shippable.** A 40-compound screen costs
  **14–30 s** on top of docking, plus one receptor prep per target. Against a
  Vina run that already takes minutes per ligand, that is noise. This is well
  inside what the product can absorb without the user noticing.
- **Minimised MM/GBSA is not.** At 71–138 s per pose, a 40-compound screen is
  **47–92 minutes** of pure rescoring. That is longer than the docking it is
  rescoring, on a box with 16 threads, for one score column. A textbook
  MM/GBSA protocol minimises; this product cannot afford to.

Receptor prep is per target, not per pose, so it amortises to nothing across a
screen. Its spread is worth noting anyway: 1E66 took 7.48 s where 1GPK, a
system of the same size, took 1.73 s. The difference is PDBFixer's
missing-atom and missing-residue work, which varies by structure, not by size.

### What the measured energies do and do not show

The spike prints a total energy and the script says in its own docstring that
it is not meaningful. The printed values — 2.0 × 10⁶, 1.1 × 10⁶ and 7.9 × 10⁷
kJ/mol — confirm that plainly: those are steric-clash magnitudes, produced
because the spike appends the ligand with Gasteiger charges and element-table
Lennard-Jones radii rather than a real parameterisation. **Nothing about
binding affinity, ranking quality or accuracy can be read off this run.** What
it establishes is the *cost* of evaluating an Amber14 + GBn2 system of this
size on CPU, which is set by system size and the generalised-Born term, not by
where the ligand parameters came from.

### The ligand force field: verified, not assumed

Section 4 recommends RDKit's MMFF94. That is now checked rather than asserted,
on the same three ligands, using only the RDKit already in the image:

| Ligand | Atoms | `MMFFGetMoleculeProperties` | Formal charge sum | Partial-charge range | vdW params | Time |
|---|---|---|---|---|---|---|
| FSN (1OYT) | 30 | **ok** | 0.0 | −0.81 … +0.55 | yes | 0.6 ms |
| HUX (1E66) | 21 | **ok** | 0.0 | −0.54 … +0.29 | yes | 0.4 ms |
| HUP (1GPK) | 18 | **ok** | 0.0 | −0.54 … +0.55 | yes | 0.4 ms |

All three sanitised cleanly from the co-crystal HETATM records, all three were
fully typed, real MMFF94 partial charges and van der Waals parameters came
back for every atom, and it cost well under a millisecond. RDKit emitted
`Molecule does not have explicit Hs` for each, which is expected from a
heavy-atom PDB block and is what `addMissingHydrogens` handles in the real
path. So the zero-dependency ligand route is real. Three ligands is a spike,
not proof that MMFF94 types every ligand a customer will submit — a fallback
for the untypeable case is part of the work in recommendation 1.

### Size, if each candidate were licence-clean

| Candidate | Weights / data shipped | Runtime it needs that the image lacks | Pack delta |
|---|---|---|---|
| OpenMM MM/GBSA | none | none | **0 MB** |
| RTMScore | 10.8 MB (×1 model) | PyTorch + DGL + MDAnalysis | ~1–2 GB |
| DeepDock | 15.3 MB | PyTorch + torch-geometric | ~1–2 GB |
| KarmaDock | 15.6 MB (+10.3 MB PDBbind CSV, must not ship) | PyTorch + torch-geometric | ~1–2 GB |
| SCORCH | **117.6 MB** | XGBoost + Keras/TensorFlow + ODDT + MGLTools | ~2–3 GB |
| ODDT RFScore/NNScore | 2.3 MB sdist, incl. PDBbind CSVs | **none — numpy/scipy/scikit-learn/pandas/joblib all present** | **~2.3 MB** |

The deep-learning stack is the real cost, not the weights. Wheel sizes as
published on PyPI, read 2026-12-28 (compressed, linux x86_64):

| Wheel | Version | Compressed size |
|---|---|---|
| `torch` (PyPI default `manylinux_2_28_x86_64`) | 2.16.0 | **547.2 MB** |
| `xgboost` | 3.5.0 | 65.5 MB |
| `scipy` | 1.18.1 | 37.5 MB |
| `scikit-learn` | 1.10.0 | 9.6 MB |
| `torch-geometric` (pure Python, needs `torch`) | 2.8.1 | 1.3 MB |

The default `torch` wheel bundles CUDA, which a CPU pack does not want; a
CPU-only build from `download.pytorch.org/whl/cpu` is materially smaller, and
**I did not measure it**, so no figure for it is offered here. Even so, the
direction is not in doubt: the smallest neural route adds hundreds of MB
compressed to a 5.00 GB pack that every lab downloads and every update
re-ships, to gain one score column. That is a finding in its own right,
independent of the licence gate.

## 6. Recommendation, ranked

1. **Build the free-energy rescorer on OpenMM, with RDKit MMFF94 ligand
   parameters.** It is the only route here that is licence-clean end to end
   (MIT + BSD), adds nothing to the pack, and runs on the CPU platform that is
   already in the image. Ship it as a *relative* pose-ranking score, not as an
   affinity, with the force-field-inconsistency caveat in the UI text.
   **Single-point only**: the measured 14–30 s for a 40-compound screen is
   affordable, the 47–92 minutes a minimised protocol would cost is not, so the
   minimisation step a textbook MM/GBSA performs has to be left out and the
   score described accordingly. This is a real piece of work — ligand typing
   with a fallback for untypeable ligands, receptor parameter caching, a score
   column, docs — but it starts from zero licence risk and zero pack growth.
2. **Ship no third-party neural rescorer.** Every one surveyed fails the gate:
   two have no licence at all, one is GPL-3.0, and the rest cannot be cleared
   because their weights encode PDBbind and the terms under which those weights
   were made could not be read. "Probably fine" is not a basis for
   redistributing someone else's curated dataset to paying customers.
3. **Do not add ODDT to the image, in any form.** It is the one candidate where
   the breach is concrete rather than arguable: the wheel carries 4,631 PDBbind
   affinities and the v2007–v2016 set index. Subprocess isolation does not help.
4. **If a neural rescorer is wanted later, train our own on CrossDocked2020
   (CC0 1.0).** Pose ranking is exactly what that set labels, so no affinity
   data is needed, and CC0 removes the training-data question entirely. This is
   a research project, not an integration, and it should wait until the pose
   benchmark that another chat is expanding has landed — there is nothing to
   tune against until then.
5. **Ask the owner nothing yet.** The only owner-level question this survey
   could raise is whether to seek written authorisation from Fudan University
   and TopScience for PDBbind-derived weights. That is not worth asking: option
   1 delivers CPU rescoring without it, and option 4 is a cleaner answer if a
   neural scorer is ever wanted.

## 7. Scope, and what this does not establish

- **No integration.** No change to the scoring stack, pipeline defaults, image,
  requirements, or any published figure. `src/docking_pro/pipeline/` was not
  touched.
- The pose benchmark, its tuning/held-out split and its harness belong to
  another chat and were not read or modified. No accuracy was measured on any
  held-out data. The structures used for timing (1OYT, 1E66, 1GPK) are three of
  the existing 19, which are already on the tuning side, and they were used
  **only to size a protein-ligand system for timing** — no accuracy claim is
  made from them.
- **The ΔG values the spike prints are not meaningful** and are labelled as such
  in the script. Only the timings and sizes are offered as evidence.
- **The timings are n = 3, on one box, at 16 threads.** The box is laptop-class
  (8 physical cores), which is why it is a fair stand-in, but a four-core lab
  laptop will be slower and **I did not measure by how much**. Three complexes
  size the problem; they do not characterise it.
- **MMFF94 typing was verified on three ligands, not on a library.** Whether it
  types every ligand a customer submits is unknown, and a fallback path is part
  of the work, not a detail of it.
- **I did not establish the pre-2024 PDBbind-CN terms** (self-signed TLS; no
  archived copy obtained). That gap is the reason the weights-only candidates
  are "unestablished" rather than "cleared" — it is not an oversight that a
  further hour would close, it is the state of the evidence.
- Licence readings are from the files and pages cited, on 2026-12-28, at the
  commits named. They are an engineering inventory in the same spirit as
  `docs/THIRD_PARTY_LICENSES.md`, and like that document they need counsel
  before anything ships.
