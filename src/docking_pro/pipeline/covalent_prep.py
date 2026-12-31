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

# 07#13/07#14: the chain may be blank (Meeko writes ":CYS:797") or multi-character,
# as PDB files carry when an mmCIF entry has more than 62 chains; the residue number
# may carry a PDB insertion code ("797A").
_COVALENT_TOKEN = re.compile(r"^([A-Za-z0-9]*):(-?\d+)([A-Za-z]?)$")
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
    """Parse chain:resnum token (e.g. A:797).

    Kept as a two-tuple for existing callers. Use
    :func:`parse_covalent_residue_token_full` when the insertion code matters.
    """
    chain_id, resnum, _icode = parse_covalent_residue_token_full(token)
    return chain_id, resnum


def parse_covalent_residue_token_full(token: str) -> tuple[str, int, str]:
    """Parse ``chain:resnum[icode]`` into ``(chain, resnum, insertion_code)``.

    The chain is returned **unchanged**: upper-casing it here is what made a
    lower-case chain validate against one chain and then be handed to Meeko as
    another (07#13). A blank chain is legal and means "the only chain".
    """
    match = _COVALENT_TOKEN.match(str(token).strip())
    if not match:
        raise ValueError(
            f"Invalid covalent residue token: {token!r} "
            "(use chain:resnum, e.g. A:797, A:797A, or :797 for a blank chain)"
        )
    return match.group(1), int(match.group(2)), match.group(3)


def detect_residue_type(
    pdb_path: Path, chain_id: str, resnum: int, *, icode: str = ""
) -> str:
    """Detect the three-letter residue name at ``chain:resnum[icode]``.

    Only **polymer** residues are considered (Biopython hetero flag ``" "``).
    Matching on the residue number alone returned whichever residue came first
    in the file, so a HETATM ion sharing the author number could be reported as
    the reactive residue's type, and ``797`` could not be told apart from
    ``797A`` (07#14).
    """
    wanted_icode = str(icode or "").strip().upper()
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure("receptor", str(pdb_path))
    for model in structure:
        if chain_id not in model:
            continue
        same_number: list[str] = []
        match_name: str | None = None
        for residue in model[chain_id]:
            het_flag, number, insertion = residue.id[0], residue.id[1], residue.id[2]
            if str(het_flag).strip():
                continue  # HETATM or water, not a polymer residue
            if number != resnum:
                continue
            found_icode = str(insertion or "").strip().upper()
            same_number.append(found_icode)
            if found_icode == wanted_icode and match_name is None:
                match_name = str(residue.get_resname()).strip().upper()
        if match_name is not None:
            # Meeko's --rec_residue addresses residues by number only, so it
            # cannot distinguish 797 from 797A. Refuse rather than tether to
            # whichever one it happens to match first.
            if len(same_number) > 1:
                variants = ", ".join(
                    f"{resnum}{code}" if code else str(resnum) for code in same_number
                )
                raise ValueError(
                    f"Residue {chain_id}:{resnum}{wanted_icode} is ambiguous in "
                    f"{pdb_path.name}: the chain holds {variants}. Meeko targets a "
                    "residue by number alone and cannot tell insertion variants apart, "
                    "so covalent docking cannot safely target this site."
                )
            return match_name
        if same_number:
            variants = ", ".join(
                f"{resnum}{code}" if code else str(resnum) for code in same_number
            )
            raise ValueError(
                f"Residue {chain_id}:{resnum}{wanted_icode} not found in "
                f"{pdb_path.name}; the chain holds {variants}."
            )
    token = f"{chain_id}:{resnum}{wanted_icode}"
    raise ValueError(f"Residue {token} not found in {pdb_path.name}")


def validate_covalent_residue(pdb_path: Path, token: str, *, expected_type: str | None = None) -> str:
    """Validate reactive residue exists; return detected residue type."""
    chain_id, resnum, icode = parse_covalent_residue_token_full(token)
    residue_type = detect_residue_type(pdb_path, chain_id, resnum, icode=icode)
    if expected_type and residue_type != expected_type.strip().upper():
        raise ValueError(
            f"Covalent residue {token} is {residue_type}, expected {expected_type.strip().upper()}"
        )
    return residue_type


# How far the same residue may sit apart in two preparations of one receptor before the
# match is refused. PDBFixer keeps the coordinates of the heavy atoms it was given, so a
# true counterpart is normally at 0.000 A; the allowance covers an optional sterics relax.
_RESIDUE_MATCH_TOLERANCE_A = 2.0


def _polymer_residues(pdb_path: Path, chain_id: str) -> list:
    """Every polymer residue of one chain, in file order (Biopython residues)."""
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure("receptor", str(pdb_path))
    for model in structure:
        if chain_id not in model:
            continue
        return [res for res in model[chain_id] if not str(res.id[0]).strip()]
    return []


def _residue_anchor(residue) -> tuple[float, float, float] | None:
    """The CA coordinate, or the centroid of the residue's atoms when it has no CA."""
    try:
        if "CA" in residue:
            return tuple(float(x) for x in residue["CA"].coord)
        atoms = [atom for atom in residue]
        if not atoms:
            return None
        n = float(len(atoms))
        return tuple(sum(float(atom.coord[i]) for atom in atoms) / n for i in range(3))
    except Exception:  # noqa: BLE001 - a malformed residue is "no anchor", not a crash
        return None


def _residue_token(residue) -> str:
    chain = str(residue.get_parent().id or "").strip()
    icode = str(residue.id[2] or "").strip()
    return f"{chain}:{int(residue.id[1])}{icode}"


def resolve_covalent_residue_token(
    token: str,
    *,
    receptor_pdb: Path,
    author_pdb: Path | None = None,
    expected_type: str | None = None,
) -> tuple[str, str]:
    """Say which residue of ``receptor_pdb`` is the ``token`` the lab picked.

    The lab picks the reactive residue on the structure it downloaded, and the dry run
    validates the token against that same file (``proteins/raw/<code>.pdb``). Docking runs
    against the *prepared* receptor, and preparation renumbers: PDBFixer writes its output
    through ``PDBFile.writeFile`` without ``keepIds``, which numbers residues 1..N and drops
    the crystal numbering and its gaps. On 6WV3 the lab's ``A:277`` (CYS) is ``A:272`` in
    ``proteins/protonated/``, and ``A:277`` there is an ALA — so covalent prep refused with
    "Warhead 'acrylamide' targets ('CYS',), not 'ALA'" and the whole target failed with
    "Covalent docking requires prepared conjugate PDBQT paths" (tier test 2.09, 8.09).

    Returns ``(token_in_receptor_pdb, residue_type)``. The type is resolved in the file the
    token is written in, so ``expected_type`` (what the lab saved) is checked against what
    the lab sees. Renumbering the prepared receptor instead would relabel every PLIP
    interaction and flexible residue in the product, so the token is mapped here instead.

    The counterpart is the nearest polymer residue of the same chain and name within
    ``_RESIDUE_MATCH_TOLERANCE_A`` of the picked residue's CA. Nothing is guessed: with no
    such residue this raises, because tethering a warhead to the wrong residue is worse than
    a failed run.
    """
    chain_id, resnum, icode = parse_covalent_residue_token_full(token)
    receptor_pdb = Path(receptor_pdb)
    author = Path(author_pdb) if author_pdb is not None else None
    if author is None or not author.exists() or author.resolve() == receptor_pdb.resolve():
        return token, validate_covalent_residue(receptor_pdb, token, expected_type=expected_type)

    # The lab's own frame of reference, and the same refusal the dry run gives.
    residue_type = validate_covalent_residue(author, token, expected_type=expected_type)

    try:
        if detect_residue_type(receptor_pdb, chain_id, resnum, icode=icode) == residue_type:
            return token, residue_type  # the preparation kept the numbering
    except ValueError:
        pass  # absent or ambiguous at that number in the prepared file: fall through

    picked = None
    for residue in _polymer_residues(author, chain_id):
        if int(residue.id[1]) == resnum and str(residue.id[2] or "").strip().upper() == icode.strip().upper():
            picked = residue
            break
    anchor = _residue_anchor(picked) if picked is not None else None
    best = None
    best_distance = None
    if anchor is not None:
        for residue in _polymer_residues(receptor_pdb, chain_id):
            if str(residue.get_resname()).strip().upper() != residue_type:
                continue
            other = _residue_anchor(residue)
            if other is None:
                continue
            distance = sum((a - b) ** 2 for a, b in zip(anchor, other)) ** 0.5
            if best_distance is None or distance < best_distance:
                best, best_distance = residue, distance
    if best is not None and best_distance is not None and best_distance <= _RESIDUE_MATCH_TOLERANCE_A:
        mapped = _residue_token(best)
        if mapped != token:
            logger.info(
                "Covalent residue %s of %s is %s in the prepared receptor %s "
                "(%s, %.3f A apart); preparation renumbered the residues.",
                token,
                author.name,
                mapped,
                receptor_pdb.name,
                residue_type,
                best_distance,
            )
        return mapped, residue_type

    held = "nothing"
    try:
        held = detect_residue_type(receptor_pdb, chain_id, resnum, icode=icode)
    except ValueError as exc:
        held = f"no such polymer residue ({exc})"
    nearest = (
        f"the nearest {residue_type} of chain {chain_id} is {_residue_token(best)}, "
        f"{best_distance:.1f} A away"
        if best is not None and best_distance is not None
        else f"chain {chain_id} of the prepared receptor holds no {residue_type} at all"
    )
    raise ValueError(
        f"Covalent residue {token} is {residue_type} in {author.name} but cannot be located in the "
        f"prepared receptor {receptor_pdb.name}: that number holds {held}, and {nearest}. "
        "Covalent docking will not tether the warhead to a residue it cannot identify. "
        "Check the reactive residue on the Setup screen against the structure's own numbering."
    )


def meeko_rec_residue(chain_id: str, resnum: int, residue_type: str) -> str:
    """Format Meeko --rec_residue argument (chain:RES:resnum, e.g. A:CYS:797).

    The chain is passed through as written. Upper-casing it sent ``a:797`` to
    Meeko as ``A:CYS:797`` — a different chain, and in a symmetric dimer one
    that often has a residue of the same name and number (07#13).
    """
    chain = str(chain_id or "").strip()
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

    label = ligand_name or ligand_smiles
    mmff_reason = ""
    try:
        # RDKit signals failure by return code, not by raising: -1 means MMFF
        # could not be set up for this molecule, 1 means it ran out of
        # iterations. Discarding it skipped the warning below entirely (07#15).
        mmff_status = AllChem.MMFFOptimizeMolecule(mol, maxIters=200)
    except Exception:
        mmff_reason = "MMFF optimization raised"
    else:
        if mmff_status == -1:
            mmff_reason = "MMFF has no parameters for this conjugate"
        elif mmff_status != 0:
            mmff_reason = "MMFF did not converge within 200 iterations"
    if mmff_reason:
        logger.warning(
            "MMFF optimization failed for conjugate (%s) — using embedded geometry",
            mmff_reason,
        )
        add_run_warning(
            f"{label}: MMFF optimization failed for the covalent conjugate geometry "
            f"({mmff_reason}) — docking used the raw embedded (un-optimized) 3D "
            "structure, which may bias the pose/score."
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
