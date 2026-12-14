"""Covalent ligand preparation via Meeko tethered docking protocol."""

from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path

from Bio.PDB import PDBParser
from rdkit import Chem
from rdkit.Chem import AllChem

from docking_pro.chemistry.warhead_presets import build_conjugate_smiles, resolve_tether_options
from docking_pro.logging_config import get_logger
from docking_pro.paths import rel, validate_path_component
from docking_pro.pipeline.docking_engine import add_run_warning
from docking_pro.pipeline.pipeline_utils import clean_subprocess_env
from docking_pro.workflow.cache_fingerprint import file_content_fingerprint

logger = get_logger(__name__)

_COVALENT_TOKEN = re.compile(r"^([A-Za-z0-9]):(\d+)$")
# Ligands UI labels the empty choice "(none)". Missing and blank stay that choice.
_NONE_WARHEADS = frozenset({"", "none", "(none)"})


def stored_ligand_warhead(ligand_info: dict | None) -> str:
    """Return the warhead saved on the ligand record.

    A missing key, a blank value, or the Ligands choice ``(none)`` stays empty.
    Callers must not substitute acrylamide for that choice.
    """
    if not isinstance(ligand_info, dict) or "warhead" not in ligand_info:
        return ""
    raw = ligand_info.get("warhead")
    if raw is None:
        return ""
    text = str(raw).strip().lower()
    if text in _NONE_WARHEADS:
        return ""
    return text


def parse_covalent_residue_token(token: str) -> tuple[str, int]:
    """Parse chain:resnum token (e.g. A:797)."""
    match = _COVALENT_TOKEN.match(str(token).strip())
    if not match:
        raise ValueError(f"Invalid covalent residue token: {token!r} (use chain:resnum e.g. A:797)")
    return match.group(1), int(match.group(2))


def detect_residue_type(pdb_path: Path, chain_id: str, resnum: int) -> str:
    """Detect three-letter residue name at chain:resnum."""
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure("receptor", str(pdb_path))
    for model in structure:
        if chain_id not in model:
            continue
        for residue in model[chain_id]:
            if residue.id[1] == resnum:
                return str(residue.get_resname()).strip().upper()
    raise ValueError(f"Residue {chain_id}:{resnum} not found in {pdb_path.name}")


def validate_covalent_residue(pdb_path: Path, token: str, *, expected_type: str | None = None) -> str:
    """Validate reactive residue exists; return detected residue type."""
    chain_id, resnum = parse_covalent_residue_token(token)
    residue_type = detect_residue_type(pdb_path, chain_id, resnum)
    if expected_type and residue_type != expected_type.strip().upper():
        raise ValueError(
            f"Covalent residue {token} is {residue_type}, expected {expected_type.strip().upper()}"
        )
    return residue_type


def meeko_rec_residue(chain_id: str, resnum: int, residue_type: str) -> str:
    """Format Meeko --rec_residue argument (chain:RES:resnum, e.g. A:CYS:797)."""
    chain = (chain_id or "A").strip().upper()
    return f"{chain}:{residue_type.strip().upper()}:{resnum}"


def build_conjugate_sdf(
    ligand_smiles: str,
    warhead: str,
    output_sdf: Path,
    *,
    residue_type: str = "CYS",
    random_seed: int = 42,
    ligand_name: str | None = None,
) -> Path:
    """Build 3D conjugate SDF from ligand SMILES and warhead preset."""
    conjugate_smiles = build_conjugate_smiles(ligand_smiles, warhead, residue_type=residue_type)
    mol = Chem.MolFromSmiles(conjugate_smiles)
    if mol is None:
        raise ValueError(f"Invalid conjugate SMILES: {conjugate_smiles}")

    mol = Chem.AddHs(mol)
    params = AllChem.ETKDGv3()
    params.randomSeed = int(random_seed)
    if AllChem.EmbedMolecule(mol, params) != 0:
        raise ValueError(f"3D embedding failed for conjugate of {ligand_smiles!r}")

    try:
        AllChem.MMFFOptimizeMolecule(mol, maxIters=200)
    except Exception:
        logger.warning("MMFF optimization failed for conjugate — using embedded geometry")
        label = ligand_name or ligand_smiles
        add_run_warning(
            f"{label}: MMFF optimization failed for the covalent conjugate geometry — docking "
            "used the raw embedded (un-optimized) 3D structure, which may bias the pose/score."
        )

    output_sdf.parent.mkdir(parents=True, exist_ok=True)
    writer = Chem.SDWriter(str(output_sdf))
    writer.write(mol)
    writer.close()
    return output_sdf


def prepare_covalent_ligand_pdbqt(
    conjugate_sdf: Path,
    receptor_pdb: Path,
    rec_residue: str,
    tether_smarts: str,
    tether_indices: tuple[int, int],
    output_pdbqt: Path,
) -> Path:
    """Run mk_prepare_ligand.py for tethered covalent PDBQT output."""
    output_pdbqt.parent.mkdir(parents=True, exist_ok=True)
    idx_a, idx_b = tether_indices
    cmd = [
        "mk_prepare_ligand.py",
        "-i",
        str(conjugate_sdf),
        "--receptor",
        str(receptor_pdb),
        "--rec_residue",
        rec_residue,
        "--tether_smarts",
        tether_smarts,
        "--tether_smarts_indices",
        str(idx_a),
        str(idx_b),
        # mk_prepare_ligand.py uses -o literally (it appends .pdbqt only when -o
        # is absent), so pass the exact path checked below (07#11).
        "-o",
        str(output_pdbqt),
    ]
    # Remove any earlier conjugate first, so the existence check below proves
    # this call wrote the file rather than finding an older ligand's output.
    output_pdbqt.unlink(missing_ok=True)
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        env=clean_subprocess_env(),
    )
    if (
        result.returncode != 0
        or not output_pdbqt.is_file()
        or output_pdbqt.stat().st_size == 0
    ):
        message = (
            (result.stderr or "").strip()
            or (result.stdout or "").strip()
            or (
                f"mk_prepare_ligand.py exited with code {result.returncode}"
                if result.returncode
                else f"mk_prepare_ligand.py exited 0 but wrote no output at {output_pdbqt}"
            )
        )
        raise RuntimeError(f"Meeko covalent prep failed: {message}")
    return output_pdbqt


def prepare_covalent_ligand_for_target(
    ligand_name: str,
    ligand_smiles: str,
    ligand_info: dict,
    *,
    receptor_pdb: Path,
    covalent_residue: str,
    covalent_residue_type: str | None = None,
    work_dir: Path | None = None,
    random_seed: int = 42,
) -> Path:
    """Full covalent prep pipeline for one ligand against one receptor target."""
    # The name becomes ``<name>_covalent.sdf/.pdbqt/.meta`` below.
    validate_path_component(ligand_name, kind="ligand name")
    warhead = stored_ligand_warhead(ligand_info)
    if not warhead:
        raise ValueError(
            f"Ligand {ligand_name} warhead is (none). "
            "Covalent preparation uses that choice and does not substitute acrylamide."
        )
    residue_type = covalent_residue_type or validate_covalent_residue(
        receptor_pdb, covalent_residue
    )
    chain_id, resnum = parse_covalent_residue_token(covalent_residue)
    validate_covalent_residue(receptor_pdb, covalent_residue, expected_type=residue_type)

    base_dir = work_dir or rel("pdbqt_ligands")
    base_dir.mkdir(parents=True, exist_ok=True)
    conjugate_sdf = base_dir / f"{ligand_name}_covalent.sdf"
    output_pdbqt = base_dir / f"{ligand_name}_covalent.pdbqt"
    cache_meta = base_dir / f"{ligand_name}_covalent.meta"
    receptor_fp = file_content_fingerprint(receptor_pdb)
    # Resolve the tether before the cache check: a corrected tether_smarts or
    # tether_smarts_indices override must miss the cache (07#12).
    tether_smarts, tether_indices = resolve_tether_options(warhead, ligand_info)
    cache_key = hashlib.sha256(
        (
            f"{ligand_smiles}|{warhead}|{covalent_residue}|{receptor_fp}|{residue_type}"
            f"|seed={int(random_seed)}"
            f"|tether={tether_smarts}|{int(tether_indices[0])},{int(tether_indices[1])}"
        ).encode()
    ).hexdigest()[:16]

    if output_pdbqt.exists() and cache_meta.is_file() and cache_meta.read_text(encoding="utf-8") == cache_key:
        logger.info("Using cached covalent PDBQT for %s", ligand_name)
        return output_pdbqt

    # Cache miss: drop the old stamp first, so a failure below can never leave
    # the previous conjugate looking current.
    cache_meta.unlink(missing_ok=True)
    build_conjugate_sdf(
        ligand_smiles,
        warhead,
        conjugate_sdf,
        residue_type=residue_type,
        random_seed=random_seed,
        ligand_name=ligand_name,
    )
    rec_token = meeko_rec_residue(chain_id, resnum, residue_type)

    prepare_covalent_ligand_pdbqt(
        conjugate_sdf,
        receptor_pdb,
        rec_token,
        tether_smarts,
        tether_indices,
        output_pdbqt,
    )
    cache_meta.write_text(cache_key, encoding="utf-8")
    return output_pdbqt
