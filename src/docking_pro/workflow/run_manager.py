"""Immutable run folders, config snapshots, and run manifests."""

from __future__ import annotations

import hashlib
import json
import multiprocessing
import os
import platform
import secrets
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import yaml

from docking_pro.identity import resolve_run_user
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.paths import get_active_station, rel
from docking_pro.pipeline.pipeline_utils import resolve_tool_path

logger = get_logger(__name__)

# 12#3: written into a run folder whose archive could not be scoped to the run.
ARCHIVE_NOTE_NAME = "ARCHIVE_INCOMPLETE.txt"

RUN_ARTIFACTS = (
    "config_snapshot.yaml",
    "manifest.json",
    "docking_summary_report.txt",
    "summary_report.txt",
    "admet_profile.csv",
    "interaction_profile.csv",
    "batch_results.csv",
    "receptor_prep.json",
)


def _config_hash(config: dict[str, Any]) -> str:
    payload = yaml.safe_dump(config, sort_keys=True, default_flow_style=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _tool_version_from_cli(binary: str, *, args: tuple[str, ...] = ("--version",)) -> str | None:
    """Best-effort version string from an external binary (tolerate missing).

    Resolved the same way the pipeline actually invokes its tools, so the
    manifest cannot report a version from a different installation than the
    one that did the work (the container ships two ``obabel`` builds).
    """
    path = resolve_tool_path(binary) or shutil.which(binary)
    if not path:
        return None
    try:
        completed = subprocess.run(
            [path, *args],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = (completed.stdout or completed.stderr or "").strip()
    if not text:
        return None
    first = text.splitlines()[0].strip()
    return first[:120] or None


def snapshot_environment_versions() -> dict[str, str]:
    """Capture chemistry/docking tool versions for manifest provenance."""
    versions: dict[str, str] = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
    }
    try:
        from rdkit import rdBase

        versions["rdkit"] = str(rdBase.rdkitVersion)
    except Exception:
        pass
    try:
        import meeko

        versions["meeko"] = str(getattr(meeko, "__version__", "unknown"))
    except Exception:
        pass
    try:
        import vina as vina_mod

        vina_ver = getattr(vina_mod, "__version__", None)
        if vina_ver:
            versions["vina"] = str(vina_ver)
    except Exception:
        pass
    if "vina" not in versions:
        vina_cli = _tool_version_from_cli("vina")
        if vina_cli:
            versions["vina"] = vina_cli
    gnina_cli = _tool_version_from_cli("gnina")
    if gnina_cli:
        versions["gnina"] = gnina_cli
    obabel_cli = _tool_version_from_cli("obabel")
    if obabel_cli:
        versions["obabel"] = obabel_cli
    versions.update(_receptor_prep_tier_snapshot())
    versions.update(_protonation_library_snapshot())
    return versions


_PREP_TIER_BINARIES = (
    ("meeko_mk_prepare_receptor", "mk_prepare_receptor.py"),
    ("adfr_prepare_receptor", "prepare_receptor"),
    ("openbabel_obabel", "obabel"),
)

#: What a tier's entry says when the binary does not resolve. A definite
#: negative, not an omitted key: a reader cannot tell "absent" from "the probe
#: did not look" when the key simply is not there.
#:
#: It says "the prep PATH" rather than "PATH" because those are two different
#: sets, and the difference is the whole reason this field resolves the way it
#: does. :func:`clean_subprocess_env` builds the PATH the pipeline dispatches
#: on: on POSIX the virtualenv's ``bin``, ``/opt/venv/bin`` when it exists, then
#: ``/usr/local/bin``, ``/usr/bin``, ``/bin`` -- and *nothing inherited*, since
#: ``_cleaned_path``'s POSIX branch never reads its ``inherited`` argument. Off
#: POSIX it is the virtualenv's ``bin`` followed by the inherited PATH.
#:
#: So a tool installed anywhere else is installed and unreachable at the same
#: time -- ``/opt/ADFRsuite/bin/prepare_receptor`` is the ordinary ADFR layout,
#: and nothing puts it on the list above. The previous wording, "not found on
#: PATH", was accurate about that PATH and read as "not installed" to everyone
#: but its author, which is the same two-vocabularies defect this field exists
#: to remove from the artefacts. Being right about what runs is the property
#: worth keeping; sounding right about what exists is not worth losing for it.
PREP_TIER_MISSING = "not on the prep PATH"


#: Protonation runs PDBFixer when it can and silently falls back to OpenBabel when
#: it cannot, so a missing library is a *degraded run*, not a failed one.
_PROTONATION_LIBRARIES = ("pdbfixer", "openmm")

#: What a library's entry says when it cannot be imported at all.
PROTONATION_LIBRARY_MISSING = "not importable"

#: What it says when the library is there but its version cannot be determined --
#: a conda install with no distribution metadata, typically. Importable is the
#: fact that changes behaviour; the version is provenance on top of it.
PROTONATION_LIBRARY_UNKNOWN_VERSION = "present, version unknown"


def _protonation_library_snapshot() -> dict[str, str]:
    """Record whether PDBFixer and OpenMM are importable, and at what version.

    These are the *other* silent fallback. ``add_hydrogens_pdbfixer`` catches
    ``ImportError`` and protonates with OpenBabel instead, warning that "missing
    residues/atoms will not be rebuilt, which can affect binding-site accuracy" --
    so a run without them is a different pipeline, not a broken one, in the same
    way an image without ADFR was. Neither library appeared in this snapshot, and
    the per-receptor ``record.protonation_engine`` that says which one actually ran
    reaches no published artefact, so a reader of two disagreeing figures had no
    way to tell a PDBFixer run from an OpenBabel-protonated one.

    These two are also the tools whose output the 2026-12-06 Meeko failures were
    raised on: the valence exceptions came from RDKit reading a *protonated*
    receptor, so the protonation toolchain is upstream of them.

    Deliberately resolved without importing either module. ``find_spec`` answers
    the question that changes behaviour -- can the import succeed -- and
    ``importlib.metadata`` reads the version off the installed distribution, so a
    provenance probe never loads OpenMM's platform plugins as a side effect. That
    would be safe here (``_deterministic_openmm`` sets the thread count through
    ``Platform.setPropertyDefaultValue`` precisely because it must work after the
    plugin has loaded) but a snapshot function should not be the thing that
    decides when a numerical library initialises.
    """
    import importlib.metadata
    import importlib.util

    snapshot: dict[str, str] = {}
    for name in _PROTONATION_LIBRARIES:
        try:
            found = importlib.util.find_spec(name) is not None
        except Exception:  # noqa: BLE001 - a broken parent package is "not usable"
            found = False
        if not found:
            snapshot[name] = PROTONATION_LIBRARY_MISSING
            continue
        try:
            snapshot[name] = importlib.metadata.version(name)
        except Exception:  # noqa: BLE001 - installed without metadata (conda)
            snapshot[name] = PROTONATION_LIBRARY_UNKNOWN_VERSION
    return snapshot


def _receptor_prep_tier_snapshot() -> dict[str, str]:
    """Record which receptor-prep tiers resolve, as presence and not as versions.

    The Meeko -> ADFR -> OpenBabel fallback is resolved from PATH per receptor,
    so which tier prepared a receptor is a property of the *image*. Until now no
    run artefact this product has ever written could say whether the middle tier
    was even installed. ``docs/VALIDATION.md`` is where that fact lives for the
    2026-12-06 docking-power figures -- ADFR was absent, ``prepare_receptor``
    exited 127 on every attempt, and five of nineteen receptors fell through the
    empty middle tier to the lowest-fidelity OpenBabel typing -- and prose beside
    a published number is not a record. Two runs whose figures disagree should be
    able to show that difference from their own artefacts.

    Presence rather than a version string on purpose: ADFR's ``prepare_receptor``
    takes no ``--version``, so a version probe would hand back its usage banner
    and report a version for a binary it never successfully ran. A resolved path
    can only come from a tool that is there; :data:`PREP_TIER_MISSING` says only
    that the tool is not on the PATH this pipeline dispatches on, which is a
    strictly smaller claim than "not installed" -- see that constant for how the
    two come apart.

    Resolved through :func:`resolve_tool_path`, the same resolver the pipeline
    dispatches on, so this cannot report a tool from a different installation
    than the one that would do the work.
    """
    snapshot: dict[str, str] = {}
    for label, binary in _PREP_TIER_BINARIES:
        try:
            resolved = resolve_tool_path(binary)
        except Exception:  # noqa: BLE001 - provenance must never break a run
            continue
        snapshot[label] = str(resolved) if resolved else PREP_TIER_MISSING
    try:
        from docking_pro.pipeline.protein_prep import preferred_receptor_prep_tool

        snapshot["receptor_prep_preference"] = preferred_receptor_prep_tool()
    except Exception:  # noqa: BLE001 - as above
        pass
    return snapshot


_MAX_RUN_ID_ATTEMPTS = 20


def create_run_folder(project_name: str, config: dict[str, Any]) -> Path:
    """Create an immutable run directory with a config snapshot.

    Run ids are timestamp-based (second resolution), so two runs started
    within the same second — e.g. back-to-back batch queue iterations —
    would otherwise collide and silently share a directory. To guard against
    that (P3-009), a fresh candidate directory is created atomically
    (``mkdir`` without ``exist_ok``); on collision a short random suffix is
    appended and retried, and the call fails loudly if no unique directory
    can be allocated after several attempts.
    """
    runs_root = rel("runs")
    runs_root.mkdir(parents=True, exist_ok=True)
    base_id = datetime.now(timezone.utc).strftime("run_%Y%m%d_%H%M%S")

    run_dir: Path | None = None
    last_error: OSError | None = None
    for attempt in range(_MAX_RUN_ID_ATTEMPTS):
        candidate_id = base_id if attempt == 0 else f"{base_id}_{secrets.token_hex(3)}"
        candidate_dir = runs_root / candidate_id
        try:
            candidate_dir.mkdir(parents=True, exist_ok=False)
        except FileExistsError as exc:
            last_error = exc
            continue
        run_dir = candidate_dir
        break

    if run_dir is None:
        raise FileExistsError(
            f"Could not allocate a unique run directory under {runs_root} "
            f"(base id {base_id}, {_MAX_RUN_ID_ATTEMPTS} attempts exhausted)"
        ) from last_error

    snapshot = run_dir / "config_snapshot.yaml"
    snapshot.write_text(yaml.safe_dump(config, sort_keys=False, default_flow_style=False), encoding="utf-8")
    logger.info("Created run folder %s for %s", run_dir, project_name)
    return run_dir


def build_run_manifest(
    run_dir: Path,
    config: dict[str, Any],
    screening_results: dict[str, Any] | None = None,
    *,
    status: str = "completed",
    error: str | None = None,
    warnings: list[str] | None = None,
    started_at: str | None = None,
    completed_at: str | None = None,
    receptor_prep: dict[str, Any] | None = None,
    active_ligands: list[str] | None = None,
    ligand_prep: dict[str, Any] | None = None,
    binding_site: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a reproducibility manifest for a docking run.

    ``receptor_prep``, ``ligand_prep`` and ``binding_site`` are the three
    science-provenance blocks: what was done to the protein, what was done to
    each ligand, and how the search box was defined. They are what makes a run
    auditable after the fact, so they are recorded even for failed runs.
    """
    screening_results = screening_results or {}
    score_column = _manifest_score_column(
        screening_results, (config.get("docking_params") or {}).get("scoring_engine")
    )
    ligand_scores: dict[str, dict[str, float | None]] = {}
    for target_name, df in screening_results.items():
        if df is None or getattr(df, "empty", True):
            continue
        for _, row in df.iterrows():
            ligand_id = str(row.get("ligand_name", ""))
            if not ligand_id:
                continue
            score = _manifest_ligand_score(row, score_column)
            ligand_scores.setdefault(ligand_id, {})[target_name] = score

    now = datetime.now(timezone.utc).isoformat()
    dock_params = config.get("docking_params") or {}
    manifest_ligands = _resolve_active_ligands(config, screening_results, active_ligands)
    manifest = {
        "run_id": run_dir.name,
        "project_name": config.get("project_name", "Arene Docking Run"),
        "started_at": started_at or now,
        "status": status,
        "config_hash": _config_hash(config),
        "user": resolve_run_user(),
        "random_seed": dock_params.get("random_seed"),
        "environment": snapshot_environment_versions(),
        "execution": _manifest_execution(config),
        "inputs": {
            "active_ligands": manifest_ligands,
            "active_receptors": [
                name
                for name, info in (config.get("receptors") or {}).items()
                if info.get("active", True)
            ],
            "docking_params": config.get("docking_params", {}),
        },
        "outputs": {
            "ligand_scores": ligand_scores,
            # Which column ligand_scores holds, so readers know its direction.
            "ligand_score_column": score_column,
            "artifact_dir": str(run_dir),
        },
    }
    engines_used = _manifest_scoring_engines_used(screening_results)
    if engines_used:
        manifest["outputs"]["scoring_engines_used"] = engines_used
    # What the receptor was while each pose was docked, from the same rows. The
    # methods paragraph cannot see rows, so without this record it could not say
    # whether the side chains were flexible. Omitted when nothing is recorded.
    modes_used = _manifest_docking_modes_used(screening_results)
    if modes_used:
        manifest["outputs"]["docking_modes_used"] = modes_used
    if completed_at:
        manifest["completed_at"] = completed_at
    elif status not in {"in_progress"}:
        manifest["completed_at"] = now
    if error:
        manifest["error"] = error
    if warnings:
        manifest["warnings"] = warnings
    if receptor_prep:
        manifest["receptor_prep"] = receptor_prep
    if ligand_prep:
        manifest["ligand_prep"] = ligand_prep
    if binding_site:
        manifest["binding_site"] = binding_site
    if not manifest.get("user"):
        manifest.pop("user", None)
    return manifest


def _manifest_execution(config: dict[str, Any]) -> dict[str, Any]:
    """How the run was spread over the machine, for the manifest.

    A run that took four hours and a run that took one can be the same science
    on different hardware, and until this block existed the manifest could not
    tell them apart: it recorded every docking parameter and nothing at all
    about how the work was executed. A wall-clock number that cannot say how
    many CPU threads it had is hard to compare against a later one.

    ``cpu_threads`` is the thread count Vina is actually given, resolved by the
    same :func:`resolve_cpu_count` the engines call, so a pinned ``n_cpu`` and
    an unpinned one are both reported as what they came out as rather than as
    what was asked for. ``concurrent_dockings`` is 1 because that is what this
    pipeline does: one docking at a time, per target, with every thread it has.
    It is recorded explicitly, rather than left to be assumed by a later
    reader, so that a run made under some other arrangement cannot be mistaken
    for one of these.

    One case this cannot speak for is a run dispatched to another machine (the
    AWS Batch backend), whose manifest is written by whatever cut it: the core
    count then belongs to the writer, not the executor.
    """
    from docking_pro.pipeline.pipeline_utils import resolve_cpu_count

    dock_params = config.get("docking_params") or {}
    requested = dock_params.get("n_cpu")
    try:
        # Only a positive integer is a pin; 0, -1 or nonsense fall back to all cores
        # (resolve_cpu_count), and the manifest must say so.
        try:
            pinned = int(requested) > 0 if requested is not None else False
        except (TypeError, ValueError):
            pinned = False
        return {
            "cpu_cores": multiprocessing.cpu_count(),
            "cpu_threads": resolve_cpu_count(requested),
            "concurrent_dockings": 1,
            "cpu_source": "docking_params.n_cpu" if pinned else "all_cores",
        }
    except Exception:  # noqa: BLE001 - never fail a run over a manifest field
        return {}


#: The result column every engine stamps on the rows it produced. Declared in
#: ``docking_engine.SCREENING_COLUMNS`` as part of the canonical screening
#: schema; ``gnina_engine`` writes ``gnina``, ``covalent_engine`` writes
#: ``vina_covalent``, and the Vina path writes the resolved ``sf_name``.
SCORING_ENGINE_COLUMN = "scoring_engine"


def _manifest_scoring_engines_used(screening_results: dict[str, Any]) -> list[str]:
    """Which engines actually produced this run's rows.

    The manifest recorded the engine the run was **asked** for
    (``inputs.docking_params.scoring_engine``) and no outcome at all, so
    ``export.methods_export`` had nothing to key its engine sentence to and
    re-derived one at export time from the request plus
    ``is_feature_enabled(Feature.GNINA)`` -- which made one manifest render two
    different methods paragraphs depending on the licence present when the lab
    clicked export, with ``DOCKING_PRO_FORCE_DOWNGRADE`` alone enough to flip
    it. ``export.report_export`` already preferred this column, ungated, for
    the table beside that paragraph, so the two could disagree inside one
    export bundle.

    This is the per-pose column aggregated at the one point that holds both the
    rows and the manifest. Empty -- so the key is omitted entirely -- for a run
    that produced no rows, which has no outcome to record; readers treat an
    absent key as unrecorded rather than as an answer.
    """
    engines: set[str] = set()
    for df in (screening_results or {}).values():
        if df is None or getattr(df, "empty", True):
            continue
        if SCORING_ENGINE_COLUMN not in getattr(df, "columns", []):
            continue
        for value in df[SCORING_ENGINE_COLUMN].dropna().unique():
            token = str(value).strip().lower()
            if token:
                engines.add(token)
    return sorted(engines)


#: The result column every engine stamps with the receptor treatment a pose was
#: docked under: ``FLEX`` when a flexible side-chain layer was built and used,
#: ``RIGID`` otherwise (``docking_engine.pose_mode_from_flex``). Declared in
#: ``docking_engine.SCREENING_COLUMNS``; a test keeps the two in step.
DOCKING_MODE_USED_COLUMN = "docking_mode_used"

#: The column that says whether a row produced a pose at all.
_ROW_SUCCESS_COLUMN = "success"


def _row_succeeded(value: Any) -> bool:
    """True only for an explicit success: ``True``, ``np.True_``, ``"True"`` or ``1``.

    ``False``, ``"False"``, ``None`` and NaN are all not a success. A failed
    row's ``docking_mode_used`` is only the mode that was *requested*, so it must
    not be read as evidence of what the receptor was.
    """
    return str(value).strip().lower() in {"true", "1", "1.0"}


def _manifest_docking_modes_used(screening_results: dict[str, Any]) -> list[str]:
    """Which receptor treatments (``FLEX`` / ``RIGID``) the run's poses were docked under.

    The same job as :func:`_manifest_scoring_engines_used`, for the same reason:
    ``export.methods_export`` is given a config and a run id, never the rows, so
    the per-row ``docking_mode_used`` column has to be aggregated here, where the
    rows and the manifest meet. Upper-cased and de-duplicated; empty -- so the key
    is omitted -- when no row carries the column or none succeeded, which readers
    treat as unrecorded rather than as ``RIGID``.

    Only successful rows count when the frame has a ``success`` column, because a
    failed row carries the *requested* mode. A frame with no ``success`` column
    cannot be filtered, so every row counts.
    """
    modes: set[str] = set()
    for df in (screening_results or {}).values():
        if df is None or getattr(df, "empty", True):
            continue
        columns = getattr(df, "columns", [])
        if DOCKING_MODE_USED_COLUMN not in columns:
            continue
        rows = df
        if _ROW_SUCCESS_COLUMN in columns:
            rows = df[df[_ROW_SUCCESS_COLUMN].map(_row_succeeded)]
        for value in rows[DOCKING_MODE_USED_COLUMN].dropna().unique():
            token = str(value).strip().upper()
            if token:
                modes.add(token)
    return sorted(modes)


def _manifest_score_column(screening_results: dict[str, Any], scoring_engine: Any) -> str:
    """One score column for the whole run, so ligand_scores never mixes kinds.

    GNINA CNN affinity (higher is better) when the run is GNINA and any target
    holds CNN values, else Vina ``best_affinity`` (lower is better).
    """
    from docking_pro.shared.score_direction import (
        CNN_SCORE_COLUMN,
        VINA_SCORE_COLUMN,
        primary_score_column,
    )

    for df in screening_results.values():
        if df is None or getattr(df, "empty", True):
            continue
        if primary_score_column(df, scoring_engine) == CNN_SCORE_COLUMN:
            return CNN_SCORE_COLUMN
    return VINA_SCORE_COLUMN


def _manifest_ligand_score(row: Any, score_column: str = "best_affinity") -> float | None:
    """Return the row's ``score_column`` value, or None when missing or NaN.

    No fallback to another column: a CNN affinity and a Vina kcal/mol run in
    opposite directions and must not share one ``ligand_scores`` map.
    """
    value = row.get(score_column)
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return number


def manifest_score_column(manifest: dict[str, Any]) -> str:
    """Column a manifest's ``ligand_scores`` were taken from.

    Manifests written before ``ligand_score_column`` existed preferred CNN
    affinity whenever a GNINA run produced one, so infer it from the engine.
    """
    from docking_pro.shared.score_direction import CNN_SCORE_COLUMN, VINA_SCORE_COLUMN

    outputs = manifest.get("outputs") or {}
    recorded = outputs.get("ligand_score_column")
    if recorded in (CNN_SCORE_COLUMN, VINA_SCORE_COLUMN):
        return str(recorded)
    params = (manifest.get("inputs") or {}).get("docking_params") or {}
    engine = str(params.get("scoring_engine") or "vina").lower().strip()
    cnn_mode = str(params.get("cnn_scoring") or "rescore").lower().strip()
    if engine == "gnina" and cnn_mode != "none":
        return CNN_SCORE_COLUMN
    return VINA_SCORE_COLUMN


def manifest_best_ligand_scores(manifest: dict[str, Any]) -> tuple[dict[str, float], str]:
    """Return ``({ligand: best score across targets}, score_column)`` for a run."""
    from docking_pro.shared.score_direction import best_score

    column = manifest_score_column(manifest)
    scores: dict[str, float] = {}
    for ligand_id, target_scores in ((manifest.get("outputs") or {}).get("ligand_scores") or {}).items():
        if isinstance(target_scores, dict):
            best = best_score(target_scores.values(), column)
            if best is not None:
                scores[str(ligand_id)] = best
    return scores, column


def _resolve_active_ligands(
    config: dict[str, Any],
    screening_results: dict[str, Any],
    override: list[str] | None,
) -> list[str]:
    """Prefer caller override, then docked screening names, else config keys."""
    if override is not None:
        return list(override)
    names: list[str] = []
    seen: set[str] = set()
    for df in screening_results.values():
        if df is None or getattr(df, "empty", True):
            continue
        columns = getattr(df, "columns", None)
        if columns is None or "ligand_name" not in columns:
            continue
        for name in df["ligand_name"].astype(str).tolist():
            if name and name not in seen:
                seen.add(name)
                names.append(name)
    if names:
        return names
    return list((config.get("ligands") or {}).keys())


def write_run_manifest(run_dir: Path, manifest: dict[str, Any]) -> Path:
    """Persist manifest.json inside the run folder (atomic replace)."""
    path = run_dir / "manifest.json"
    tmp_path = path.with_suffix(".json.tmp")
    payload = json.dumps(manifest, indent=2)
    tmp_path.write_text(payload, encoding="utf-8")
    tmp_path.replace(path)
    return path


def begin_run_tracking(run_dir: Path, config: dict[str, Any]) -> str:
    """Write an in-progress manifest as soon as a run folder is created.

    The manifest records which process owns the run (pid plus the same
    boot/start-time identity the pipeline lock uses), so a recovery sweep can
    tell a genuinely abandoned run from one that is still executing even if the
    lock file is missing or was written for a different pid (11#12).
    """
    import os

    from docking_pro.pipeline.run_lock import _container_boot_token, _pid_start_time

    started_at = datetime.now(timezone.utc).isoformat()
    manifest = build_run_manifest(
        run_dir,
        config,
        {},
        status="in_progress",
        started_at=started_at,
    )
    pid = os.getpid()
    manifest["owner_process"] = {
        "pid": pid,
        "boot_token": _container_boot_token(),
        "pid_start_time": _pid_start_time(pid),
    }
    write_run_manifest(run_dir, manifest)
    return started_at


def _run_owner_is_another_live_process(manifest: dict[str, Any]) -> bool:
    """True when this run belongs to a *different* process that is still alive.

    Reuses the lock's own owner check, so a recycled pid or a restarted
    container does not read as alive.

    Runs owned by **this** process are deliberately still sweepable: the API's
    graceful shutdown must be able to finalize its own interrupted runs, and it
    is itself alive while doing so. 11#12 is about other processes' runs, so
    the carve-out leaves the fix intact.
    """
    import os

    owner = manifest.get("owner_process")
    if not isinstance(owner, dict):
        return False
    pid = owner.get("pid")
    if pid is None or int(pid) == os.getpid():
        return False
    from docking_pro.pipeline.run_lock import _is_lock_owner_alive

    try:
        return bool(_is_lock_owner_alive(owner))
    except Exception:  # pragma: no cover - never block recovery on this check
        return False


def finalize_run_manifest(
    run_dir: Path,
    config: dict[str, Any],
    screening_results: dict[str, Any] | None,
    *,
    status: str,
    started_at: str,
    error: str | None = None,
    warnings: list[str] | None = None,
    workflow_meta: dict[str, Any] | None = None,
    archived_files: list[str] | None = None,
    receptor_prep: dict[str, Any] | None = None,
    active_ligands: list[str] | None = None,
    ligand_prep: dict[str, Any] | None = None,
    binding_site: dict[str, Any] | None = None,
) -> Path:
    """Write the terminal manifest for a run (completed, failed, or partial)."""
    manifest = build_run_manifest(
        run_dir,
        config,
        screening_results,
        status=status,
        error=error,
        warnings=warnings,
        started_at=started_at,
        completed_at=datetime.now(timezone.utc).isoformat(),
        receptor_prep=receptor_prep,
        active_ligands=active_ligands,
        ligand_prep=ligand_prep,
        binding_site=binding_site,
    )
    if workflow_meta:
        manifest["workflow"] = workflow_meta
    if archived_files is not None:
        manifest.setdefault("outputs", {})["archived_files"] = archived_files
    path = write_run_manifest(run_dir, manifest)
    cleanup_temp_vina_maps()
    logger.info(
        "DOCKING FINISHED — run %s is %s. It is not still running. Open Results for poses and scores.",
        run_dir.name,
        status,
    )
    return path


def update_receptor_prep_sidecar(receptor_prep: dict[str, Any] | None) -> Path | None:
    """Merge per-target receptor-prep tool info into a ``results/`` sidecar file.

    Kept separate from ``manifest.json`` (which only reflects the most recent
    run) so the Results tab — which can show results merged additively across
    many runs — can show a prep-quality badge for every target ever prepped
    in this workspace, not just the ones touched by the latest run. Returns
    the sidecar path, or ``None`` when there is nothing new to record.
    """
    if not receptor_prep:
        return None
    path = rel("results", "receptor_prep.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    existing: dict[str, Any] = {}
    if path.is_file():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            existing = {}
    existing.update(receptor_prep)
    tmp_path = path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    tmp_path.replace(path)
    return path


def mark_run_failed(
    run_dir: Path | str,
    error: str,
    *,
    clean_vina_maps: bool = True,
    audit_may_raise: bool = True,
) -> None:
    """Mark an in-progress run as failed (e.g. after UI-level exception).

    Used by the UI "Cancel running pipeline" button and by
    ``sweep_stale_in_progress_runs`` (startup orphan recovery) — both bypass
    ``orchestrator._upsert_run_status`` entirely, so this is the second (and
    only other) audit-event hook point needed to cover every way a run can
    end up "failed".

    ``audit_may_raise=False`` is for the startup sweep: under
    ``DOCKING_PRO_AUDIT_STRICT=1`` with no audit key an audit failure would
    otherwise stop the sweep at the first orphan, leaving the rest
    ``in_progress`` and skipping that run's webhook.
    """
    _finalize_run_terminal(
        run_dir,
        status="failed",
        error=error,
        clean_vina_maps=clean_vina_maps,
        audit_may_raise=audit_may_raise,
    )


def mark_run_cancelled(run_dir: Path | str, error: str = "Cancelled by user") -> None:
    """Mark an in-progress run as cancelled (user/API cooperative cancel).

    Keeps job status and run-history status aligned as ``cancelled`` instead of
    recording a false ``failed`` outcome when the chemist intentionally stops.
    """
    _finalize_run_terminal(run_dir, status="cancelled", error=error)


def _finalize_run_terminal(
    run_dir: Path | str,
    *,
    status: str,
    error: str,
    clean_vina_maps: bool = True,
    audit_may_raise: bool = True,
) -> None:
    """Write a terminal status for a run that is still in progress.

    A run that has already finished is left alone: a cancel that arrives after
    the run completed used to rewrite a ``completed`` manifest as ``cancelled``
    and fire a webhook saying so (11#12).

    ``clean_vina_maps`` is false for the startup/shutdown sweeps, which may be
    looking at another process's station while its Vina batch is still reading
    those maps.

    ``audit_may_raise`` is passed through to ``record_audit_event_best_effort``;
    the startup sweep sets it false so one unrecordable audit event (strict, no
    audit key) does not stop the sweep at the first orphan.
    """
    path = Path(run_dir)
    manifest_path = path / "manifest.json"
    manifest: dict[str, Any]
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            manifest = {"run_id": path.name, "started_at": datetime.now(timezone.utc).isoformat()}
        else:
            current = str(manifest.get("status") or "").strip()
            if current and current != "in_progress":
                logger.info(
                    "Run %s already finished as %s; not rewriting it as %s",
                    path.name,
                    current,
                    status,
                )
                return
    else:
        manifest = {"run_id": path.name, "started_at": datetime.now(timezone.utc).isoformat()}
    manifest["status"] = status
    manifest["error"] = error
    manifest["completed_at"] = datetime.now(timezone.utc).isoformat()
    write_run_manifest(path, manifest)

    audit_event = "run_cancelled" if status == "cancelled" else "run_failed"
    if get_tier_manager().is_feature_enabled(Feature.AUDIT_TRAIL):
        from docking_pro.compliance.audit_events import record_audit_event_best_effort

        record_audit_event_best_effort(
            audit_event,
            resolve_run_user(),
            {
                "run_id": manifest.get("run_id", path.name),
                "station_id": get_active_station(),
                "project_name": manifest.get("project_name"),
                "status": status,
                "error": error,
            },
            context=f"for {status} run {path.name}",
            logger=logger,
            may_raise=audit_may_raise,
        )

    try:
        from docking_pro.integrations.webhooks import maybe_notify_run_webhook

        maybe_notify_run_webhook(
            run_id=str(manifest.get("run_id", path.name)),
            station_id=get_active_station(),
            project_name=manifest.get("project_name"),
            status=status,
            manifest=manifest,
        )
    except Exception as exc:
        logger.warning("Could not notify webhook for %s run %s: %s", status, path.name, exc)

    if clean_vina_maps:
        cleanup_temp_vina_maps()


def cleanup_temp_vina_maps() -> None:
    """Remove temporary Vina affinity maps after a run finishes.

    Maps are only needed while that Vina batch is docking. Leaving them after
    success (or fail/cancel) costs ~100+ MiB per oversized target.
    """
    try:
        maps_root = rel("results", "vina_maps")
        if maps_root.exists():
            shutil.rmtree(maps_root, ignore_errors=True)
            maps_root.mkdir(parents=True, exist_ok=True)
            logger.info("Cleaned temporary vina_maps after run")
    except Exception as exc:
        logger.warning("Could not clean vina_maps: %s", exc)


def sweep_stale_in_progress_runs(
    *,
    stale_after_seconds: int = 900,
    dead_lock_pid: int | None = None,
    dead_lock_run_id: str | None = None,
    keep_run_id: str | None = None,
) -> list[str]:
    """Finalize orphaned in-progress manifests during startup recovery.

    The dead lock owner run (if provided) is always marked failed immediately.
    ``keep_run_id`` is never touched (the live lock owner, or the run about
    to start). Other in-progress runs are swept when their ``started_at`` is
    older than ``stale_after_seconds``.
    """
    runs_dir = rel("runs")
    if not runs_dir.is_dir():
        return []

    now = datetime.now(timezone.utc)
    recovered: list[str] = []
    dead_run_id = (dead_lock_run_id or "").strip() or None
    keep_id = (keep_run_id or "").strip() or None

    for run_dir in sorted(runs_dir.glob("run_*")):
        if keep_id and run_dir.name == keep_id:
            continue
        manifest_path = run_dir / "manifest.json"
        if not manifest_path.is_file():
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if manifest.get("status") != "in_progress":
            continue
        if run_dir.name != dead_run_id and _run_owner_is_another_live_process(manifest):
            # Another live process is still executing this run: honouring only
            # the lock misses a run whose lock file is gone or was acquired for
            # a different pid (11#12). This process's own runs stay sweepable,
            # so shutdown can still close out its own. The dead lock owner is
            # failed unconditionally, below.
            continue

        should_fail = False
        if dead_run_id and run_dir.name == dead_run_id:
            should_fail = True
            reason = (
                f"Recovered stale in-progress run from dead process pid={dead_lock_pid}"
                if dead_lock_pid is not None
                else "Recovered stale in-progress run from dead process"
            )
        else:
            started_at_raw = str(manifest.get("started_at") or "").strip()
            started_at: datetime | None = None
            if started_at_raw:
                try:
                    started_at = datetime.fromisoformat(started_at_raw.replace("Z", "+00:00"))
                except ValueError:
                    started_at = None
            if started_at is None or (now - started_at) >= timedelta(seconds=max(stale_after_seconds, 0)):
                should_fail = True
            reason = "Recovered stale in-progress run during startup sweep"

        if not should_fail:
            continue
        mark_run_failed(run_dir, reason, clean_vina_maps=False, audit_may_raise=False)
        recovered.append(run_dir.name)

    return recovered


def _keep_run_id_from_active_lock() -> str | None:
    """Return the live pipeline lock owner, or None when no lock is active."""
    from docking_pro.pipeline.run_lock import is_lock_active, read_lock

    if not is_lock_active():
        return None
    lock = read_lock() or {}
    candidate = lock.get("run_id")
    return str(candidate) if candidate else None


def sweep_interrupted_runs_all_stations(
    reason: str | None = None,
    *,
    keep_live_lock_owner: bool = True,
) -> list[str]:
    """Mark leftover in-progress runs failed across every workspace station.

    Each station passes the active lock's ``run_id`` as ``keep_run_id``, so a
    genuinely executing run is never marked failed — including at shutdown,
    where the lock may be held by the Streamlit UI, the desktop app or a second
    API process whose dock is still running (11#12). This process's own
    leftover run is recovered by the next startup sweep, once its pid is gone.

    ``keep_live_lock_owner`` is kept for callers that still pass it, but the
    live lock owner is now always spared.
    """
    from docking_pro.paths import active_station_context, clear_paths_cache
    from docking_pro.workspace.manager import list_stations

    recovered: list[str] = []
    try:
        stations = list_stations() or []
    except Exception:
        logger.warning("Could not list stations for interrupted-run sweep", exc_info=True)
        return recovered

    for station in stations:
        station_id = ""
        if isinstance(station, str):
            station_id = station
        elif isinstance(station, dict):
            station_id = str(station.get("id") or station.get("station_id") or "").strip()
        if not station_id:
            continue
        try:
            with active_station_context(station_id):
                clear_paths_cache()
                # The live lock owner is spared even at shutdown: the lock may
                # belong to the Streamlit UI, the desktop app or a second API
                # process whose dock is still running (11#12). This process's
                # own leftover run is recovered by the next startup sweep,
                # when its pid is gone and the lock is no longer active.
                keep_run_id = _keep_run_id_from_active_lock()
                found = sweep_stale_in_progress_runs(
                    stale_after_seconds=0,
                    keep_run_id=keep_run_id,
                )
                recovered.extend(f"{station_id}:{name}" for name in found)
        except Exception:
            logger.warning(
                "Could not sweep interrupted runs for station %s", station_id, exc_info=True
            )
        finally:
            clear_paths_cache()
    if recovered:
        logger.info(
            "Finalized interrupted in-progress run(s): %s%s",
            ", ".join(recovered),
            f" ({reason})" if reason else "",
        )
    return recovered


def _copy_rows_for_run(source: Path, target: Path, run_id: str) -> bool:
    """Copy only ``run_id``'s rows of a cumulative CSV. False if it can't be scoped."""
    try:
        import pandas as pd

        frame = pd.read_csv(source)
    except Exception:
        return False
    if "run_id" not in frame.columns:
        return False
    frame[frame["run_id"].astype(str) == str(run_id)].to_csv(target, index=False)
    return True


def _archive_target_poses(
    target_src: Path, target_dst: Path, run_id: str, notes: list[str]
) -> list[str]:
    """Copy one target's poses for this run only (11#13).

    12#3: when the screening CSV could not say which poses are this run's, the
    fallback copied *every* pose in ``results/docked_poses/<target>/`` -- the
    whole station's history -- into this run's folder, and said so only in the
    log. A run archive is the record a scientist keeps and may submit with a
    paper, so poses that cannot be shown to belong to this run are left out and
    named in ``ARCHIVE_INCOMPLETE.txt`` instead. Nothing is lost: the poses stay
    in ``results/docked_poses/``; only this copy of them is withheld.
    """
    wanted: set[str] | None = None
    reason = ""
    screening_csv = target_src / f"{target_src.name}_screening_results.csv"
    if not screening_csv.is_file():
        reason = f"{screening_csv.name} is not there"
    else:
        try:
            import pandas as pd

            frame = pd.read_csv(screening_csv)
            missing = [
                column
                for column in ("run_id", "docked_pdbqt")
                if column not in frame.columns
            ]
            if missing:
                reason = f"{screening_csv.name} has no {' or '.join(missing)} column"
            else:
                rows = frame[frame["run_id"].astype(str) == str(run_id)]
                wanted = {
                    Path(str(value)).name
                    for value in rows["docked_pdbqt"].tolist()
                    if str(value).strip() and str(value) != "nan"
                }
        except Exception as exc:
            reason = f"{screening_csv.name} could not be read ({exc})"

    copied: list[str] = []
    omitted: list[str] = []
    target_dst.mkdir(parents=True, exist_ok=True)
    for item in sorted(target_src.iterdir()):
        if item.is_dir():
            continue
        destination = target_dst / item.name
        try:
            if item.suffix.lower() == ".csv":
                if not _copy_rows_for_run(item, destination, run_id):
                    shutil.copy2(item, destination)
                    notes.append(
                        f"docked_poses/{target_src.name}/{item.name} was copied whole: its"
                        " rows could not be narrowed to this run, so it may hold rows"
                        " from other runs."
                    )
                copied.append(str(destination))
            elif wanted is None:
                omitted.append(item.name)
            elif item.name not in wanted:
                continue
            else:
                shutil.copy2(item, destination)
                copied.append(str(destination))
        except OSError as exc:
            logger.warning("Could not archive %s: %s", item, exc)
            notes.append(f"docked_poses/{target_src.name}/{item.name} was not archived: {exc}")

    if omitted:
        logger.error(
            "Run %s: %d pose file(s) for %s left out of the archive because %s",
            run_id,
            len(omitted),
            target_src.name,
            reason,
        )
        listed = ", ".join(omitted[:20])
        if len(omitted) > 20:
            listed += f" and {len(omitted) - 20} more"
        notes.append(
            f"docked_poses/{target_src.name}/ holds {len(omitted)} pose file(s) that could"
            f" not be shown to belong to this run, because {reason}. They were NOT copied"
            " here rather than be filed as this run's work. They are still in"
            f" results/docked_poses/{target_src.name}/. Left out: {listed}"
        )
    return copied


def archive_run_outputs(run_dir: Path) -> list[str]:
    """Copy this run's result artifacts into the immutable run folder.

    11#13: the station's ``results/`` tree is cumulative, so copying it whole put
    every earlier run's rows and poses inside this run's archive. An archive that
    claims to be one run's record has to hold one run's rows, or an export, a
    comparison or an audit reads another run's numbers as this one's. Rows are
    filtered by ``run_id`` and poses by this run's screening rows; anything that
    cannot be scoped is copied whole, with a warning.
    """
    run_id = run_dir.name
    copied: list[str] = []
    notes: list[str] = []
    for name in RUN_ARTIFACTS:
        if name in {"config_snapshot.yaml", "manifest.json"}:
            continue
        source = rel("results", name) if name != "docking_summary_report.txt" else rel("results", name)
        if not source.exists() and name == "docking_summary_report.txt":
            source = rel("results", "summary_report.txt")
            name = "summary_report.txt"
        if not source.exists():
            continue
        target = run_dir / Path(name).name
        try:
            if source.suffix.lower() == ".csv" and _copy_rows_for_run(source, target, run_id):
                copied.append(str(target))
                continue
            shutil.copy2(source, target)
            copied.append(str(target))
        except OSError as exc:
            logger.warning("Could not archive %s: %s", source, exc)

    figures_src = rel("figures")
    if figures_src.is_dir():
        figures_dst = run_dir / "figures"
        figures_dst.mkdir(parents=True, exist_ok=True)
        for png in figures_src.glob("*.png"):
            try:
                shutil.copy2(png, figures_dst / png.name)
                copied.append(str(figures_dst / png.name))
            except OSError:
                pass

    plots_src = rel("results", "plots")
    if plots_src.is_dir():
        plots_dst = run_dir / "plots"
        plots_dst.mkdir(parents=True, exist_ok=True)
        for png in plots_src.glob("*.png"):
            try:
                shutil.copy2(png, plots_dst / png.name)
                copied.append(str(plots_dst / png.name))
            except OSError:
                pass

    poses_src = rel("results", "docked_poses")
    if poses_src.is_dir():
        poses_dst = run_dir / "docked_poses"
        if poses_dst.exists():
            shutil.rmtree(poses_dst)
        poses_dst.mkdir(parents=True, exist_ok=True)
        for target_src in sorted(path for path in poses_src.iterdir() if path.is_dir()):
            copied.extend(
                _archive_target_poses(target_src, poses_dst / target_src.name, run_id, notes)
            )
        for loose in sorted(path for path in poses_src.iterdir() if path.is_file()):
            try:
                shutil.copy2(loose, poses_dst / loose.name)
                copied.append(str(poses_dst / loose.name))
            except OSError as exc:
                logger.warning("Could not archive %s: %s", loose, exc)

    note_path = run_dir / ARCHIVE_NOTE_NAME
    if notes:
        note_path.write_text(
            f"This archive is NOT a complete record of run {run_id}.\n"
            "Read this before using it as the record of what was docked.\n\n"
            + "\n\n".join(f"- {note}" for note in notes)
            + "\n",
            encoding="utf-8",
        )
        copied.append(str(note_path))
    elif note_path.exists():
        # An earlier archive of this run folder left a note that no longer holds.
        note_path.unlink(missing_ok=True)

    return copied


def list_run_history(limit: int = 20) -> list[dict[str, Any]]:
    """Return recent run folders with manifest metadata.

    ``orphaned`` is set only when status is ``in_progress`` and the run is
    *not* the live pipeline lock owner (P3-017). A genuinely executing run
    stays ``orphaned: false``.
    """
    from docking_pro.pipeline.run_lock import is_lock_active, read_lock

    runs_dir = rel("runs")
    if not runs_dir.is_dir():
        return []

    live_run_id: str | None = None
    if is_lock_active():
        lock = read_lock() or {}
        candidate = lock.get("run_id")
        if candidate:
            live_run_id = str(candidate)

    entries: list[dict[str, Any]] = []
    for run_dir in sorted(runs_dir.iterdir(), reverse=True):
        if not run_dir.is_dir() or not run_dir.name.startswith("run_"):
            continue
        manifest_path = run_dir / "manifest.json"
        meta: dict[str, Any] = {"run_id": run_dir.name, "path": str(run_dir)}
        if manifest_path.exists():
            try:
                meta.update(json.loads(manifest_path.read_text(encoding="utf-8")))
            except json.JSONDecodeError:
                meta["status"] = "unknown"
        else:
            meta["status"] = "in_progress"
        if meta.get("status") == "in_progress":
            meta["orphaned"] = meta.get("run_id") != live_run_id
        entries.append(meta)
        if len(entries) >= limit:
            break
    return entries
