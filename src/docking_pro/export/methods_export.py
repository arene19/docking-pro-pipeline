"""Auto-generated methods paragraph from run settings."""

from __future__ import annotations

import json
import platform
import sys
from typing import Any

import yaml

from docking_pro.export.derived_columns import derived_columns_block
from docking_pro.export.limitations import limitations_block
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.paths import rel
from docking_pro.workflow.results_view import latest_run_id


def _load_manifest_context(run_id: str | None = None) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Return (manifest, config_snapshot) for the requested or latest run."""
    rid = run_id or latest_run_id()
    if not rid:
        return None, None
    run_dir = rel("runs", rid)
    manifest_path = run_dir / "manifest.json"
    if not manifest_path.is_file():
        return None, None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, None
    snapshot: dict[str, Any] | None = None
    snap_path = run_dir / "config_snapshot.yaml"
    if snap_path.is_file():
        try:
            snapshot = yaml.safe_load(snap_path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            snapshot = None
    return manifest, snapshot


def _context_from_manifest(manifest: dict[str, Any], snapshot: dict[str, Any] | None) -> dict[str, Any]:
    inputs = manifest.get("inputs") or {}
    dock_params = dict(inputs.get("docking_params") or {})
    if manifest.get("random_seed") is not None and "random_seed" not in dock_params:
        dock_params["random_seed"] = manifest["random_seed"]

    receptors = (snapshot or {}).get("receptors") or {}
    active_receptors = inputs.get("active_receptors") or []
    receptor_names = active_receptors or [
        name for name, info in receptors.items() if info.get("active", True)
    ]
    ligands = inputs.get("active_ligands") or list(((snapshot or {}).get("ligands") or {}).keys())

    return {
        "docking_params": dock_params,
        "receptors": receptors,
        "receptor_names": receptor_names,
        "ligand_count": len(ligands),
        "workflow": (snapshot or {}).get("workflow") or manifest.get("workflow") or {},
        # Read from the manifest, never from the snapshot: the snapshot is the
        # config the run was given, and the whole point of this key is that the
        # run may not have done what the config asked. None means unrecorded.
        "hbond_enforced": (manifest.get("workflow") or {}).get("post_dock_hbond_enforced"),
        # Same rule for tautomers: ``ligand_prep.policy.tautomers`` is the run's
        # record of what ligand prep actually did (``prep_policy`` resolves it
        # from the request *and* the licensed feature), while the config key
        # ``workflow.tautomer_enum`` is only the request. None means unrecorded.
        **_tautomer_record(manifest),
        "environment": manifest.get("environment") or {},
        "run_id": manifest.get("run_id"),
        "warning_count": len(manifest.get("warnings") or []),
        "status": manifest.get("status"),
    }


def _tautomer_record(manifest: dict[str, Any]) -> dict[str, Any]:
    """What the run recorded about tautomer enumeration.

    ``None`` for every key when the manifest predates the record, which the
    clause reports as unrecorded rather than guessing either way.

    Before PR #112, ``policy.tautomers`` held the config *request*, not the
    outcome, under the same key -- an Academic run with ``tautomer_enum: true``
    wrote ``True`` there without enumerating anything. ``tautomers_requested``
    arrived in the same change, so its presence is what marks ``tautomers`` as
    an outcome; without it the key is treated as unrecorded.
    """
    policy = ((manifest.get("ligand_prep") or {}).get("policy")) or {}
    requested = policy.get("tautomers_requested")
    ran = policy.get("tautomers") if "tautomers_requested" in policy else None
    return {
        "tautomers_enumerated": None if ran is None else bool(ran),
        "tautomers_requested": None if requested is None else bool(requested),
        "tautomer_note": policy.get("tautomer_note"),
    }


def _context_from_config(config: dict[str, Any]) -> dict[str, Any]:
    receptors = config.get("receptors") or {}
    return {
        "docking_params": config.get("docking_params") or {},
        "receptors": receptors,
        "receptor_names": [name for name, info in receptors.items() if info.get("active", True)],
        "ligand_count": len(config.get("ligands") or {}),
        "workflow": config.get("workflow") or {},
        "environment": {},
        "run_id": None,
        "warning_count": 0,
        # No run, so nothing ran: a config alone can never evidence a filter.
        "hbond_enforced": None,
        "tautomers_enumerated": None,
        "tautomers_requested": None,
        "tautomer_note": None,
    }


def _resolve_context(config: dict[str, Any] | None, run_id: str | None) -> dict[str, Any]:
    manifest, snapshot = _load_manifest_context(run_id)
    if manifest:
        return _context_from_manifest(manifest, snapshot)
    if config is not None:
        return _context_from_config(config)
    config_path = rel("config.yaml")
    if config_path.is_file():
        with open(config_path, encoding="utf-8") as handle:
            loaded = yaml.safe_load(handle) or {}
        return _context_from_config(loaded)
    return _context_from_config({})


#: GNINA CNN scoring modes that actually run the neural network over the poses.
#: ``none`` is the shipped "Vina only — classic scoring, no AI" mode: GNINA
#: runs, but the pose and the reported affinity are AutoDock Vina's and no
#: rescoring happens.  Kept in step with ``gnina_engine.CNN_SCORING_MODES`` by
#: a test, so a mode added there cannot silently stop being described.
CNN_RESCORING_MODES: frozenset[str] = frozenset(
    {"rescore", "refinement", "metrorescore", "metrorefine", "all"}
)


def _gnina_clause(cnn_scoring: Any) -> str:
    """The GNINA sentence, claiming CNN rescoring only where it actually ran.

    This paragraph is written to be pasted into a paper, and
    ``docs/VALIDATION.md`` records that every GNINA run this project has
    measured failed and that there is no GNINA accuracy number for this app.
    So the rescoring claim is made from the recorded mode and from nothing
    else: ``none`` says plainly that the numbers are Vina's, and a mode the
    run did not record is reported as unrecorded rather than assumed.  The
    pipeline's own default is ``rescore`` (``run_defaults.py``), but a default
    is not a record of what happened.
    """
    mode = "" if cnn_scoring is None else str(cnn_scoring).strip().lower()
    if mode in CNN_RESCORING_MODES:
        return (
            f"Molecular docking used GNINA with CNN scoring mode '{mode}' "
            f"(AI-augmented rescoring of Vina-generated poses)."
        )
    if mode == "none":
        return (
            "Molecular docking used GNINA with CNN scoring disabled "
            "(cnn_scoring: none): the poses and the reported affinity are "
            "AutoDock Vina's, and the CNN did not rescore them."
        )
    if mode:
        return f"Molecular docking used GNINA with CNN scoring mode '{mode}'."
    return (
        "Molecular docking used GNINA. The run did not record a cnn_scoring "
        "mode, so whether the CNN rescored the Vina-generated poses is not "
        "stated here."
    )


def _engine_clause(dock_params: dict[str, Any]) -> str:
    if "scoring_engine" not in dock_params:
        return "Molecular docking was performed with the Arene Docking pipeline."
    scoring_engine = str(dock_params["scoring_engine"]).lower()
    if scoring_engine == "gnina" and not get_tier_manager().is_feature_enabled(Feature.GNINA):
        scoring_engine = "vina"
    if scoring_engine == "gnina":
        return _gnina_clause(dock_params.get("cnn_scoring"))
    if scoring_engine == "vina":
        return "Molecular docking was performed with AutoDock Vina using the Arene Docking pipeline."
    return f"Molecular docking was performed with scoring engine '{scoring_engine}'."


def _search_clause(dock_params: dict[str, Any]) -> str:
    parts: list[str] = []
    if "exhaustiveness" in dock_params:
        parts.append(f"Search exhaustiveness was set to {dock_params['exhaustiveness']}")
    pose_bits: list[str] = []
    if "num_modes" in dock_params:
        pose_bits.append(f"up to {dock_params['num_modes']} poses retained per ligand")
    if "energy_range" in dock_params:
        pose_bits.append(f"within a {dock_params['energy_range']} kcal/mol energy window")
    if "min_rmsd" in dock_params:
        pose_bits.append(f"minimum inter-pose RMSD of {dock_params['min_rmsd']} Å")
    if pose_bits:
        joined_pose = ", ".join(pose_bits)
        if parts:
            parts[0] = f"{parts[0]}, with {joined_pose}"
        else:
            parts.append(f"Docking retained {joined_pose}")
    return ". ".join(parts) + "." if parts else ""


def _conformer_clause(dock_params: dict[str, Any]) -> str:
    if "random_seed" not in dock_params and "num_conformers" not in dock_params:
        return ""
    clause = "3D ligand conformers used RDKit ETKDGv3"
    if "random_seed" in dock_params:
        clause += f" with random seed {dock_params['random_seed']}"
    if "num_conformers" in dock_params:
        clause += f" ({dock_params['num_conformers']} conformers per ligand)"
    return clause + "."


def _receptor_clause(receptors: dict[str, Any], workflow: dict[str, Any]) -> str:
    parts: list[str] = []
    # Only claim receptor protonation when workflow explicitly enabled it —
    # presence of receptor metadata alone is not evidence of prep (BETA-SCI-019).
    if workflow.get("physiological_protonation"):
        parts.append("Receptor structures were prepared with protonation")
    uses_native_box = any(
        info.get("native_ligand_resname")
        or info.get("box_center")
        or info.get("box_center_x") is not None
        for info in receptors.values()
        if isinstance(info, dict)
    )
    if uses_native_box:
        parts.append(
            "grid boxes were centered on co-crystal ligands unless manually overridden"
        )
    if not parts:
        return ""
    return ". ".join(parts) + "."


def _plip_clause(workflow: dict[str, Any]) -> str:
    if workflow.get("run_enable_plip"):
        return "Interaction profiling used PLIP."
    return ""


def _ligand_prep_clause(
    workflow: dict[str, Any],
    dock_params: dict[str, Any],
    *,
    hbond_enforced: bool | None = None,
    tautomers_enumerated: bool | None = None,
    tautomers_requested: bool | None = None,
    tautomer_note: str | None = None,
    collapse_by_parent: bool | None = None,
) -> str:
    """Describe ligand enumeration / covalent / flex choices actually used.

    ``hbond_enforced`` is the run's own record of whether the post-dock
    pharmacophore filter ran (``manifest.workflow.post_dock_hbond_enforced``);
    ``None`` means the run did not record it. Defect D7 of the 2026-12-27
    verification audit: this clause claimed "poses were filtered for required
    hydrogen-bond residues" from ``required_hbond_residues`` being set in the
    config, which on an Academic run - where PLIP is not licensed and the filter
    is dropped - put a false claim in the paragraph this project builds to be
    pasted into a paper. Same class as D1, which was the engine label in this
    same file: key off what the run recorded, never off what it was asked for.

    ``tautomers_enumerated`` is the same thing for tautomer enumeration
    (``manifest.ligand_prep.policy.tautomers``), with ``tautomers_requested``
    and ``tautomer_note`` carrying the request and the reason the two differ.
    ``None`` means the run did not record it. This clause used to watch a
    config key the pipeline never writes (``enumerate_tautomers``; the real one
    is ``workflow.tautomer_enum``), so the paragraph silently omitted a step
    that had happened -- and, read from the config alone, would have claimed
    one that had not on an Academic run, where the feature is unlicensed and
    ``orchestrator`` drops the expansion.

    ``collapse_by_parent`` is not a run fact at all: collapsing enumerants to
    parent compound IDs is a property of the table the caller is exporting
    beside this paragraph, so it is passed in explicitly and claimed only when
    the caller says True. ``None`` -- including every caller that exports no
    table -- makes no claim either way.
    """
    bits: list[str] = []
    if workflow.get("physiological_protonation"):
        ph = workflow.get("physiological_ph", 7.4)
        bits.append(f"ligands were protonated at pH {ph}")
    requested = bool(tautomers_requested) or bool(workflow.get("tautomer_enum"))
    if tautomers_enumerated is True:
        bits.append("tautomers were enumerated within configured limits")
    elif requested:
        if tautomers_enumerated is False:
            # The manifest keeps the validator's exact wording in
            # ``tautomer_note``; this paragraph is pasted into papers, so it
            # states the fact plainly instead of quoting a tier/env-var message.
            reason = " because it is not licensed on this tier" if tautomer_note else ""
            bits.append(f"tautomer enumeration was requested but not performed{reason}")
        else:
            bits.append(
                "tautomer enumeration was configured; whether it ran was not "
                "recorded for this run"
            )
    if collapse_by_parent:
        bits.append("enumerants were collapsed to parent compound IDs for ranking")
    # ``docking_params.docking_mode`` is the key the pipeline reads
    # (``orchestrator``, ``dry_run``); the run refuses covalent mode outright
    # on an unlicensed tier (``require_pro``), so a recorded run in this mode
    # did dock covalently. The old keys (``covalent_docking``, ``covalent``)
    # were never written, so the paragraph omitted covalent docking entirely.
    if str(dock_params.get("docking_mode", "")).lower().strip() == "covalent":
        bits.append("covalent docking restraints were applied")
    # ``pharmacophore_residues`` is read by no filter code, but is kept on
    # purpose (PR #111): a run configured with it alone is told plainly that no
    # pharmacophore filter was applied, rather than getting silence.
    pharm = workflow.get("required_hbond_residues") or workflow.get("pharmacophore_residues")
    if pharm:
        if hbond_enforced is True:
            bits.append("poses were filtered for required hydrogen-bond residues")
        elif hbond_enforced is False:
            bits.append(
                "required hydrogen-bond residues were configured but no "
                "pharmacophore filter was applied to the poses"
            )
        else:
            bits.append(
                "required hydrogen-bond residues were configured; whether the "
                "pharmacophore filter ran was not recorded for this run"
            )
    if not bits:
        return ""
    if len(bits) == 1:
        return bits[0][0].upper() + bits[0][1:] + "."
    return bits[0][0].upper() + bits[0][1:] + "; " + "; ".join(bits[1:]) + "."


def build_methods_paragraph(
    config: dict[str, Any] | None = None,
    *,
    run_id: str | None = None,
    collapse_by_parent: bool | None = None,
) -> str:
    """Return a manuscript-style methods blurb from the executed run manifest.

    ``collapse_by_parent`` describes the table the caller is exporting alongside
    this paragraph, not the run: pass the value handed to
    :func:`~docking_pro.export.report_export.build_export_dataframe`. ``None``
    (the default, and the right answer for any caller that exports no table)
    makes no claim about collapsing.
    """
    ctx = _resolve_context(config, run_id)
    dock_params = ctx["docking_params"]
    receptor_names = ctx["receptor_names"]
    ligand_count = ctx["ligand_count"]
    workflow = ctx["workflow"]

    target_text = ", ".join(receptor_names) if receptor_names else "the selected target(s)"
    sentences = [_engine_clause(dock_params)]
    if ligand_count:
        sentences.append(f"{ligand_count} compound(s) were docked against {target_text}.")
    search_text = _search_clause(dock_params)
    if search_text:
        sentences.append(search_text)
    conformer_text = _conformer_clause(dock_params)
    if conformer_text:
        sentences.append(conformer_text)
    ligand_text = _ligand_prep_clause(
        workflow,
        dock_params,
        hbond_enforced=ctx.get("hbond_enforced"),
        tautomers_enumerated=ctx.get("tautomers_enumerated"),
        tautomers_requested=ctx.get("tautomers_requested"),
        tautomer_note=ctx.get("tautomer_note"),
        collapse_by_parent=collapse_by_parent,
    )
    if ligand_text:
        sentences.append(ligand_text)
    receptor_text = _receptor_clause(ctx["receptors"], workflow)
    if receptor_text:
        sentences.append(receptor_text)
    plip_text = _plip_clause(workflow)
    if plip_text:
        sentences.append(plip_text)

    env = ctx["environment"]
    python_ver = env.get("python") or sys.version.split()[0]
    platform_txt = env.get("platform") or platform.platform()
    tool_bits: list[str] = []
    for key, label in (
        ("rdkit", "RDKit"),
        ("meeko", "Meeko"),
        ("vina", "Vina"),
        ("gnina", "GNINA"),
        ("obabel", "OpenBabel"),
    ):
        value = env.get(key)
        if value:
            tool_bits.append(f"{label} {value}")
    if tool_bits:
        sentences.append(
            f"Software: Python {python_ver} on {platform_txt} ({'; '.join(tool_bits)})."
        )
    else:
        sentences.append(f"Software: Python {python_ver} on {platform_txt}.")

    methods_paragraph = " ".join(sentences)
    if ctx.get("run_id"):
        methods_paragraph = f"Run {ctx['run_id']}: {methods_paragraph}"
    status = ctx.get("status")
    if status and status != "completed":
        # Same wording as the CSV/Excel/PDF caveats for this run.
        methods_paragraph += (
            f"\n\nRun status: {status} — this run did not complete, so results may be partial."
        )

    warning_count = ctx.get("warning_count") or 0
    if warning_count:
        plural = "s" if warning_count != 1 else ""
        methods_paragraph += (
            f"\n\nSee run caveats — {warning_count} warning{plural} recorded for this run "
            "(exported PDF/CSV/Excel reports for this run include the full list)."
        )
    # Derived ranking columns are reported in the methods text too: a manuscript
    # quoting a ligand efficiency from this app must carry the fact that it was
    # computed from a docking score.
    methods_paragraph += (
        "\n\nSize-normalised ranking metrics (ligand efficiency, LipE and BEI) were "
        "computed from the docking score, not from measured affinity; see the derived "
        "column definitions below."
    )
    return f"{methods_paragraph}\n\n{derived_columns_block()}\n\n{limitations_block()}"


def export_methods_bytes(
    config: dict[str, Any] | None = None,
    *,
    run_id: str | None = None,
    collapse_by_parent: bool | None = None,
) -> bytes:
    return build_methods_paragraph(
        config, run_id=run_id, collapse_by_parent=collapse_by_parent
    ).encode("utf-8")
