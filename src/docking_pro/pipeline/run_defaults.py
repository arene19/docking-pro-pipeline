"""Shared default run parameters for UI and API."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from docking_pro.workflow.pharmacophore_filter import parse_required_residues
from docking_pro.workflow.results_policy import DEFAULT_RESULTS_POLICY

from docking_pro.licensing.tier_manager import Feature, get_tier_manager

DEFAULT_DOCKING_PARAMS: dict[str, Any] = {
    "docking_mode": "standard",
    "exhaustiveness": 16,
    "num_modes": 9,
    "energy_range": 3.0,
    "min_rmsd": 1.0,
    "num_conformers": 20,
    "random_seed": 42,
    "n_cpu": None,
    "dock_timeout_s": 900,
    "scoring_engine": "vina",
    "cnn_scoring": "rescore",
    "cnn_model": "default",
}

DEFAULT_WORKFLOW: dict[str, Any] = {
    "results_policy": DEFAULT_RESULTS_POLICY,
    "physiological_protonation": True,
    "physiological_ph": 7.4,
    # Receptor-preparation policy defaults. Each receptor may override these
    # with the same key names (see
    # docking_pro.pipeline.prep_policy.ReceptorPrepPolicy.from_config).
    # Defaults reproduce historical prep behaviour: waters, ions and other
    # heteroatoms removed, missing loops and side chains rebuilt by PDBFixer.
    "prep_waters": "remove",
    "prep_ions": "remove",
    "prep_cofactors": "remove",
    "prep_rebuild_missing_loops": True,
    "prep_complete_side_chains": True,
    "max_protonation_states": 2,
    "protonation_dominant_only": False,
    "tautomer_enum": False,
    "max_tautomers": 3,
    # Stereoisomer enumeration is off by default: it multiplies the docking
    # cost per compound. When on, only *undefined* centres are expanded, so a
    # fully specified ligand is docked exactly as drawn.
    "stereo_enum": False,
    "max_stereoisomers": 8,
    "stereo_only_undefined": True,
    "cloud_backend": "local",
    "pre_dock_filter_pains": True,
    "pre_dock_filter_sa": True,
    "pre_dock_max_sa": 6.0,
    "required_hbond_residues": [],
    "post_dock_enforce_hbond": False,
    "allow_flexible_rigid_fallback": False,
    "run_enable_flexible": True,
    "run_enable_plip": False,
    "run_force_reprotonation": False,
    "run_report_current_only": True,
}


def merge_run_defaults(config: dict[str, Any]) -> dict[str, Any]:
    """Merge project template config with UI/API defaults."""
    merged = dict(config)
    merged["docking_params"] = {
        **DEFAULT_DOCKING_PARAMS,
        **(config.get("docking_params") or {}),
    }
    merged["workflow"] = {
        **DEFAULT_WORKFLOW,
        **(config.get("workflow") or {}),
    }
    return merged


@dataclass
class PipelineRunOptions:
    """Runtime flags shared by UI subprocess, API jobs, and batch queue."""

    enable_plip: bool = False
    #: What the caller asked for, before :func:`effective_enable_plip` was
    #: applied to it. The orchestrator applies the tier gate again -- it is the
    #: one gate every caller passes through -- and discloses a refusal in the
    #: run manifest, which it can only do if it knows PLIP was asked for.
    #: Resolving the gate here and handing the orchestrator the result alone
    #: left ``enable_plip=False`` indistinguishable from "never wanted", so the
    #: disclosure added for ``run_pipeline(enable_plip=True)`` never fired for
    #: an API, SDK or batch-queue job. ``None`` means "same as ``enable_plip``",
    #: which is right for a caller that did not pre-resolve the gate.
    plip_requested: bool | None = None
    enable_flexible: bool = True
    force_reprotonation: bool = False
    report_all: bool = False
    skip_pre_dock_filter: bool = False

    def as_kwargs(self) -> dict[str, Any]:
        return asdict(self)


def effective_enable_plip(
    enable_plip: bool,
    post_dock_enforce_hbond: bool,
    required_hbond_residues: str | list[str] | None,
) -> bool:
    """PLIP is required for post-dock H-bond enforcement; Pro+ feature gated."""
    residues = (
        required_hbond_residues
        if isinstance(required_hbond_residues, list)
        else parse_required_residues(required_hbond_residues)
    )
    want = bool(enable_plip)
    if post_dock_enforce_hbond and residues and not want:
        want = True
    if want and not get_tier_manager().is_feature_enabled(Feature.PLIP):
        return False
    return want


def plip_hbond_tier_downgrade_warning(
    required_hbond_residues: str | list[str] | None,
) -> str:
    """The user-facing line for a post-dock H-bond filter dropped by the tier gate.

    :func:`effective_enable_plip` returning ``False`` is the intended tier policy.
    Returning it without a line on the delivered artefact was defect D7 of the
    2026-12-27 verification audit: an Academic run configured with
    ``post_dock_enforce_hbond`` exited 0, applied no pharmacophore filter, and
    said so only in a ``logger.warning`` that died with the process. This is the
    text that goes in the run manifest's ``warnings``, from where
    ``docking_pro.export.report_export.build_run_caveats`` carries it into the
    Run Caveats of every export surface.

    It names three things on purpose - the residues that were asked for, the
    capability the tier does not include, and the fact that nothing was filtered
    - because a reader who cannot tell which poses were never excluded cannot
    tell what the hit list means.
    """
    residues = (
        required_hbond_residues
        if isinstance(required_hbond_residues, list)
        else parse_required_residues(required_hbond_residues)
    )
    residue_text = ", ".join(str(r) for r in residues) if residues else "the requested residues"
    return (
        f"Post-dock H-bond pharmacophore enforcement was requested on {residue_text}, "
        "but PLIP interaction profiling is not included in the "
        f"{get_tier_manager().display_name()} tier. The filter did not run: no pose "
        "was excluded for a missing required H-bond, and this run produced no "
        "interaction profile. No pose in this report was checked against the "
        "requested pharmacophore."
    )


def plip_tier_downgrade_warning() -> str:
    """The user-facing line for PLIP asked for directly and refused by the tier.

    :func:`effective_enable_plip` has always applied the tier gate, but
    ``run_pipeline(enable_plip=True)`` reached the run without passing through
    it: the orchestrator consulted it only when post-dock H-bond enforcement
    had asked for PLIP implicitly. A caller that set the flag itself -- the
    only way being a hand-edited config on a self-hosted install -- therefore
    kept PLIP on whatever the tier said. Routing every caller through the gate
    closes that, and this is the line that discloses the result, in the same
    place as :func:`plip_hbond_tier_downgrade_warning`: the run manifest's
    ``warnings``, which ``report_export.build_run_caveats`` carries into the
    Run Caveats of every export surface.
    """
    return (
        "PLIP interaction profiling was requested for this run, but it is not "
        f"included in the {get_tier_manager().display_name()} tier. No interaction "
        "profile was generated: no pose in this report has recorded "
        "protein-ligand contacts."
    )


def plip_unavailable_warning(*, installed: bool, attempted: int) -> str:
    """The user-facing line for PLIP that the tier allowed but that produced nothing.

    The tier gate already had two disclosures (:func:`plip_tier_downgrade_warning`
    and :func:`plip_hbond_tier_downgrade_warning`). Neither covers the commoner
    case: a tier that *includes* PLIP on an install where PLIP is not importable.
    PLIP is deliberately absent from ``requirements.txt`` and ``pyproject.toml``
    -- it cannot be installed before openbabel-wheel without
    ``--no-build-isolation``, so declaring it would break installs -- and only
    the Dockerfile installs it. Every install that is not the Docker image is
    therefore in this state, and until this line existed it produced a log
    message and nothing else, while the methods paragraph asserted that
    interaction profiling had used PLIP.

    ``installed`` says whether ``plip`` was importable at all; ``attempted`` is
    how many poses the run offered it. The three cases read differently on
    purpose: a lab that cannot install a package needs different advice from a
    lab whose run produced no pose to profile.
    """
    if not installed:
        return (
            "PLIP interaction profiling was enabled for this run, but the PLIP "
            "package is not installed in this environment. No interaction profile "
            "was generated: no pose in this report has recorded protein-ligand "
            "contacts, and any pharmacophore or contact-based column is blank "
            "because nothing was measured, not because nothing was found. PLIP "
            "must be installed after openbabel-wheel with "
            "`pip install plip --no-build-isolation`; the shipped Docker image "
            "already has it."
        )
    if attempted == 0:
        return (
            "PLIP interaction profiling was enabled for this run, but no docked "
            "pose was available to profile. No interaction profile was generated "
            "for this run."
        )
    return (
        "PLIP interaction profiling was enabled and ran, but produced no result "
        f"for any of the {attempted} pose(s) offered to it. No interaction "
        "profile was generated: no pose in this report has recorded "
        "protein-ligand contacts."
    )


def pipeline_options_from_workflow(
    workflow: dict[str, Any] | None,
    *,
    enable_plip: bool | None = None,
    enable_flexible: bool | None = None,
    force_reprotonation: bool | None = None,
    report_current_only: bool | None = None,
    skip_pre_dock_filter: bool = False,
) -> PipelineRunOptions:
    """Map persisted workflow toggles to orchestrator kwargs."""
    wf = workflow or {}
    plip = enable_plip if enable_plip is not None else bool(wf.get("run_enable_plip", False))
    flexible = enable_flexible if enable_flexible is not None else bool(wf.get("run_enable_flexible", True))
    reprotonate = (
        force_reprotonation
        if force_reprotonation is not None
        else bool(wf.get("run_force_reprotonation", False))
    )
    report_only = (
        report_current_only
        if report_current_only is not None
        else bool(wf.get("run_report_current_only", True))
    )
    plip_requested = bool(plip)
    plip = effective_enable_plip(
        plip,
        bool(wf.get("post_dock_enforce_hbond", False)),
        wf.get("required_hbond_residues"),
    )
    return PipelineRunOptions(
        enable_plip=plip,
        plip_requested=plip_requested,
        enable_flexible=flexible,
        force_reprotonation=reprotonate,
        report_all=not report_only,
        skip_pre_dock_filter=skip_pre_dock_filter,
    )
