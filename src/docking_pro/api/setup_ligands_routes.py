"""Setup / Ligands action routes for the React UI (Prompt 2).

Mounted onto the workspace router. Pure config patches stay on
``PUT /stations/{id}/config``; these endpoints cover uploads, pocket
detection, chemistry tools, cache, and redocking validation.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any

import requests
from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field

from docking_pro.api.auth import (
    ApiCaller,
    api_rbac_active,
    assert_station_access,
    assert_station_id_required,
)
from docking_pro.api.upload_limits import (
    batch_csv_max_bytes,
    ensemble_zip_max_bytes,
    generic_upload_max_bytes,
    read_upload_capped,
    receptor_upload_max_bytes,
)
from docking_pro.errors import AreneError
from docking_pro.licensing.rbac import Permission, has_permission
from docking_pro.licensing.tier_manager import Feature, get_limits, get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.paths import (
    UnsafePathError,
    active_station_context,
    clear_paths_cache,
    rel,
    validate_path_component,
)
from docking_pro.pipeline.prep_policy import KEEP_METALS_AND_COFACTORS_KEY
from docking_pro.shared.residue_names import RESNAME_FORMAT_HELP, is_valid_pdb_resname
from docking_pro.workspace.manager import sanitize_station_id, station_exists, validate_station_id

logger = get_logger(__name__)

_PDB_ID_RE = re.compile(r"^[0-9][A-Za-z0-9]{3}$")


def _sanitize_ligand_name(name: str) -> str:
    """Strip and reject empty or path-like ligand ids before they become library keys."""
    cleaned = (name or "").strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="Ligand name cannot be empty.")
    if len(cleaned) > 120:
        raise HTTPException(status_code=400, detail="Ligand name is too long.")
    try:
        validate_path_component(cleaned, kind="ligand name")
    except UnsafePathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return cleaned


def _load_master(station_id: str) -> dict[str, Any]:
    from docking_pro.pipeline.config_utils import MasterConfigLoadError, load_master_config

    try:
        return dict(load_master_config(station_id))
    except MasterConfigLoadError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Could not load station config: {exc}",
        ) from exc


def _save_master(master: dict[str, Any], station_id: str) -> None:
    from docking_pro.pipeline.config_utils import MasterConfigSaveBlockedError, save_master_config

    try:
        save_master_config(master, station_id=station_id)
    except MasterConfigSaveBlockedError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Could not load station config: {exc}",
        ) from exc
    except UnsafePathError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _require_feature(feature: Feature, label: str) -> None:
    if not get_tier_manager().is_feature_enabled(feature):
        # Which feature stays in the detail, for the log and a report; the user
        # gets the catalogue's tier hint and a code support can quote.
        raise AreneError("E5003", detail=f"{label} requires Pro tier or higher")


def _station_guard(station_id: str, caller: ApiCaller) -> str:
    try:
        station_id = validate_station_id(station_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    assert_station_id_required(caller, station_id)
    assert_station_access(caller, station_id)
    if not station_exists(station_id):
        raise HTTPException(status_code=404, detail="Station not found")
    return station_id


def _receptor_entry(master: dict[str, Any], target: str) -> dict[str, Any]:
    receptors = master.get("receptors") or {}
    entry = receptors.get(target)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"Target '{target}' not found")
    if not isinstance(entry, dict):
        raise HTTPException(status_code=400, detail=f"Invalid receptor entry for '{target}'")
    return dict(entry)


def _safe_target_name(value: str | None, *, fallback: str) -> str:
    requested = (value or "").strip() or fallback
    return sanitize_station_id(requested[:120])[:120] or fallback


def _validate_pdb_bytes(raw: bytes, filename: str) -> Any:
    """Validate PDB bytes with the shared validator before persistent storage."""
    from docking_pro.validation.pdb_validator import validate_pdb_file

    suffix = Path(filename).suffix.lower()
    with tempfile.NamedTemporaryFile(suffix=suffix if suffix in {".pdb", ".ent"} else ".pdb", delete=False) as tmp:
        tmp.write(raw)
        tmp_path = Path(tmp.name)
    try:
        return validate_pdb_file(tmp_path)
    finally:
        tmp_path.unlink(missing_ok=True)


def _pdb_response_metadata(pdb_id: str, pdb_path: Path, validation: Any) -> dict[str, Any]:
    """Return title and quality fields available from existing PDB parsers."""
    from Bio.PDB import PDBParser

    from docking_pro.pipeline.pdb_quality import ensure_pdb_quality_cached

    title: str | None = None
    try:
        parser = PDBParser(QUIET=True)
        parser.get_structure(pdb_id, str(pdb_path))
        parsed_title = str(parser.get_header().get("name") or "").strip()
        title = parsed_title or None
    except Exception:
        # The shared validator already established that the coordinates parse.
        logger.warning("Could not parse PDB title metadata for %s", pdb_id)

    quality = ensure_pdb_quality_cached(pdb_id, pdb_path)
    quality_data = quality.to_dict()
    quality_data["resolution_is_coarse"] = quality.resolution_is_coarse
    quality_data["is_ensemble_method"] = quality.is_ensemble_method
    return {
        "title": title,
        "quality": quality_data,
        "atom_count": int(validation.atom_count),
        "chain_ids": list(validation.chain_ids or []),
    }


def _resolve_pdb_for_pockets(target: str, entry: dict[str, Any], *, download: bool) -> Path:
    from docking_pro.pipeline.receptor_paths import resolve_custom_receptor_pdb

    pdb_path = resolve_custom_receptor_pdb(target, entry)
    if pdb_path is None:
        pdb_id = str(entry.get("pdb_id") or "").strip().upper()
        if not pdb_id:
            raise HTTPException(
                status_code=400,
                detail="Upload a custom PDB or set a PDB ID before detecting pockets.",
            )
        candidate = rel("proteins", "raw", f"{pdb_id}.pdb")
        if candidate.is_file():
            return candidate
        if download:
            from docking_pro.pipeline.protein_prep import download_pdb

            try:
                download_pdb(pdb_id)
            except Exception as exc:
                raise AreneError(
                    "E2002",
                    detail=f"Could not download PDB {pdb_id} for pocket detection: {exc}",
                    pdb_id=pdb_id,
                ) from exc
            if candidate.is_file():
                return candidate
        raise HTTPException(
            status_code=400,
            detail="Upload a custom PDB or download a structure before detecting pockets.",
        )
    return pdb_path


class PocketDetectBody(BaseModel):
    method: str = "fpocket"
    padding: float | None = None
    top_n: int = Field(default=3, ge=1, le=20)
    download_if_missing: bool = True


class PdbFetchBody(BaseModel):
    pdb_id: str = Field(min_length=1, max_length=20)
    target_name: str | None = Field(default=None, max_length=120)
    padding: float = Field(default=8.0, ge=1.0, le=30.0)


class GridPatchBody(BaseModel):
    force_center: list[float] | None = None
    force_size: list[float] | None = None
    selected_pocket: int | None = None
    pocket_method: str | None = None
    detected_pockets: list[dict[str, Any]] | None = None
    ensemble_enabled: bool | None = None
    ensemble_members: list[str] | None = None
    clear: bool = False
    use_forced_grid: bool | None = None
    forced_grid_confirmed: bool | None = None
    # Advanced receptor fields (Streamlit Setup data_editor / grid panel)
    flexible_residues: list[str] | None = None
    covalent_residue: str | None = None
    native_ligand_resname: str | None = None
    native_ligand_chain: str | None = None
    chain_mode: str | None = None
    chains: list[str] | None = None
    chain: str | None = None
    require_cofactors: bool | None = None
    padding: float | None = None
    retain_heterogens: bool | None = None
    # Explicit receptor-preparation policy (see
    # docking_pro.pipeline.prep_policy.ReceptorPrepPolicy). Omitted fields fall
    # back to the workflow defaults, then to the legacy retain_heterogens flag.
    prep_waters: str | None = None
    prep_ions: str | None = None
    prep_cofactors: str | None = None
    # One switch for "this is a metalloprotein": expands to prep_ions=keep and
    # prep_cofactors=keep in ReceptorPrepPolicy.from_config, below the explicit
    # per-category keys so those still win where they are set.
    prep_keep_metals_and_cofactors: bool | None = None
    prep_ph: float | None = None
    prep_rebuild_missing_loops: bool | None = None
    prep_complete_side_chains: bool | None = None


class StructurePreviewBody(BaseModel):
    smiles: str = Field(default="", max_length=10000)
    name: str = ""
    source: str | None = Field(default=None, max_length=40)
    pubchem_cid: int | None = Field(default=None, ge=1)
    large: bool = False


class StereoBody(BaseModel):
    base_name: str = Field(min_length=1, max_length=120)
    smiles: str = Field(min_length=1)
    max_isomers: int = Field(default=16, ge=2, le=64)
    persist: bool = True


class TautomerPreviewBody(BaseModel):
    base_name: str = Field(min_length=1, max_length=120)
    smiles: str = Field(min_length=1)
    max_tautomers: int = Field(default=3, ge=1, le=8)


class TautomerApplyBody(BaseModel):
    rows: list[dict[str, str]] = Field(min_length=1)


class CacheClearBody(BaseModel):
    ligand_ids: list[str] | None = None
    all: bool = False
    clear_input: bool = True
    clear_docked: bool = True
    clear_csv_rows: bool = True


class RedockBody(BaseModel):
    dock_cfg: dict[str, Any] | None = None
    download_if_missing: bool = True


class ChecklistBody(BaseModel):
    ref_ligand_name: str | None = None
    ref_ligand_smiles: str | None = None
    download_if_missing: bool = True


class EnantiomerPairBody(BaseModel):
    base_name: str = Field(min_length=1, max_length=120)
    smiles: str = Field(min_length=1)
    persist: bool = False
    active: bool = False
    overwrite: bool = False


class PubChemLookupBody(BaseModel):
    query: str = Field(min_length=1, max_length=200)


class LigandAddEntry(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    smiles: str = Field(min_length=1, max_length=10000)
    source: str | None = Field(default=None, max_length=40)
    pubchem_cid: int | None = Field(default=None, ge=1)


class LigandValidateAddBody(BaseModel):
    entries: list[LigandAddEntry] = Field(min_length=1, max_length=100)


class LigandSmilesEditBody(BaseModel):
    smiles: str = Field(min_length=1, max_length=10000)


def register_setup_ligands_routes(router: APIRouter, *, auth_fn) -> None:
    """Attach Prompt-2 Setup/Ligands endpoints to ``router``.

    ``auth_fn`` is the workspace ``_auth`` helper (API key + workspace gate).
    """

    @router.get("/stations/{station_id}/setup/capabilities")
    def setup_capabilities(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        tm = get_tier_manager()
        limits = get_limits()
        return {
            "station_id": station_id,
            "tier": tm.tier.value if hasattr(tm.tier, "value") else str(tm.tier),
            "pocket_engines": list(limits.pocket_engines),
            "max_ensemble_frames": int(limits.max_ensemble_frames),
            "features": {
                "p2rank": tm.is_feature_enabled(Feature.P2RANK),
                "ensemble": tm.is_feature_enabled(Feature.ENSEMBLE_DOCKING),
                "library_presets": tm.is_feature_enabled(Feature.LIBRARY_PRESETS),
                "stereoisomer_enum": tm.is_feature_enabled(Feature.STEREOISOMER_ENUM),
                "tautomer_enum": tm.is_feature_enabled(Feature.TAUTOMER_ENUM),
            },
        }

    @router.post("/stations/{station_id}/receptors/fetch")
    def fetch_receptor(
        station_id: str,
        body: PdbFetchBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        """Fetch and validate one RCSB structure before activating its config."""
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        pdb_id = body.pdb_id.strip().upper()
        if not _PDB_ID_RE.fullmatch(pdb_id):
            raise AreneError("E2003", detail=f"PDB ID {pdb_id!r} is not four characters")
        target = _safe_target_name(body.target_name, fallback=f"PDB_{pdb_id}")

        with active_station_context(station_id):
            clear_paths_cache()
            candidate = rel("proteins", "raw", f"{pdb_id}.pdb")
            existed_before = candidate.is_file()
            from docking_pro.pipeline.protein_prep import download_pdb

            try:
                pdb_path = Path(download_pdb(pdb_id))
            # One code for "we could not get the file from RCSB", whatever the
            # transport said: the user's next move is the same (proxy, firewall,
            # offline — or upload the file instead), and support would rather be
            # told E2002 than told to tell apart a 502 from a 504. Which
            # exception it was stays in the detail, and so in the log.
            except requests.HTTPError as exc:
                status = exc.response.status_code if exc.response is not None else None
                if status == 404:
                    raise AreneError(
                        "E2004", detail=f"RCSB has no PDB entry {pdb_id}", pdb_id=pdb_id
                    ) from exc
                raise AreneError(
                    "E2002",
                    detail=f"RCSB answered HTTP {status or 'error'} for PDB {pdb_id}",
                    pdb_id=pdb_id,
                ) from exc
            except requests.Timeout as exc:
                raise AreneError(
                    "E2002", detail=f"RCSB timed out fetching PDB {pdb_id}", pdb_id=pdb_id
                ) from exc
            except requests.ConnectionError as exc:
                raise AreneError(
                    "E2002",
                    detail=f"No network while fetching PDB {pdb_id}: {exc}",
                    pdb_id=pdb_id,
                ) from exc
            except requests.RequestException as exc:
                raise AreneError(
                    "E2002",
                    detail=f"Network error fetching PDB {pdb_id}: {type(exc).__name__}",
                    pdb_id=pdb_id,
                ) from exc
            except OSError as exc:
                raise AreneError(
                    "E2005",
                    detail=f"Could not store PDB {pdb_id} in this station: {exc}",
                    pdb_id=pdb_id,
                ) from exc

            from docking_pro.validation.pdb_validator import validate_pdb_file

            validation = validate_pdb_file(pdb_path)
            if not validation.ok:
                if not existed_before:
                    pdb_path.unlink(missing_ok=True)
                raise AreneError(
                    "E2006",
                    detail=f"RCSB returned an unusable PDB for {pdb_id}: {validation.message}",
                    pdb_id=pdb_id,
                )

            metadata = _pdb_response_metadata(pdb_id, pdb_path, validation)
            master = _load_master(station_id)
            receptors = dict(master.get("receptors") or {})
            previous = receptors.get(target)
            entry = dict(previous) if isinstance(previous, dict) else {}
            for stale_key in (
                "custom_pdb_path",
                "ensemble_enabled",
                "ensemble_members",
                "force_center",
                "force_size",
                "selected_pocket",
                "pocket_method",
                "detected_pockets",
            ):
                entry.pop(stale_key, None)
            entry.update(
                {
                    "pdb_id": pdb_id,
                    "active": True,
                    "source": "rcsb",
                    "padding": float(body.padding),
                }
            )
            receptors[target] = entry
            master["receptors"] = receptors
            _save_master(master, station_id)
            return {
                "station_id": station_id,
                "target": target,
                "pdb_id": pdb_id,
                "pdb_path": str(pdb_path),
                **metadata,
                "receptor": entry,
                "master": master,
            }

    @router.post("/stations/{station_id}/receptors/{target}/pockets/detect")
    def detect_pockets_route(
        station_id: str,
        target: str,
        body: PocketDetectBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        method = (body.method or "fpocket").strip().lower()
        if method == "p2rank":
            _require_feature(Feature.P2RANK, "P2Rank pocket detection")
        with active_station_context(station_id):
            clear_paths_cache()
            master = _load_master(station_id)
            entry = _receptor_entry(master, target)
            pdb_path = _resolve_pdb_for_pockets(target, entry, download=body.download_if_missing)
            padding = float(body.padding if body.padding is not None else entry.get("padding", 6.0))
            from docking_pro.pipeline.pocket_detection import detect_pockets, rank_pockets_for_config

            try:
                pockets = detect_pockets(
                    pdb_path,
                    method=method,
                    padding=padding,
                    top_n=body.top_n,
                )
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            except FileNotFoundError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except RuntimeError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            ranked, selection_required = rank_pockets_for_config(
                pockets, entry, pdb_path=pdb_path
            )
            recommended = next((p for p in ranked if p.get("recommended")), None)
            return {
                "station_id": station_id,
                "target": target,
                "method": method,
                "pdb_path_used": str(pdb_path),
                "pockets": ranked,
                "selection_required": selection_required,
                "recommended_pocket_id": None if recommended is None else recommended.get("pocket_id"),
            }

    @router.patch("/stations/{station_id}/receptors/{target}/grid")
    def patch_grid(
        station_id: str,
        target: str,
        body: GridPatchBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        with active_station_context(station_id):
            clear_paths_cache()
            master = _load_master(station_id)
            receptors = dict(master.get("receptors") or {})
            entry = _receptor_entry(master, target)

            if body.clear:
                for key in (
                    "force_center",
                    "force_size",
                    "selected_pocket",
                    "pocket_method",
                    "forced_grid_confirmed",
                    "use_forced_grid",
                ):
                    entry.pop(key, None)
            elif body.use_forced_grid is False:
                # 14#5: "Use forced grid" off wins over a selected pocket; the
                # pipeline keys on force_center/force_size being present.
                for key in ("force_center", "force_size", "selected_pocket", "pocket_method"):
                    entry.pop(key, None)
            elif (
                body.selected_pocket is not None
                and body.detected_pockets
                and body.force_center is None
                and body.force_size is None
            ):
                # Apply a detected pocket. A request that also types a box is a
                # manual edit (14#5) and is handled below.
                chosen = next(
                    (
                        p
                        for p in body.detected_pockets
                        if int(p.get("pocket_id", -1)) == int(body.selected_pocket)
                    ),
                    None,
                )
                if chosen is None:
                    raise HTTPException(status_code=400, detail="selected_pocket not in detected_pockets")
                center = list(chosen.get("center") or [])
                size = list(chosen.get("size") or [])
                if len(center) != 3 or len(size) != 3:
                    raise HTTPException(status_code=400, detail="Pocket center/size must be length-3")
                entry["force_center"] = [float(v) for v in center]
                entry["force_size"] = [float(v) for v in size]
                entry["selected_pocket"] = int(body.selected_pocket)
                entry["pocket_method"] = body.pocket_method or chosen.get("method") or "fpocket"
                entry["detected_pockets"] = body.detected_pockets
            else:
                manual_box = body.force_center is not None or body.force_size is not None
                if manual_box and body.selected_pocket is None:
                    # A typed box is no longer the applied pocket's box.
                    entry.pop("selected_pocket", None)
                if body.force_center is not None:
                    if len(body.force_center) != 3:
                        raise HTTPException(status_code=400, detail="force_center must be [x,y,z]")
                    if any(abs(float(v)) > 1000 for v in body.force_center):
                        raise HTTPException(status_code=400, detail="force_center values must be within ±1000 Å")
                    entry["force_center"] = [float(v) for v in body.force_center]
                if body.force_size is not None:
                    if len(body.force_size) != 3:
                        raise HTTPException(status_code=400, detail="force_size must be [sx,sy,sz]")
                    if any(not (1.0 <= float(v) <= 200.0) for v in body.force_size):
                        raise HTTPException(status_code=400, detail="force_size values must be 1–200 Å")
                    entry["force_size"] = [float(v) for v in body.force_size]
                if body.detected_pockets is not None:
                    entry["detected_pockets"] = body.detected_pockets
                if body.selected_pocket is not None:
                    entry["selected_pocket"] = body.selected_pocket
                if body.pocket_method is not None:
                    entry["pocket_method"] = body.pocket_method
                if body.use_forced_grid is True and (
                    not entry.get("force_center") or not entry.get("force_size")
                ):
                    raise HTTPException(
                        status_code=400,
                        detail="use_forced_grid requires force_center and force_size",
                    )

            if body.ensemble_enabled is not None:
                if body.ensemble_enabled:
                    _require_feature(Feature.ENSEMBLE_DOCKING, "Ensemble docking")
                entry["ensemble_enabled"] = bool(body.ensemble_enabled)
            if body.ensemble_members is not None:
                from docking_pro.workflow.ensemble_io import ensemble_member_path

                for member in body.ensemble_members:
                    try:
                        ensemble_member_path(member)
                    except UnsafePathError as exc:
                        raise HTTPException(status_code=400, detail=str(exc)) from exc
                entry["ensemble_members"] = list(body.ensemble_members)

            if body.flexible_residues is not None:
                entry["flexible_residues"] = [
                    str(r).strip() for r in body.flexible_residues if str(r).strip()
                ]
            if body.covalent_residue is not None:
                if body.covalent_residue.strip():
                    _require_feature(Feature.COVALENT_DOCKING, "Covalent docking residue")
                entry["covalent_residue"] = str(body.covalent_residue).strip()
            if body.native_ligand_resname is not None:
                resname = str(body.native_ligand_resname).strip()
                # The name is written into the ChimeraX export script, where it
                # becomes part of an atom-spec; reject anything that is not a
                # residue name at the point it enters the config (09#1).
                if resname and not is_valid_pdb_resname(resname):
                    raise HTTPException(
                        status_code=400,
                        detail=f"native_ligand_resname is invalid: {RESNAME_FORMAT_HELP}",
                    )
                entry["native_ligand_resname"] = resname
            if body.native_ligand_chain is not None:
                entry["native_ligand_chain"] = str(body.native_ligand_chain).strip() or None
            if body.chain_mode is not None:
                mode = str(body.chain_mode).strip().lower()
                if mode not in {"single", "multi", "all"}:
                    raise HTTPException(status_code=400, detail="chain_mode must be single|multi|all")
                entry["chain_mode"] = mode
            if body.chains is not None:
                entry["chains"] = [str(c).strip() for c in body.chains if str(c).strip()]
            if body.chain is not None:
                entry["chain"] = str(body.chain).strip() or "A"
            if body.require_cofactors is not None:
                entry["require_cofactors"] = bool(body.require_cofactors)
            if body.retain_heterogens is not None:
                entry["retain_heterogens"] = bool(body.retain_heterogens)
            if body.prep_keep_metals_and_cofactors is not None:
                entry[KEEP_METALS_AND_COFACTORS_KEY] = bool(
                    body.prep_keep_metals_and_cofactors
                )
            for field_name in ("prep_waters", "prep_ions", "prep_cofactors"):
                value = getattr(body, field_name)
                if value is None:
                    continue
                token = str(value).strip().lower()
                if token not in {"keep", "remove"}:
                    raise HTTPException(
                        status_code=400, detail=f"{field_name} must be 'keep' or 'remove'"
                    )
                entry[field_name] = token
            if body.prep_ph is not None:
                ph = float(body.prep_ph)
                if not (0.0 <= ph <= 14.0):
                    raise HTTPException(status_code=400, detail="prep_ph must be 0–14")
                entry["prep_ph"] = ph
            if body.prep_rebuild_missing_loops is not None:
                entry["prep_rebuild_missing_loops"] = bool(body.prep_rebuild_missing_loops)
            if body.prep_complete_side_chains is not None:
                entry["prep_complete_side_chains"] = bool(body.prep_complete_side_chains)
            if body.padding is not None:
                pad = float(body.padding)
                if not (1.0 <= pad <= 30.0):
                    raise HTTPException(status_code=400, detail="padding must be 1–30 Å")
                entry["padding"] = pad

            if body.use_forced_grid is True or body.forced_grid_confirmed is True:
                entry["use_forced_grid"] = True
                entry["forced_grid_confirmed"] = True
            elif body.use_forced_grid is False or body.forced_grid_confirmed is False:
                entry["use_forced_grid"] = False
                entry.pop("forced_grid_confirmed", None)

            size_to_check = entry.get("force_size")
            if size_to_check:
                from docking_pro.pipeline.grid_box import oversized_grid_error

                message = oversized_grid_error(target, size_to_check, entry)
                if message:
                    raise HTTPException(status_code=400, detail=message)

            receptors[target] = entry
            master["receptors"] = receptors
            _save_master(master, station_id)
            return {"station_id": station_id, "target": target, "receptor": entry, "master": master}

    @router.post("/stations/{station_id}/receptors/{target}/upload")
    async def upload_receptor(
        station_id: str,
        target: str,
        kind: str = Form(default="structure"),
        file: UploadFile = File(...),
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        kind_norm = (kind or "structure").strip().lower()
        max_bytes = (
            ensemble_zip_max_bytes()
            if kind_norm == "ensemble"
            else receptor_upload_max_bytes()
        )
        label = "Ensemble ZIP" if kind_norm == "ensemble" else "Receptor upload"
        raw = await read_upload_capped(file, max_bytes=max_bytes, label=label)
        if not raw:
            raise HTTPException(status_code=400, detail="Empty upload")
        filename = file.filename or "upload.pdb"
        target = _safe_target_name(target, fallback="Custom_Receptor")

        validation = None
        if kind_norm == "structure":
            validation = _validate_pdb_bytes(raw, filename)
            if not validation.ok:
                raise HTTPException(status_code=400, detail=validation.message)
        elif kind_norm != "ensemble":
            raise HTTPException(status_code=400, detail="kind must be 'structure' or 'ensemble'")

        with active_station_context(station_id):
            clear_paths_cache()
            master = _load_master(station_id)
            receptors = dict(master.get("receptors") or {})
            previous = receptors.get(target)
            if previous is not None and not isinstance(previous, dict):
                raise HTTPException(status_code=400, detail=f"Invalid receptor entry for '{target}'")
            entry = dict(previous or {})

            if kind_norm == "ensemble":
                _require_feature(Feature.ENSEMBLE_DOCKING, "Ensemble docking")
                from docking_pro.workflow.ensemble_io import extract_ensemble_zip

                try:
                    members = extract_ensemble_zip(raw, target)
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                limits = get_limits()
                if len(members) > int(limits.max_ensemble_frames):
                    raise HTTPException(
                        status_code=400,
                        detail=f"Ensemble exceeds tier limit of {limits.max_ensemble_frames} frames",
                    )
                entry["ensemble_enabled"] = True
                entry["ensemble_members"] = members
                receptors[target] = entry
                master["receptors"] = receptors
                _save_master(master, station_id)
                return {
                    "station_id": station_id,
                    "target": target,
                    "ensemble_members": members,
                    "master": master,
                }

            from docking_pro.pipeline.protein_prep import save_uploaded_receptor

            try:
                path = save_uploaded_receptor(raw, filename, target_name=target)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            for stale_key in (
                "pdb_id",
                "ensemble_enabled",
                "ensemble_members",
                "force_center",
                "force_size",
                "selected_pocket",
                "pocket_method",
                "detected_pockets",
            ):
                entry.pop(stale_key, None)
            entry["custom_pdb_path"] = path
            entry["source"] = "upload"
            entry["active"] = True
            entry.setdefault("padding", 8.0)
            # Custom uploads often include edited residues / cofactors — keep them by default.
            if "retain_heterogens" not in entry:
                entry["retain_heterogens"] = True
            receptors[target] = entry
            master["receptors"] = receptors
            _save_master(master, station_id)
            return {
                "station_id": station_id,
                "target": target,
                "custom_pdb_path": path,
                "atom_count": int(validation.atom_count),
                "chain_ids": list(validation.chain_ids or []),
                "retain_heterogens": entry.get("retain_heterogens"),
                KEEP_METALS_AND_COFACTORS_KEY: entry.get(KEEP_METALS_AND_COFACTORS_KEY),
                "master": master,
            }

    @router.post("/stations/{station_id}/receptors/{target}/validate/redocking")
    def run_redocking(
        station_id: str,
        target: str,
        body: RedockBody | None = None,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        payload = body or RedockBody()
        with active_station_context(station_id):
            clear_paths_cache()
            master = _load_master(station_id)
            entry = _receptor_entry(master, target)
            from docking_pro.validation.receptor_validation import (
                save_redocking_result,
                validate_target_redocking,
            )

            # validate_target_redocking runs in its own cancel scope; it must
            # not clear a running docking job's cancel state (04#8, 06#11).
            try:
                result = validate_target_redocking(
                    target,
                    entry,
                    dock_cfg=payload.dock_cfg,
                    download_if_missing=payload.download_if_missing,
                    workflow=master.get("workflow") if isinstance(master.get("workflow"), dict) else {},
                    library_ligands=master.get("ligands") or {},
                )
            except Exception as exc:
                logger.exception("Redocking validation failed for %s", target)
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            save_redocking_result(result)
            return result.to_dict()

    @router.get("/stations/{station_id}/receptors/{target}/validate/redocking")
    def get_redocking(
        station_id: str,
        target: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.validation.receptor_validation import load_redocking_result

            result = load_redocking_result(target)
            return {"result": result.to_dict() if result else None}

    @router.post("/stations/{station_id}/receptors/{target}/validate/checklist")
    def run_validation_checklist(
        station_id: str,
        target: str,
        body: ChecklistBody | None = None,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        """Full Setup validation checklist (PDB, grid, flex, optional RMSD/contacts)."""
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        payload = body or ChecklistBody()
        with active_station_context(station_id):
            clear_paths_cache()
            master = _load_master(station_id)
            entry = _receptor_entry(master, target)
            from docking_pro.pipeline.config_utils import get_smiles
            from docking_pro.validation.receptor_validation import (
                format_report_text,
                load_redocking_result,
                suggest_ref_ligand,
                validate_receptor,
            )

            ref_name = (payload.ref_ligand_name or "").strip() or None
            ref_smiles = (payload.ref_ligand_smiles or "").strip() or None
            if not ref_name:
                ref_name, ref_smiles = suggest_ref_ligand(target, master.get("ligands"))
            elif not ref_smiles:
                ref_smiles = get_smiles((master.get("ligands") or {}).get(ref_name, ""))
            try:
                report = validate_receptor(
                    target,
                    entry,
                    ref_ligand_name=ref_name,
                    ref_ligand_smiles=ref_smiles,
                    download_if_missing=payload.download_if_missing,
                    ligands=master.get("ligands") or {},
                )
            except Exception as exc:
                logger.exception("Validation checklist failed for %s", target)
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            data = report.to_dict()
            data["text"] = format_report_text(report)
            data["ref_ligand_name"] = ref_name
            redock = load_redocking_result(target)
            data["redocking"] = redock.to_dict() if redock else None
            return data

    @router.post("/stations/{station_id}/ligands/upload/structures")
    async def upload_structures(
        station_id: str,
        file: UploadFile = File(...),
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        raw = await read_upload_capped(
            file, max_bytes=generic_upload_max_bytes(), label="Ligand structure upload"
        )
        filename = file.filename or "library.sdf"
        suffix = Path(filename).suffix.lower()
        if suffix not in {".sdf", ".mol", ".mol2"}:
            raise HTTPException(status_code=400, detail="Upload an .sdf, .mol, or .mol2 file")
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.shared.ligands import (
                STRUCTURE_PARSE_FAILED,
                merge_structure_imports,
                parse_structure_bytes,
            )

            try:
                imported, errors, drop_keys = parse_structure_bytes(raw, filename)
            except Exception as exc:
                logger.warning("Structure upload parse failed: %s", exc)
                # STRUCTURE_PARSE_FAILED stays for the Streamlit UI, which has no
                # catalogue; here the code carries the same advice.
                raise AreneError(
                    "E2020", detail=f"{STRUCTURE_PARSE_FAILED} ({filename}: {exc})"
                ) from exc
            master = _load_master(station_id)
            ligands = merge_structure_imports(dict(master.get("ligands") or {}), imported, drop_keys)
            master["ligands"] = ligands
            _save_master(master, station_id)
            return {
                "station_id": station_id,
                "imported": imported,
                "errors": errors,
                "drop_keys": drop_keys,
                "added": len(imported),
                "master": master,
            }

    @router.post("/stations/{station_id}/ligands/pubchem/lookup")
    def lookup_pubchem_ligand(
        station_id: str,
        body: PubChemLookupBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        from docking_pro.integrations.pubchem import (
            PubChemMalformedResponse,
            PubChemNotFound,
            PubChemRateLimited,
            PubChemUnavailable,
            lookup_compound,
        )

        try:
            compound = lookup_compound(body.query)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except PubChemNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PubChemRateLimited as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except PubChemUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except PubChemMalformedResponse as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {"station_id": station_id, **compound.to_dict()}

    @router.post("/stations/{station_id}/ligands/validate-add")
    def validate_add_ligands(
        station_id: str,
        body: LigandValidateAddBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        """Atomically validate, canonicalize, and add active ligands."""
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        from docking_pro.validation.smiles_validator import validate_smiles

        prepared: list[tuple[LigandAddEntry, str]] = []
        invalid: list[dict[str, str]] = []
        seen_names: set[str] = set()
        duplicate_names: list[str] = []
        for entry in body.entries:
            name = entry.name.strip()
            if not name:
                invalid.append({"name": entry.name, "message": "Ligand name cannot be empty."})
                continue
            try:
                validate_path_component(name, kind="ligand name")
            except UnsafePathError as exc:
                invalid.append({"name": name, "message": str(exc)})
                continue
            if name in seen_names:
                duplicate_names.append(name)
            seen_names.add(name)
            result = validate_smiles(entry.smiles)
            if not result.ok or not result.canonical_smiles:
                invalid.append({"name": name, "message": result.message})
            else:
                prepared.append((entry, result.canonical_smiles))
        if invalid:
            raise HTTPException(
                status_code=400,
                detail={"message": "One or more ligand names or SMILES are invalid.", "invalid": invalid},
            )

        with active_station_context(station_id):
            clear_paths_cache()
            master = _load_master(station_id)
            ligands = dict(master.get("ligands") or {})
            duplicate_names.extend(name for name in seen_names if name in ligands)

            canonical_existing: dict[str, list[str]] = {}
            for existing_name, raw in ligands.items():
                existing_smiles = (
                    raw if isinstance(raw, str) else str((raw or {}).get("smiles") or "")
                )
                result = validate_smiles(existing_smiles)
                if result.ok and result.canonical_smiles:
                    canonical_existing.setdefault(result.canonical_smiles, []).append(existing_name)

            duplicate_structures: list[dict[str, Any]] = []
            incoming_structures: dict[str, str] = {}
            for entry, canonical in prepared:
                name = entry.name.strip()
                matches = canonical_existing.get(canonical, [])
                if canonical in incoming_structures:
                    matches = [*matches, incoming_structures[canonical]]
                if matches:
                    duplicate_structures.append(
                        {"name": name, "matches": sorted(set(matches)), "canonical_smiles": canonical}
                    )
                incoming_structures.setdefault(canonical, name)

            if duplicate_names or duplicate_structures:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "message": "Ligand duplicates detected; nothing was saved.",
                        "duplicate_names": sorted(set(duplicate_names)),
                        "duplicate_structures": duplicate_structures,
                    },
                )

            added: list[dict[str, Any]] = []
            for entry, canonical in prepared:
                name = entry.name.strip()
                record: dict[str, Any] = {"smiles": canonical, "active": True}
                if entry.source:
                    record["source"] = entry.source.strip()
                if entry.pubchem_cid is not None:
                    record["pubchem_cid"] = entry.pubchem_cid
                ligands[name] = record
                added.append({"name": name, **record})
            master["ligands"] = ligands
            _save_master(master, station_id)
            return {
                "station_id": station_id,
                "added": added,
                "count": len(added),
                "master": master,
            }

    @router.put("/stations/{station_id}/ligands/{name}/smiles")
    def edit_ligand_smiles(
        station_id: str,
        name: str,
        body: LigandSmilesEditBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        """Change one ligand's SMILES with the same checks as validate-add (14#10).

        The SMILES is parsed and canonicalised, and refused if another ligand
        already has that structure. Every other field of the entry (active,
        warhead, source, …) is kept; a PubChem CID is dropped when the structure
        changes, because it no longer describes this molecule.
        """
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        from docking_pro.validation.smiles_validator import validate_smiles

        result = validate_smiles(body.smiles)
        if not result.ok or not result.canonical_smiles:
            raise HTTPException(
                status_code=400,
                detail={
                    "message": "One or more ligand names or SMILES are invalid.",
                    "invalid": [{"name": name, "message": result.message}],
                },
            )
        canonical = result.canonical_smiles
        with active_station_context(station_id):
            clear_paths_cache()
            master = _load_master(station_id)
            ligands = dict(master.get("ligands") or {})
            if name not in ligands:
                raise HTTPException(status_code=404, detail=f"Ligand {name!r} not found")
            raw = ligands[name]
            record: dict[str, Any] = (
                dict(raw) if isinstance(raw, dict) else {"smiles": str(raw or ""), "active": True}
            )
            old = validate_smiles(str(record.get("smiles") or ""))
            old_canonical = old.canonical_smiles if old.ok else None
            matches = []
            for other_name, other_raw in ligands.items():
                if other_name == name:
                    continue
                other_smiles = (
                    other_raw if isinstance(other_raw, str) else str((other_raw or {}).get("smiles") or "")
                )
                other = validate_smiles(other_smiles)
                if other.ok and other.canonical_smiles == canonical:
                    matches.append(other_name)
            if matches:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "message": "Ligand duplicates detected; nothing was saved.",
                        "duplicate_names": [],
                        "duplicate_structures": [
                            {"name": name, "matches": sorted(matches), "canonical_smiles": canonical}
                        ],
                    },
                )
            if canonical != old_canonical:
                record.pop("pubchem_cid", None)
                if record.get("source"):
                    record["source"] = "edited"
            record["smiles"] = canonical
            ligands[name] = record
            master["ligands"] = ligands
            _save_master(master, station_id)
            return {"station_id": station_id, "ligand": {"name": name, **record}, "master": master}

    @router.get("/stations/{station_id}/library-presets")
    def list_library_presets(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        from docking_pro.library_presets import DISCLAIMER, list_presets

        enabled = get_tier_manager().is_feature_enabled(Feature.LIBRARY_PRESETS)
        presets = []
        if enabled:
            presets = [
                {
                    "id": p.id,
                    "title": p.title,
                    "description": p.description,
                    "n_ligands": p.n_ligands,
                    "id_prefix": p.id_prefix,
                    "is_demo": p.is_demo,
                }
                for p in list_presets()
            ]
        return {
            "station_id": station_id,
            "enabled": enabled,
            "disclaimer": DISCLAIMER,
            "presets": presets,
        }

    @router.post("/stations/{station_id}/library-presets/{preset_id}/apply")
    def apply_library_preset(
        station_id: str,
        preset_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.LIBRARY_PRESETS, "Library screening presets")
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.library_presets import load_preset_ligands
            from docking_pro.shared.library_presets import merge_preset_into_library

            try:
                rows = load_preset_ligands(preset_id)
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            except (KeyError, FileNotFoundError, ValueError) as exc:
                raise HTTPException(status_code=400, detail=f"Could not load preset: {exc}") from exc
            master = _load_master(station_id)
            merged, n_added, n_skipped = merge_preset_into_library(
                dict(master.get("ligands") or {}), rows
            )
            master["ligands"] = merged
            _save_master(master, station_id)
            return {
                "station_id": station_id,
                "preset_id": preset_id,
                "added": n_added,
                "skipped": n_skipped,
                "master": master,
            }

    @router.get("/stations/{station_id}/ligands/warheads")
    def list_warheads(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        _station_guard(station_id, caller)
        from docking_pro.chemistry.warhead_presets import WARHEAD_CHOICES, WARHEAD_PRESETS

        return {
            "choices": list(WARHEAD_CHOICES),
            "presets": [
                {"name": p.name, "label": p.label, "target_residue_types": list(p.target_residue_types)}
                for p in WARHEAD_PRESETS.values()
            ],
            "covalent_enabled": get_tier_manager().is_feature_enabled(Feature.COVALENT_DOCKING),
        }

    @router.post("/stations/{station_id}/ligands/structure-preview")
    def structure_preview(
        station_id: str,
        body: StructurePreviewBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        from docking_pro.chemistry.ligand_preview import render_structure_preview

        payload = render_structure_preview(
            body.smiles,
            body.name,
            source=body.source,
            pubchem_cid=body.pubchem_cid,
            large=body.large,
        )
        payload["station_id"] = station_id
        if not payload["ok"]:
            raise HTTPException(status_code=400, detail=payload["message"] or "Could not draw this SMILES.")
        return payload

    @router.get("/stations/{station_id}/ligands/{ligand_name}/structure-preview")
    def saved_ligand_preview(
        station_id: str,
        ligand_name: str,
        large: bool = False,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        from docking_pro.chemistry.ligand_preview import (
            as_pubchem_cid,
            ligand_smiles_and_meta,
            render_structure_preview,
        )

        with active_station_context(station_id):
            clear_paths_cache()
            master = _load_master(station_id)
        ligands = master.get("ligands") or {}
        if ligand_name not in ligands:
            raise HTTPException(status_code=404, detail="Ligand not found")
        smiles, meta = ligand_smiles_and_meta(ligands[ligand_name])
        payload = render_structure_preview(
            smiles,
            ligand_name,
            source=str(meta.get("source") or "") or None,
            pubchem_cid=as_pubchem_cid(meta.get("pubchem_cid")),
            large=large,
        )
        payload["station_id"] = station_id
        if not payload["ok"]:
            raise HTTPException(status_code=400, detail=payload["message"] or "Could not draw this SMILES.")
        return payload

    @router.post("/stations/{station_id}/ligands/chemistry/enantiomer-pair")
    def enantiomer_pair(
        station_id: str,
        body: EnantiomerPairBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        from docking_pro.chemistry.enantiomer_tools import (
            format_stereocenters,
            generate_rs_enantiomer_pair,
        )

        try:
            base_name = _sanitize_ligand_name(body.base_name)
            pair = generate_rs_enantiomer_pair(base_name, body.smiles.strip())
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        rows = [
            {
                "name": pair.r_name,
                "suffix": pair.r_name[len(pair.base_name) + 1 :] if pair.r_name.startswith(pair.base_name + "_") else "R",
                "stereocenters": format_stereocenters(pair.r_chiral_centers),
                "smiles": pair.r_smiles,
            },
            {
                "name": pair.s_name,
                "suffix": pair.s_name[len(pair.base_name) + 1 :] if pair.s_name.startswith(pair.base_name + "_") else "S",
                "stereocenters": format_stereocenters(pair.s_chiral_centers),
                "smiles": pair.s_smiles,
            },
        ]
        master = None
        added = 0
        if body.persist:
            with active_station_context(station_id):
                clear_paths_cache()
                master = _load_master(station_id)
                ligands = dict(master.get("ligands") or {})
                conflicts = [n for n in (pair.r_name, pair.s_name) if n in ligands]
                if conflicts and not body.overwrite:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Already in library: {', '.join(conflicts)}",
                    )
                for row in rows:
                    ligands[row["name"]] = {
                        "smiles": row["smiles"],
                        "active": bool(body.active),
                    }
                master["ligands"] = ligands
                _save_master(master, station_id)
                added = 2
        return {
            "station_id": station_id,
            "rows": rows,
            "warnings": list(pair.warnings or []),
            "added": added,
            "master": master,
        }

    @router.post("/stations/{station_id}/ligands/csv/import")
    async def import_ligand_csv(
        station_id: str,
        file: UploadFile = File(...),
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        """Legacy Ligands-tab CSV upload — adds compounds to the library (not batch queue)."""
        import tempfile

        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        raw = await read_upload_capped(
            file, max_bytes=batch_csv_max_bytes(), label="Ligand CSV upload"
        )
        if not raw:
            raise HTTPException(status_code=400, detail="Empty CSV upload")
        suffix = Path(file.filename or "ligands.csv").suffix or ".csv"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(raw)
            tmp_path = Path(tmp.name)
        ligands: dict[str, str] = {}
        errors: list[str] = []
        warnings: list[str] = []
        added = 0
        skipped = 0
        master: dict[str, Any] = {}
        try:
            from docking_pro.batch.queue_runner import parse_ligand_csv

            with active_station_context(station_id):
                clear_paths_cache()
                ligands, errors, warnings = parse_ligand_csv(tmp_path)
                master = _load_master(station_id)
                existing = dict(master.get("ligands") or {})
                for lig_id, smiles in ligands.items():
                    if lig_id in existing:
                        skipped += 1
                        continue
                    existing[lig_id] = {"smiles": smiles, "active": True}
                    added += 1
                master["ligands"] = existing
                if added:
                    _save_master(master, station_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            tmp_path.unlink(missing_ok=True)
        return {
            "station_id": station_id,
            "added": added,
            "skipped": skipped,
            "count": len(ligands),
            "errors": errors,
            "warnings": warnings,
            "master": master,
        }

    @router.post("/stations/{station_id}/ligands/chemistry/stereoisomers")
    def expand_stereoisomers(
        station_id: str,
        body: StereoBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.STEREOISOMER_ENUM, "Stereoisomer enumeration")
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.chemistry.enantiomer_tools import enumerate_stereoisomers

            base_name = _sanitize_ligand_name(body.base_name)
            try:
                pairs = enumerate_stereoisomers(
                    base_name,
                    body.smiles.strip(),
                    body.max_isomers,
                )
            except Exception as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            entries = [{"name": name, "smiles": smiles} for name, smiles in pairs]
            master = None
            replaced: list[str] = []
            if body.persist:
                master = _load_master(station_id)
                ligands = dict(master.get("ligands") or {})
                for item in entries:
                    if item["name"] in ligands:
                        replaced.append(item["name"])
                    ligands[item["name"]] = {"smiles": item["smiles"], "active": True}
                master["ligands"] = ligands
                _save_master(master, station_id)
            return {
                "station_id": station_id,
                "entries": entries,
                "added": len(entries) if body.persist else 0,
                "replaced": replaced,
                "master": master,
            }

    @router.post("/stations/{station_id}/ligands/chemistry/tautomers/preview")
    def preview_tautomers(
        station_id: str,
        body: TautomerPreviewBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.TAUTOMER_ENUM, "Tautomer enumeration")
        from docking_pro.chemistry.tautomer_tools import enumerate_tautomers

        try:
            tautomers = enumerate_tautomers(body.smiles.strip(), max_tautomers=body.max_tautomers)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        base = body.base_name.strip()
        rows = [
            {"name": f"{base}_taut_{idx}", "smiles": smi}
            for idx, smi in enumerate(tautomers, start=1)
        ]
        return {"station_id": station_id, "rows": rows}

    @router.post("/stations/{station_id}/ligands/chemistry/tautomers/apply")
    def apply_tautomers(
        station_id: str,
        body: TautomerApplyBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.TAUTOMER_ENUM, "Tautomer enumeration")
        from docking_pro.validation.smiles_validator import validate_smiles

        with active_station_context(station_id):
            clear_paths_cache()
            master = _load_master(station_id)
            ligands = dict(master.get("ligands") or {})
            added = 0
            replaced: list[str] = []
            for row in body.rows:
                raw_name = str(row.get("name") or "").strip()
                smiles = str(row.get("smiles") or "").strip()
                if not raw_name and not smiles:
                    continue
                name = _sanitize_ligand_name(raw_name)
                result = validate_smiles(smiles)
                if not result.ok or not result.canonical_smiles:
                    raise HTTPException(status_code=400, detail=result.message)
                if name in ligands:
                    replaced.append(name)
                ligands[name] = {"smiles": result.canonical_smiles, "active": True}
                added += 1
            master["ligands"] = ligands
            _save_master(master, station_id)
            return {
                "station_id": station_id,
                "added": added,
                "replaced": replaced,
                "master": master,
            }

    @router.get("/stations/{station_id}/ligands/{ligand_id}/cache")
    def ligand_cache_preview(
        station_id: str,
        ligand_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.workflow.cache_manager import find_ligand_cache_files

            ligand_id = _sanitize_ligand_name(ligand_id)
            return {"station_id": station_id, "ligand_id": ligand_id, "entries": find_ligand_cache_files(ligand_id)}

    @router.post("/stations/{station_id}/ligands/cache/clear")
    def clear_cache(
        station_id: str,
        body: CacheClearBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        if not (body.clear_input or body.clear_docked or body.clear_csv_rows):
            raise HTTPException(status_code=400, detail="Select at least one cache category")
        with active_station_context(station_id):
            clear_paths_cache()
            master = _load_master(station_id)
            library_ids = sorted((master.get("ligands") or {}).keys())
            if body.all:
                targets = library_ids
            else:
                targets = [
                    _sanitize_ligand_name(str(x)) for x in (body.ligand_ids or []) if str(x).strip()
                ]
            if not targets:
                raise HTTPException(status_code=400, detail="No ligands selected")
            from docking_pro.workflow.cache_manager import clear_ligand_cache, sweep_ligand_meta_files

            manifest: list[dict[str, Any]] = []
            errors: list[str] = []
            for ligand_name in targets:
                cleared, errs = clear_ligand_cache(
                    ligand_name,
                    clear_input=body.clear_input,
                    clear_docked=body.clear_docked,
                    clear_csv_rows=body.clear_csv_rows,
                )
                for item in cleared:
                    manifest.append({**item, "ligand": ligand_name})
                errors.extend(errs)
            leftover_meta: list[str] = []
            if body.clear_input:
                extra, extra_errs, leftover_meta = sweep_ligand_meta_files(
                    library_names=set(library_ids),
                    clear_names=set(targets),
                )
                manifest.extend(extra)
                errors.extend(extra_errs)
            return {
                "station_id": station_id,
                "cleared": manifest,
                "errors": errors,
                "ligand_count": len(targets),
                "leftover_meta": leftover_meta,
            }

    @router.get("/stations/{station_id}/archive/preview")
    def archive_preview(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.workflow.cache_manager import find_archivable_results

            return {"station_id": station_id, "files": find_archivable_results()}

    @router.post("/stations/{station_id}/archive/start-fresh")
    def start_fresh(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        # ``rbac_enforced`` survives a downgrade or lapse (#140/#160); the tier
        # alone does not, so ``api_rbac_active()`` is not sufficient here.
        if caller is not None and (
            api_rbac_active() or getattr(caller, "rbac_enforced", False)
        ):
            role = caller.role
            if not (
                has_permission(role, Permission.DELETE_STATIONS)
                or has_permission(role, Permission.VIEW_AUDIT_TRAIL)
            ):
                raise HTTPException(
                    status_code=403,
                    detail="Start Fresh requires Manager or Admin role",
                )
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.workflow.cache_manager import archive_previous_results

            name, archive_dir, manifest = archive_previous_results()
            return {
                "station_id": station_id,
                "archive_name": name,
                "archive_dir": str(archive_dir),
                "manifest": manifest,
            }
