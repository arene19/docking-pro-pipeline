# First-run guide

Start with a **holo** structure that has a drug-like co-crystal ligand.

## Recommended first target

Use **VKORC1 / 6WV3** (native ligand `SWF`, S-warfarin). That pocket is the
teaching example for grid, redock, and pharmacophore checks.

**Do not start with 1MBN myoglobin.** Myoglobin has a heme cofactor and no
drug-like native ligand. A Vina score near −7 kcal/mol on that protein is not
evidence that a compound binds.

Physiological pH is configured as `workflow.physiological_ph` (default 7.4).
There is no v1 pH slider in the UI.

## Resource limits

Customer compose caps the API container at **4G RAM**. GPU compose uses an
**8G** cap when enabled. Large libraries or ensemble screens may need those
limits raised on the host.

## Ranking honesty

Default Results/export scope is **Comparable setup**. All runs is inspection
only. Docking scores are ranking scores, not measured affinities or ΔG.

### Do not rank on raw score alone

A Vina or Vinardo score grows more negative as a ligand grows, so the top of a
list sorted on **Docking score** is largely the library's largest compounds.
Every export and the Results table therefore carry size-normalised columns
beside the score, in all tiers:

| Column | Definition | Better |
| --- | --- | --- |
| `Heavy_Atom_Count` | non-hydrogen atoms in the exported SMILES | — |
| `Score_Derived_LE_kcal_per_HA` | −score / heavy atoms | higher |
| `Score_Derived_LipE` | −score − cLogP | higher |
| `Score_Derived_BEI` | 1000 × (−score / 1.3642) / MW | higher |
| `Efficiency_Basis` | which engine the row's metrics came from | — |

`Heavy_Atom_Count` and `Score_Derived_LE_kcal_per_HA` need only the docking
score and the SMILES, so they are filled on **every tier**, including Academic.
`Score_Derived_LipE` and `Score_Derived_BEI` additionally need LogP and MW,
which come from the ADMET profile (Pro+); on Academic those two cells are
blank rather than guessed.

These are **size-normalised docking scores, not measured ligand efficiencies**
— the potency term is a docking score, not an assay result, so they cannot be
compared with published LE/LipE/BEI values. They are computed only for kcal/mol
engines (Vina, Vinardo) and never across engines; GNINA rows leave them blank
and say so in `Efficiency_Basis`.

**Results → Analysis** plots docking score against heavy-atom count with a
fitted trend and the run's Pearson r. When score tracks size strongly (r ≤
−0.5) the Hits tab shows a banner with a one-click **Sort by ligand
efficiency**. The default order is still the engine-aware score order the API
sends; clicking a sorted header a third time, or **Back to score order**,
restores it.

Practical reading: shortlist on raw score, then re-read the same rows by LE.
A compound that is top-10 on both is worth more of your attention than one that
is top-10 on score alone.

### Is the pose even possible?

A score says nothing about whether the geometry it scored can exist. Vina will
return a ligand folded through itself, with a distorted bond, a buckled
aromatic ring, an inverted stereocentre, overlapping the protein, or sitting
half outside the search box — and score it respectably. So every top-ranked
pose is checked, on every tier:

| Column | What it says |
| --- | --- |
| `Pose_Valid` | `True` when every check that ran passed, `False` when one failed, **blank when the pose was not checked** |
| `Pose_Validity_Failures` | which checks failed, and which could not be run |
| `Pose_Strain_kcal_mol` | heuristic torsional strain — reported, never part of the verdict |

The checks are: bond lengths, bond angles, aromatic-ring planarity, double-bond
planarity, saturated-ring puckering and internal steric clash (all from
PoseBusters); steric clash with the receptor; stereochemistry against the input
SMILES; and containment in the search box.

Three things to know about how to read them.

**A failing pose is marked, not removed.** It stays in the hit list, the export,
the figures and the report, carrying `PHYSICALLY IMPLAUSIBLE POSE` and the names
of the checks it failed. You may well want to look at *why* it failed, and a
result silently dropped is worse than a bad one shown. The **Results → Overview**
card says how many failed ("3 of 50 top poses fail physical validity") and names
them; the hits table, the ligand drawer and the 3D viewer badge each row; the
figures glyph the compound and say so in the caption; the ChimeraX script draws
the marker over the scene and colours the ligand red; the PDF has its own
section.

**A valid pose can still be the wrong pose.** Passing means the geometry is
possible — not that the binding mode is right, not that the ligand binds at all,
and not that it binds in this site. `Pose_Valid` is a floor, not evidence.
[docs/VALIDATION_CHECKLIST.md](VALIDATION_CHECKLIST.md) says what to do about
each failure.

**Blank is not a pass.** An empty `Pose_Valid` means nothing was checked: a run
that predates this feature, a ligand whose SMILES the run did not record (bond
orders cannot be recovered from a PDB file, and the geometry checks need them),
or a pose file that could not be read. It is drawn in grey and says "Pose not
checked" rather than looking like a tick.

### Metalloproteins: keep the metal

Receptor prep removes metals and cofactors **by default**. For a metalloprotein
that is the wrong pocket before any pose is scored, and no pose check can repair
it. Tick **"Keep metals and cofactors"** in Setup → the receptor's advanced
fields (equivalent to setting both *Ions / metals* and *Other heteroatoms* to
*Keep*; those dropdowns still win where you set them explicitly). Waters are a
separate choice, and buffers and cryoprotectants are always removed.

The receptor-clash check is metal-aware, so a genuine coordination contact
(1.7-3.0 A from a receptor metal to a ligand N/O/S/P/halogen) is not reported as
a clash. Closer than 1.7 A it is a clash regardless.
