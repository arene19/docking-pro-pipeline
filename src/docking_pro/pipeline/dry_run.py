"""Pipeline dry-run validation (config, PDB, grid box, flex residues)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from Bio.PDB import PDBParser

from docking_pro.chemistry.warhead_presets import validate_warhead_name
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.paths import is_safe_path_component, rel
from docking_pro.pipeline.config_utils import (
    active_ligand_names,
    active_receptor_names,
    is_active,
    ligands_to_smiles_dict,
)
from docking_pro.pipeline.covalent_prep import stored_ligand_warhead, validate_covalent_residue
from docking_pro.workflow.ensemble_io import list_configured_ensemble_members
from docking_pro.pipeline.grid_box import oversized_grid_error, resolve_docking_box
from docking_pro.pipeline.prep_policy import (
    PRO_ACTIVATION_HINT,
    STEREOISOMER_ENUM_TIER_MESSAGE,
    TAUTOMER_ENUM_TIER_MESSAGE,
    ReceptorPrepPolicy,
)
from docking_pro.pipeline.protein_prep import (
    download_pdb,
    normalize_chain_selection,
    receptor_basename,
)
from docking_pro.pipeline.receptor_paths import resolve_custom_receptor_pdb
from docking_pro.workflow.pharmacophore_filter import is_valid_residue_token, parse_required_residues

logger = get_logger(__name__)

_FLEX_TOKEN = re.compile(r"^([A-Za-z0-9]):(\d+)$")
_HBOND_CHAIN_TOKEN = re.compile(r"^([A-Za-z0-9]+):(\d+)$")
_HBOND_RESNAME_TOKEN = re.compile(r"^([A-Za-z]{3})(\d+)$")


@dataclass
class DryRunResult:
    errors: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _unparseable_pdb_error(pdb_path: Path, exc: Exception) -> str:
    """One wording for a PDB that Biopython cannot read (06#12).

    The grid-box call in ``validate_pipeline_config`` already reports a bad file
    as a validation error; these parses used to raise straight out of dry-run,
    so the same file crashed the validate and submit routes with a 500 and the
    CLI preflight with a traceback.
    """
    return (
        f"Could not parse PDB {pdb_path.name} — {exc}. "
        "The file is truncated or malformed; re-download or re-export it."
    )


def _validate_flex_residues(raw_pdb: Path, flex_list: list[str]) -> list[str]:
    errors: list[str] = []
    if not flex_list:
        return errors
    if not raw_pdb.exists():
        errors.append(f"Cannot validate flexible residues — PDB not found: {raw_pdb.name}")
        return errors
    parser = PDBParser(QUIET=True)
    try:
        structure = parser.get_structure("x", str(raw_pdb))
    except Exception as exc:  # 06#12
        errors.append(_unparseable_pdb_error(raw_pdb, exc))
        return errors
    for token in flex_list:
        match = _FLEX_TOKEN.match(str(token).strip())
        if not match:
            errors.append(f"Invalid flexible residue token: {token!r} (use chain:resnum e.g. A:217)")
            continue
        chain_id, resnum = match.group(1), int(match.group(2))
        found = False
        for model in structure:
            if chain_id not in model:
                continue
            for residue in model[chain_id]:
                if residue.id[1] == resnum:
                    found = True
                    break
        if not found:
            errors.append(f"Flexible residue {token} not found in {raw_pdb.name}")
    return errors


def _validate_required_hbond_residues(raw_pdb: Path, required_residues: list[str]) -> list[str]:
    """Validate that chain:resnum pharmacophore tokens exist in the receptor.

    Token *format* is validated once globally (see ``validate_pipeline_config``);
    this only checks per-receptor residue *existence* for well-formed
    ``chain:resnum`` tokens (``RESNAME``+resnum tokens can't be verified without
    a chain and are accepted as-is). ``workflow.required_hbond_residues`` is
    only enforced *after* a full docking + PLIP run (see the post-dock filter
    in ``orchestrator.py``), so a chain:resnum token that doesn't exist in the
    receptor would otherwise silently drop every ligand only after paying the
    full docking cost (P3-004).
    """
    errors: list[str] = []
    if not required_residues or not raw_pdb.exists():
        return errors

    parser = PDBParser(QUIET=True)
    try:
        structure = parser.get_structure("x", str(raw_pdb))
    except Exception as exc:  # 06#12
        errors.append(_unparseable_pdb_error(raw_pdb, exc))
        return errors

    for token in required_residues:
        raw_token = token.strip()
        chain_match = _HBOND_CHAIN_TOKEN.match(raw_token)
        resname_match = _HBOND_RESNAME_TOKEN.match(raw_token)
        if chain_match:
            chain_id, resnum = chain_match.group(1), int(chain_match.group(2))
            found = False
            for model in structure:
                if chain_id not in model:
                    continue
                for residue in model[chain_id]:
                    if residue.id[1] == resnum:
                        found = True
                        break
            if not found:
                errors.append(
                    f"required_hbond_residues token {token!r} not found in {raw_pdb.name} "
                    f"(no residue at chain {chain_id}, resnum {resnum})."
                )
            continue
        if resname_match:
            resname, resnum = resname_match.group(1).upper(), int(resname_match.group(2))
            found = False
            for model in structure:
                for chain in model:
                    for residue in chain:
                        if residue.get_resname().strip().upper() == resname and residue.id[1] == resnum:
                            found = True
                            break
                    if found:
                        break
            if not found:
                errors.append(
                    f"required_hbond_residues token {token!r} not found in {raw_pdb.name} "
                    f"(no {resname} residue numbered {resnum})."
                )
    return errors


def detect_disconnected_salt_smiles(smiles: str) -> bool:
    """Return True when SMILES contains multiple disconnected fragments (e.g. salts)."""
    from rdkit import Chem

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return False
    return len(Chem.GetMolFrags(mol)) > 1


def detect_metal_ions_in_pdb(pdb_path: Path, chain_ids: list[str] | None = None) -> list[str]:
    """Return residue tokens (e.g. A:ZN:301) for metal ions that will be stripped during prep."""
    metal_elements = {"ZN", "MG", "CA", "FE", "MN", "CU", "CO", "NI", "CD", "HG", "NA", "K"}
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure("x", str(pdb_path))
    hits: list[str] = []
    for model in structure:
        for chain in model:
            if chain_ids is not None and chain.id not in chain_ids:
                continue
            for residue in chain:
                resname = residue.get_resname().strip().upper()
                if resname in metal_elements or any(atom.element.upper() in {"ZN", "MG", "FE", "CA", "MN", "CU"} for atom in residue):
                    hits.append(f"{chain.id}:{resname}:{residue.id[1]}")
    return hits


def _report_metal_ions(
    result: DryRunResult,
    *,
    label: str,
    pdb_path: Path,
    chain_ids: list[str] | None,
    target_info: dict,
    workflow: dict | None = None,
) -> None:
    """Hard-fail metals only when the prep policy will strip them; otherwise warn.

    Reads the resolved :class:`~docking_pro.pipeline.prep_policy.ReceptorPrepPolicy`
    rather than the raw ``retain_heterogens`` flag, so a receptor that keeps
    ions through the new per-category setting is not rejected here.
    """
    if not pdb_path.exists():
        return
    try:
        metals = detect_metal_ions_in_pdb(pdb_path, chain_ids)
    except Exception as exc:  # 06#12
        # Reported, never swallowed: an empty list here would pass a
        # metalloprotein through as if it held no ions.
        result.errors.append(f"{label}: {_unparseable_pdb_error(pdb_path, exc)}")
        return
    if not metals:
        return
    metal_list = ", ".join(metals[:5])
    policy = ReceptorPrepPolicy.from_config(target_info, workflow)
    if policy.ions == "keep":
        result.messages.append(
            f"{label}: metalloprotein ions detected ({metal_list}) — "
            "the receptor preparation policy keeps ions, so they will be retained during prep."
        )
        return
    result.errors.append(
        f"{label}: metalloprotein ions detected ({metal_list}) — "
        "the receptor preparation policy removes ions. Set ion handling to 'keep' for "
        "this target (or upload a custom prepared receptor) before docking a metalloprotein."
    )


def _covalent_vinardo_requested(dock_cfg: dict) -> bool:
    """True when a covalent run would need Vinardo, directly or via consensus."""
    from docking_pro.pipeline.consensus import resolve_consensus_settings

    try:
        settings = resolve_consensus_settings(dock_cfg)
    except ValueError:
        return str(dock_cfg.get("scoring_engine", "vina")).lower().strip() == "vinardo"
    return "vinardo" in settings.run_engines


def _check_scoring_consensus(result: DryRunResult, dock_cfg: dict, tier_manager) -> None:
    """Validate the scoring function and consensus settings before a run starts.

    Reports the extra dock cost as a message rather than an error: consensus is
    a deliberate trade, but the user should see the multiplier before starting.
    """
    from docking_pro.pipeline.consensus import resolve_consensus_settings

    try:
        settings = resolve_consensus_settings(dock_cfg)
    except ValueError as exc:
        result.errors.append(str(exc))
        return

    allowed = tier_manager.limits.scoring_engines
    for engine in settings.run_engines:
        if engine == "gnina":
            continue  # GNINA has its own availability check above.
        if engine not in allowed:
            result.errors.append(
                f"Scoring engine '{engine}' requires Pro tier. {PRO_ACTIVATION_HINT}"
            )

    if settings.enabled:
        if not tier_manager.is_feature_enabled(Feature.CONSENSUS_SCORING):
            result.errors.append(
                f"Consensus scoring requires Pro tier. {PRO_ACTIVATION_HINT}"
            )
        else:
            result.messages.append(
                f"Consensus scoring: {len(settings.run_engines)} scoring functions "
                f"({', '.join(settings.run_engines)}) by {settings.method} — roughly "
                f"{settings.cost_multiplier()}x the dock time of a single-engine run."
            )

    try:
        from docking_pro.chemistry.ensemble_tools import normalize_ensemble_aggregation

        normalize_ensemble_aggregation(dock_cfg.get("ensemble_scoring"))
    except ValueError as exc:
        result.errors.append(str(exc))


def validate_pipeline_config(
    config: dict,
    *,
    download_missing_pdb: bool = True,
    enable_flexible: bool | None = None,
) -> DryRunResult:
    """Validate an active docking configuration without running Vina."""
    result = DryRunResult()
    ligand_dict = config.get("ligands", {})
    receptors_dict = config.get("receptors", {})

    flat_ligands = ligands_to_smiles_dict(ligand_dict, active_only=True)
    workflow_cfg = config.get("workflow") or {}
    active_receptors = {
        name: info
        for name, info in receptors_dict.items()
        if is_active(info, default=True)
    }

    required_hbond_residues = parse_required_residues(workflow_cfg.get("required_hbond_residues"))
    use_flexible = (
        bool(enable_flexible)
        if enable_flexible is not None
        else bool(workflow_cfg.get("run_enable_flexible", True))
    )
    if required_hbond_residues:
        format_errors = [
            f"Invalid required_hbond_residues token {token!r}: use 'chain:resnum' "
            "(e.g. A:217) or resname+resnum (e.g. ASP217)."
            for token in required_hbond_residues
            if not is_valid_residue_token(token)
        ]
        result.errors.extend(format_errors)

    if not ligand_dict:
        result.errors.append("No ligands defined in configuration.")
    elif not flat_ligands:
        result.errors.append("No active ligands found in configuration (all filtered or inactive)")
    else:
        result.messages.append(f"{len(flat_ligands)} active ligand(s) detected.")
        allow_desalt = bool(workflow_cfg.get("allow_desalt", True))
        for name, smiles in flat_ligands.items():
            if detect_disconnected_salt_smiles(smiles) and not allow_desalt:
                result.errors.append(
                    f"Ligand {name}: disconnected salt/counter-ion SMILES detected. "
                    "Enable workflow.allow_desalt: true to dock the largest organic fragment only."
                )
            elif detect_disconnected_salt_smiles(smiles):
                result.messages.append(
                    f"Ligand {name}: salt SMILES will be reduced to the largest organic fragment."
                )

    for name in [*flat_ligands, *active_receptors]:
        if not is_safe_path_component(name):
            result.errors.append(
                f"{name!r}: name cannot be used as a file name "
                "(no '/', '\\', drive prefix, control characters, '.' or '..')."
            )

    if not active_receptors:
        result.errors.append("No active receptors defined in configuration.")
    else:
        result.messages.append(f"{len(active_receptors)} active receptor(s) detected.")

    for target_name, target_info in active_receptors.items():
        pdb_code = str(target_info.get("pdb_id", "")).strip()
        if not pdb_code:
            # An uploaded receptor has no pdb_id: the API upload route clears it
            # and sets custom_pdb_path instead (06#4). Rejecting it here made
            # every validated run refuse uploaded structures.
            if resolve_custom_receptor_pdb(target_name, target_info) is None:
                result.errors.append(
                    f"Receptor {target_name}: needs a pdb_id or an uploaded PDB."
                )
                continue

        chain_mode, chains = normalize_chain_selection(target_info)
        receptor_base = receptor_basename(target_name, chain_mode, chains)
        expected_pdbqt = rel("pdbqt_receptors", f"{receptor_base}.pdbqt")
        if expected_pdbqt.exists():
            result.messages.append(f"{target_name}: cached receptor PDBQT found.")

        raw_pdb = rel("proteins", "raw", f"{pdb_code}.pdb") if pdb_code else None
        custom_pdb = resolve_custom_receptor_pdb(target_name, target_info)
        ensemble_enabled = bool(target_info.get("ensemble_enabled"))
        if custom_pdb:
            raw_pdb = custom_pdb
            result.messages.append(f"{target_name}: using custom PDB upload.")
        elif ensemble_enabled and target_info.get("ensemble_members"):
            result.messages.append(f"{target_name}: ensemble mode — member PDBs validated separately.")
            continue
        elif raw_pdb is None:
            result.errors.append(f"Receptor {target_name}: needs a pdb_id or an uploaded PDB.")
            continue
        elif not raw_pdb.exists():
            if download_missing_pdb:
                try:
                    download_pdb(pdb_code, rel("proteins", "raw"))
                    result.messages.append(f"{target_name}: downloaded PDB {pdb_code}.")
                except Exception as exc:
                    result.errors.append(f"{target_name}: PDB download failed — {exc}")
                    result.messages.append(
                        f"{target_name}: offline or blocked network — pre-stage {pdb_code}.pdb "
                        "under proteins/raw/ before docking."
                    )
                    continue
            else:
                result.errors.append(f"{target_name}: raw PDB missing ({raw_pdb}).")
                result.messages.append(
                    f"{target_name}: air-gapped installs must pre-stage {pdb_code}.pdb under "
                    "proteins/raw/ (RCSB download unavailable offline)."
                )
                continue

        try:
            box_params = resolve_docking_box(str(raw_pdb), target_info)
            result.messages.append(
                f"{target_name}: grid center={box_params['center']}, size={box_params['size']}"
            )
            oversized = oversized_grid_error(target_name, box_params.get("size"), target_info)
            if oversized:
                result.errors.append(oversized)
            elif target_info.get("forced_grid_confirmed"):
                result.messages.append(
                    f"{target_name}: oversized grid accepted because forced_grid_confirmed is set."
                )
        except Exception as exc:
            result.errors.append(f"{target_name}: grid box calculation failed — {exc}")

        if use_flexible:
            flex_errors = _validate_flex_residues(raw_pdb, target_info.get("flexible_residues", []))
            result.errors.extend(flex_errors)
        result.errors.extend(_validate_required_hbond_residues(raw_pdb, required_hbond_residues))

        if raw_pdb.exists():
            chain_ids = None if chain_mode == "all" else chains
            _report_metal_ions(
                result,
                label=target_name,
                pdb_path=raw_pdb,
                chain_ids=chain_ids,
                target_info=target_info,
                workflow=config.get("workflow"),
            )

    dock_cfg = config.get("docking_params") or {}
    tier_manager = get_tier_manager()
    if str(dock_cfg.get("scoring_engine", "vina")).lower() == "gnina":
        from docking_pro.pipeline.gnina_engine import GNINA_GPU_ONLY_MESSAGE, is_gnina_available

        if not tier_manager.is_feature_enabled(Feature.GNINA):
            result.errors.append(f"GNINA requires Pro tier. {PRO_ACTIVATION_HINT}")
        elif not is_gnina_available():
            result.errors.append(GNINA_GPU_ONLY_MESSAGE)
    if workflow_cfg.get("tautomer_enum") and not tier_manager.is_feature_enabled(Feature.TAUTOMER_ENUM):
        result.errors.append(TAUTOMER_ENUM_TIER_MESSAGE)
    # Stereoisomer enumeration is the same Pro+ gate and had no check here at
    # all, so a config asking for it validated clean on Academic and the run
    # went ahead with the expansion dropped and nothing said.
    if workflow_cfg.get("stereo_enum") and not tier_manager.is_feature_enabled(
        Feature.STEREOISOMER_ENUM
    ):
        result.errors.append(STEREOISOMER_ENUM_TIER_MESSAGE)

    _check_scoring_consensus(result, dock_cfg, tier_manager)

    docking_mode = str(dock_cfg.get("docking_mode", "standard")).lower().strip()
    if docking_mode == "covalent":
        from docking_pro.pipeline.covalent_engine import covalent_unavailable_reason

        # First and on every tier: the run refuses for this reason whatever else
        # is wrong with the configuration, so it is the first thing to read.
        result.errors.append(covalent_unavailable_reason(docking_mode))
        tier_manager = get_tier_manager()
        if not tier_manager.is_feature_enabled(Feature.COVALENT_DOCKING):
            result.errors.append(
                f"Covalent docking requires Pro tier. {PRO_ACTIVATION_HINT}"
            )
        if str(dock_cfg.get("scoring_engine", "vina")).lower() == "gnina":
            result.errors.append("GNINA rescoring is not supported for covalent docking.")
        if _covalent_vinardo_requested(dock_cfg):
            from docking_pro.pipeline.covalent_engine import VINARDO_COVALENT_MESSAGE

            result.errors.append(VINARDO_COVALENT_MESSAGE)
        for target_name, target_info in active_receptors.items():
            token = str(target_info.get("covalent_residue", "")).strip()
            if not token:
                result.errors.append(f"{target_name}: covalent_residue is required for covalent docking.")
                continue
            pdb_code = str(target_info.get("pdb_id", "")).strip()
            raw_pdb = rel("proteins", "raw", f"{pdb_code}.pdb")
            custom_pdb = resolve_custom_receptor_pdb(target_name, target_info)
            if custom_pdb:
                raw_pdb = custom_pdb
            if not raw_pdb.exists():
                result.errors.append(f"{target_name}: cannot validate covalent residue — PDB missing.")
                continue
            try:
                detected = validate_covalent_residue(
                    raw_pdb,
                    token,
                    expected_type=target_info.get("covalent_residue_type"),
                )
                if detected != "CYS":
                    result.errors.append(
                        f"{target_name}: covalent docking v1 supports CYS nucleophiles only (found {detected})."
                    )
                result.messages.append(f"{target_name}: covalent site {token} ({detected}) validated.")
            except ValueError as exc:
                result.errors.append(f"{target_name}: {exc}")

        for name, entry in ligand_dict.items():
            if not is_active(entry, default=True):
                continue
            info = entry if isinstance(entry, dict) else {}
            warhead = stored_ligand_warhead(info)
            if not warhead:
                result.errors.append(
                    f"Ligand {name}: warhead is (none). Choose a warhead for covalent docking."
                )
                continue
            if not validate_warhead_name(warhead):
                result.errors.append(f"Ligand {name}: unknown warhead preset {warhead!r}.")
            elif warhead == "custom":
                if not info.get("tether_smarts") or not info.get("tether_smarts_indices"):
                    result.errors.append(
                        f"Ligand {name}: custom warhead requires tether_smarts and tether_smarts_indices."
                    )

    for target_name, target_info in active_receptors.items():
        if not target_info.get("ensemble_enabled"):
            continue
        tier_manager = get_tier_manager()
        if not tier_manager.is_feature_enabled(Feature.ENSEMBLE_DOCKING):
            result.errors.append(
                f"{target_name}: ensemble docking requires Pro tier. {PRO_ACTIVATION_HINT}"
            )
        members = target_info.get("ensemble_members") or []
        if len(members) < 2:
            result.errors.append(
                f"{target_name}: ensemble_enabled requires at least 2 ensemble_members (upload a ZIP in Setup)."
            )
            continue
        try:
            resolved = list_configured_ensemble_members(target_info)
        except (FileNotFoundError, ValueError) as exc:
            result.errors.append(f"{target_name}: {exc}")
            continue
        if len(resolved) < 2:
            result.errors.append(f"{target_name}: fewer than 2 ensemble member files found on disk.")
            continue
        max_frames = int(tier_manager.limits.max_ensemble_frames)
        if max_frames > 0 and len(resolved) > max_frames:
            result.errors.append(
                f"{target_name}: ensemble has {len(resolved)} frames but tier limit is {max_frames}."
            )
        result.messages.append(
            f"{target_name}: ensemble docking with {len(resolved)} receptor conformers validated."
        )
        if len(flat_ligands) * len(resolved) > 200:
            result.messages.append(
                f"{target_name}: large ensemble screen ({len(flat_ligands)} ligands × {len(resolved)} frames) — "
                "expect long runtimes; reduce library size or frame count if needed."
            )
        for member_path in resolved:
            try:
                box_params = resolve_docking_box(str(member_path), target_info)
                result.messages.append(
                    f"{target_name}/{member_path.name}: grid center={box_params['center']}, "
                    f"size={box_params['size']}"
                )
                oversized = oversized_grid_error(
                    f"{target_name}/{member_path.name}", box_params.get("size"), target_info
                )
                if oversized:
                    result.errors.append(oversized)
            except Exception as exc:
                result.errors.append(f"{target_name}/{member_path.name}: grid box failed — {exc}")
            flex_list = target_info.get("flexible_residues", [])
            if use_flexible and flex_list:
                result.errors.extend(_validate_flex_residues(member_path, flex_list))
            result.errors.extend(
                _validate_required_hbond_residues(member_path, required_hbond_residues)
            )
            member_chain_mode, member_chains = normalize_chain_selection(target_info)
            member_chain_ids = None if member_chain_mode == "all" else member_chains
            _report_metal_ions(
                result,
                label=f"{target_name}/{member_path.name}",
                pdb_path=member_path,
                chain_ids=member_chain_ids,
                target_info=target_info,
                workflow=config.get("workflow"),
            )

    workflow_cfg = config.get("workflow") or {}
    allow_flexible_rigid_fallback = bool(workflow_cfg.get("allow_flexible_rigid_fallback", False))
    flex_targets = [
        name
        for name, info in active_receptors.items()
        if info.get("flexible_residues")
    ]
    if use_flexible and flex_targets and not allow_flexible_rigid_fallback:
        for target_name in flex_targets:
            result.messages.append(
                f"{target_name}: flexible side-chains configured — fail-closed mode "
                "(flexible prep failures abort the run; no rigid fallback)."
            )
        logger.info(
            "Fail-closed flexible docking enabled for %d target(s): %s",
            len(flex_targets),
            ", ".join(flex_targets),
        )

    # Preview pre-dock filtering then expansion so dry-run matches orchestrator
    # (OPEN-P5-008 / Batch 25; P3-012 filter-before-expand).
    if flat_ligands:
        preview_ligands = dict(flat_ligands)
        if bool(workflow_cfg.get("allow_desalt", True)):
            from docking_pro.pipeline.ligand_prep import desalt_ligand_smiles_dict

            preview_ligands = desalt_ligand_smiles_dict(preview_ligands)
        from docking_pro.pipeline.orchestrator import _is_reference_ligand
        from docking_pro.workflow.pre_dock_filter import filter_ligands_pre_dock

        before = len(preview_ligands)
        preview_ligands, pre_dock_skips = filter_ligands_pre_dock(
            preview_ligands,
            skip_pains=bool(workflow_cfg.get("pre_dock_filter_pains", True)),
            max_sa_score=float(workflow_cfg.get("pre_dock_max_sa", 6.0)),
            skip_sa=not bool(workflow_cfg.get("pre_dock_filter_sa", True)),
            # The same exemption the run itself applies. This message is a
            # PREDICTION about that run: without this it would promise to skip
            # a reference ligand the run then docks, which is the shape of
            # defect #336, #337 and #341 were all about -- a surface stating
            # something that is not true.
            exempt={
                name
                for name in preview_ligands
                if _is_reference_ligand(name, ligand_dict)
            },
        )
        if pre_dock_skips:
            result.messages.append(
                f"Pre-dock filter would skip {len(pre_dock_skips)} parent ligand(s) "
                f"({before} → {len(preview_ligands)} remaining before expansion)."
            )
        if workflow_cfg.get("physiological_protonation", True):
            from docking_pro.chemistry.protonation import expand_ligands_with_protonation

            before = len(preview_ligands)
            preview_ligands = expand_ligands_with_protonation(
                preview_ligands,
                pH=float(workflow_cfg.get("physiological_ph", 7.4)),
                max_states=int(workflow_cfg.get("max_protonation_states", 2)),
                dominant_only=bool(workflow_cfg.get("protonation_dominant_only", False)),
            )
            result.messages.append(
                f"Physiological protonation preview: {before} → {len(preview_ligands)} ligand state(s)."
            )
        if workflow_cfg.get("tautomer_enum") and tier_manager.is_feature_enabled(Feature.TAUTOMER_ENUM):
            from docking_pro.chemistry.tautomer_tools import expand_ligands_with_tautomers

            before = len(preview_ligands)
            preview_ligands, _ = expand_ligands_with_tautomers(
                preview_ligands,
                max_tautomers=int(workflow_cfg.get("max_tautomers", 3)),
            )
            result.messages.append(
                f"Tautomer enumeration preview: {before} → {len(preview_ligands)} ligand state(s)."
            )
        if not preview_ligands:
            result.errors.append(
                "No active ligands would remain after pre-dock filtering "
                "(and protonation/tautomer expansion) — adjust filters or ligand set before docking."
            )

    return result


def validate_pipeline_config_file(config_path: str | Path, **kwargs) -> DryRunResult:
    path = Path(config_path)
    if not path.exists():
        return DryRunResult(errors=[f"Configuration file not found: {path}"])
    with open(path, encoding="utf-8") as handle:
        config = yaml.safe_load(handle) or {}
    return validate_pipeline_config(config, **kwargs)
