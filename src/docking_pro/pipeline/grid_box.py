"""Grid box calculation for AutoDock Vina."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from Bio.PDB import PDBParser

from docking_pro.logging_config import get_logger
from docking_pro.pipeline.docking_engine import add_run_warning
from docking_pro.pipeline.pocket_detection import pocket_to_box

logger = get_logger(__name__)

DEFAULT_GRID_PADDING = 6.0
MAX_SAFE_BOX_EDGE_A = 28.0
OVERSIZED_BOX_MESSAGE = (
    "docking box edge exceeds {limit:.0f} Å — a protein-sized box is not a binding site. "
    "Use the structure's co-crystal ligand, or pick a smaller site. To dock against this box "
    "anyway, type its centre and size under Setup → Grid & pockets and tick "
    "\"Use forced grid for this target\" (API: forced_grid_confirmed)."
)


def box_edges(size: Any) -> list[float]:
    if size is None:
        return []
    return [float(v) for v in size]


def is_oversized_box(size: Any, *, limit: float = MAX_SAFE_BOX_EDGE_A) -> bool:
    edges = box_edges(size)
    return bool(edges) and max(edges) > float(limit)


def forced_grid_is_confirmed(receptor_info: dict[str, Any] | None) -> bool:
    info = receptor_info or {}
    return bool(info.get("forced_grid_confirmed"))


def oversized_grid_error(
    target_name: str,
    size: Any,
    receptor_info: dict[str, Any] | None = None,
    *,
    limit: float = MAX_SAFE_BOX_EDGE_A,
) -> str | None:
    """Return a hard-fail message when an oversized box is not explicitly confirmed."""
    if not is_oversized_box(size, limit=limit):
        return None
    if forced_grid_is_confirmed(receptor_info):
        return None
    edge = max(box_edges(size))
    return (
        f"{target_name}: box edge {edge:.1f} Å — "
        + OVERSIZED_BOX_MESSAGE.format(limit=limit)
    )


def assert_box_allowed(
    target_name: str,
    size: Any,
    receptor_info: dict[str, Any] | None = None,
    *,
    limit: float = MAX_SAFE_BOX_EDGE_A,
) -> None:
    message = oversized_grid_error(target_name, size, receptor_info, limit=limit)
    if message:
        raise ValueError(message)


def assert_config_grids_allowed(config: dict[str, Any]) -> None:
    """Fail closed on oversized boxes even when dry-run validation is skipped."""
    receptors = config.get("receptors") or {}
    if not isinstance(receptors, dict):
        return
    for name, info in receptors.items():
        if not isinstance(info, dict):
            continue
        if info.get("active") is False:
            continue
        size = info.get("force_size")
        if size is None:
            continue
        assert_box_allowed(str(name), size, info)


def list_native_ligand_matches(
    pdb_path: str,
    ligand_resname: str,
) -> list[tuple[Any, str]]:
    """Return ``(model_id, chain_id)`` for every matching native ligand residue."""
    if not ligand_resname:
        return []
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure("protein", pdb_path)
    matches: list[tuple[Any, str]] = []
    for model in structure:
        for chain in model:
            for residue in chain:
                if residue.get_resname() == ligand_resname:
                    matches.append((model.id, chain.id))
    return matches


def auto_box_from_native_ligand(
    pdb_path: str,
    ligand_resname: str,
    padding: float = DEFAULT_GRID_PADDING,
    force_size: list[float] | None = None,
    force_center: list[float] | None = None,
    *,
    ligand_chain: str | None = None,
    log_result: bool = True,
) -> dict[str, tuple[float, float, float]]:
    """Calculate Vina search box from a co-crystal ligand or manual overrides.

    Only a single occurrence of ``ligand_resname`` is used to define the box.
    On multi-chain/multi-model receptors where the same ligand residue name is
    repeated (e.g. a symmetric homodimer with one copy of the ligand per
    protomer), aggregating coordinates across *all* occurrences would produce
    an oversized and/or mis-centered box spanning multiple binding sites. If
    ``ligand_chain`` is not given and more than one occurrence exists, the
    first occurrence encountered (in model, then chain, iteration order) is
    used deterministically and a warning is logged; pass ``ligand_chain`` to
    disambiguate explicitly.
    """
    if force_center is not None and force_size is not None:
        return {
            "center": (float(force_center[0]), float(force_center[1]), float(force_center[2])),
            "size": (float(force_size[0]), float(force_size[1]), float(force_size[2])),
        }

    if not ligand_resname:
        raise ValueError(f"Grid search requires a native ligand residue name for {pdb_path}")

    parser = PDBParser(QUIET=True)
    structure = parser.get_structure("protein", pdb_path)

    matches: list[tuple[Any, str, Any]] = []
    for model in structure:
        for chain in model:
            if ligand_chain and str(chain.id) != str(ligand_chain):
                continue
            for residue in chain:
                if residue.get_resname() == ligand_resname:
                    matches.append((model.id, chain.id, residue))

    if not matches:
        raise ValueError(
            f"Reference ligand '{ligand_resname}' not found in {pdb_path}. "
            "Upload a PDB containing the co-crystal ligand, detect a binding pocket, "
            "or provide manual box coordinates."
        )

    if len(matches) > 1:
        occurrences = ", ".join(f"model={m} chain={c}" for m, c, _ in matches)
        warning = (
            f"Ligand '{ligand_resname}' occurs {len(matches)} times in {pdb_path} "
            f"({occurrences}); using the first occurrence "
            f"(model={matches[0][0]} chain={matches[0][1]}) to define the grid box. "
            "Pass an explicit chain to disambiguate if this is not the intended binding site."
        )
        logger.warning(warning)
        add_run_warning(warning)

    _, _, selected_residue = matches[0]
    coords: list[np.ndarray] = [atom.get_coord() for atom in selected_residue]

    coord_array = np.array(coords)
    min_coords = coord_array.min(axis=0)
    max_coords = coord_array.max(axis=0)
    # 07#9: the size below is the bounding-box extent, which is sized for a box
    # centred on the bounding-box midpoint. Using the atom centroid instead left
    # the padding asymmetric — several Angstrom on one face and none on the
    # other for an unevenly distributed ligand, so part of the reference ligand
    # could fall outside the search volume it was sized to contain.
    center = (min_coords + max_coords) / 2.0
    size = np.array(force_size) if force_size is not None else (max_coords - min_coords) + (2 * padding)

    box = {
        "center": (float(center[0]), float(center[1]), float(center[2])),
        "size": (float(size[0]), float(size[1]), float(size[2])),
    }
    if log_result:
        logger.info("Grid box for %s: center=%s size=%s", pdb_path, box["center"], box["size"])
    return box


def _native_ligand_present(
    pdb_path: str, ligand_resname: str | None, ligand_chain: str | None = None
) -> bool:
    if not ligand_resname:
        return False
    try:
        auto_box_from_native_ligand(
            pdb_path, ligand_resname, ligand_chain=ligand_chain, log_result=False
        )
        return True
    except ValueError:
        return False


#: The three ways a search box can be defined, in the order they are tried.
#: ``detected_pocket`` is the only one that is a *prediction* rather than an
#: observation, so it is flagged as guessed and warned about loudly.
BINDING_SITE_SOURCES = ("explicit_coordinates", "cocrystal_ligand", "detected_pocket")

GUESSED_SITE_WARNING = (
    "{target}: the docking box was placed on a COMPUTATIONALLY PREDICTED pocket "
    "({method}, pocket {pocket_id}{score}) — not on an observed co-crystal ligand. "
    "The binding site itself is a guess: if the prediction is wrong, every pose and "
    "score for this target is meaningless, however good the numbers look. Confirm the "
    "pocket against known site residues, or define the box from a co-crystal ligand or "
    "explicit coordinates, before trusting these results."
)


def describe_binding_site(
    pdb_path: str,
    receptor_info: dict[str, Any],
    *,
    padding: float | None = None,
    target_name: str = "",
) -> dict[str, Any]:
    """Return the provenance of a target's search box without raising.

    Thin wrapper over :func:`resolve_docking_box` so there is exactly one copy
    of the decision logic. On failure the returned record has
    ``source="undefined"`` and carries the error, which is what the manifest
    should say for a run that never got a box.
    """
    record: dict[str, Any] = {}
    try:
        resolve_docking_box(
            pdb_path, receptor_info, padding=padding, record=record, target_name=target_name
        )
    except Exception as exc:  # noqa: BLE001 - provenance must never raise
        record.setdefault("source", "undefined")
        record["error"] = str(exc)
        record["guessed"] = True
    return record


def resolve_docking_box(
    pdb_path: str,
    receptor_info: dict[str, Any],
    *,
    padding: float | None = None,
    record: dict[str, Any] | None = None,
    target_name: str = "",
) -> dict[str, tuple[float, float, float]]:
    """Resolve Vina grid box from manual coords, native ligand, or selected pocket.

    When ``record`` is given it is filled in place with the site's provenance
    — which of :data:`BINDING_SITE_SOURCES` was used, the identifying detail
    (ligand resname/chain, or pocket method/id/score), and a ``guessed`` flag.
    A guessed site also raises a loud run warning, because a wrong pocket
    invalidates every number a run produces and nothing else in the output
    would reveal it.
    """
    pad = float(
        padding if padding is not None else receptor_info.get("padding", DEFAULT_GRID_PADDING)
    )
    force_center = receptor_info.get("force_center")
    force_size = receptor_info.get("force_size")
    native_chain = receptor_info.get("native_ligand_chain")
    label = str(target_name or receptor_info.get("pdb_id") or Path(str(pdb_path)).stem)

    def _note(**fields: Any) -> None:
        if record is not None:
            record.update(fields)

    if force_center and force_size:
        box = auto_box_from_native_ligand(
            pdb_path,
            receptor_info.get("native_ligand_resname") or "",
            padding=pad,
            force_center=force_center,
            force_size=force_size,
            ligand_chain=native_chain,
        )
        _note(
            source="explicit_coordinates",
            guessed=False,
            center=list(box["center"]),
            size=list(box["size"]),
            detail="box centre and size were supplied explicitly",
        )
        return box

    native_res = receptor_info.get("native_ligand_resname")
    if native_res and _native_ligand_present(pdb_path, native_res, native_chain):
        box = auto_box_from_native_ligand(
            pdb_path, native_res, padding=pad, ligand_chain=native_chain
        )
        _note(
            source="cocrystal_ligand",
            guessed=False,
            center=list(box["center"]),
            size=list(box["size"]),
            padding_angstrom=pad,
            native_ligand_resname=str(native_res),
            native_ligand_chain=str(native_chain) if native_chain else None,
            detail=f"box derived from co-crystal ligand {native_res} plus {pad:.1f} A padding",
        )
        return box

    detected = receptor_info.get("detected_pockets") or []
    selected_id = receptor_info.get("selected_pocket")
    if selected_id is not None and detected:
        for pocket in detected:
            as_dict = pocket if isinstance(pocket, dict) else getattr(pocket, "to_dict", dict)()
            pocket_id = as_dict.get("pocket_id")
            if pocket_id != selected_id:
                continue
            box = pocket_to_box(pocket)
            method = str(as_dict.get("method") or receptor_info.get("pocket_method") or "pocket detection")
            score = as_dict.get("score")
            _note(
                source="detected_pocket",
                guessed=True,
                center=list(box["center"]),
                size=list(box["size"]),
                pocket_method=method,
                pocket_id=pocket_id,
                pocket_score=score,
                pocket_residues=list(as_dict.get("residues") or []),
                detail=f"box derived from predicted pocket {pocket_id} ({method})",
            )
            warning = GUESSED_SITE_WARNING.format(
                target=label,
                method=method,
                pocket_id=pocket_id,
                score=f", score {float(score):.2f}" if isinstance(score, (int, float)) else "",
            )
            logger.warning(warning)
            add_run_warning(warning)
            return box

    _note(source="undefined", guessed=True)
    raise ValueError(
        "Could not define a docking grid. Detect binding sites with fpocket, provide a co-crystal "
        "ligand resname, or set manual force_center and force_size."
    )
