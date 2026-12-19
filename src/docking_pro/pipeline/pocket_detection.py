"""Binding-site detection via fpocket and P2Rank (Pro)."""

from __future__ import annotations

import csv
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from Bio.PDB import PDBParser

from docking_pro.licensing.tier_manager import get_limits, get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.pipeline.docking_engine import add_run_warning
from docking_pro.pipeline.pipeline_utils import clean_subprocess_env

logger = get_logger(__name__)

# 07#5: anchored to the start of the line on purpose. Unanchored, this also
# matched fpocket's "Druggability Score :" line, which follows "Score :" and
# overwrote it, so the stored value was the druggability score.
POCKET_SCORE_RE = re.compile(r"^\s*Score\s*:\s*([-\d.]+)", re.IGNORECASE)


@dataclass
class DetectedPocket:
    pocket_id: int
    score: float
    center: tuple[float, float, float]
    size: tuple[float, float, float]
    residues: list[str]
    method: str = "fpocket"

    def to_dict(self) -> dict:
        return asdict(self)


def _coords_from_pdb(pdb_path: Path) -> np.ndarray:
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure("pocket", str(pdb_path))
    coords: list[np.ndarray] = []
    for model in structure:
        for chain in model:
            for residue in chain:
                for atom in residue:
                    coords.append(atom.get_coord())
    if not coords:
        return np.empty((0, 3))
    return np.array(coords)


def _box_from_coords(coords: np.ndarray, padding: float = 5.0) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    if coords.size == 0:
        raise ValueError("No atoms found for pocket bounding box")
    min_c = coords.min(axis=0)
    max_c = coords.max(axis=0)
    # 07#9: midpoint, not centroid — the size is the bounding-box extent, so a
    # centroid centre leaves the padding asymmetric and can put part of the
    # pocket outside the box.
    center = (min_c + max_c) / 2.0
    size = (max_c - min_c) + (2 * padding)
    return (
        (float(center[0]), float(center[1]), float(center[2])),
        (float(size[0]), float(size[1]), float(size[2])),
    )


def _extent_from_coords(coords: np.ndarray, padding: float = 5.0) -> tuple[float, float, float]:
    """Return the padded (x, y, z) extent spanned by a set of atom coordinates."""
    if coords.size == 0:
        raise ValueError("No atoms found for pocket extent")
    min_c = coords.min(axis=0)
    max_c = coords.max(axis=0)
    extent = (max_c - min_c) + (2 * padding)
    return (float(extent[0]), float(extent[1]), float(extent[2]))


def _center_from_coords(coords: np.ndarray) -> tuple[float, float, float]:
    """Return the bounding-box midpoint of a set of atom coordinates.

    07#10: pairing :func:`_extent_from_coords` with a centre taken from
    somewhere else (P2Rank's own ``center_x/y/z``) sized the box from the lining
    residues but placed it around a different point, so it could overshoot one
    side of the cavity and clip the other.
    """
    if coords.size == 0:
        raise ValueError("No atoms found for pocket centre")
    min_c = coords.min(axis=0)
    max_c = coords.max(axis=0)
    mid = (min_c + max_c) / 2.0
    return (float(mid[0]), float(mid[1]), float(mid[2]))


def _residue_coord_lookup(pdb_path: Path) -> dict[tuple[str, int], np.ndarray]:
    """Map (chain_id, resnum) -> stacked atom coordinates for the first model."""
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure("p2rank_receptor", str(pdb_path))
    lookup: dict[tuple[str, int], list[np.ndarray]] = {}
    for model in structure:
        for chain in model:
            for residue in chain:
                if residue.id[0] != " ":
                    continue
                lookup.setdefault((chain.id, residue.id[1]), []).extend(
                    atom.get_coord() for atom in residue
                )
        break
    return {key: np.array(coords) for key, coords in lookup.items() if coords}


def _residues_from_pdb(pdb_path: Path) -> list[str]:
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure("pocket", str(pdb_path))
    residues: set[str] = set()
    for model in structure:
        for chain in model:
            for residue in chain:
                if residue.id[0] == " ":
                    residues.add(f"{chain.id}:{residue.id[1]}")
    return sorted(residues)


def parse_fpocket_output(output_dir: Path, pdb_stem: str, *, padding: float = 5.0, top_n: int = 3) -> list[DetectedPocket]:
    """Parse fpocket output directory into ranked pocket records."""
    # 07#5: fpocket nests its report beside the pocket PDBs, at
    # {stem}_out/{stem}_info.txt. Reading it one level too high meant the file
    # was never found, `scores` stayed empty, and every pocket silently fell
    # back to its atom count — which was then reported to the user and the API
    # as an fpocket score, and used for ranking.
    info_candidates = [
        output_dir / f"{pdb_stem}_out" / f"{pdb_stem}_info.txt",
        output_dir / f"{pdb_stem}_info.txt",
    ]
    info_path = next((c for c in info_candidates if c.is_file()), None)
    if info_path is None:
        info_path = next(iter(sorted(output_dir.rglob("*_info.txt"))), None)
    scores: dict[int, float] = {}
    if info_path is not None and info_path.is_file():
        current_id: int | None = None
        for line in info_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            pocket_match = re.match(r"Pocket\s+(\d+)\s*:", line.strip())
            if pocket_match:
                current_id = int(pocket_match.group(1))
                continue
            score_match = POCKET_SCORE_RE.search(line)
            if score_match and current_id is not None:
                scores[current_id] = float(score_match.group(1))

    pocket_dir = output_dir / f"{pdb_stem}_out" / "pockets"
    if not pocket_dir.is_dir():
        pocket_dir = output_dir / "pockets"
    if pocket_dir.is_dir():
        pocket_files = sorted(pocket_dir.glob("pocket*_atm.pdb"))
    else:
        # Some fpocket builds nest output differently — search broadly.
        pocket_files = sorted(output_dir.rglob("pocket*_atm.pdb"))

    pockets: list[DetectedPocket] = []
    unscored: list[int] = []
    for pocket_file in pocket_files:
        id_match = re.search(r"pocket(\d+)", pocket_file.stem, re.IGNORECASE)
        if not id_match:
            continue
        pocket_id = int(id_match.group(1))
        coords = _coords_from_pdb(pocket_file)
        if coords.size == 0:
            continue
        center, size = _box_from_coords(coords, padding=padding)
        score = scores.get(pocket_id)
        if score is None:
            unscored.append(pocket_id)
            score = float(len(coords))
        pockets.append(
            DetectedPocket(
                pocket_id=pocket_id,
                score=score,
                center=center,
                size=size,
                residues=_residues_from_pdb(pocket_file),
            )
        )

    if unscored:
        warning = (
            f"fpocket scores could not be read for {len(unscored)} of {len(pockets)} "
            f"pockets (looked for {pdb_stem}_out/{pdb_stem}_info.txt under "
            f"{output_dir}); those pockets are ranked by atom count instead, which is "
            "not an fpocket score and is not comparable to one."
        )
        logger.warning(warning)
        add_run_warning(warning)

    pockets.sort(key=lambda item: item.score, reverse=True)
    return pockets[:top_n]


def detect_pockets_fpocket(
    pdb_path: str | Path,
    *,
    padding: float = 5.0,
    top_n: int = 3,
) -> list[DetectedPocket]:
    """Run fpocket and return top binding sites."""
    pdb_path = Path(pdb_path)
    if not pdb_path.is_file():
        raise FileNotFoundError(f"PDB not found: {pdb_path}")
    if shutil.which("fpocket") is None:
        raise RuntimeError("fpocket is not installed. Rebuild the Docker image with ./start.sh --build")

    with tempfile.TemporaryDirectory(prefix="fpocket_") as tmp:
        work = Path(tmp)
        # fpocket writes `{stem}_out/` next to the input PDB — copy into work
        # so parsing always looks in the same tree.
        work_pdb = work / pdb_path.name
        shutil.copy2(pdb_path, work_pdb)
        cmd = ["fpocket", "-f", str(work_pdb)]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=str(work),
            env=clean_subprocess_env(),
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "fpocket failed")

        pockets = parse_fpocket_output(work, work_pdb.stem, padding=padding, top_n=top_n)
        if not pockets:
            out_dirs = [p.name for p in work.iterdir()]
            raise RuntimeError(
                "fpocket completed but no pockets were found. "
                "This target may lack clear cavities (e.g. some membrane proteins), "
                "or the structure may need cleanup. "
                f"Work dir contents: {', '.join(out_dirs) or '(empty)'}. "
                "Try a different PDB, adjust chains, or set the grid manually."
            )
        logger.info("fpocket detected %d pocket(s) for %s", len(pockets), pdb_path.name)
        return pockets


def _p2rank_executable() -> str | None:
    home = os.environ.get("P2RANK_HOME")
    if home:
        candidate = Path(home) / "prank"
        if candidate.is_file():
            return str(candidate)
    return shutil.which("prank")


def _normalize_p2rank_residue(token: str) -> str:
    token = token.strip()
    if not token:
        return token
    if "_" in token:
        chain, resnum = token.split("_", 1)
        return f"{chain}:{resnum}"
    return token


def parse_p2rank_output(
    predictions_csv: Path,
    *,
    padding: float = 5.0,
    top_n: int = 3,
    default_size: float = 20.0,
    receptor_pdb: Path | None = None,
) -> list[DetectedPocket]:
    """Parse P2Rank ``*_predictions.csv`` into ranked pocket records.

    P2Rank does not report a pocket bounding box directly, only a predicted
    center and the lining ``residue_ids``. When ``receptor_pdb`` is supplied,
    the box size is derived from the actual spatial extent of those lining
    residues (falling back to a fixed cube only when that isn't possible), so
    very large or very small pockets aren't all boxed identically.
    """
    if not predictions_csv.is_file():
        raise FileNotFoundError(f"P2Rank predictions CSV not found: {predictions_csv}")

    residue_lookup: dict[tuple[str, int], np.ndarray] = {}
    if receptor_pdb is not None and Path(receptor_pdb).is_file():
        try:
            residue_lookup = _residue_coord_lookup(Path(receptor_pdb))
        except Exception as exc:
            logger.warning(
                "Could not parse %s for P2Rank pocket extents (%s); using fixed-size boxes",
                receptor_pdb,
                exc,
            )

    pockets: list[DetectedPocket] = []
    with predictions_csv.open(encoding="utf-8", errors="ignore", newline="") as handle:
        reader = csv.DictReader(handle)
        for raw_row in reader:
            if not raw_row:
                continue
            row = {str(key).strip(): (value.strip() if isinstance(value, str) else value) for key, value in raw_row.items()}
            rank_raw = row.get("rank") or row.get("Rank") or ""
            score_raw = row.get("score") or row.get("Score") or "0"
            try:
                pocket_id = int(str(rank_raw).strip())
                score = float(str(score_raw).strip())
            except ValueError:
                continue
            try:
                center = (
                    float(row.get("center_x", 0)),
                    float(row.get("center_y", 0)),
                    float(row.get("center_z", 0)),
                )
            except (TypeError, ValueError):
                continue
            residue_tokens = str(row.get("residue_ids") or "").split()
            residues = [_normalize_p2rank_residue(token) for token in residue_tokens if token.strip()]

            # 07#10: `default_size` is already a finished edge length, so adding
            # 2*padding to it turned the REST route's 20 A default into a 32 A
            # cube at the default padding of 6.0.
            size = (default_size, default_size, default_size)
            if residue_lookup and residues:
                coord_chunks: list[np.ndarray] = []
                for token in residues:
                    if ":" not in token:
                        continue
                    chain_id, resnum_raw = token.split(":", 1)
                    try:
                        key = (chain_id.strip(), int(resnum_raw.strip()))
                    except ValueError:
                        continue
                    residue_coords = residue_lookup.get(key)
                    if residue_coords is not None:
                        coord_chunks.append(residue_coords)
                if coord_chunks:
                    try:
                        lining = np.concatenate(coord_chunks, axis=0)
                        # 07#10: take the centre from the same coordinates the
                        # size is derived from. Sizing the box to the lining
                        # residues but centring it on P2Rank's own center_x/y/z
                        # mixed two reference frames, so the box could overshoot
                        # one side of the cavity and clip the other.
                        size = _extent_from_coords(lining, padding=padding)
                        center = _center_from_coords(lining)
                    except ValueError:
                        pass

            pockets.append(
                DetectedPocket(
                    pocket_id=pocket_id,
                    score=score,
                    center=center,
                    size=size,
                    residues=residues,
                    method="p2rank",
                )
            )

    pockets.sort(key=lambda item: item.score, reverse=True)
    return pockets[:top_n]


def detect_pockets_p2rank(
    pdb_path: str | Path,
    *,
    padding: float = 5.0,
    top_n: int = 3,
) -> list[DetectedPocket]:
    """Run P2Rank and return top binding sites (Pro tier)."""
    get_tier_manager().require_pro("P2Rank pocket detection")

    pdb_path = Path(pdb_path)
    if not pdb_path.is_file():
        raise FileNotFoundError(f"PDB not found: {pdb_path}")

    prank = _p2rank_executable()
    if prank is None:
        raise RuntimeError(
            "P2Rank is not installed. Rebuild the Docker image with ./start.sh --build "
            "or set P2RANK_HOME to a P2Rank installation."
        )

    with tempfile.TemporaryDirectory(prefix="p2rank_") as tmp:
        work = Path(tmp)
        cmd = [prank, "predict", "-f", str(pdb_path.resolve()), "-o", str(work), "-visualizations", "0"]
        result = subprocess.run(cmd, capture_output=True, text=True, env=clean_subprocess_env())
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "P2Rank failed")

        predictions = work / f"{pdb_path.stem}_predictions.csv"
        if not predictions.is_file():
            matches = sorted(work.glob("*_predictions.csv"))
            predictions = matches[0] if matches else predictions

        pockets = parse_p2rank_output(predictions, padding=padding, top_n=top_n, receptor_pdb=pdb_path)
        if not pockets:
            raise RuntimeError("P2Rank completed but no pockets were parsed")
        logger.info("P2Rank detected %d pocket(s) for %s", len(pockets), pdb_path.name)
        return pockets


def detect_pockets(
    pdb_path: str | Path,
    *,
    method: str = "fpocket",
    padding: float = 5.0,
    top_n: int = 3,
) -> list[DetectedPocket]:
    """Detect binding sites with fpocket (default) or P2Rank (Pro)."""
    method = (method or "fpocket").lower().strip()
    limits = get_limits()
    if method not in limits.pocket_engines:
        allowed = ", ".join(limits.pocket_engines)
        raise PermissionError(
            f"Pocket engine {method!r} is not available on the {get_tier_manager().display_name()} tier "
            f"(allowed: {allowed})."
        )
    if method == "p2rank":
        return detect_pockets_p2rank(pdb_path, padding=padding, top_n=top_n)
    return detect_pockets_fpocket(pdb_path, padding=padding, top_n=top_n)


def _pocket_as_dict(pocket: DetectedPocket | dict) -> dict:
    if isinstance(pocket, DetectedPocket):
        return pocket.to_dict()
    return dict(pocket)


def _parse_residue_token(token: str) -> tuple[str, int] | None:
    text = str(token or "").strip()
    if not text:
        return None
    if ":" in text:
        chain, rest = text.split(":", 1)
        rest = rest.strip()
        digits = "".join(ch for ch in rest if ch.isdigit())
        if not digits:
            return None
        return chain.strip(), int(digits)
    digits = "".join(ch for ch in text if ch.isdigit())
    if not digits:
        return None
    return "", int(digits)


def _native_ligand_centroid(
    pdb_path: Path,
    resname: str,
    chain_id: str | None = None,
) -> np.ndarray | None:
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure("native_centroid", str(pdb_path))
    coords: list[np.ndarray] = []
    for model in structure:
        for chain in model:
            if chain_id and chain.id != chain_id:
                continue
            for residue in chain:
                if residue.get_resname().strip() != resname.strip():
                    continue
                coords.extend(atom.get_coord() for atom in residue if atom.element != "H")
        break
    if not coords:
        return None
    return np.mean(np.array(coords), axis=0)


def _point_in_box(point: np.ndarray, center: tuple[float, float, float], size: tuple[float, float, float]) -> bool:
    half = np.array(size, dtype=float) / 2.0
    delta = np.abs(np.array(point, dtype=float) - np.array(center, dtype=float))
    return bool(np.all(delta <= half + 1e-6))


def rank_pockets_for_config(
    pockets: list[DetectedPocket | dict],
    receptor_info: dict | None = None,
    *,
    pdb_path: str | Path | None = None,
) -> tuple[list[dict], bool]:
    """Rank pockets by native-ligand containment, then key residues, then score.

    Returns ``(ranked_pockets, selection_required)``. A pocket is marked
    ``recommended`` only when it contains the configured native ligand or
    overlaps configured key residues. Callers must not silently apply #1.
    """
    info = receptor_info or {}
    native_res = str(info.get("native_ligand_resname") or "").strip()
    native_chain = str(info.get("native_ligand_chain") or "").strip() or None
    key_tokens = info.get("key_residues") or info.get("pharmacophore_residues") or []
    if isinstance(key_tokens, str):
        key_tokens = [key_tokens]
    wanted_keys = [_parse_residue_token(str(token)) for token in key_tokens]
    wanted_keys = [item for item in wanted_keys if item is not None]

    centroid = None
    if pdb_path and native_res:
        try:
            centroid = _native_ligand_centroid(Path(pdb_path), native_res, native_chain)
        except Exception:
            centroid = None

    ranked: list[dict] = []
    for pocket in pockets:
        record = _pocket_as_dict(pocket)
        residues = [str(token) for token in (record.get("residues") or [])]
        residue_keys = [_parse_residue_token(token) for token in residues]
        key_hits = 0
        for wanted in wanted_keys:
            for have in residue_keys:
                if have is None:
                    continue
                if wanted[1] != have[1]:
                    continue
                if not wanted[0] or not have[0] or wanted[0] == have[0]:
                    key_hits += 1
                    break
        contains_native = False
        center = tuple(record.get("center") or ())
        size = tuple(record.get("size") or ())
        if centroid is not None and len(center) == 3 and len(size) == 3:
            contains_native = _point_in_box(centroid, center, size)
        recommended = bool(contains_native or key_hits)
        record["contains_native_ligand"] = contains_native
        record["key_residue_hits"] = key_hits
        record["recommended"] = recommended
        ranked.append(record)

    ranked.sort(
        key=lambda item: (
            1 if item.get("contains_native_ligand") else 0,
            int(item.get("key_residue_hits") or 0),
            float(item.get("score") or 0.0),
        ),
        reverse=True,
    )
    has_evidence = any(item.get("recommended") for item in ranked)
    if not has_evidence:
        for item in ranked:
            item["recommended"] = False
    selection_required = True
    return ranked, selection_required


def pocket_to_box(pocket: DetectedPocket | dict) -> dict[str, tuple[float, float, float]]:
    """Convert a detected pocket to Vina box parameters."""
    if isinstance(pocket, dict):
        return {
            "center": tuple(float(x) for x in pocket["center"]),
            "size": tuple(float(x) for x in pocket["size"]),
        }
    return {"center": pocket.center, "size": pocket.size}
