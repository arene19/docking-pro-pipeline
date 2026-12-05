"""Receptor preparation: PDB download, cleaning, protonation, PDBQT."""

from __future__ import annotations

import glob
import math
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import requests
from Bio.PDB import PDBIO, PDBParser, Select

from docking_pro.logging_config import get_logger
from docking_pro.paths import rel
from docking_pro.pipeline.docking_engine import add_run_warning
from docking_pro.pipeline.pdb_quality import ensure_pdb_quality_cached
from docking_pro.pipeline.pipeline_utils import clean_subprocess_env, run_external_command

logger = get_logger(__name__)

SOLVENT_RESNAMES = {
    "HOH",
    "WAT",
    "H2O",
    "DOD",
    "D2O",
    "SO4",
    "PO4",
    "GOL",
    "PEG",
    "EDO",
    "DMS",
    "ACT",
    "MES",
    "CIT",
    "OH",
    "CL",
    "BR",
    "IOD",
    "NA",
    "K",
    "CA",
    "MG",
    "NH4",
    "ACE",
    "EOH",
    "MOH",
    "FMT",
    "NO3",
    "CO3",
    "ACY",
}


@dataclass
class ReceptorPrepResult:
    """Outcome of receptor PDBQT preparation, recording which toolchain succeeded.

    ``tool`` is one of ``"meeko"``, ``"adfr"``, or ``"openbabel"`` (best fidelity
    first) so manifest/UI consumers can render a prep-quality badge without
    re-parsing pipeline logs. ``heterogens_stripped`` carries any non-water
    HETATM residue names PDBFixer removed upstream (see
    :func:`add_hydrogens_pdbfixer`), merged in by the caller.
    """

    pdbqt_path: str
    tool: str
    heterogens_stripped: list[str] = field(default_factory=list)


def _crystallographic_heterogen_resnames(pdb_path: Path) -> set[str]:
    """Return distinct non-water HETATM residue names present in a PDB file.

    Used to detect whether PDBFixer's ``removeHeterogens`` is about to drop
    metals/cofactors (as opposed to only crystallographic water), so the
    caller can decide whether a run-warning is warranted.
    """
    resnames: set[str] = set()
    try:
        text = pdb_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return resnames
    for line in text.splitlines():
        if line.startswith("HETATM"):
            resname = line[17:20].strip()
            if resname and resname not in SOLVENT_RESNAMES:
                resnames.add(resname)
    return resnames


def _strip_non_protein_hetatms(pdb_path: Path) -> list[str]:
    """Remove HETATM records from a PDB file (PDBFixer-equivalent default).

    Returns the distinct non-water heterogen residue names that were removed.
    ATOM records and non-coordinate records are preserved.
    """
    path = Path(pdb_path)
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    stripped_resnames = _crystallographic_heterogen_resnames(path)
    kept: list[str] = []
    for line in text.splitlines(keepends=True):
        if line.startswith("HETATM"):
            continue
        kept.append(line)
    path.write_text("".join(kept), encoding="utf-8")
    return sorted(stripped_resnames)


def preferred_receptor_prep_tool() -> str:
    """Return the highest-fidelity receptor PDBQT tool available on PATH."""
    if shutil.which("mk_prepare_receptor.py"):
        return "meeko"
    if shutil.which("prepare_receptor"):
        return "adfr"
    return "openbabel"


_RECEPTOR_PREP_TOOL_RANK = {"meeko": 3, "adfr": 2, "openbabel": 1, "unknown": 0}


def receptor_prep_tool_rank(tool: str) -> int:
    """Rank receptor prep tools (higher = preferred)."""
    return _RECEPTOR_PREP_TOOL_RANK.get(str(tool).strip().lower(), 0)


def run_system_command(cmd: list[str], **kwargs):
    """Run an external tool as an argument list with a sanitized environment.

    Never uses ``shell=True`` — commands are always passed as argument lists so
    receptor/ligand paths or residue tokens containing spaces or shell
    metacharacters cannot break or alter the invoked command (P1-007).
    """
    return run_external_command(cmd, env=clean_subprocess_env(), **kwargs)


def chain_suffix(chain_mode: str, chains: list[str]) -> str:
    """Build a filename suffix describing selected chains."""
    if chain_mode == "all" or not chains:
        return "allchains"
    if len(chains) == 1:
        return f"chain{chains[0]}"
    return "chains" + "".join(chains)


def receptor_basename(
    target_name: str,
    chain_mode: str,
    chains: list[str],
    *,
    member_suffix: str = "",
    reduced: bool = False,
) -> str:
    """Return the base filename stem for prepared receptor artifacts."""
    base = f"{target_name}_{chain_suffix(chain_mode, chains)}_protonated"
    if reduced:
        base = f"{base}_reduced"
    if member_suffix:
        safe_suffix = member_suffix.strip("_")
        return f"{base}__{safe_suffix}"
    return base


def normalize_chain_selection(target_info: dict) -> tuple[str, list[str]]:
    """Resolve chain_mode and chains list from receptor config."""
    chain_mode = target_info.get("chain_mode", "single")
    if chain_mode == "all":
        return "all", []
    chains = target_info.get("chains")
    if chains:
        return chain_mode, [str(c).strip() for c in chains if str(c).strip()]
    legacy_chain = str(target_info.get("chain", "A")).strip() or "A"
    return chain_mode, [legacy_chain]


def download_pdb(pdb_id: str, output_dir: str | Path | None = None) -> str:
    """Download a structure from RCSB PDB.

    Also parses and caches structural quality metadata (resolution, R-free,
    experimental method) from the legacy header on every call — cheap since
    the full text is already in hand (fresh download) or on disk (cache hit),
    and :func:`ensure_pdb_quality_cached` no-ops once a PDB id is recorded.
    """
    target_dir = Path(output_dir) if output_dir else rel("proteins", "raw")
    target_dir.mkdir(parents=True, exist_ok=True)
    output_path = target_dir / f"{pdb_id.upper()}.pdb"

    if output_path.exists():
        ensure_pdb_quality_cached(pdb_id, output_path)
        return str(output_path)

    url = f"https://files.rcsb.org/download/{pdb_id.upper()}.pdb"
    logger.info("Downloading PDB %s from RCSB", pdb_id)
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target_dir,
            prefix=f".{output_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(response.text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, output_path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    ensure_pdb_quality_cached(pdb_id, output_path)
    return str(output_path)


class ChainSelect(Select):
    """Filter chains and strip solvent/co-solvents."""

    def __init__(self, chain_ids: list[str] | None = None) -> None:
        self.chain_ids = chain_ids

    def accept_chain(self, chain) -> bool:
        if self.chain_ids is None:
            return True
        return chain.id in self.chain_ids

    def accept_residue(self, residue) -> bool:
        if residue.get_resname() in SOLVENT_RESNAMES:
            return False
        return True


def clean_protein(
    pdb_path: str | Path,
    chain_ids: list[str] | None = None,
    output_dir: str | Path | None = None,
    output_suffix: str | None = None,
) -> str:
    """Extract selected chains (or all chains) from a PDB file."""
    pdb_path = Path(pdb_path)
    target_dir = Path(output_dir) if output_dir else rel("proteins", "clean")
    target_dir.mkdir(parents=True, exist_ok=True)

    if output_suffix:
        suffix = output_suffix
    elif chain_ids is None:
        suffix = "allchains"
    elif len(chain_ids) == 1:
        suffix = f"chain{chain_ids[0]}"
    else:
        suffix = "chains" + "".join(chain_ids)

    output_path = target_dir / f"{pdb_path.stem}_{suffix}.pdb"

    parser = PDBParser(QUIET=True)
    structure = parser.get_structure(pdb_path.stem, str(pdb_path))
    io = PDBIO()
    io.set_structure(structure)
    io.save(str(output_path), ChainSelect(chain_ids))
    return str(output_path)


def _distance(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def _mirror_bond_position(
    center: tuple[float, float, float],
    neighbor_a: tuple[float, float, float],
    neighbor_b: tuple[float, float, float],
) -> tuple[float, float, float]:
    """Return an ideal sp2 substituent position for ``center``'s third bond.

    Given two existing bonded neighbors of a trigonal-planar atom, the third
    substituent direction is (to a good approximation) the negated sum of the
    other two normalized bond vectors. Bond length is taken from
    ``center``-``neighbor_b`` so the new position matches the local geometry
    (e.g. a carboxylate C-O bond length).
    """

    def _unit(vec: tuple[float, float, float]) -> tuple[float, float, float]:
        norm = math.sqrt(sum(component**2 for component in vec)) or 1.0
        return tuple(component / norm for component in vec)

    e1 = _unit(tuple(neighbor_a[i] - center[i] for i in range(3)))
    e2 = _unit(tuple(neighbor_b[i] - center[i] for i in range(3)))
    bond_length = _distance(center, neighbor_b)
    summed = tuple(-(e1[i] + e2[i]) for i in range(3))
    e3 = _unit(summed)
    return tuple(center[i] + bond_length * e3[i] for i in range(3))


_OXT_IMPLAUSIBLE_DISTANCE_A = 2.0


def _fix_implausible_terminal_oxt(pdb_path: str | Path) -> int:
    """Repair C-terminal OXT atoms placed implausibly close to CA.

    PDBFixer's ``addMissingAtoms()`` occasionally places a newly-added
    C-terminal carboxylate oxygen (OXT) only ~1.8 Å from CA instead of the
    expected ~2.2-2.5 Å for a non-bonded 1-3 contact. Downstream, Meeko's
    RDKit-based bond-order perception (``mk_prepare_receptor.py``) reads that
    implausibly short contact as a real bond, inflating CA to five bonds and
    raising an ``AtomValenceException`` — observed on 1HSG (HIV protease
    chain A), which otherwise has no altLoc/missing-atom/multi-chain issues.

    Re-derives OXT from ideal sp2 carboxylate geometry (mirroring the
    existing C-O bond across the CA-C axis) whenever the CA-OXT distance
    looks implausible. Returns the number of residues corrected; a no-op
    (returns 0) for receptors that never had a poorly-placed OXT, so it is
    safe to call unconditionally on every prepared receptor.
    """
    path = Path(pdb_path)
    try:
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    except OSError:
        return 0

    residues: dict[tuple[str, str, str], dict[str, int]] = {}
    for idx, line in enumerate(lines):
        if not (line.startswith("ATOM") or line.startswith("HETATM")):
            continue
        if len(line) < 54:
            continue
        name = line[12:16].strip()
        key = (line[21], line[22:26], line[26])
        residues.setdefault(key, {})[name] = idx

    def _coord(idx: int) -> tuple[float, float, float]:
        line = lines[idx]
        return (float(line[30:38]), float(line[38:46]), float(line[46:54]))

    def _set_coord(idx: int, xyz: tuple[float, float, float]) -> None:
        line = lines[idx]
        lines[idx] = f"{line[:30]}{xyz[0]:8.3f}{xyz[1]:8.3f}{xyz[2]:8.3f}{line[54:]}"

    fixed = 0
    for atom_idx in residues.values():
        if not {"CA", "C", "O", "OXT"}.issubset(atom_idx):
            continue
        ca = _coord(atom_idx["CA"])
        c = _coord(atom_idx["C"])
        o = _coord(atom_idx["O"])
        oxt = _coord(atom_idx["OXT"])
        if _distance(ca, oxt) >= _OXT_IMPLAUSIBLE_DISTANCE_A:
            continue
        new_oxt = _mirror_bond_position(c, ca, o)
        _set_coord(atom_idx["OXT"], new_oxt)
        fixed += 1

    if fixed:
        path.write_text("".join(lines), encoding="utf-8")
    return fixed


def add_hydrogens_pdbfixer(
    input_pdb: str | Path,
    output_pdb: str | Path,
    pH: float = 7.4,
    *,
    retain_heterogens: bool = False,
) -> tuple[str, list[str]]:
    """Protonate a receptor using PDBFixer or OpenBabel fallback.

    Returns ``(output_pdb_path, heterogens_stripped)`` where
    ``heterogens_stripped`` lists any non-water HETATM residue names removed
    to match PDBFixer defaults (empty when ``retain_heterogens`` is True).
    """
    input_pdb = Path(input_pdb)
    output_pdb = Path(output_pdb)
    output_pdb.parent.mkdir(parents=True, exist_ok=True)
    heterogens_stripped: list[str] = []

    try:
        from openmm.app import PDBFile
        from pdbfixer import PDBFixer

        heterogen_resnames = _crystallographic_heterogen_resnames(input_pdb)

        fixer = PDBFixer(filename=str(input_pdb))
        fixer.findMissingResidues()
        fixer.findNonstandardResidues()
        fixer.replaceNonstandardResidues()
        if retain_heterogens:
            logger.info(
                "Retaining heterogens in %s (custom receptor / retain_heterogens=True).",
                input_pdb.name,
            )
        else:
            fixer.removeHeterogens(keepWater=False)
            if heterogen_resnames:
                heterogens_stripped = sorted(heterogen_resnames)
                heterogen_warning = (
                    f"{input_pdb.name}: PDBFixer removed non-water heterogen(s) "
                    f"({', '.join(heterogens_stripped)}) — if any of these is a catalytic "
                    "metal ion or cofactor required for ligand binding, this receptor is no longer "
                    "structurally representative and results may not reflect true binding-site "
                    "geometry. Upload a custom PDB and enable Retain heterogens/cofactors."
                )
                logger.warning(heterogen_warning)
                add_run_warning(heterogen_warning)
            else:
                logger.info(
                    "Removed crystallographic heterogens (water/ions only) from %s.",
                    input_pdb.name,
                )
        fixer.findMissingAtoms()
        fixer.addMissingAtoms()
        fixer.addMissingHydrogens(pH)
        with open(output_pdb, "w", encoding="utf-8") as handle:
            PDBFile.writeFile(fixer.topology, fixer.positions, handle)
    except ImportError:
        warning = (
            f"PDBFixer unavailable; {input_pdb.name} was protonated with OpenBabel instead — "
            "missing residues/atoms will not be rebuilt, which can affect binding-site accuracy."
        )
        logger.warning(warning)
        add_run_warning(warning)
        if retain_heterogens:
            cmd = ["obabel", str(input_pdb), "-O", str(output_pdb), "-h", "--pH", str(pH)]
            run_system_command(cmd, check=True)
        else:
            # Strip HETATMs before OpenBabel so the fallback matches PDBFixer defaults.
            staging = output_pdb.with_name(output_pdb.stem + "_obabel_input.pdb")
            staging.write_text(
                input_pdb.read_text(encoding="utf-8", errors="ignore"),
                encoding="utf-8",
            )
            heterogens_stripped = _strip_non_protein_hetatms(staging)
            if heterogens_stripped:
                heterogen_warning = (
                    f"{input_pdb.name}: OpenBabel protonation fallback stripped non-water "
                    f"heterogen(s) ({', '.join(heterogens_stripped)}) to match PDBFixer defaults — "
                    "if any of these is a catalytic metal ion or cofactor required for ligand "
                    "binding, enable Retain heterogens/cofactors."
                )
                logger.warning(heterogen_warning)
                add_run_warning(heterogen_warning)
            cmd = ["obabel", str(staging), "-O", str(output_pdb), "-h", "--pH", str(pH)]
            run_system_command(cmd, check=True)
            try:
                staging.unlink(missing_ok=True)
            except OSError:
                pass

    oxt_fixed = _fix_implausible_terminal_oxt(output_pdb)
    if oxt_fixed:
        logger.info(
            "%s: corrected %d implausible terminal OXT placement(s) before receptor typing "
            "(prevents spurious valence errors in downstream receptor prep).",
            output_pdb.name,
            oxt_fixed,
        )

    return str(output_pdb), heterogens_stripped


def strip_disulfide_bonds(pdb_path: str | Path) -> None:
    """Remove SSBOND records so reduced structures can be relaxed."""
    path = Path(pdb_path)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines(keepends=True) if not line.startswith("SSBOND")]
    path.write_text("".join(lines), encoding="utf-8")


def _is_pdb_hydrogen_name(atom_name: str) -> bool:
    token = atom_name.strip().upper()
    if not token or token.startswith("HO"):
        return False
    if token[0] == "H":
        return True
    return len(token) > 1 and token[0].isdigit() and token[1] == "H"


def _strip_hetatm_hydrogens(pdb_path: str | Path) -> Path:
    """Drop HETATM hydrogens using element / PDB hydrogen naming, not H* prefix."""
    src = Path(pdb_path)
    dest = src.with_name(src.stem + "_nohetH.pdb")
    kept: list[str] = []
    for line in src.read_text(encoding="utf-8", errors="ignore").splitlines(keepends=True):
        if line.startswith("HETATM"):
            element = line[76:78].strip().upper() if len(line) >= 78 else ""
            if element in {"H", "D"}:
                continue
            if not element and _is_pdb_hydrogen_name(line[12:16]):
                continue
        kept.append(line)
    dest.write_text("".join(kept), encoding="utf-8")
    return dest


def minimize_sterics(pdb_path: str | Path) -> None:
    """Refuse whole-receptor UFF; it can move the binding site."""
    warning = (
        f"relax_sterics requested for {Path(pdb_path).name} but whole-receptor UFF "
        "minimization is disabled because it can move binding-site atoms. "
        "Coordinates were left unchanged."
    )
    logger.warning(warning)
    add_run_warning(warning)
    raise RuntimeError(warning)


def _first_match(basename: str) -> str | None:
    matches = sorted(glob.glob(f"{basename}*.pdbqt"))
    return matches[0] if matches else None


def _stderr_detail(result) -> str:
    """Extract a short diagnosable error string from a CompletedProcess."""
    detail = (getattr(result, "stderr", "") or getattr(result, "stdout", "") or "").strip()
    return detail or "no stderr captured"


def protein_to_pdbqt(
    protonated_pdb: str | Path,
    output_dir: str | Path | None = None,
) -> ReceptorPrepResult:
    """Prepare a rigid receptor PDBQT (Meeko → ADFR → OpenBabel).

    Returns a :class:`ReceptorPrepResult` recording which toolchain actually
    produced the PDBQT (``"meeko"``, ``"adfr"``, or ``"openbabel"``) so
    callers can surface a prep-quality signal instead of only a path.
    """
    protonated_pdb = Path(protonated_pdb)
    target_dir = Path(output_dir) if output_dir else rel("pdbqt_receptors")
    target_dir.mkdir(parents=True, exist_ok=True)
    output_path = target_dir / f"{protonated_pdb.stem}.pdbqt"
    output_basename = target_dir / protonated_pdb.stem

    def _try_meeko(source: Path) -> ReceptorPrepResult | None:
        cmd = ["mk_prepare_receptor.py", "-i", str(source), "-o", str(output_basename), "-p"]
        result = run_system_command(cmd, capture_output=True, text=True)
        produced = output_path if output_path.exists() else _first_match(str(output_basename))
        if result.returncode == 0 and produced:
            if produced != str(output_path):
                shutil.move(produced, output_path)
            return ReceptorPrepResult(str(output_path), "meeko")
        logger.warning(
            "Meeko receptor prep unavailable for %s (rc=%s): %s",
            source.name,
            result.returncode,
            _stderr_detail(result),
        )
        return None

    prepared = _try_meeko(protonated_pdb)
    fallback_pdb = protonated_pdb
    if prepared is None:
        try:
            fallback_pdb = _strip_hetatm_hydrogens(protonated_pdb)
            logger.info("Retrying receptor prep on cofactor-H-stripped %s", fallback_pdb.name)
            prepared = _try_meeko(fallback_pdb)
        except OSError as exc:
            logger.warning("Could not strip HETATM hydrogens for %s: %s", protonated_pdb.name, exc)
    if prepared is not None:
        return prepared

    logger.warning("Trying ADFR prepare_receptor on %s", fallback_pdb.name)
    cmd = [
        "prepare_receptor",
        "-r",
        str(fallback_pdb),
        "-o",
        str(output_path),
        "-A",
        "hydrogens",
        "-U",
        "nphs_lps_waters_deleteAltB",
    ]
    result = run_system_command(cmd, capture_output=True, text=True)
    if result.returncode == 0 and output_path.exists():
        warning = (
            f"Meeko receptor prep was unavailable for {protonated_pdb.name}; "
            "fell back to ADFR prepare_receptor. Atom typing/charges may differ "
            "slightly from the primary Meeko toolchain."
        )
        logger.warning(warning)
        add_run_warning(warning)
        return ReceptorPrepResult(str(output_path), "adfr")

    logger.warning(
        "ADFR unavailable for %s (rc=%s): %s; using OpenBabel receptor conversion",
        fallback_pdb.name,
        result.returncode,
        _stderr_detail(result),
    )
    warning = (
        f"Meeko and ADFR receptor prep were both unavailable for {protonated_pdb.name}; "
        "fell back to a basic OpenBabel PDBQT conversion. Charges and atom typing are "
        "lower fidelity than the primary toolchain — treat scores with extra caution."
    )
    logger.warning(warning)
    add_run_warning(warning)
    cmd = ["obabel", str(fallback_pdb), "-O", str(output_path), "-xr"]
    run_system_command(cmd, check=True)
    return ReceptorPrepResult(str(output_path), "openbabel")


def save_uploaded_receptor(
    upload_bytes: bytes,
    filename: str,
    target_name: str | None = None,
) -> str:
    """Save an uploaded receptor PDB to the custom proteins directory."""
    from docking_pro.validation.pdb_validator import MAX_PDB_BYTES

    if len(upload_bytes) > MAX_PDB_BYTES:
        raise ValueError(
            f"PDB file is too large ({len(upload_bytes) // (1024 * 1024)} MB). "
            f"Limit is {MAX_PDB_BYTES // (1024 * 1024)} MB."
        )
    custom_dir = rel("proteins", "custom")
    custom_dir.mkdir(parents=True, exist_ok=True)
    if target_name:
        target = custom_dir / f"{target_name}.pdb"
    else:
        target = custom_dir / Path(filename).name
    target.write_bytes(upload_bytes)
    return str(target)
