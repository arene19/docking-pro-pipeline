"""Per-pose structure helpers for the Results page and pose exports.

Everything here works from files already on disk after a run: the docked
PDBQT (one MODEL per pose) and the receptor PDB the run used. Nothing is
downloaded and nothing in the docking or preparation pipeline is changed.

* :func:`load_pose` rebuilds an RDKit molecule for one pose (bond orders from
  the Meeko ``REMARK SMILES`` lines, else from a SMILES template, else
  connectivity only) and reads the per-pose scores from the REMARK lines.
* :func:`pocket_residues` lists receptor residues near the pose (binding-site
  focus in the 3D viewer).
* :func:`detect_interactions` returns per-pose contacts: PLIP when installed
  (same engine as the interaction table), else a documented geometric
  fallback.
* :func:`ligand_2d` gives 2D depiction coordinates for the interaction diagram.
* :func:`pose_sdf_block` / :func:`pymol_script` build the chemist exports.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import numpy as np

from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

# AutoDock (PDBQT) atom types -> element symbols. Column 77+ of a PDBQT line
# is an atom *type*, not an element: "A" is an aromatic carbon, "OA" an
# acceptor oxygen, "HD" a polar hydrogen.
_AD_TYPE_TO_ELEMENT: dict[str, str] = {
    "C": "C",
    "A": "C",
    "N": "N",
    "NA": "N",
    "NS": "N",
    "O": "O",
    "OA": "O",
    "OS": "O",
    "S": "S",
    "SA": "S",
    "H": "H",
    "HD": "H",
    "HS": "H",
    "P": "P",
    "F": "F",
    "CL": "Cl",
    "BR": "Br",
    "I": "I",
    "B": "B",
    "SE": "Se",
    "SI": "Si",
    "FE": "Fe",
    "ZN": "Zn",
    "MG": "Mg",
    "MN": "Mn",
    "CA": "Ca",
    "CU": "Cu",
    "NI": "Ni",
    "CO": "Co",
    "NA+": "Na",
    "K": "K",
    "G0": "C",  # Meeko glue / macrocycle pseudo-carbons
    "G1": "C",
    "G2": "C",
    "G3": "C",
    "CG0": "C",
    "CG1": "C",
    "CG2": "C",
    "CG3": "C",
}

INTERACTION_TYPES = ("hbond", "hydrophobic", "pi_stacking", "salt_bridge", "halogen")

# Geometric fallback thresholds (same limits PLIP uses by default).
HBOND_DIST_MAX = 4.1  # donor–acceptor heavy atoms
HBOND_DON_ANGLE_MIN = 100.0
HYDROPHOBIC_DIST_MAX = 4.0
PISTACK_DIST_MAX = 5.5
PISTACK_ANG_DEV = 30.0
PISTACK_OFFSET_MAX = 2.0
SALTBRIDGE_DIST_MAX = 5.5
HALOGEN_DIST_MAX = 4.0
# A halogen bond is a directional sigma-hole interaction, so distance alone is
# not enough (09#7). PLIP's defaults: C-X...A donor angle 165 +/- 30 deg
# (vertex at the halogen) and X...A-Y acceptor angle 120 +/- 30 deg (vertex at
# the acceptor).
HALOGEN_DON_ANGLE = 165.0
HALOGEN_ACC_ANGLE = 120.0
HALOGEN_ANGLE_DEV = 30.0
POCKET_CUTOFF = 5.0

# Longest heavy-atom covalent bond we treat as "bonded" when reconstructing a
# receptor atom's neighbours from coordinates (S-S is 2.05 A; C-C is 1.54 A).
_COVALENT_HEAVY_MAX = 2.1
_COVALENT_H_MAX = 1.35

# Retained only as a fallback label; the hydrophobic rule now tests the protein
# carbon's own neighbours, as PLIP does, instead of a residue whitelist (09#9).
_HYDROPHOBIC_RESIDUES = {"ALA", "VAL", "LEU", "ILE", "MET", "PHE", "TRP", "PRO", "TYR", "CYS"}
_AROMATIC_RINGS: dict[str, tuple[tuple[str, ...], ...]] = {
    "PHE": (("CG", "CD1", "CD2", "CE1", "CE2", "CZ"),),
    "TYR": (("CG", "CD1", "CD2", "CE1", "CE2", "CZ"),),
    "HIS": (("CG", "ND1", "CD2", "CE1", "NE2"),),
    "TRP": (("CD2", "CE2", "CE3", "CZ2", "CZ3", "CH2"), ("CG", "CD1", "NE1", "CE2", "CD2")),
}
_POSITIVE_ATOMS = {"LYS": ("NZ",), "ARG": ("NE", "NH1", "NH2"), "HIS": ("ND1", "NE2")}
_NEGATIVE_ATOMS = {"ASP": ("OD1", "OD2"), "GLU": ("OE1", "OE2")}

# PLIP matches charged *groups*, not formal charges. Docking SMILES are
# routinely written neutral (`C(=O)O`, `CCN`), and in the connectivity_only
# path every formal charge is 0 by construction, so keying salt bridges on
# GetFormalCharge() returned nothing for a ligand whose carboxylate clearly
# bridges to an ARG (09#9). These patterns are matched in addition to formal
# charge, and only their heteroatoms are used as the interaction point.
_LIG_NEGATIVE_SMARTS = (
    "[CX3](=O)[OX1H0-,OX2H1]",          # carboxylate / carboxylic acid
    "[SX4](=O)(=O)[OX1H0-,OX2H1]",      # sulfonate / sulfonic acid
    "[PX4](=O)([OX1H0-,OX2H1])",        # phosphate / phosphonate
    "c1nnn[nH,n-]1",                     # tetrazole
)
_LIG_POSITIVE_SMARTS = (
    "[NX3][CX3](=[NX3])[NX3]",           # guanidine / guanidinium
    "[CX3](=[NX3])[NX3]",                # amidine
    # Aliphatic amine: not an amide, not an aromatic-N, not attached to C=O/N/S.
    "[NX3;H2,H1,H0;!$(N[#6]=[O,N,S]);!$(N=*);!$(N#*);!$(N[a]);!$(N[SX4](=O)=O)]",
    "[NX4+]",                            # quaternary / protonated amine
)
_BACKBONE = {"N", "CA", "C", "O", "OXT"}

_VINA_RE = re.compile(r"REMARK\s+VINA\s+RESULT:\s*(-?\d+(?:\.\d+)?)")
_CNN_SCORE_RE = re.compile(r"REMARK\s+CNNscore:?\s+(-?\d+(?:\.\d+)?)", re.IGNORECASE)
_CNN_AFF_RE = re.compile(r"REMARK\s+CNNaffinity:?\s+(-?\d+(?:\.\d+)?)", re.IGNORECASE)
_MIN_AFF_RE = re.compile(r"REMARK\s+minimizedAffinity:?\s+(-?\d+(?:\.\d+)?)", re.IGNORECASE)


def ad_type_to_element(atom_type: str) -> str:
    """Map a PDBQT AutoDock type (or a plain element) to an element symbol."""
    token = (atom_type or "").strip().upper()
    if not token:
        return "C"
    if token in _AD_TYPE_TO_ELEMENT:
        return _AD_TYPE_TO_ELEMENT[token]
    letters = re.sub(r"[^A-Z]", "", token)
    if not letters:
        return "C"
    return letters[0] + letters[1:2].lower() if len(letters) > 1 else letters


def _pdbqt_atom_type(line: str) -> str:
    if len(line) <= 76:
        return ""
    tail = line[76:].strip()
    return tail.split()[0] if tail else ""


def pdbqt_line_to_pdb(line: str) -> str:
    """One PDBQT ATOM/HETATM line as a PDB line with a real element column."""
    element = ad_type_to_element(_pdbqt_atom_type(line))
    field_ = element.upper() if len(element) == 2 else f"{element.upper():>2}"
    return f"{line[:66]:<76}{field_}\n"


def split_pdbqt_models(text: str) -> list[list[str]]:
    """Lines of each MODEL block (a file without MODEL records is one model)."""
    models: list[list[str]] = []
    current: list[str] | None = None
    loose: list[str] = []
    for line in text.splitlines():
        if line.startswith("MODEL"):
            current = []
            continue
        if line.startswith("ENDMDL"):
            if current is not None:
                models.append(current)
            current = None
            continue
        if current is not None:
            current.append(line)
        else:
            loose.append(line)
    if not models and any(l.startswith(("ATOM", "HETATM")) for l in loose):
        models.append(loose)
    return models


def model_scores(model_lines: Iterable[str]) -> dict[str, float]:
    """Scores stated in one pose's REMARK lines (Vina, gnina CNN)."""
    text = "\n".join(model_lines)
    scores: dict[str, float] = {}
    for key, rx in (
        ("vina_kcal_mol", _VINA_RE),
        ("minimized_affinity_kcal_mol", _MIN_AFF_RE),
        ("cnn_score", _CNN_SCORE_RE),
        ("cnn_affinity", _CNN_AFF_RE),
    ):
        match = rx.search(text)
        if match:
            try:
                scores[key] = float(match.group(1))
            except ValueError:
                pass
    return scores


def model_pdb_text(model_lines: Iterable[str]) -> str:
    return "".join(pdbqt_line_to_pdb(l) for l in model_lines if l.startswith(("ATOM", "HETATM")))


@dataclass
class PoseMol:
    """One docked pose as an RDKit molecule plus what we know about it."""

    mol: Any  # rdkit.Chem.Mol with one conformer
    model_index: int
    model_count: int
    scores: dict[str, float]
    bond_source: str  # "pdbqt_smiles" | "smiles_template" | "connectivity_only"
    warnings: list[str] = field(default_factory=list)

    def heavy_coords(self) -> np.ndarray:
        conf = self.mol.GetConformer()
        idx = [a.GetIdx() for a in self.mol.GetAtoms() if a.GetAtomicNum() > 1]
        return np.array([list(conf.GetAtomPosition(i)) for i in idx], dtype=float).reshape(-1, 3)


def _single_conformer(mol: Any, conf_index: int) -> Any:
    from rdkit import Chem

    out = Chem.Mol(mol)
    confs = list(out.GetConformers())
    keep = confs[conf_index].GetId() if conf_index < len(confs) else confs[0].GetId()
    for conf in confs:
        if conf.GetId() != keep:
            out.RemoveConformer(conf.GetId())
    return out


def _meeko_pose(text: str, model_index: int) -> Any | None:
    if "REMARK SMILES" not in text:
        return None
    try:
        from meeko import PDBQTMolecule, RDKitMolCreate
    except Exception:  # pragma: no cover - meeko ships in the image
        return None
    try:
        pmol = PDBQTMolecule(text, skip_typing=True)
        mols = RDKitMolCreate.from_pdbqt_mol(pmol)
    except Exception as exc:
        logger.info("Meeko could not rebuild pose: %s", exc)
        return None
    mols = [m for m in (mols or []) if m is not None]
    if not mols or mols[0].GetNumConformers() == 0:
        return None
    return _single_conformer(mols[0], model_index)


def _connectivity_pose(model_lines: list[str], smiles_hint: str | None) -> tuple[Any | None, str, list[str]]:
    from rdkit import Chem
    from rdkit.Chem import AllChem

    warnings: list[str] = []
    block = model_pdb_text(model_lines)
    if not block:
        return None, "connectivity_only", ["Pose has no atoms."]
    mol = Chem.MolFromPDBBlock(block, removeHs=False, sanitize=False, proximityBonding=True)
    if mol is None:
        return None, "connectivity_only", ["Could not read pose coordinates."]
    heavy = Chem.RemoveHs(mol, sanitize=False)
    if smiles_hint:
        template = Chem.MolFromSmiles(smiles_hint)
        if template is not None:
            try:
                assigned = AllChem.AssignBondOrdersFromTemplate(template, heavy)
                Chem.SanitizeMol(assigned)
                return assigned, "smiles_template", warnings
            except Exception as exc:
                warnings.append(f"Bond orders could not be matched to the ligand SMILES ({exc}).")
    try:
        Chem.SanitizeMol(heavy)
    except Exception:
        heavy.UpdatePropertyCache(strict=False)
    warnings.append(
        "Bond orders were not stored with this pose; bonds are drawn from atom distances only "
        "(all single). Aromatic rings and charges may be missing."
    )
    return heavy, "connectivity_only", warnings


def load_pose(pdbqt_path: Path, model_index: int = 0, smiles_hint: str | None = None) -> PoseMol | None:
    """Rebuild one pose of a docked PDBQT as an RDKit molecule."""
    try:
        text = Path(pdbqt_path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    models = split_pdbqt_models(text)
    if not models:
        return None
    model_index = max(0, min(int(model_index), len(models) - 1))
    lines = models[model_index]
    scores = model_scores(lines)
    mol = _meeko_pose(text, model_index)
    if mol is not None:
        return PoseMol(mol, model_index, len(models), scores, "pdbqt_smiles")
    mol, source, warnings = _connectivity_pose(lines, smiles_hint)
    if mol is None:
        return None
    return PoseMol(mol, model_index, len(models), scores, source, warnings)


# --------------------------------------------------------------------------
# Receptor


@dataclass
class ReceptorAtom:
    serial: int
    name: str
    resname: str
    chain: str
    resnr: int
    icode: str
    element: str
    xyz: tuple[float, float, float]


def parse_receptor_pdb(text: str) -> list[ReceptorAtom]:
    atoms: list[ReceptorAtom] = []
    for line in text.splitlines():
        if not line.startswith(("ATOM", "HETATM")) or len(line) < 54:
            continue
        resname = line[17:20].strip()
        if line.startswith("HETATM") and resname in {"HOH", "WAT"}:
            continue
        try:
            xyz = (float(line[30:38]), float(line[38:46]), float(line[46:54]))
            resnr = int(line[22:26])
        except ValueError:
            continue
        try:
            serial = int(line[6:11])
        except ValueError:
            serial = len(atoms) + 1
        name = line[12:16].strip()
        element = line[76:78].strip() if len(line) >= 78 else ""
        if not element:
            element = re.sub(r"[^A-Za-z]", "", name)[:1] or "C"
        atoms.append(
            ReceptorAtom(serial, name, resname, line[21].strip(), resnr, line[26].strip(), element.capitalize(), xyz)
        )
    return atoms


def _angle_at(vertex: np.ndarray, a: np.ndarray, b: np.ndarray) -> float | None:
    """Angle a-vertex-b in degrees, or None when either arm has zero length."""
    v1 = np.asarray(a, dtype=float) - np.asarray(vertex, dtype=float)
    v2 = np.asarray(b, dtype=float) - np.asarray(vertex, dtype=float)
    n1 = float(np.linalg.norm(v1))
    n2 = float(np.linalg.norm(v2))
    if n1 == 0.0 or n2 == 0.0:
        return None
    cosine = float(np.dot(v1, v2) / (n1 * n2))
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))


def _within(angle: float | None, target: float, deviation: float) -> bool:
    return angle is not None and abs(angle - target) <= deviation


class _ReceptorNeighbors:
    """Bonded neighbours of receptor atoms, reconstructed from coordinates.

    ``parse_receptor_pdb`` yields a flat atom list with no connectivity, but the
    angle tests for halogen bonds (09#7) and protein-donor hydrogen bonds (09#8)
    need each atom's attached heavy atom or hydrogen. Bonds are inferred by
    distance, which also picks up cross-residue bonds such as a backbone N to
    the preceding residue's C.
    """

    def __init__(self, receptor: list[ReceptorAtom]) -> None:
        self._receptor = receptor
        self._xyz = (
            np.array([a.xyz for a in receptor], dtype=float)
            if receptor
            else np.zeros((0, 3))
        )
        self._heavy = np.array(
            [a.element != "H" for a in receptor], dtype=bool
        )
        self.has_hydrogens = bool(receptor) and bool((~self._heavy).any())
        self._heavy_cache: dict[int, list[np.ndarray]] = {}
        self._h_cache: dict[int, list[np.ndarray]] = {}

    def _bonded(self, index: int, *, heavy: bool) -> list[np.ndarray]:
        cache = self._heavy_cache if heavy else self._h_cache
        hit = cache.get(index)
        if hit is not None:
            return hit
        if self._xyz.size == 0:
            cache[index] = []
            return []
        point = self._xyz[index]
        limit = _COVALENT_HEAVY_MAX if heavy else _COVALENT_H_MAX
        distances = np.linalg.norm(self._xyz - point, axis=1)
        mask = (distances > 0.1) & (distances <= limit)
        mask &= self._heavy if heavy else ~self._heavy
        found = [self._xyz[int(i)] for i in np.nonzero(mask)[0]]
        cache[index] = found
        return found

    def heavy_neighbors(self, index: int) -> list[np.ndarray]:
        return self._bonded(index, heavy=True)

    def hydrogens(self, index: int) -> list[np.ndarray]:
        return self._bonded(index, heavy=False)

    def heavy_neighbor_elements(self, index: int) -> set[str]:
        """Elements bonded to this atom, hydrogens included."""
        if self._xyz.size == 0:
            return set()
        point = self._xyz[index]
        distances = np.linalg.norm(self._xyz - point, axis=1)
        elements: set[str] = set()
        for i in np.nonzero((distances > 0.1) & (distances <= _COVALENT_HEAVY_MAX))[0]:
            other = self._receptor[int(i)]
            if other.element == "H" and distances[i] > _COVALENT_H_MAX:
                continue
            elements.add(other.element)
        return elements


def _residue_id(atom: ReceptorAtom) -> str:
    core = f"{atom.resname}{atom.resnr}{atom.icode}"
    return f"{atom.chain}:{core}" if atom.chain else core


def pocket_residues(receptor: list[ReceptorAtom], ligand_xyz: np.ndarray, cutoff: float = POCKET_CUTOFF) -> list[dict[str, Any]]:
    """Residues with any atom within ``cutoff`` Å of a ligand heavy atom."""
    if not receptor or ligand_xyz.size == 0:
        return []
    coords = np.array([a.xyz for a in receptor], dtype=float)
    lo = ligand_xyz.min(axis=0) - cutoff
    hi = ligand_xyz.max(axis=0) + cutoff
    box = np.all((coords >= lo) & (coords <= hi), axis=1)
    best: dict[tuple[str, int, str], dict[str, Any]] = {}
    for i in np.nonzero(box)[0]:
        atom = receptor[int(i)]
        if atom.element == "H":
            continue
        dist = float(np.min(np.linalg.norm(ligand_xyz - coords[i], axis=1)))
        if dist > cutoff:
            continue
        key = (atom.chain, atom.resnr, atom.icode)
        prev = best.get(key)
        if prev is None or dist < prev["min_distance"]:
            best[key] = {
                "chain": atom.chain,
                "resnr": atom.resnr,
                "icode": atom.icode,
                "resname": atom.resname,
                "label": _residue_id(atom),
                "min_distance": round(dist, 2),
            }
    return sorted(best.values(), key=lambda r: (r["chain"], r["resnr"], r["icode"]))


# --------------------------------------------------------------------------
# Interactions


def _heavy_index_map(mol: Any) -> tuple[list[int], np.ndarray]:
    conf = mol.GetConformer()
    idx = [a.GetIdx() for a in mol.GetAtoms() if a.GetAtomicNum() > 1]
    xyz = np.array([list(conf.GetAtomPosition(i)) for i in idx], dtype=float).reshape(-1, 3)
    return idx, xyz


def _nearest_atoms(coords: Iterable[Iterable[float]], idx: list[int], xyz: np.ndarray, tol: float = 0.35) -> list[int]:
    found: list[int] = []
    for c in coords:
        point = np.asarray(list(c), dtype=float)
        if xyz.size == 0 or point.shape != (3,):
            continue
        d = np.linalg.norm(xyz - point, axis=1)
        j = int(np.argmin(d))
        if d[j] <= tol and idx[j] not in found:
            found.append(idx[j])
    return found


def _entry(
    kind: str,
    *,
    resname: str,
    resnr: int,
    chain: str,
    distance: float,
    ligand_atoms: list[int],
    ligand_point: Iterable[float],
    protein_point: Iterable[float],
    **extra: Any,
) -> dict[str, Any]:
    label = f"{resname}{resnr}"
    return {
        "type": kind,
        "residue": f"{chain}:{label}" if chain else label,
        "resname": resname,
        "resnr": int(resnr),
        "chain": chain,
        "distance": round(float(distance), 2),
        "ligand_atoms": [int(i) for i in ligand_atoms],
        "ligand_point": [round(float(v), 3) for v in ligand_point],
        "protein_point": [round(float(v), 3) for v in protein_point],
        **extra,
    }


def _ring_geometry(points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    center = points.mean(axis=0)
    _, _, vt = np.linalg.svd(points - center)
    normal = vt[2]
    return center, normal / (np.linalg.norm(normal) or 1.0)


def _angle_between(n1: np.ndarray, n2: np.ndarray) -> float:
    cosang = abs(float(np.dot(n1, n2)))
    return math.degrees(math.acos(max(-1.0, min(1.0, cosang))))


def detect_interactions_geometric(receptor: list[ReceptorAtom], mol: Any) -> list[dict[str, Any]]:
    """Distance/angle rules close to PLIP's defaults, for installs without PLIP."""
    from rdkit import Chem

    conf = mol.GetConformer()

    def pos(i: int) -> np.ndarray:
        return np.array(list(conf.GetAtomPosition(i)), dtype=float)

    lig_heavy, lig_xyz = _heavy_index_map(mol)
    if not receptor or lig_xyz.size == 0:
        return []
    rec_xyz = np.array([a.xyz for a in receptor], dtype=float)
    lo = lig_xyz.min(axis=0) - 6.5
    hi = lig_xyz.max(axis=0) + 6.5
    near = [i for i in np.nonzero(np.all((rec_xyz >= lo) & (rec_xyz <= hi), axis=1))[0]]
    near_idx = [int(i) for i in near]
    near_atoms = [receptor[int(i)] for i in near]
    near_xyz = rec_xyz[near] if near else np.zeros((0, 3))
    bonds = _ReceptorNeighbors(receptor)
    out: list[dict[str, Any]] = []

    # Hydrogen bonds: N/O pairs within HBOND_DIST_MAX; when a ligand donor
    # carries explicit H, require a D-H...A angle >= HBOND_DON_ANGLE_MIN.
    for li in lig_heavy:
        atom = mol.GetAtomWithIdx(li)
        if atom.GetSymbol() not in {"N", "O"}:
            continue
        lp = pos(li)
        hs = [n.GetIdx() for n in atom.GetNeighbors() if n.GetAtomicNum() == 1]
        lig_can_donate = atom.GetTotalNumHs() > 0 or bool(hs)
        lig_can_accept = atom.GetSymbol() == "O" or (
            atom.GetSymbol() == "N" and not atom.GetIsAromatic() and atom.GetFormalCharge() <= 0 and atom.GetTotalNumHs() == 0
        ) or (atom.GetSymbol() == "N" and atom.GetIsAromatic() and atom.GetTotalNumHs() == 0)
        for ri, ra, rp in zip(near_idx, near_atoms, near_xyz):
            if ra.element not in {"N", "O"}:
                continue
            d = float(np.linalg.norm(rp - lp))
            if d > HBOND_DIST_MAX or d < 2.4:
                continue
            # Proline's ring nitrogen carries no hydrogen in any protonation
            # state, so it cannot donate; `ra.element == "N"` alone reported a
            # hydrogen bond for any ligand acceptor packed against a PRO
            # backbone N (09#8).
            prot_donor = (
                ra.element == "N" and not (ra.resname == "PRO" and ra.name == "N")
            ) or ra.name in {"OG", "OG1", "OH", "OW"}
            prot_acceptor = ra.element == "O" or (ra.resname == "HIS" and ra.name in {"ND1", "NE2"})
            if lig_can_donate and prot_acceptor:
                ok = True
                if hs:
                    ok = False
                    for h in hs:
                        v1 = lp - pos(h)
                        v2 = rp - pos(h)
                        ang = math.degrees(
                            math.acos(max(-1.0, min(1.0, float(np.dot(v1, v2) / (np.linalg.norm(v1) * np.linalg.norm(v2) or 1.0)))))
                        )
                        if ang >= HBOND_DON_ANGLE_MIN:
                            ok = True
                            break
                elif d > 3.5:
                    ok = False  # no hydrogens to check the angle: be stricter on distance
                if ok:
                    out.append(
                        _entry("hbond", resname=ra.resname, resnr=ra.resnr, chain=ra.chain, distance=d,
                               ligand_atoms=[li], ligand_point=lp, protein_point=rp,
                               ligand_role="donor", protein_atom=ra.name, sidechain=ra.name not in _BACKBONE)
                    )
                    continue
            if lig_can_accept and prot_donor and d <= 3.5:
                # The protonated receptor PDB the run produced does carry
                # explicit hydrogens, but this branch never used them: the
                # D-H...A angle was only ever checked for *ligand* donors
                # (09#8). When the receptor has hydrogens, require the same
                # angle here; when it has none, fall back to distance only so
                # un-protonated inputs do not lose every protein-donor contact.
                prot_hs = bonds.hydrogens(ri) if bonds.has_hydrogens else []
                if bonds.has_hydrogens and prot_hs:
                    if not any(
                        (_angle_at(h, rp, lp) or 0.0) >= HBOND_DON_ANGLE_MIN for h in prot_hs
                    ):
                        continue
                elif bonds.has_hydrogens:
                    # Receptor is protonated but this donor has no H attached:
                    # it is not a donor.
                    continue
                out.append(
                    _entry("hbond", resname=ra.resname, resnr=ra.resnr, chain=ra.chain, distance=d,
                           ligand_atoms=[li], ligand_point=lp, protein_point=rp,
                           ligand_role="acceptor", protein_atom=ra.name, sidechain=ra.name not in _BACKBONE)
                )

    # Hydrophobic: ligand carbons bonded only to C/H vs side-chain carbons of
    # hydrophobic residues; keep the closest contact per residue/ligand atom.
    best_h: dict[tuple[str, int, int], dict[str, Any]] = {}
    for li in lig_heavy:
        atom = mol.GetAtomWithIdx(li)
        if atom.GetSymbol() not in {"C", "Cl", "Br", "I", "F"} or atom.GetSymbol() == "F":
            continue
        if atom.GetSymbol() == "C" and any(n.GetSymbol() not in {"C", "H"} for n in atom.GetNeighbors()):
            continue
        lp = pos(li)
        for ri, ra, rp in zip(near_idx, near_atoms, near_xyz):
            if ra.element != "C":
                continue
            # PLIP's rule is "a carbon whose neighbours are only C/H", not a
            # 10-residue whitelist. The whitelist dropped the aliphatic stems of
            # LYS, ARG, GLU, GLN and THR — a large share of real pocket packing —
            # while counting TYR CZ (bonded to OH) and CYS CB (bonded to SG),
            # which fail PLIP's own neighbour test (09#9).
            neighbors = bonds.heavy_neighbor_elements(ri)
            if neighbors - {"C", "H"}:
                continue
            d = float(np.linalg.norm(rp - lp))
            if d > HYDROPHOBIC_DIST_MAX:
                continue
            key = (ra.chain, ra.resnr, li)
            if key not in best_h or d < best_h[key]["distance"]:
                best_h[key] = _entry("hydrophobic", resname=ra.resname, resnr=ra.resnr, chain=ra.chain, distance=d,
                                     ligand_atoms=[li], ligand_point=lp, protein_point=rp, protein_atom=ra.name)
    # PLIP keeps one hydrophobic contact per residue (the shortest) after clustering.
    per_res: dict[tuple[str, int], dict[str, Any]] = {}
    for item in best_h.values():
        key = (item["chain"], item["resnr"])
        if key not in per_res or item["distance"] < per_res[key]["distance"]:
            per_res[key] = item
    out.extend(per_res.values())

    # Pi-stacking: ligand aromatic rings vs PHE/TYR/TRP/HIS rings.
    ring_info = mol.GetRingInfo()
    lig_rings = []
    for ring in ring_info.AtomRings():
        if len(ring) in (5, 6) and all(mol.GetAtomWithIdx(i).GetIsAromatic() for i in ring):
            pts = np.array([pos(i) for i in ring])
            c, n = _ring_geometry(pts)
            lig_rings.append((list(ring), c, n))
    by_residue: dict[tuple[str, int, str], dict[str, np.ndarray]] = {}
    for ra, rp in zip(near_atoms, near_xyz):
        if ra.resname in _AROMATIC_RINGS:
            by_residue.setdefault((ra.chain, ra.resnr, ra.resname), {})[ra.name] = rp
    for (chain, resnr, resname), names in by_residue.items():
        for ring_names in _AROMATIC_RINGS[resname]:
            if not all(n in names for n in ring_names):
                continue
            pc, pn = _ring_geometry(np.array([names[n] for n in ring_names]))
            for ring, lc, ln in lig_rings:
                d = float(np.linalg.norm(pc - lc))
                if d > PISTACK_DIST_MAX:
                    continue
                ang = _angle_between(ln, pn)
                proj = lambda c, n, p: float(np.linalg.norm((p - c) - np.dot(p - c, n) * n))  # noqa: E731
                offset = min(proj(lc, ln, pc), proj(pc, pn, lc))
                if ang < PISTACK_ANG_DEV and offset <= PISTACK_OFFSET_MAX:
                    stype = "parallel"
                elif abs(90.0 - ang) < PISTACK_ANG_DEV and offset <= PISTACK_OFFSET_MAX:
                    stype = "T-shaped"
                else:
                    continue
                out.append(_entry("pi_stacking", resname=resname, resnr=resnr, chain=chain, distance=d,
                                  ligand_atoms=ring, ligand_point=lc, protein_point=pc,
                                  stacking=stype, angle=round(ang, 1), offset=round(offset, 2)))

    # Salt bridges: charged ligand groups vs ASP/GLU/LYS/ARG/HIS groups.
    charged_lig: dict[int, int] = {}
    for li in lig_heavy:
        formal = mol.GetAtomWithIdx(li).GetFormalCharge()
        if formal > 0:
            charged_lig[li] = 1
        elif formal < 0:
            charged_lig[li] = -1
    for patterns, sign in ((_LIG_NEGATIVE_SMARTS, -1), (_LIG_POSITIVE_SMARTS, 1)):
        for smarts in patterns:
            query = Chem.MolFromSmarts(smarts)
            if query is None:
                continue
            for match in mol.GetSubstructMatches(query):
                for idx in match:
                    if mol.GetAtomWithIdx(idx).GetSymbol() in {"N", "O"}:
                        charged_lig.setdefault(idx, sign)
    # One bridge per (residue, ligand charge sign), the shortest — a carboxylate
    # contributes two oxygens and a guanidinium three nitrogens, and PLIP reports
    # the charge centre once, not once per atom.
    best_sb: dict[tuple[str, int, int], dict[str, Any]] = {}
    for li, charge in charged_lig.items():
        lp = pos(li)
        targets = _NEGATIVE_ATOMS if charge > 0 else _POSITIVE_ATOMS
        for ra, rp in zip(near_atoms, near_xyz):
            if ra.resname not in targets or ra.name not in targets[ra.resname]:
                continue
            d = float(np.linalg.norm(rp - lp))
            if d > SALTBRIDGE_DIST_MAX:
                continue
            key = (ra.chain, ra.resnr, charge)
            if key in best_sb and best_sb[key]["distance"] <= d:
                continue
            best_sb[key] = _entry(
                "salt_bridge", resname=ra.resname, resnr=ra.resnr, chain=ra.chain, distance=d,
                ligand_atoms=[li], ligand_point=lp, protein_point=rp,
                ligand_charge="positive" if charge > 0 else "negative",
            )
    out.extend(best_sb.values())

    # Halogen bonds: C-X ... A, with PLIP's two angle tests. Distance alone
    # reported a chlorine packed side-on against a backbone carbonyl — the
    # common case, since Cl is also hydrophobic — as a halogen bond, and
    # accepted backbone amide N, LYS NZ and ARG NH1/NH2 (all donors) as
    # acceptors (09#7).
    for li in lig_heavy:
        atom = mol.GetAtomWithIdx(li)
        if atom.GetSymbol() not in {"Cl", "Br", "I"}:
            continue
        carbons = [n.GetIdx() for n in atom.GetNeighbors() if n.GetAtomicNum() > 1]
        if not carbons:
            continue  # no C-X vector: the sigma hole is undefined
        lp = pos(li)
        c_pos = pos(carbons[0])
        for ri, ra, rp in zip(near_idx, near_atoms, near_xyz):
            if ra.element not in {"O", "N"}:
                continue
            # A nitrogen that donates (backbone amide N, LYS NZ, ARG NH*) is not
            # a halogen-bond acceptor. With a protonated receptor we can tell
            # from the hydrogens; without one, fall back to the known donors.
            if ra.element == "N":
                if bonds.has_hydrogens:
                    if bonds.hydrogens(ri):
                        continue
                elif ra.name == "N" or (
                    ra.resname in {"LYS", "ARG"} and ra.name in {"NZ", "NE", "NH1", "NH2"}
                ):
                    continue
            d = float(np.linalg.norm(rp - lp))
            if d > HALOGEN_DIST_MAX:
                continue
            # C-X...A, vertex at the halogen: ~165 deg puts the acceptor on the
            # sigma hole, opposite the carbon.
            if not _within(_angle_at(lp, c_pos, rp), HALOGEN_DON_ANGLE, HALOGEN_ANGLE_DEV):
                continue
            # X...A-Y, vertex at the acceptor, Y its attached heavy atom.
            acceptor_neighbors = bonds.heavy_neighbors(ri)
            if not acceptor_neighbors:
                continue
            if not any(
                _within(_angle_at(rp, lp, y), HALOGEN_ACC_ANGLE, HALOGEN_ANGLE_DEV)
                for y in acceptor_neighbors
            ):
                continue
            out.append(_entry("halogen", resname=ra.resname, resnr=ra.resnr, chain=ra.chain, distance=d,
                              ligand_atoms=[li], ligand_point=lp, protein_point=rp, protein_atom=ra.name))

    _ = Chem  # keep import for type tools
    return out


_PLIP_WORKER = r"""
import json, sys
from plip.structure.preparation import PDBComplex

def coords(atom):
    return [float(v) for v in getattr(atom, "coords", atom)]

def res(i):
    return {"resname": str(i.restype), "resnr": int(i.resnr), "chain": str(i.reschain)}

cx = PDBComplex()
cx.output_path = sys.argv[2]
cx.load_pdb(sys.argv[1])
cx.analyze()
out = []
for key, iset in cx.interaction_sets.items():
    if not key.startswith("LIG"):
        continue
    for h in list(getattr(iset, "hbonds_ldon", [])) + list(getattr(iset, "hbonds_pdon", [])):
        lig, prot = (h.a, h.d) if h.protisdon else (h.d, h.a)
        out.append({"type": "hbond", **res(h), "distance": float(h.distance_ad),
                    "ligand": [coords(lig)], "protein": coords(prot),
                    "ligand_role": "acceptor" if h.protisdon else "donor",
                    "sidechain": bool(getattr(h, "sidechain", False)), "angle": float(h.angle)})
    for c in getattr(iset, "hydrophobic_contacts", []):
        out.append({"type": "hydrophobic", **res(c), "distance": float(c.distance),
                    "ligand": [coords(c.ligatom)], "protein": coords(c.bsatom)})
    for p in getattr(iset, "pistacking", []):
        out.append({"type": "pi_stacking", **res(p), "distance": float(p.distance),
                    "ligand": [coords(a) for a in p.ligandring.atoms],
                    "ligand_center": [float(v) for v in p.ligandring.center],
                    "protein": [float(v) for v in p.proteinring.center],
                    "stacking": "parallel" if p.type == "P" else "T-shaped",
                    "angle": float(p.angle), "offset": float(p.offset)})
    for s in list(getattr(iset, "saltbridge_lneg", [])) + list(getattr(iset, "saltbridge_pneg", [])):
        lig, prot = (s.negative, s.positive) if s.protispos else (s.positive, s.negative)
        out.append({"type": "salt_bridge", **res(s), "distance": float(s.distance),
                    "ligand": [coords(a) for a in lig.atoms],
                    "ligand_center": [float(v) for v in lig.center],
                    "protein": [float(v) for v in prot.center],
                    "ligand_charge": "negative" if s.protispos else "positive"})
    for x in getattr(iset, "halogen_bonds", []):
        out.append({"type": "halogen", **res(x), "distance": float(x.distance),
                    "ligand": [coords(x.don.x)], "protein": coords(x.acc.o)})
print("@@PLIP@@" + json.dumps(out))
"""


def _complex_pdb(receptor_text: str, mol: Any) -> str:
    """Receptor ATOM lines plus the pose as a HETATM residue LIG with CONECTs."""
    lines: list[str] = []
    serial = 0
    for line in receptor_text.splitlines():
        if line.startswith(("ATOM", "HETATM")):
            resname = line[17:20].strip()
            if line.startswith("HETATM") and resname in {"HOH", "WAT", "LIG"}:
                continue
            serial += 1
            lines.append(f"{line[:6]}{serial % 100000:>5}{line[11:]}")
        elif line.startswith("TER"):
            lines.append("TER")
    conf = mol.GetConformer()
    base = serial
    for atom in mol.GetAtoms():
        i = atom.GetIdx()
        p = conf.GetAtomPosition(i)
        sym = atom.GetSymbol()
        name = f"{sym}{i + 1}"[:4]
        elem = sym.upper() if len(sym) == 2 else f"{sym.upper():>2}"
        lines.append(
            f"HETATM{(base + i + 1) % 100000:>5} {name:<4} LIG Z 999    "
            f"{p.x:8.3f}{p.y:8.3f}{p.z:8.3f}  1.00  0.00          {elem}"
        )
    for atom in mol.GetAtoms():
        nbrs = [base + n.GetIdx() + 1 for n in atom.GetNeighbors()]
        if nbrs:
            lines.append("CONECT" + "".join(f"{v:>5}" for v in [base + atom.GetIdx() + 1, *nbrs[:4]]))
    lines.append("END")
    return "\n".join(lines) + "\n"


def plip_available() -> bool:
    import importlib.util

    return importlib.util.find_spec("plip") is not None


def detect_interactions_plip(receptor_text: str, mol: Any, timeout_s: float = 120.0) -> list[dict[str, Any]] | None:
    """Per-pose PLIP contacts, run in a child process (PLIP and Vina must not share one)."""
    if not plip_available():
        return None
    from docking_pro.pipeline.pipeline_utils import python_worker_env

    idx, xyz = _heavy_index_map(mol)
    with tempfile.TemporaryDirectory(prefix="arene_plip_") as tmp:
        complex_path = Path(tmp) / "complex.pdb"
        complex_path.write_text(_complex_pdb(receptor_text, mol), encoding="utf-8")
        try:
            proc = subprocess.run(
                [sys.executable, "-c", _PLIP_WORKER, str(complex_path), tmp],
                capture_output=True,
                text=True,
                timeout=timeout_s,
                env=python_worker_env(),
                cwd=tmp,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            logger.warning("PLIP pose analysis did not finish: %s", exc)
            return None
    if proc.returncode != 0:
        logger.warning("PLIP pose analysis failed (rc=%s): %s", proc.returncode, (proc.stderr or "")[-800:])
        return None
    payload = next((l[8:] for l in reversed(proc.stdout.splitlines()) if l.startswith("@@PLIP@@")), None)
    if payload is None:
        return None
    try:
        raw = json.loads(payload)
    except json.JSONDecodeError:
        return None
    out: list[dict[str, Any]] = []
    for item in raw:
        atoms = _nearest_atoms(item.get("ligand") or [], idx, xyz)
        pts = item.get("ligand_center") or (np.mean(np.array(item["ligand"], dtype=float), axis=0).tolist() if item.get("ligand") else [0, 0, 0])
        extra = {k: v for k, v in item.items() if k not in {"type", "resname", "resnr", "chain", "distance", "ligand", "ligand_center", "protein"}}
        out.append(
            _entry(item["type"], resname=item["resname"], resnr=item["resnr"], chain=item["chain"],
                   distance=item["distance"], ligand_atoms=atoms, ligand_point=pts,
                   protein_point=item.get("protein") or [0, 0, 0], **extra)
        )
    return out


def detect_interactions(receptor_text: str, pose: PoseMol, *, prefer_plip: bool = True) -> tuple[str, list[dict[str, Any]], list[str]]:
    """(engine, interactions, warnings) for one pose."""
    warnings: list[str] = []
    if prefer_plip:
        found = detect_interactions_plip(receptor_text, pose.mol)
        if found is not None:
            return "plip", found, warnings
        if plip_available():
            warnings.append("PLIP could not analyse this pose; contacts below come from the built-in geometric rules.")
    receptor = parse_receptor_pdb(receptor_text)
    return "geometric", detect_interactions_geometric(receptor, pose.mol), warnings


# --------------------------------------------------------------------------
# 2D depiction


def ligand_2d(mol: Any) -> dict[str, Any]:
    """2D coordinates and bonds for depiction; atom ``id`` is the index in ``mol``.

    Hydrogens are dropped where ``RemoveHs`` drops them. Any that it keeps - an
    isotopic H such as a deuterium, or one defining double-bond stereochemistry -
    stays in the depiction and carries its real index, rather than shifting every
    id after it (09#10).
    """
    from rdkit import Chem
    from rdkit.Chem import rdDepictor

    # 09#10: the mapping is read back off the atoms instead of assuming that
    # position k in ``work`` is the k'th heavy atom of ``mol``. RemoveHs defaults
    # to removeIsotopes=False and removeDefiningBondStereo=False, so a kept H
    # shifted every id after it - the atom loop silently labelled the wrong
    # atoms, and the bond loop ran off the end of the list with an IndexError
    # that the route turns into 422 "2D depiction failed".
    tagged = Chem.Mol(mol)
    for atom in tagged.GetAtoms():
        atom.SetIntProp("_origIdx", atom.GetIdx())
    work = Chem.RWMol(Chem.RemoveHs(tagged, sanitize=False))

    def _orig_idx(position: int) -> int:
        atom = work.GetAtomWithIdx(position)
        if atom.HasProp("_origIdx"):
            return int(atom.GetIntProp("_origIdx"))
        return position

    try:
        work.UpdatePropertyCache(strict=False)
        Chem.SetHybridization(work)
    except Exception:
        pass
    rdDepictor.SetPreferCoordGen(True)
    rdDepictor.Compute2DCoords(work)
    conf = work.GetConformer()
    atoms = []
    for k, atom in enumerate(work.GetAtoms()):
        p = conf.GetAtomPosition(k)
        atoms.append(
            {
                "id": _orig_idx(k),
                "element": atom.GetSymbol(),
                "x": round(p.x, 3),
                "y": round(-p.y, 3),  # SVG y grows downwards
                "charge": atom.GetFormalCharge(),
                "hs": atom.GetTotalNumHs() if atom.GetSymbol() not in {"C"} else 0,
                "aromatic": atom.GetIsAromatic(),
            }
        )
    bonds = []
    for bond in work.GetBonds():
        a, b = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        order = 1.5 if bond.GetIsAromatic() else float(bond.GetBondTypeAsDouble() or 1.0)
        bonds.append({"a": _orig_idx(a), "b": _orig_idx(b), "order": order})
    try:
        smiles = Chem.MolToSmiles(work)
    except Exception:
        smiles = ""
    return {"atoms": atoms, "bonds": bonds, "smiles": smiles}


# --------------------------------------------------------------------------
# Exports


def _sdf_safe(value: Any) -> str:
    text = "" if value is None else str(value)
    if text.lower() in {"nan", "none"}:
        return ""
    # A property value may not contain a blank line or the $$$$ delimiter.
    return " ".join(part for part in text.replace("$$$$", "").splitlines() if part.strip())


def pose_sdf_block(pose: PoseMol, name: str, properties: dict[str, Any]) -> str:
    """One SDF record (MOL block + properties + $$$$)."""
    from rdkit import Chem

    mol = Chem.Mol(pose.mol)
    for key in list(mol.GetPropNames()):  # drop tool-internal props (e.g. Meeko's)
        mol.ClearProp(key)
    mol.SetProp("_Name", _sdf_safe(name) or "pose")
    for key, value in properties.items():
        clean_key = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(key)).strip("_")
        value_text = _sdf_safe(value)
        if clean_key and value_text != "":
            mol.SetProp(clean_key, value_text)
    try:
        block = Chem.MolToMolBlock(mol, kekulize=True)
    except Exception:
        block = Chem.MolToMolBlock(mol, kekulize=False)
    lines = [block.rstrip("\n")]
    for key in mol.GetPropNames():
        if key.startswith("_"):
            continue
        lines.append(f">  <{key}>")
        lines.append(mol.GetProp(key))
        lines.append("")
    lines.append("$$$$")
    return "\n".join(lines) + "\n"


def _pml_object_name(text: str, used: set[str]) -> str:
    base = re.sub(r"[^A-Za-z0-9_]+", "_", text).strip("_")[:60] or "pose"
    if base[0].isdigit():
        base = f"p_{base}"
    name = base
    n = 2
    while name in used:
        name = f"{base}_{n}"
        n += 1
    used.add(name)
    return name


def pymol_script(
    *,
    receptor_name: str,
    receptor_pdb: str | None,
    poses: list[tuple[str, str]],
    pocket_selection: list[dict[str, Any]],
    title: str,
) -> str:
    """Self-contained PyMOL .pml: receptor and poses are embedded, no side files.

    ``poses`` is ``[(object label, MOL block), ...]``. Open with
    File > Run Script (or ``pymol file.pml``).
    """
    used: set[str] = set()
    rec_obj = _pml_object_name(receptor_name or "receptor", used)
    lines = [
        f"# {title}",
        "# Generated by Arene Docking. Open in PyMOL: File > Run Script..., or `pymol thisfile.pml`.",
        "# Receptor and poses are embedded below, so this file works on its own.",
        "reinitialize",
        "python",
        "from pymol import cmd",
    ]
    if receptor_pdb:
        lines.append(f"cmd.read_pdbstr({receptor_pdb!r}, {rec_obj!r})")
    pose_objs: list[str] = []
    for label, molblock in poses:
        obj = _pml_object_name(label, used)
        pose_objs.append(obj)
        lines.append(f"cmd.read_molstr({molblock!r}, {obj!r})")
    lines.append("python end")
    lines += [
        "hide everything",
        "bg_color white",
        "set cartoon_transparency, 0.2",
        "set stick_radius, 0.18",
    ]
    if receptor_pdb:
        lines += [f"show cartoon, {rec_obj}", f"color grey80, {rec_obj} and elem C"]
    lig_sel = " or ".join(pose_objs) if pose_objs else "none"
    lines += [f"show sticks, {lig_sel}", f"util.cbag {lig_sel}" if pose_objs else ""]
    if receptor_pdb and pocket_selection:
        parts = []
        for r in pocket_selection:
            chain = r.get("chain") or ""
            resi = f"{r['resnr']}{r.get('icode') or ''}"
            parts.append(f"(chain {chain} and resi {resi})" if chain else f"(resi {resi})")
        lines += [
            f"select pocket, {rec_obj} and ({' or '.join(parts)})",
            "show sticks, pocket and not name N+C+O",
            "color grey60, pocket and elem C",
            f"distance hbonds, ({lig_sel}), ({rec_obj}), mode=2",
            "color yellow, hbonds",
            "hide labels, hbonds",
        ]
    if len(pose_objs) > 1:
        lines.append(f"disable {' '.join(pose_objs[1:])}")
        lines.append("# Toggle the other poses in the object panel on the right.")
    lines += [f"orient {lig_sel}", f"zoom {lig_sel}, 6", "deselect"]
    return "\n".join(l for l in lines if l != "") + "\n"
