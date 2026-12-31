"""Receptor setup validation: PDB, native ligand, grid box, flex residues, RMSD, contacts."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import threading
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import numpy as np
import yaml
from Bio.PDB import PDBIO, PDBParser, Select
from rdkit import Chem
from rdkit.Chem import AllChem

from docking_pro.logging_config import get_logger
from docking_pro.paths import rel
from docking_pro.pipeline.analysis import (
    _extract_pdbqt_atom_type,
    _pdb_element_field,
    _pdbqt_type_to_element,
    calculate_docking_rmsd,
    run_plip_analysis,
)
from docking_pro.pipeline.config_utils import get_smiles, load_config, receptor_prep_flags
from docking_pro.pipeline.grid_box import DEFAULT_GRID_PADDING, auto_box_from_native_ligand, resolve_docking_box
from docking_pro.pipeline.prep_policy import ReceptorPrepPolicy
from docking_pro.pipeline.receptor_paths import resolve_custom_receptor_pdb
from docking_pro.pipeline.protein_prep import (
    SOLVENT_RESNAMES,
    download_pdb,
    normalize_chain_selection,
    receptor_basename,
)
from docking_pro.shared.plip_outcome import plip_outcome

logger = get_logger(__name__)

# CASF/PDBbind self-docking ("redocking") convention: redocking the native
# co-crystal ligand back into its own pocket and recovering the crystal pose
# to within 2.0 A RMSD is the standard benchmark definition of a successful
# docking-power test (see e.g. Cheng et al., J. Chem. Inf. Model. 2009, and
# the PDBbind CASF-2016 docking-power assessment). 2.0-3.0 A is treated as a
# marginal/borderline recovery; above 3.0 A is a failed redock. These are
# advisory thresholds only — see docs/SCIENTIFIC_LIMITATIONS.md.
REDOCKING_RMSD_PASS_ANGSTROM = 2.0
REDOCKING_RMSD_MARGINAL_ANGSTROM = 3.0

# Below this many heavy atoms, a HETATM residue is unlikely to be a genuine
# drug-like co-crystal ligand (e.g. a stray metal ion or small buffer
# component someone mistakenly entered as native_ligand_resname) even if its
# resname isn't in SOLVENT_RESNAMES.
MIN_NATIVE_LIGAND_HEAVY_ATOMS = 5

_REDOCKING_SIDECAR = ("results", "redocking_validation.json")
# Guard file for the sidecar's read-modify-write; see ``_redocking_sidecar_guard``.
_REDOCKING_SIDECAR_GUARD = "redocking_validation.json.guard"
_sidecar_thread_lock = threading.Lock()


@dataclass
class CheckResult:
    check_id: str
    label: str
    passed: bool
    detail: str = ""
    value: Any = None


@dataclass
class ValidationReport:
    target_name: str
    checks: list[CheckResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def overall_pass(self) -> bool:
        required = [c for c in self.checks if not c.check_id.startswith("optional_")]
        return bool(required) and all(c.passed for c in required)

    def to_dict(self) -> dict:
        return {
            "target_name": self.target_name,
            "overall_pass": self.overall_pass,
            "checks": [asdict(c) for c in self.checks],
            "warnings": self.warnings,
        }


def _parse_flex_residue(token: str) -> tuple[str, int] | None:
    token = token.strip()
    match = re.match(r"^([A-Za-z0-9]):(\d+)$", token)
    if not match:
        return None
    return match.group(1), int(match.group(2))


def _parse_key_residue(entry: Any, default_chain: str) -> dict | None:
    """Parse a key_residues config entry into {chain, resnum, label}."""
    if isinstance(entry, dict):
        resnum = entry.get("resnum") or entry.get("residue") or entry.get("number")
        if resnum is None:
            return None
        chain = str(entry.get("chain", default_chain)).strip() or default_chain
        label = entry.get("label")
        if not label:
            resname = entry.get("resname", "")
            label = f"{resname}{resnum}".strip() or f"{chain}:{resnum}"
        return {"chain": chain, "resnum": int(resnum), "label": str(label)}

    token = str(entry).strip()
    if not token:
        return None

    parts = token.split(":")
    if len(parts) >= 2 and parts[1].isdigit():
        chain = parts[0] or default_chain
        resnum = int(parts[1])
        label = parts[2] if len(parts) >= 3 else f"{chain}:{resnum}"
        return {"chain": chain, "resnum": resnum, "label": label}

    match = re.match(r"^([A-Za-z]{3})(\d+)$", token, re.IGNORECASE)
    if match:
        return {
            "chain": default_chain,
            "resnum": int(match.group(2)),
            "label": token.upper(),
        }
    return None


def _hashed_flex_cache_paths(protonated_pdb: Path, flex_list: list) -> tuple[Path, Path]:
    from docking_pro.pipeline.docking_engine import _flex_cache_key

    flex_key = _flex_cache_key(str(protonated_pdb), [str(item) for item in flex_list])
    stem = protonated_pdb.stem
    base_dir = rel("results", "pdbqt_receptors")
    return (
        base_dir / f"{stem}_{flex_key}_rigid.pdbqt",
        base_dir / f"{stem}_{flex_key}_flex.pdbqt",
    )


def _receptor_paths(target_name: str, receptor_info: dict) -> dict[str, Path]:
    chain_mode, chains = normalize_chain_selection(receptor_info)
    pdb_id = str(receptor_info.get("pdb_id", "")).strip().upper()
    receptor_base = receptor_basename(target_name, chain_mode, chains)
    protonated = rel("proteins", "protonated", f"{receptor_base}.pdb")
    flex_list = receptor_info.get("flexible_residues") or []
    if flex_list and protonated.is_file():
        flex_rigid, flex_side = _hashed_flex_cache_paths(protonated, flex_list)
    else:
        flex_rigid = rel("results", "pdbqt_receptors", f"{receptor_base}_rigid.pdbqt")
        flex_side = rel("results", "pdbqt_receptors", f"{receptor_base}_flex.pdbqt")
    return {
        "raw_pdb": rel("proteins", "raw", f"{pdb_id}.pdb"),
        "protonated_pdb": protonated,
        "receptor_pdbqt": rel("pdbqt_receptors", f"{receptor_base}.pdbqt"),
        "flex_rigid": flex_rigid,
        "flex_side": flex_side,
    }


def _native_ligand_info(pdb_path: Path, resname: str, chain_id: str | None = None) -> dict:
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure("x", str(pdb_path))
    hits = []
    for model in structure:
        for chain in model:
            if chain_id and chain.id != chain_id:
                continue
            for residue in chain:
                if residue.get_resname().strip() == resname.strip():
                    atoms = [a for a in residue if a.element != "H"]
                    hits.append(
                        {
                            "chain": chain.id,
                            "resnum": residue.id[1],
                            "resname": residue.get_resname(),
                            "n_atoms": len(list(residue.get_atoms())),
                            "n_heavy": len(atoms),
                            "centroid": np.mean([a.coord for a in atoms], axis=0).tolist() if atoms else None,
                        }
                    )
    return {"found": bool(hits), "instances": hits}


def _residue_exists(pdb_path: Path, chain_id: str, resnum: int) -> bool:
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure("x", str(pdb_path))
    for model in structure:
        if chain_id not in model:
            return False
        for residue in model[chain_id]:
            if residue.id[0] == " " and residue.id[1] == resnum:
                return True
    return False


def _residues_near_ligand(
    pdb_path: Path,
    resname: str,
    chain_id: str | None = None,
    cutoff: float = 5.0,
    *,
    ligand_chain_id: str | None = None,
    protein_chain_id: str | None = None,
) -> list[dict]:
    lig_chain = ligand_chain_id or chain_id
    prot_chain = protein_chain_id
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure("x", str(pdb_path))
    lig_coords: list[np.ndarray] = []
    for model in structure:
        for chain in model:
            if lig_chain and chain.id != lig_chain:
                continue
            for residue in chain:
                if residue.get_resname().strip() == resname.strip():
                    lig_coords.extend(a.coord for a in residue if a.element != "H")
    if not lig_coords:
        return []

    # Nearest ligand heavy atom, not the ligand centroid. Collapsing the ligand
    # to one point made `distance_A` — reported and thresholded as a
    # ligand-to-residue distance — a centroid distance instead. For an elongated
    # ligand (1HSG MK1 is ~15 Å across) genuine contact residues sit 6-12 Å from
    # the centroid and were dropped, so the pocket list this feeds (and the
    # required `pocket_contacts` check built from it) was truncated or empty for
    # a correctly configured receptor (09#4).
    lig_array = np.asarray(lig_coords, dtype=float)
    nearby: list[dict] = []
    for model in structure:
        for chain in model:
            if prot_chain and chain.id != prot_chain:
                continue
            for residue in chain:
                if residue.id[0] != " ":
                    continue
                heavy = [a for a in residue if a.element != "H"]
                if not heavy:
                    continue
                prot_array = np.asarray([a.coord for a in heavy], dtype=float)
                distance = float(
                    np.min(np.linalg.norm(prot_array[:, None, :] - lig_array[None, :, :], axis=-1))
                )
                if distance <= cutoff:
                    nearby.append(
                        {
                            "chain": chain.id,
                            "resnum": residue.id[1],
                            "resname": residue.get_resname(),
                            "distance_A": round(distance, 2),
                        }
                    )
    nearby.sort(key=lambda item: item["distance_A"])
    return nearby


def _pdbqt_to_temp_pdb(pdbqt_path: Path, out_pdb: Path) -> bool:
    try:
        with open(pdbqt_path, encoding="utf-8") as fin, open(out_pdb, "w", encoding="utf-8") as fout:
            for line in fin:
                if line.startswith("ENDMDL"):
                    break
                if line.startswith(("ATOM", "HETATM")):
                    element = _pdbqt_type_to_element(_extract_pdbqt_atom_type(line))
                    fout.write(f"{line[:66]:<76}{_pdb_element_field(element)}\n")
        return out_pdb.exists() and out_pdb.stat().st_size > 0
    except OSError:
        return False


def _min_ligand_residue_distance(
    ligand_pdb: Path, receptor_pdb: Path, chain_id: str, resnum: int
) -> float | None:
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure("rec", str(receptor_pdb))
    target = None
    for model in structure:
        if chain_id not in model:
            return None
        for residue in model[chain_id]:
            if residue.id[0] == " " and residue.id[1] == resnum:
                target = residue
                break
    if target is None:
        return None

    rec_coords = [a.coord for a in target if a.element != "H"]
    if not rec_coords:
        return None

    lig = parser.get_structure("lig", str(ligand_pdb))
    lig_coords = [a.coord for a in lig.get_atoms() if a.element != "H"]
    if not lig_coords:
        return None

    return float(min(np.linalg.norm(rc - lc) for rc in rec_coords for lc in lig_coords))


def find_docked_pose(target_name: str, ligand_name: str) -> Path | None:
    candidates = [
        rel("results", "docked_poses", target_name, f"{ligand_name}_{target_name}_docked.pdbqt"),
        rel("results", "docked_poses", target_name, f"{ligand_name}_docked.pdbqt"),
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def key_contacts_from_config(receptor_info: dict) -> list[dict]:
    """Resolve configured key residues for contact validation."""
    chain_mode, chains = normalize_chain_selection(receptor_info)
    default_chain = chains[0] if chains else str(receptor_info.get("chain", "A"))
    raw_entries = receptor_info.get("key_residues") or []
    contacts: list[dict] = []
    for entry in raw_entries:
        parsed = _parse_key_residue(entry, default_chain)
        if parsed:
            contacts.append(parsed)
    return contacts


@dataclass
class RedockingResult:
    """Outcome of redocking a target's native co-crystal ligand into its own pocket.

    ``status`` is one of ``"pass"``, ``"marginal"``, ``"fail"`` (RMSD computed
    and classified — see ``REDOCKING_RMSD_PASS_ANGSTROM`` /
    ``REDOCKING_RMSD_MARGINAL_ANGSTROM``), ``"no_native_ligand"`` (structure
    has no usable co-crystal ligand — e.g. an apo structure), or ``"error"``
    (redocking could not be completed — see ``detail``).
    """

    target_name: str
    status: str
    rmsd_angstrom: float | None = None
    native_ligand_resname: str | None = None
    native_ligand_chain: str | None = None
    engine: str = "vina"
    detail: str = ""
    checked_at: str = ""
    ligand_chemistry_source: str = ""
    #: Which receptor-prep toolchain produced the PDBQT this redocking actually
    #: docked against: ``"meeko"``, ``"adfr"`` or ``"openbabel"``, best fidelity
    #: first.
    #:
    #: The choice is made from ``PATH`` at run time
    #: (:func:`docking_pro.pipeline.protein_prep.preferred_receptor_prep_tool`,
    #: then a Meeko -> ADFR -> OpenBabel fallback per receptor), so the same
    #: structure and the same seed give a different receptor — and a different
    #: score — on an image that carries a different set of those tools. The
    #: 2026-12-06 docking-power figures turn on exactly that: five of nineteen
    #: receptors fell back to OpenBabel because ADFR was absent from the image,
    #: and the record said nothing about it, so a re-run on today's image could
    #: not be told apart from a re-run that disagreed.
    #:
    #: ``"unknown"`` for a receptor cached by a pipeline that predates the
    #: sidecar; ``""`` when preparation did not run in this attempt.
    receptor_prep_tool: str = ""
    #: Which engine protonated the receptor -- ``"pdbfixer"`` or ``"openbabel"``.
    #: A second silent fallback: ``add_hydrogens_pdbfixer`` catches ``ImportError``
    #: and protonates with OpenBabel, warning that missing residues and atoms will
    #: not be rebuilt. Empty means not recorded, which is not the same as OpenBabel.
    protonation_engine: str = ""

    @property
    def passed(self) -> bool:
        return self.status == "pass"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict[str, Any]) -> "RedockingResult":
        fields = {f for f in RedockingResult.__dataclass_fields__}
        return RedockingResult(**{k: v for k, v in data.items() if k in fields})


def classify_redocking_rmsd(rmsd: float) -> str:
    """Classify a redocking RMSD per the CASF/PDBbind self-docking convention."""
    if rmsd < REDOCKING_RMSD_PASS_ANGSTROM:
        return "pass"
    if rmsd <= REDOCKING_RMSD_MARGINAL_ANGSTROM:
        return "marginal"
    return "fail"


def _redocking_sidecar_path() -> Path:
    return rel(*_REDOCKING_SIDECAR)


def _os_lock_fd(fd: int) -> None:
    try:
        import fcntl
    except ImportError:  # Windows (dev checkouts only; the backend ships on Linux)
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
    else:
        fcntl.flock(fd, fcntl.LOCK_EX)


def _os_unlock_fd(fd: int) -> None:
    try:
        import fcntl
    except ImportError:
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def _redocking_sidecar_guard() -> Iterator[None]:
    """Serialise the sidecar's read-modify-write (review 09#5).

    ``save_redocking_result`` loads the whole sidecar, adds one target and
    writes it back, so two targets validated at once would each write a copy
    of what they read and one result would be lost. Held only for that
    read-modify-write, never for a docking run.

    The guard file is resolved through :func:`docking_pro.paths.rel`, so it is
    scoped per Docking Station just like the sidecar it protects. An OS file
    lock covers other processes and is dropped by the kernel if the holder
    dies; the thread lock covers threads of this process, which is what the
    API worker and the Streamlit batch threads actually are. This mirrors
    ``pipeline.run_lock._lock_file_guard``; the two are deliberately separate
    so a medium-severity fix does not touch the pipeline run lock.
    """
    guard = _redocking_sidecar_path().with_name(_REDOCKING_SIDECAR_GUARD)
    guard.parent.mkdir(parents=True, exist_ok=True)
    with _sidecar_thread_lock:
        fd = os.open(str(guard), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            _os_lock_fd(fd)
            try:
                yield
            finally:
                _os_unlock_fd(fd)
        finally:
            os.close(fd)


def load_redocking_validation_sidecar() -> dict[str, Any]:
    """Return the cumulative ``results/redocking_validation.json`` sidecar, or ``{}``."""
    path = _redocking_sidecar_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        # Every writer publishes the file whole (unique temp + ``replace``), so
        # this should not happen; log it rather than letting every stored
        # redocking result vanish from the UI without a trace (review 09#5).
        logger.warning("Redocking sidecar %s is not valid JSON; ignoring it", path)
        return {}
    except OSError:
        logger.warning("Redocking sidecar %s could not be read; ignoring it", path)
        return {}
    return data if isinstance(data, dict) else {}


def save_redocking_result(result: RedockingResult) -> Path:
    """Persist one target's redocking result into the shared sidecar (atomic replace).

    Target-scoped (not per-run) — mirrors the shape of ``receptor_prep.json``
    but keyed by target since a redocking check is "valid until the structure
    or grid setup changes", not tied to any one docking run.

    The load/mutate/write is serialised per station and the temp file carries a
    unique suffix, so two targets validated at the same time cannot lose a
    result or publish a half-written sidecar (review 09#5).
    """
    path = _redocking_sidecar_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _redocking_sidecar_guard():
        existing = load_redocking_validation_sidecar()
        existing[result.target_name] = result.to_dict()
        tmp_path = path.with_suffix(f".json.tmp.{uuid.uuid4().hex}")
        try:
            tmp_path.write_text(json.dumps(existing, indent=2), encoding="utf-8")
            tmp_path.replace(path)
        except BaseException:
            try:
                tmp_path.unlink()
            except OSError:
                pass
            raise
    return path


def load_redocking_result(target_name: str) -> RedockingResult | None:
    """Return the stored redocking result for one target, if any."""
    entry = load_redocking_validation_sidecar().get(target_name)
    if not isinstance(entry, dict):
        return None
    return RedockingResult.from_dict(entry)


def find_native_ligand_for_redocking(
    pdb_path: str | Path, receptor_info: dict
) -> dict[str, Any] | None:
    """Resolve the configured native ligand to a genuine, re-dockable co-crystal ligand.

    Returns ``{"resname", "chain", "resnum"}`` for the first matching instance,
    or ``None`` when there is nothing valid to redock — either no
    ``native_ligand_resname`` is configured, the resname isn't present in the
    structure, it resolves only to a solvent/buffer component (see
    ``SOLVENT_RESNAMES``), or it has too few heavy atoms to plausibly be a
    drug-like ligand (see ``MIN_NATIVE_LIGAND_HEAVY_ATOMS``). This is the
    common "apo structure" / "only crystallization additives" case.
    """
    resname = str(receptor_info.get("native_ligand_resname", "")).strip().upper()
    if not resname or resname in SOLVENT_RESNAMES:
        return None

    chain = receptor_info.get("native_ligand_chain")
    info = _native_ligand_info(Path(pdb_path), resname, chain_id=chain)
    if not info["found"]:
        return None

    inst = info["instances"][0]
    if inst["n_heavy"] < MIN_NATIVE_LIGAND_HEAVY_ATOMS:
        return None

    return {"resname": resname, "chain": inst["chain"], "resnum": inst["resnum"]}


def _pdb_residue_mol(
    pdb_path: str | Path, resname: str, chain: str, resnum: int
) -> Chem.Mol | None:
    """Load one HETATM residue as an RDKit mol (distance-based bonds, crystal coords)."""
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure("native_ligand", str(pdb_path))

    target_residue = None
    for model in structure:
        for pdb_chain in model:
            if pdb_chain.id != chain:
                continue
            for residue in pdb_chain:
                if residue.get_resname().strip() == resname and residue.id[1] == resnum:
                    target_residue = residue
                    break
            if target_residue is not None:
                break
        if target_residue is not None:
            break
    if target_residue is None:
        return None

    class _SingleResidueSelect(Select):
        def accept_residue(self, residue) -> bool:
            return residue is target_residue

    # A private temp directory, not a fixed name in the shared station
    # directory: two overlapping validation requests in one station used to
    # resolve the same path, so one request's write truncated the file the
    # other was parsing and its cleanup deleted the file underneath
    # (review 09#5). ``calculate_docking_rmsd`` already works this way.
    try:
        with tempfile.TemporaryDirectory(prefix="native_extract_") as tmp_dir:
            tmp_pdb = Path(tmp_dir) / f"{resname}_{chain}_{resnum}.pdb"
            io = PDBIO()
            io.set_structure(structure)
            io.save(str(tmp_pdb), _SingleResidueSelect())
            mol = Chem.MolFromPDBFile(str(tmp_pdb), removeHs=False, sanitize=False)
        if mol is None:
            return None
        try:
            mol = Chem.RemoveHs(mol)
        except Exception:
            pass
        return mol
    except Exception:
        return None


def _assign_smiles_onto_coords(template_smiles: str, pdb_mol: Chem.Mol) -> str | None:
    """Assign CCD/library bond orders onto crystal coordinates if heavy-atom counts match."""
    template = Chem.MolFromSmiles(str(template_smiles).strip())
    if template is None or pdb_mol is None:
        return None
    try:
        template = Chem.RemoveHs(template)
        pdb_noh = Chem.RemoveHs(Chem.Mol(pdb_mol))
    except Exception:
        return None
    if template.GetNumHeavyAtoms() != pdb_noh.GetNumHeavyAtoms():
        return None
    try:
        assigned = AllChem.AssignBondOrdersFromTemplate(template, pdb_noh)
        Chem.SanitizeMol(assigned)
        return Chem.MolToSmiles(assigned, isomericSmiles=True)
    except Exception:
        return None


def _library_smiles_candidates(library_ligands: dict | None) -> list[str]:
    if not library_ligands:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for info in library_ligands.values():
        smiles = get_smiles(info)
        if not smiles or smiles in seen:
            continue
        seen.add(smiles)
        out.append(smiles)
    return out


def resolve_native_ligand_chemistry(
    pdb_path: str | Path,
    resname: str,
    chain: str,
    resnum: int,
    *,
    library_ligands: dict | None = None,
    allow_network: bool = True,
) -> tuple[str | None, str]:
    """Resolve native-ligand SMILES: CCD → matching library SMILES → PDB guess.

    If CCD chemistry exists but cannot be assigned onto the crystal residue,
    PDB bond-guessing is skipped (it saturates aromatics). Returns
    ``(smiles, source)`` where source is ``ccd``, ``library``, ``pdb_guess``,
    ``ccd_mismatch``, or ``none``.
    """
    pdb_mol = _pdb_residue_mol(pdb_path, resname, chain, resnum)
    if pdb_mol is None:
        return None, "none"

    from docking_pro.chemistry.ccd_cache import ccd_smiles_for_resname

    ccd_smiles = ccd_smiles_for_resname(resname, allow_network=allow_network)
    if ccd_smiles:
        assigned = _assign_smiles_onto_coords(ccd_smiles, pdb_mol)
        if assigned:
            return assigned, "ccd"
        return None, "ccd_mismatch"

    for lib_smiles in _library_smiles_candidates(library_ligands):
        assigned = _assign_smiles_onto_coords(lib_smiles, pdb_mol)
        if assigned:
            return assigned, "library"

    try:
        mol = Chem.Mol(pdb_mol)
        Chem.SanitizeMol(mol)
        smiles = Chem.MolToSmiles(mol)
        if smiles and Chem.MolFromSmiles(smiles) is not None:
            return smiles, "pdb_guess"
    except Exception:
        pass
    return None, "none"


def extract_native_ligand_smiles(
    pdb_path: str | Path,
    resname: str,
    chain: str,
    resnum: int,
    *,
    library_ligands: dict | None = None,
    allow_network: bool = True,
) -> str | None:
    """Extract one native-ligand HETATM residue from a PDB as a SMILES string.

    Prefers PDB Chemical Component Dictionary chemistry, then a station-library
    SMILES with a matching heavy-atom count, and only then RDKit distance-based
    bond perception (which often saturates aromatic rings).
    """
    smiles, _source = resolve_native_ligand_chemistry(
        pdb_path,
        resname,
        chain,
        resnum,
        library_ligands=library_ligands,
        allow_network=allow_network,
    )
    return smiles


def _allow_flex_fallback_for_redock(
    dock_cfg: dict[str, Any] | None,
    workflow: dict[str, Any] | None = None,
) -> bool:
    """Redock is a pose check — default flexible→rigid fallback to True."""
    cfg = dock_cfg or {}
    workflow_cfg = workflow if isinstance(workflow, dict) else {}
    nested = cfg.get("workflow")
    if not workflow_cfg and isinstance(nested, dict):
        workflow_cfg = nested
    if not workflow_cfg:
        try:
            loaded = load_config()
            if isinstance(loaded.get("workflow"), dict):
                workflow_cfg = loaded["workflow"]
        except Exception:
            workflow_cfg = {}
    if "allow_flexible_rigid_fallback" in workflow_cfg:
        return bool(workflow_cfg.get("allow_flexible_rigid_fallback"))
    if "allow_flexible_rigid_fallback" in cfg:
        return bool(cfg.get("allow_flexible_rigid_fallback"))
    return True


def _workflow_defaults() -> dict[str, Any]:
    """Workflow block to resolve the receptor-prep policy against.

    Redocking is often invoked from the API with an empty body, so fall back
    to the saved project config and then to the shipped defaults rather than
    silently preparing the receptor under a different policy than a real run.
    """
    try:
        workflow = load_config().get("workflow")
    except Exception:
        workflow = None
    if workflow:
        return dict(workflow)
    from docking_pro.pipeline.run_defaults import DEFAULT_WORKFLOW

    return dict(DEFAULT_WORKFLOW)


def validate_target_redocking(
    target_name: str,
    receptor_info: dict,
    dock_cfg: dict[str, Any] | None = None,
    download_if_missing: bool = True,
    *,
    workflow: dict[str, Any] | None = None,
    library_ligands: dict | None = None,
) -> RedockingResult:
    """Run :func:`_validate_target_redocking` in its own cancel scope.

    Redocking runs on an API request thread or the Streamlit script thread,
    possibly while a docking job or batch queue runs in the same process. Its
    own scope keeps it from clearing that run's cancel flag or detaching that
    run's worker subprocess, and keeps a job cancel from killing the redock
    worker instead (review 04#8, 06#11).
    """
    import uuid

    from docking_pro.pipeline.cancel import job_cancel_scope

    with job_cancel_scope(f"redock:{uuid.uuid4().hex}"):
        return _validate_target_redocking(
            target_name,
            receptor_info,
            dock_cfg,
            download_if_missing,
            workflow=workflow,
            library_ligands=library_ligands,
        )


def _validate_target_redocking(
    target_name: str,
    receptor_info: dict,
    dock_cfg: dict[str, Any] | None = None,
    download_if_missing: bool = True,
    *,
    workflow: dict[str, Any] | None = None,
    library_ligands: dict | None = None,
) -> RedockingResult:
    """Redock a target's native co-crystal ligand into its own pocket (self-docking).

    This is the standard PDBbind/CASF-style sanity check for structure-based
    virtual screening: extract the crystal ligand, generate a fresh 3D
    conformer (not the crystal coordinates), dock it back into the receptor
    using the *exact same* receptor-prep and grid-box derivation the real
    pipeline uses, and measure RMSD to the original crystal pose. A low RMSD
    means the grid box / pocket / receptor prep for this target recovers the
    known answer; see ``REDOCKING_RMSD_PASS_ANGSTROM`` for the pass/fail bands.

    Deliberately reuses :func:`docking_pro.pipeline.orchestrator._prepare_receptor_conformer`
    and :func:`docking_pro.pipeline.grid_box.resolve_docking_box` (the same
    functions a real run calls) rather than a simplified/parallel docking
    path, so this validates the actual target-specific setup.

    Never raises — every failure mode (missing structure, no native ligand,
    ligand-prep failure, docking failure) is reported as a
    ``RedockingResult(status="error"|"no_native_ligand", detail=...)`` so UI
    callers can render a clear message instead of a stack trace.
    """
    from docking_pro.pipeline import orchestrator as _orchestrator
    from docking_pro.pipeline.docking_engine import virtual_screening
    from docking_pro.pipeline.ligand_prep import generate_3d_conformers, sdf_to_pdbqt_meeko
    from docking_pro.pipeline.run_defaults import DEFAULT_DOCKING_PARAMS
    from docking_pro.workflow.cache_fingerprint import docking_param_fingerprint, file_content_fingerprint

    # Runs in a fresh cancel scope (see validate_target_redocking), so no
    # leftover cancel from a prior Cancel / shutdown can abort it and there is
    # nothing to clear here.

    now = datetime.now(timezone.utc).isoformat()

    # Filled in the moment receptor prep returns, and read by ``_error`` rather
    # than passed at each call site: there are three error returns after prep and
    # wiring them one by one is how one gets missed, which would report a blank
    # prep tool for exactly the failures where knowing it matters most.
    prep_tool_used: dict[str, str] = {"tool": "", "protonation": ""}

    def _error(detail: str, **extra: Any) -> RedockingResult:
        extra.setdefault("receptor_prep_tool", prep_tool_used["tool"])
        extra.setdefault("protonation_engine", prep_tool_used["protonation"])
        return RedockingResult(target_name=target_name, status="error", detail=detail, checked_at=now, **extra)

    docking_mode = str(receptor_info.get("docking_mode", "standard")).lower().strip()
    if docking_mode == "covalent":
        return _error("Redocking validation is not supported for covalent-docking targets in v1.")

    cfg = {**DEFAULT_DOCKING_PARAMS, **(dock_cfg or {})}
    chain_mode, chains = normalize_chain_selection(receptor_info)
    pdb_id = str(receptor_info.get("pdb_id", "")).strip().upper()

    raw_pdb = resolve_custom_receptor_pdb(target_name, receptor_info)
    if raw_pdb is None:
        raw_pdb = rel("proteins", "raw", f"{pdb_id}.pdb")
        if not raw_pdb.is_file():
            if not (download_if_missing and pdb_id):
                return _error(f"PDB structure not available: {raw_pdb}")
            try:
                download_pdb(pdb_id, rel("proteins", "raw"))
            except Exception as exc:
                return _error(f"Could not download {pdb_id} from RCSB: {exc}")

    if not raw_pdb.is_file():
        return _error(f"PDB structure not available: {raw_pdb}")

    native = find_native_ligand_for_redocking(raw_pdb, receptor_info)
    if native is None:
        return RedockingResult(
            target_name=target_name,
            status="no_native_ligand",
            detail=(
                "No co-crystal ligand found in this structure (or the configured "
                "co-crystal ligand code is a water/buffer component) — redocking "
                "validation is unavailable for this target. This is expected for "
                "apo structures or PDB entries with only crystallization additives."
            ),
            checked_at=now,
        )

    if library_ligands is None:
        try:
            library_ligands = load_config().get("ligands") or {}
        except Exception:
            library_ligands = {}

    native_smiles, chemistry_source = resolve_native_ligand_chemistry(
        raw_pdb,
        native["resname"],
        native["chain"],
        native["resnum"],
        library_ligands=library_ligands,
    )
    if chemistry_source == "ccd_mismatch":
        return _error(
            f"CCD chemistry for {native['resname']} does not match the crystal residue "
            "(atom count / bond assignment failed). Refusing PDB bond-guessing because "
            "it saturates aromatic rings.",
            native_ligand_resname=native["resname"],
            native_ligand_chain=native["chain"],
            ligand_chemistry_source=chemistry_source,
        )
    if not native_smiles or Chem.MolFromSmiles(native_smiles) is None:
        return _error(
            f"Could not perceive a valid molecule from native ligand {native['resname']} "
            "for redocking (CCD, library, and PDB bond perception all failed).",
            native_ligand_resname=native["resname"],
            native_ligand_chain=native["chain"],
            ligand_chemistry_source=chemistry_source,
        )

    validation_dir = rel("validation", "redocking", target_name)
    ligand_pdbqt_dir = validation_dir / "ligand_pdbqt"
    ligand_pdbqt_dir.mkdir(parents=True, exist_ok=True)
    ligand_name = f"__redock_native_{native['resname']}"

    try:
        mol = Chem.MolFromSmiles(native_smiles)
        sdf_path = generate_3d_conformers(
            mol,
            ligand_name,
            output_dir=validation_dir,
            num_confs=int(cfg.get("num_conformers", 20)),
            random_seed=int(cfg.get("random_seed", 42)),
        )
        sdf_to_pdbqt_meeko(sdf_path, output_dir=ligand_pdbqt_dir)
    except Exception as exc:
        return _error(
            f"Ligand preparation failed for native ligand {native['resname']}: {exc}",
            native_ligand_resname=native["resname"],
            native_ligand_chain=native["chain"],
            ligand_chemistry_source=chemistry_source,
        )

    try:
        box_params = dict(
            resolve_docking_box(
                str(raw_pdb),
                receptor_info,
                padding=receptor_info.get("padding", DEFAULT_GRID_PADDING),
            )
        )
    except Exception as exc:
        return _error(
            f"Could not derive the docking grid box: {exc}",
            native_ligand_resname=native["resname"],
            native_ligand_chain=native["chain"],
        )
    box_params["exhaustiveness"] = int(cfg.get("exhaustiveness", 16))
    box_params["num_modes"] = int(cfg.get("num_modes", 9))

    cache_identity = docking_param_fingerprint(
        num_conformers=int(cfg.get("num_conformers", 20)),
        seed=int(cfg.get("random_seed", 42)),
        box_params=box_params,
        exhaustiveness=box_params["exhaustiveness"],
        engine=str(cfg.get("scoring_engine", "vina")),
        tier="redocking_validation",
        extra={"target_name": target_name, "source_fp": file_content_fingerprint(raw_pdb)},
    )
    strip_disulfides, relax_sterics = receptor_prep_flags(target_name, receptor_info)

    try:
        receptor_pdbqt, protonated_pdb, _raw, prep_result = _orchestrator._prepare_receptor_conformer(
            raw_pdb,
            target_name,
            chain_mode,
            chains,
            strip_disulfides=strip_disulfides,
            relax_sterics=relax_sterics,
            cache_identity=cache_identity,
            retain_heterogens=bool(receptor_info.get("retain_heterogens")),
            # Redocking must use the same preparation policy as a real run,
            # or a "pass" would validate a receptor the pipeline never builds.
            prep_policy=ReceptorPrepPolicy.from_config(
                receptor_info, workflow or _workflow_defaults()
            ),
        )
    except Exception as exc:
        return _error(
            f"Receptor preparation failed: {exc}",
            native_ligand_resname=native["resname"],
            native_ligand_chain=native["chain"],
        )
    # On a cache hit this is the tool that built the cached PDBQT, not the tool
    # that would run today -- which is the right answer, because the cached file
    # is what this run docks. ``_prepare_receptor_conformer`` re-prepares when a
    # better tool has since appeared, so a stale weaker artefact is not reported
    # as a fresh one.
    prep_tool_used["tool"] = str(prep_result.tool or "")
    # The engine that actually protonated this receptor, from the prep record --
    # ``ReceptorPrepRecord.protonation_engine``, set to "pdbfixer" and overwritten
    # with "openbabel" when the import fails. Empty when ``preparation`` is, which
    # happens for prep with no explicit policy and for a cache sidecar that could
    # not be read; empty therefore means "not recorded", never "OpenBabel".
    prep_tool_used["protonation"] = str(prep_result.preparation.get("protonation_engine") or "")

    docked_dir = validation_dir / "docked_poses"
    # Match production docking: allow rigid fallback when flexible prep fails
    # (invalid flex residues / large receptors). Redocking is a pose check, not
    # a flexible-side-chain stress test. Default True when station workflow is
    # omitted (API POST body is often empty).
    allow_flex_fallback = _allow_flex_fallback_for_redock(cfg, workflow)
    try:
        virtual_screening(
            ligand_pdbqt_dir=ligand_pdbqt_dir,
            receptor_pdbqt=receptor_pdbqt,
            target_name=target_name,
            box_params=box_params,
            output_dir=docked_dir,
            exhaustiveness=box_params["exhaustiveness"],
            receptor_pdb=str(protonated_pdb if Path(protonated_pdb).exists() else raw_pdb),
            flex_res_list=receptor_info.get("flexible_residues") or [],
            needed_ligands=[ligand_name],
            num_modes=box_params["num_modes"],
            min_rmsd=float(cfg.get("min_rmsd", 1.0)),
            energy_range=float(cfg.get("energy_range", 3.0)),
            seed=int(cfg.get("random_seed", 42)),
            merge_mode="replace",
            scoring_engine=str(cfg.get("scoring_engine", "vina")),
            cnn_scoring=str(cfg.get("cnn_scoring", "rescore")),
            cnn_model=cfg.get("cnn_model"),
            param_fingerprint=cache_identity,
            allow_flexible_rigid_fallback=allow_flex_fallback,
        )
    except Exception as exc:
        return _error(
            f"Docking run failed: {exc}",
            native_ligand_resname=native["resname"],
            native_ligand_chain=native["chain"],
        )

    docked_pose = docked_dir / f"{ligand_name}_{target_name}_docked.pdbqt"
    if not docked_pose.is_file():
        detail = (
            "Docking completed but produced no pose for the native ligand "
            "(possible timeout, Vina failure, or an infeasible grid box)."
        )
        screening_csv = docked_dir / f"{target_name}_screening_results.csv"
        if screening_csv.is_file():
            try:
                import csv as _csv

                with screening_csv.open(newline="", encoding="utf-8") as fh:
                    for row in _csv.DictReader(fh):
                        err = (row.get("error") or row.get("Error") or "").strip()
                        if err:
                            detail = f"Native-ligand docking failed: {err}"
                            break
                        ok = str(row.get("success", "")).strip().lower()
                        if ok in {"false", "0", "no"}:
                            detail = (
                                "Native-ligand docking reported success=false "
                                "(check flexible residues / grid box / Vina log)."
                            )
                            break
            except OSError:
                pass
        return _error(
            detail,
            native_ligand_resname=native["resname"],
            native_ligand_chain=native["chain"],
        )

    rmsd = calculate_docking_rmsd(
        docked_pose,
        raw_pdb,
        native["resname"],
        ref_smiles=native_smiles,
        native_chain=native.get("chain"),
        native_resnum=native.get("resnum"),
    )
    if rmsd is None:
        # Which situation, not just that it happened: a crystal ligand whose
        # chemistry would not resolve and a pose that cannot be read back are
        # different reports, and this detail string is what the Setup screen
        # shows. Four of the five complexes with no RMSD on the 2026-12-30
        # held-out set recorded exactly the old sentence, which says neither.
        from docking_pro.pipeline.rmsd_verdict import (
            RMSD_NOT_COMPUTED_PREFIX,
            pose_glue_atom_types,
            pose_read_back,
            rmsd_unavailable_reason,
        )

        # Reached only past the two chemistry gates above, so ``native_smiles``
        # is a real template here and the crystal ligand was both named and
        # found; the only open question is which side the comparison could not
        # read, and nothing recorded that.
        pose_parsed, pose_note = pose_read_back(docked_pose, native_smiles or None)
        return _error(
            f"{RMSD_NOT_COMPUTED_PREFIX} for the redocked pose: "
            + rmsd_unavailable_reason(
                pose_parsed=pose_parsed,
                resname=native["resname"],
                pose_check_possible=bool(native_smiles),
                pose_glue_atoms=pose_glue_atom_types(docked_pose),
                recorded_note=pose_note,
                template="resolved" if native_smiles else "unresolved",
            ),
            native_ligand_resname=native["resname"],
            native_ligand_chain=native["chain"],
        )

    status = classify_redocking_rmsd(rmsd)
    detail = (
        f"{rmsd:.2f} \u00c5 vs. crystal {native['resname']} "
        f"(pass < {REDOCKING_RMSD_PASS_ANGSTROM:.1f} \u00c5, "
        f"marginal \u2264 {REDOCKING_RMSD_MARGINAL_ANGSTROM:.1f} \u00c5)"
    )
    return RedockingResult(
        target_name=target_name,
        status=status,
        rmsd_angstrom=round(rmsd, 3),
        native_ligand_resname=native["resname"],
        native_ligand_chain=native["chain"],
        engine=str(cfg.get("scoring_engine", "vina")),
        detail=detail,
        checked_at=now,
        ligand_chemistry_source=chemistry_source,
        receptor_prep_tool=prep_tool_used["tool"],
        protonation_engine=prep_tool_used["protonation"],
    )


def validate_receptor(
    target_name: str,
    receptor_info: dict,
    ref_ligand_name: str | None = None,
    ref_ligand_smiles: str | None = None,
    docked_pose_path: str | Path | None = None,
    key_contacts: list[dict] | None = None,
    download_if_missing: bool = True,
    rmsd_threshold: float = 2.0,
    contact_cutoff: float = 4.0,
    ligands: dict | None = None,
) -> ValidationReport:
    """Run a structured validation checklist for one receptor target."""
    report = ValidationReport(target_name=target_name)
    chain_mode, chains = normalize_chain_selection(receptor_info)
    chain = chains[0] if chains else str(receptor_info.get("chain", "A")).strip() or "A"
    pdb_id = str(receptor_info.get("pdb_id", "")).strip().upper()
    native_res = str(receptor_info.get("native_ligand_resname", "")).strip()
    padding = float(receptor_info.get("padding", DEFAULT_GRID_PADDING))
    flex_list = receptor_info.get("flexible_residues") or []
    paths = _receptor_paths(target_name, receptor_info)
    raw_pdb = paths["raw_pdb"]
    if ligands is None:
        try:
            ligands = load_config().get("ligands") or {}
        except Exception:
            ligands = {}
    _append_library_smiles_checks(report, ligands or {})
    custom_pdb = resolve_custom_receptor_pdb(target_name, receptor_info)
    if custom_pdb:
        raw_pdb = custom_pdb
        report.warnings.append(f"Using custom uploaded PDB: {custom_pdb.name}")

    if not raw_pdb.is_file() and download_if_missing and pdb_id:
        try:
            download_pdb(pdb_id, rel("proteins", "raw"))
            report.warnings.append(f"Downloaded {pdb_id} from RCSB.")
        except Exception as exc:
            report.checks.append(
                CheckResult(
                    "pdb_file",
                    "PDB structure available",
                    False,
                    f"Download failed for {pdb_id}: {exc}",
                )
            )
            return report

    pdb_ok = raw_pdb.is_file()
    report.checks.append(
        CheckResult(
            "pdb_file",
            "PDB structure available",
            pdb_ok,
            str(raw_pdb) if pdb_ok else f"Missing: {raw_pdb}",
        )
    )
    if not pdb_ok:
        return report

    # Prefer explicit ``native_ligand_chain``; otherwise search all chains for the
    # resname. Do not scope to the protein ``chain`` field alone — co-crystal
    # ligands often sit on a different chain (e.g. 1HSG MK1 on B while protein
    # chain is A). Matches ``find_native_ligand_for_redocking`` search scope.
    ligand_chain_cfg = str(receptor_info.get("native_ligand_chain") or "").strip()
    ligand_search_chain = ligand_chain_cfg or None
    native = _native_ligand_info(raw_pdb, native_res, chain_id=ligand_search_chain)
    if native["found"]:
        inst = native["instances"][0]
        detail = (
            f"{native_res} on chain {inst['chain']} res {inst['resnum']} "
            f"({inst['n_heavy']} heavy atoms)"
        )
        report.checks.append(
            CheckResult("native_ligand", "Native ligand found in PDB", True, detail, inst)
        )
    else:
        scope = f"chain {ligand_chain_cfg}" if ligand_chain_cfg else "any chain"
        report.checks.append(
            CheckResult(
                "native_ligand",
                "Native ligand found in PDB",
                False,
                f"Resname '{native_res}' not found on {scope} in {raw_pdb}",
            )
        )
        if not (receptor_info.get("force_center") and receptor_info.get("force_size")) and not receptor_info.get(
            "selected_pocket"
        ):
            report.checks.append(
                CheckResult(
                    "grid_box",
                    "Grid box coordinates",
                    False,
                    "No native ligand — detect a binding pocket or set manual grid coordinates.",
                )
            )
            return report

    try:
        box = resolve_docking_box(str(raw_pdb), receptor_info, padding=padding)
        if receptor_info.get("force_center") and receptor_info.get("force_size"):
            box_note = "manual force_center/force_size"
        elif native["found"]:
            box_note = f"auto from {native_res} + {padding} Å padding"
        else:
            box_note = f"fpocket pocket {receptor_info.get('selected_pocket', '?')}"
        center, size = box["center"], box["size"]
        report.checks.append(
            CheckResult(
                "grid_box",
                "Grid box coordinates",
                True,
                f"{box_note} | center=[{center[0]:.1f}, {center[1]:.1f}, {center[2]:.1f}] "
                f"size=[{size[0]:.1f}, {size[1]:.1f}, {size[2]:.1f}]",
                box,
            )
        )
    except Exception as exc:
        report.checks.append(CheckResult("grid_box", "Grid box coordinates", False, str(exc)))
        return report

    ligand_instance_chain = None
    ligand_instance_resnum = None
    if native["found"]:
        inst = native["instances"][0]
        ligand_instance_chain = inst.get("chain")
        ligand_instance_resnum = inst.get("resnum")
        pocket = _residues_near_ligand(
            raw_pdb,
            native_res,
            cutoff=5.0,
            ligand_chain_id=ligand_instance_chain,
            protein_chain_id=chain,
        )
        pocket_str = ", ".join(f"{r['resname']}{r['resnum']}({r['distance_A']}Å)" for r in pocket[:8])
        report.checks.append(
            CheckResult(
                "optional_pocket",
                "Pocket residues near native ligand (≤5 Å)",
                True,
                pocket_str or "none detected",
                pocket,
            )
        )
    elif receptor_info.get("detected_pockets"):
        selected = receptor_info.get("selected_pocket")
        match = next(
            (p for p in receptor_info["detected_pockets"] if p.get("pocket_id") == selected),
            None,
        )
        if match is None:
            report.checks.append(
                CheckResult(
                    "optional_pocket",
                    "Pocket residues from fpocket detection",
                    False,
                    "No selected pocket — apply a detected site instead of using the highest-scoring cavity.",
                )
            )
        else:
            residues = match.get("residues", [])[:8]
            report.checks.append(
                CheckResult(
                    "optional_pocket",
                    "Pocket residues from fpocket detection",
                    True,
                    ", ".join(residues) if residues else "none listed",
                    match,
                )
            )

    if flex_list:
        missing: list[str] = []
        found: list[str] = []
        for token in flex_list:
            parsed = _parse_flex_residue(str(token))
            if not parsed:
                missing.append(f"{token} (bad format — use A:217)")
                continue
            ch, rn = parsed
            if _residue_exists(raw_pdb, ch, rn):
                found.append(f"{ch}:{rn}")
            else:
                missing.append(f"{ch}:{rn}")
        ok = len(missing) == 0
        detail = f"{len(found)}/{len(flex_list)} valid"
        if missing:
            detail += f" | missing: {', '.join(missing)}"
        report.checks.append(
            CheckResult("flex_residues", "Flexible residues exist in structure", ok, detail)
        )
    else:
        report.checks.append(
            CheckResult("optional_flex", "Flexible residues", True, "None configured (rigid docking)")
        )

    for key, label in [
        ("protonated_pdb", "Protonated receptor PDB"),
        ("receptor_pdbqt", "Receptor PDBQT"),
    ]:
        path = paths[key]
        present = path.is_file()
        report.checks.append(
            CheckResult(
                f"optional_cache_{key}",
                label,
                True,
                str(path) if present else "Not yet built — will be created on first docking run",
            )
        )

    if flex_list:
        flex_ok = paths["flex_side"].is_file() and paths["flex_rigid"].is_file()
        report.checks.append(
            CheckResult(
                "optional_cache_flex",
                "Flexible receptor cache (rigid + flex PDBQT)",
                True,
                "Present" if flex_ok else "Not yet built — requires prody + Meeko on first flex run",
            )
        )

    redock = load_redocking_result(target_name)
    if redock is not None:
        source = redock.ligand_chemistry_source or "unknown"
        rmsd_txt = (
            f"{redock.rmsd_angstrom:.2f} Å" if redock.rmsd_angstrom is not None else "n/a"
        )
        report.checks.append(
            CheckResult(
                "optional_redock",
                "Setup native-ligand redock",
                # `fail` means the setup did NOT recover the crystal pose, so it
                # must not render as [PASS] next to an RMSD that says otherwise.
                # The check stays optional_, so this does not fail overall_pass;
                # it only stops the report claiming a pass (09#6).
                redock.status in {"pass", "marginal", "no_native_ligand"},
                f"status={redock.status} RMSD={rmsd_txt} chemistry={source}",
                redock.to_dict(),
            )
        )
        if redock.status == "pass":
            report.warnings.append(
                f"Setup redock passed ({rmsd_txt} vs crystal {redock.native_ligand_resname}, "
                f"ligand chemistry from {source})."
            )
        elif redock.status in {"fail", "error"}:
            report.warnings.append(
                f"Setup redock {redock.status}: {redock.detail or rmsd_txt}"
            )

    pose_path = Path(docked_pose_path) if docked_pose_path else None
    if pose_path is None and ref_ligand_name:
        pose_path = find_docked_pose(target_name, ref_ligand_name)

    if pose_path and pose_path.is_file():
        rmsd = calculate_docking_rmsd(
            pose_path,
            raw_pdb,
            native_res,
            ref_smiles=ref_ligand_smiles,
            native_chain=ligand_instance_chain,
            native_resnum=ligand_instance_resnum,
        )
        # Only a pose of the co-crystal ligand can be compared with the crystal
        # ligand. For any other library compound the comparison is meaningless
        # and always fails, so it must not fail overall_pass (09#3).
        is_native_reference = bool(
            ref_ligand_name
            and is_reference_ligand_entry(
                ref_ligand_name, (ligands or {}).get(ref_ligand_name)
            )
        )
        rmsd_check_id = "rmsd" if is_native_reference else "optional_rmsd"
        used_label = ref_ligand_name or pose_path.stem
        not_reference_note = (
            ""
            if is_native_reference
            else f" — {used_label} is not marked as the co-crystal reference "
            f"(*_ref or is_reference), so this is informational only"
        )
        if rmsd is not None:
            ok = rmsd < rmsd_threshold
            report.checks.append(
                CheckResult(
                    rmsd_check_id,
                    f"Re-dock RMSD vs crystal {native_res}",
                    ok if is_native_reference else True,
                    f"{rmsd:.2f} Å (threshold < {rmsd_threshold:.1f} Å) using "
                    f"{used_label}{not_reference_note}",
                    round(rmsd, 3),
                )
            )
            if not is_native_reference:
                report.warnings.append(
                    f"RMSD vs crystal {native_res} was computed against {used_label}, which is "
                    "not the co-crystal ligand. Add the native ligand to the library as "
                    f"'{target_name}_ref' (or set is_reference) for a real re-dock check."
                )
        else:
            # A path is not a reason. The checklist is the screen somebody
            # doing a sanity check reads, so it says which of the situations
            # happened, in the same words the run warning and the summary
            # report use (see ``pipeline.rmsd_verdict``). The pose is asked
            # about through ``pose_read_back``, which puts the question to the
            # same reader the pose-validity record quotes.
            #
            # ``ref_ligand_smiles`` belongs to the DOCKED compound, not to the
            # crystal ligand -- ``suggest_ref_ligand``'s second branch returns
            # any ligand that merely has a pose, SMILES unchecked. So its
            # absence is reported as the pose being uncheckable, never as the
            # crystal ligand's chemistry failing, and nothing is claimed here
            # about the template lookup, which this path does not perform.
            from docking_pro.pipeline.rmsd_verdict import (
                RMSD_NOT_COMPUTED_PREFIX,
                pose_glue_atom_types,
                pose_read_back,
                rmsd_unavailable_reason,
            )

            pose_parsed, pose_note = pose_read_back(pose_path, ref_ligand_smiles or None)
            no_rmsd_reason = rmsd_unavailable_reason(
                pose_parsed=pose_parsed,
                resname=native_res,
                pose_check_possible=bool(ref_ligand_smiles),
                pose_glue_atoms=pose_glue_atom_types(pose_path),
                recorded_note=pose_note,
                template="unknown",
            )
            report.checks.append(
                CheckResult(
                    rmsd_check_id,
                    f"Re-dock RMSD vs crystal {native_res}",
                    False if is_native_reference else True,
                    f"{RMSD_NOT_COMPUTED_PREFIX}: {no_rmsd_reason}{not_reference_note}",
                )
            )
            if not is_native_reference:
                report.warnings.append(
                    f"No RMSD vs crystal {native_res}: no co-crystal reference ligand is "
                    f"configured for {target_name} (add it as '{target_name}_ref' or set "
                    "is_reference)."
                )

        validation_dir = rel("validation")
        validation_dir.mkdir(parents=True, exist_ok=True)
        receptor_for_contacts = (
            paths["protonated_pdb"] if paths["protonated_pdb"].is_file() else raw_pdb
        )

        # A private temp directory rather than a fixed name under the shared
        # station ``validation`` directory: two overlapping validations of one
        # target resolved the same path, so each overwrote the pose the other
        # was measuring contacts against (review 09#5).
        with tempfile.TemporaryDirectory(prefix="pose_contacts_") as pose_tmp_dir:
            temp_lig = Path(pose_tmp_dir) / f"{target_name}_{ref_ligand_name or 'pose'}.pdb"
            if _pdbqt_to_temp_pdb(pose_path, temp_lig):
                pocket_res = _residues_near_ligand(
                    raw_pdb,
                    native_res,
                    cutoff=5.0,
                    ligand_chain_id=ligand_instance_chain,
                    protein_chain_id=chain,
                )
                recovered = []
                for residue in pocket_res[:12]:
                    dist = _min_ligand_residue_distance(
                        temp_lig, receptor_for_contacts, chain, residue["resnum"]
                    )
                    if dist is not None and dist <= contact_cutoff:
                        recovered.append(f"{residue['resname']}{residue['resnum']}({dist:.2f}Å)")

                report.checks.append(
                    CheckResult(
                        "pocket_contacts",
                        f"Docked pose contacts pocket (≤{contact_cutoff:.0f} Å to native-neighbor residues)",
                        bool(recovered),
                        "Contacts: " + ", ".join(recovered)
                        if recovered
                        else "No pocket residue within cutoff — pose may be misaligned or pocket definition too strict",
                        recovered,
                    )
                )

                contacts_to_check = key_contacts if key_contacts is not None else key_contacts_from_config(
                    receptor_info
                )
                for contact in contacts_to_check:
                    ch = contact.get("chain", chain)
                    rn = int(contact["resnum"])
                    label = contact.get("label", f"{contact.get('resname', '')}{rn}")
                    dist = _min_ligand_residue_distance(temp_lig, receptor_for_contacts, ch, rn)
                    if dist is None:
                        report.checks.append(
                            CheckResult(
                                f"optional_contact_{ch}_{rn}",
                                f"Key residue: {label}",
                                False,
                                f"Residue {ch}:{rn} not found",
                            )
                        )
                    else:
                        ok = dist <= contact_cutoff
                        report.checks.append(
                            CheckResult(
                                f"optional_contact_{ch}_{rn}",
                                f"Key residue: {label}",
                                ok,
                                f"min heavy-atom distance = {dist:.2f} Å (≤ {contact_cutoff:.1f} Å = contact)",
                                round(dist, 2),
                            )
                        )

        if receptor_for_contacts.is_file():
            plip_out = validation_dir / f"{target_name}_{ref_ligand_name or 'pose'}_plip.csv"
            plip = run_plip_analysis(str(receptor_for_contacts), str(pose_path), plip_out)
            if plip is not None:
                profiled, reason = plip_outcome(plip)
                if profiled:
                    hb = plip.get("H_Bond_Residues", "")
                    hp = plip.get("Hydrophobic_Residues", "")
                    report.checks.append(
                        CheckResult(
                            "optional_plip",
                            "PLIP interaction profile",
                            True,
                            f"H-bonds: {hb or 'none'} | Hydrophobic: {hp or 'none'}",
                            plip,
                        )
                    )
                else:
                    # run_plip_analysis returns a failure dict (not None, not an
                    # exception) when profiling errors. "none" would read as "no
                    # contacts" for a profile that never ran. Still optional_, so
                    # overall_pass is unchanged.
                    report.checks.append(
                        CheckResult(
                            "optional_plip",
                            "PLIP interaction profile",
                            False,
                            f"PLIP profile did not run: {reason}",
                        )
                    )
    elif ref_ligand_name:
        report.checks.append(
            CheckResult(
                "optional_rmsd",
                "Reference pose validation",
                False,
                f"No docked pose found for '{ref_ligand_name}' against {target_name}. "
                f"Dock the reference ligand first, then re-validate.",
            )
        )

    return report


def load_target_from_config(target_name: str, config_path: str | Path | None = None) -> dict | None:
    cfg = load_config(config_path)
    rec = (cfg.get("receptors") or {}).get(target_name)
    if not rec:
        return None
    out = dict(rec)
    out.pop("active", None)
    return out


def _ligand_entry_active(info: Any) -> bool:
    if isinstance(info, dict):
        return info.get("active") is not False
    return True


def _unspecified_chiral_count(smiles: str) -> int:
    mol = Chem.MolFromSmiles(str(smiles).strip())
    if mol is None:
        return 0
    Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
    return sum(
        1
        for _idx, lab in Chem.FindMolChiralCenters(
            mol, includeUnassigned=True, useLegacyImplementation=False
        )
        if lab == "?"
    )


def _append_library_smiles_checks(report: ValidationReport, ligands: dict) -> None:
    if not ligands:
        report.checks.append(
            CheckResult(
                "optional_library_smiles",
                "Library SMILES",
                True,
                "No ligands in the station library yet",
            )
        )
        return

    invalid: list[str] = []
    chiral_notes: list[str] = []
    valid_count = 0
    for name, info in ligands.items():
        smiles = get_smiles(info)
        if not smiles or Chem.MolFromSmiles(str(smiles).strip()) is None:
            invalid.append(str(name))
            continue
        valid_count += 1
        n_undef = _unspecified_chiral_count(smiles)
        if n_undef:
            chiral_notes.append(f"{name}: {n_undef} unspecified chiral center(s)")

    report.checks.append(
        CheckResult(
            "library_smiles",
            "Library SMILES parse",
            not invalid,
            (
                f"{valid_count}/{len(ligands)} valid"
                if not invalid
                else f"Invalid SMILES: {', '.join(invalid[:12])}"
                + (f" (+{len(invalid) - 12} more)" if len(invalid) > 12 else "")
            ),
        )
    )
    if chiral_notes:
        detail = "; ".join(chiral_notes[:8])
        if len(chiral_notes) > 8:
            detail += f" (+{len(chiral_notes) - 8} more)"
        report.checks.append(
            CheckResult(
                "optional_chiral",
                "Unspecified chiral centers",
                True,
                detail,
            )
        )
        report.warnings.extend(chiral_notes[:20])


def is_reference_ligand_entry(name: str, info: Any) -> bool:
    """True when this library entry is marked as the co-crystal reference.

    Either by the ``*_ref`` naming convention or by an explicit
    ``is_reference`` flag, which is what the orchestrator's RMSD loop keys on.
    """
    if str(name).endswith("_ref"):
        return True
    return bool(isinstance(info, dict) and info.get("is_reference"))


def suggest_ref_ligand(
    target_name: str,
    ligands: dict | None = None,
    config_path: str | Path | None = None,
) -> tuple[str | None, str | None]:
    """Pick the reference ligand for RMSD validation against the crystal pose.

    Order: a ``*_ref`` / ``is_reference`` entry, then any ligand that already
    has a docked pose for this target.

    The old first branch returned *the first active ligand with a parseable
    SMILES* — any screening compound in the library — which made the documented
    ``*_ref`` branch unreachable whenever any active ligand parsed. RMSD was
    then computed for compound X's pose against crystal ligand Y: the molecules
    differ, so ``AssignBondOrdersFromTemplate`` and ``GetBestRMS`` both raised,
    ``coordinate_fallback_rmsd`` bailed on the mismatched element sequence, and
    the required ``rmsd`` check reported FAIL for a correctly configured
    receptor (09#3). Callers that cannot identify a true reference now get
    ``(None, None)`` for the name, and :func:`validate_receptor` demotes the
    check to ``optional_rmsd`` when the pose is not the co-crystal ligand.
    """
    if ligands is None:
        ligands = load_config(config_path).get("ligands") or {}
    if not ligands:
        return None, None

    for name, info in ligands.items():
        if not is_reference_ligand_entry(name, info):
            continue
        smiles = get_smiles(info)
        if smiles and Chem.MolFromSmiles(str(smiles).strip()) is not None:
            return str(name), smiles

    # No declared reference: a ligand with a pose still lets the contact checks
    # run, and validate_receptor marks the RMSD it yields as informational.
    for name, info in ligands.items():
        if find_docked_pose(target_name, name):
            return str(name), get_smiles(info)
    return None, None


def format_report_text(report: ValidationReport) -> str:
    lines = [f"VALIDATION REPORT — {report.target_name}", ""]
    for check in report.checks:
        icon = "PASS" if check.passed else "FAIL"
        lines.append(f"[{icon}] {check.label}")
        if check.detail:
            lines.append(f"       {check.detail}")
    lines.append("")
    lines.append(f"Overall: {'PASS' if report.overall_pass else 'NEEDS ATTENTION'}")
    for warning in report.warnings:
        lines.append(f"Note: {warning}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate receptor setup for docking")
    parser.add_argument("--target", required=True, help="Target name from config")
    parser.add_argument("--config", default=None, help="Path to station config.yaml")
    parser.add_argument("--check-pose", default=None, help="Reference ligand name for RMSD/contacts")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    info = load_target_from_config(args.target, args.config)
    if not info:
        raise SystemExit(f"Target '{args.target}' not found in configuration")

    ref_name = args.check_pose
    ref_smi = None
    if ref_name:
        cfg = load_config(args.config)
        ref_smi = get_smiles((cfg.get("ligands") or {}).get(ref_name, ""))
    else:
        ref_name, ref_smi = suggest_ref_ligand(args.target, config_path=args.config)

    report = validate_receptor(
        args.target,
        info,
        ref_ligand_name=ref_name,
        ref_ligand_smiles=ref_smi,
    )
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(format_report_text(report))
    raise SystemExit(0 if report.overall_pass else 1)


if __name__ == "__main__":
    main()
