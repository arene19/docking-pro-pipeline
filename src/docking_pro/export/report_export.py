"""Scope-aware report export."""

from __future__ import annotations

import glob
import json
from collections.abc import Mapping
from io import BytesIO
from pathlib import Path
from typing import Any

import pandas as pd

from docking_pro.chemistry.enantiomer_tools import count_chiral_centers, format_stereocenters
from docking_pro.pipeline.pose_validity import (
    POSE_STRAIN_COLUMN,
    POSE_VALIDITY_CHECKS_COLUMN,
)
from docking_pro.export.derived_columns import (
    CNN_AFFINITY_COLUMN,
    ENGINE_COLUMN,
    GNINA_ENGINE,
    SCORE_COLUMN,
    annotate_diversity,
    apply_derived_columns,
    derived_column_names,
    derived_columns_csv_comment_lines,
    ranks_on_cnn_affinity,
    row_has_kcal_score,
    score_size_bias_note,
)
from docking_pro.export.ligand_provenance import (
    derive_ligand_provenance,
    is_enumerant_of,
    ligand_id_from_docked_pdbqt,
    resolve_parent_ligand_id,
)
from docking_pro.export.limitations import export_metadata_csv_comment_lines, limitations_csv_comment_lines
from docking_pro.logging_config import get_logger
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.paths import rel
from docking_pro.pipeline.analysis import key_interactions_from_row, match_plip_rows
from docking_pro.workflow.results_view import filter_dataframe_by_scope
from rdkit import Chem

logger = get_logger(__name__)


def _stereo_export_fields(smiles: str | None) -> tuple[str, str]:
    """Return (Stereocenters summary, Stereo_Warning) for export columns (P2-011)."""
    if not smiles or not str(smiles).strip():
        return "", ""
    try:
        mol = Chem.MolFromSmiles(str(smiles).strip())
        if mol is None:
            return "", ""
        Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
        centers = [
            (idx, label)
            for idx, label in Chem.FindMolChiralCenters(
                mol, includeUnassigned=False, useLegacyImplementation=False
            )
            if label in ("R", "S")
        ]
        if not centers:
            n = count_chiral_centers(smiles)
            if n == 0:
                return "", ""
            return f"{n} chiral center(s) (unassigned)", ""
        summary = format_stereocenters(centers)
        warning = ""
        if len(centers) > 1:
            warning = (
                f"{len(centers)} chiral centers; _R/_S naming follows the lowest-index "
                "center only — see Stereocenters for full CIP labels."
            )
        return summary, warning
    except Exception:
        return "", ""


def _ligand_smiles_lookup() -> dict[str, str]:
    """Best-effort map of ligand_name → SMILES from the active station config."""
    try:
        from docking_pro.pipeline.config_utils import load_config

        config = load_config()
    except Exception:
        return {}
    out: dict[str, str] = {}
    for name, entry in (config.get("ligands") or {}).items():
        if isinstance(entry, dict):
            smiles = entry.get("smiles")
        else:
            smiles = entry
        if smiles:
            out[str(name)] = str(smiles)
    return out
def _licence_marking() -> str | None:
    try:
        from docking_pro.licensing.license_manager import development_licence_marking

        return development_licence_marking()
    except Exception:  # pragma: no cover - a marking must never block an export
        logger.warning("Could not determine the licence marking for an export", exc_info=True)
        return None


def build_run_caveats(run_id: str | None) -> dict[str, Any]:
    """Load a run's warnings/status/skip caveats from its ``manifest.json``.

    Warnings are correctly collected during a docking run (see
    ``add_run_warning`` / ``consume_run_warnings`` in
    ``pipeline/docking_engine.py``) and persisted to the run manifest, but
    until this helper existed no export surface (PDF/CSV/Excel/methods text)
    ever read them back — a customer reviewing a report months later had no
    way to tell if anything was degraded or skipped during that run. This
    helper is the single source of truth all export formats should use.

    Never raises: returns all-empty defaults when ``run_id`` is missing or
    the manifest can't be read, so a broken/missing manifest never blocks an
    export.
    """
    caveats: dict[str, Any] = {
        "run_id": run_id,
        "warnings": [],
        "status": None,
        "error": None,
        "post_dock_hbond_skips": [],
        # Set only on a development build whose paid tier came from an
        # in-process development key (tier hardening): marking is the fallback
        # for that path, refusal is the control everywhere else.
        "licence_marking": _licence_marking(),
        # Whether PLIP actually ran, AFTER the tier gate -- the run's own record,
        # not its request. ``None`` means the run did not record it. Read by
        # ``_plip_absent_status`` so an export can say which of "not profiled",
        # "profiled, no row for this pose" and "not recorded" an empty
        # interaction cell means.
        "plip_profiled": None,
    }
    if not run_id:
        return caveats
    manifest_path = rel("runs", str(run_id), "manifest.json")
    if not manifest_path.is_file():
        return caveats
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Could not read manifest for run caveats %s: %s", run_id, exc)
        return caveats
    caveats["warnings"] = [str(w) for w in (manifest.get("warnings") or [])]
    caveats["status"] = manifest.get("status")
    caveats["error"] = manifest.get("error")
    workflow_meta = manifest.get("workflow") or {}
    caveats["post_dock_hbond_skips"] = [str(s) for s in (workflow_meta.get("post_dock_hbond_skips") or [])]
    caveats["plip_profiled"] = workflow_meta.get("plip_profiled")
    return caveats


def has_run_caveats(caveats: dict[str, Any]) -> bool:
    """True when a caveats dict has anything worth surfacing to the reader."""
    if caveats.get("warnings") or caveats.get("post_dock_hbond_skips") or caveats.get("licence_marking"):
        return True
    if caveats.get("error"):
        return True
    status = caveats.get("status")
    return bool(status and status != "completed")


def run_caveats_lines(caveats: dict[str, Any]) -> list[str]:
    """Human-readable caveat lines shared by PDF/CSV/methods export surfaces.

    Collapses repeated "Dominant protonation fallback" warnings into one summary
    so PDFs stay readable when many non-ionizable fragments are screened.
    """
    lines: list[str] = []
    if caveats.get("licence_marking"):
        lines.append(str(caveats["licence_marking"]))
    status = caveats.get("status")
    if status and status != "completed":
        lines.append(f"Run status: {status}")
    if caveats.get("error"):
        lines.append(f"Run error: {caveats['error']}")

    protonation_fallbacks: list[str] = []
    other_warnings: list[str] = []
    for warning in caveats.get("warnings") or []:
        text = str(warning)
        if "Dominant protonation fallback" in text:
            protonation_fallbacks.append(text)
        else:
            other_warnings.append(text)

    if protonation_fallbacks:
        n = len(protonation_fallbacks)
        lines.append(
            f"Note: {n} input(s) used dominant protonation fallback (no ionizable sites "
            "detected). Common for hydrocarbons/simple fragments — docking still ran; "
            "this is informational, not a failure."
        )
    for warning in other_warnings:
        lines.append(f"Warning: {warning}")
    for skip in caveats.get("post_dock_hbond_skips") or []:
        lines.append(f"Post-dock filter skip: {skip}")
    return lines


def _row_run_id(row: Any) -> str:
    """The row's run id as a usable string, or "" when it has none."""
    raw = row.get("run_id") if hasattr(row, "get") else None
    run_id = str(raw).strip() if raw is not None and not (isinstance(raw, float) and pd.isna(raw)) else ""
    return "" if run_id.lower() == "nan" else run_id


#: Written into an interaction cell when profiling RAN for this pose and found
#: no contact of that kind. A measured absence is not the same fact as a cell
#: left empty because nothing was profiled, and the two used to read identically
#: -- worse than identically, inverted: see ``_plip_absent_status``.
PLIP_NONE_DETECTED = "none detected"

#: ``PLIP_Status`` when no interaction-profile row covers this export row. Three
#: outcomes, never collapsed into one, and each keyed to what the run recorded.
#:
#: ``not measured`` and not ``not run``: #156 (merged as ``bfa6ce7``) makes
#: ``plip_profiled`` record the OUTCOME rather than the gate's answer, so a
#: False also covers a run that enabled profiling, attempted it, and produced
#: nothing -- which is every install without the PLIP package. "not run" would
#: tell that Pro user they forgot to switch it on, when they switched it on and
#: it degraded silently. A cell must not assert what nobody established; that is
#: F4's own mistake. What False always guarantees is that nothing was measured,
#: so say that, and leave WHICH cause to the run warnings. Enumerated rather
#: than counted: a tally in a comment rots. #156's author caught an earlier
#: draft saying "which-of-the-two"; checking the orchestrator showed their own
#: three was only their own function's branches; and they then found the list
#: was the wrong SHAPE, not just short -- it had flattened two independent axes
#: into one row each. A False is a point on both of the axes below. Axis A is
#: NOT #156's doing: it is the tier gate inside ``effective_enable_plip``
#: (``run_defaults.py:104-119``), which long predates it. What #156 changed is
#: that a False finally reflects the OUTCOME rather than the gate's answer,
#: which is what makes axis B reachable at all. Re-read against ``main`` after
#: #156 merged, rather than carried forward from when it was a branch:
#:
#: A. how ``enable_plip`` came to be what it is (``orchestrator.py:715-740``):
#:    - never asked, stayed off -- ``run_enable_plip: False``, the shipped
#:      default, so this is what most rows say. SILENT, deliberately: a warning
#:      here would ride on every run ever made.
#:    - asked, tier refused -> ``plip_tier_downgrade_warning``.
#:    - an H-bond pharmacophore filter was set and the tier refused PLIP
#:      OUTRIGHT -> ``plip_hbond_tier_downgrade_warning``. Not "PLIP ran and the
#:      filter was dropped": that branch is ``elif not enable_plip``, so the
#:      enforcement went with the refusal.
#:    - never asked, but an H-bond filter AUTO-ENABLED it (``:722``,
#:      ``if enable_plip and not plip_requested``; the mechanism is
#:      ``effective_enable_plip`` forcing ``want = True`` at
#:      ``run_defaults.py:117``, then gating on ``Feature.PLIP``). Logged only,
#:      not added to the manifest -- so when such a run then produces nothing,
#:      the disclosure that reaches the artefact comes from axis B, and reaches a
#:      user who never ticked PLIP at all. They set a pharmacophore filter, and
#:      the filter needs contacts to enforce. Found by #156's author against this
#:      list, which is what an enumeration is for.
#:
#: B. when ``enable_plip`` is True, why nothing was produced -- all three route
#:    through ``plip_unavailable_warning``: the PLIP package is absent (every
#:    install that is not the Docker image), no pose was available to profile
#:    (``attempted == 0``), or it ran and produced nothing for any pose.
#:
#: The property that makes the two axes safe to enumerate, and which neither
#: chat had stated: B's warning is guarded by ``if enable_plip and not
#: plip_produced`` (``orchestrator.py:1678``), so it CANNOT fire in either
#: refusal case, where ``enable_plip`` is already False. Every cause therefore
#: produces exactly one disclosure, or for the silent default none. **Relaxing
#: that guard to ``if not plip_produced`` would make a tier-refused row carry two
#: warnings that say different things.**
PLIP_STATUS_NOT_MEASURED = "not measured"
PLIP_STATUS_NO_PROFILE = "no profile"
PLIP_STATUS_UNRECORDED = "not recorded"


def _plip_absent_status(row: Any, cache: dict[str, bool | None]) -> str:
    """``PLIP_Status`` for a row that no interaction profile covers.

    Keyed to ``manifest.workflow.plip_profiled`` -- what the run RECORDED, after
    the tier gate -- never to ``run_enable_plip``, which is only the request and
    which ``config_snapshot.yaml`` keeps from before any gate. Same rule as the
    methods paragraph's PLIP clause and ``used_features``: a request is not a
    record of what happened.

    The three answers are kept apart because they are three different facts, and
    a reader can act on each: *not measured* means no interaction profile exists
    for this run at all -- either nobody asked for one (the shipped default on
    every tier is ``run_enable_plip: False``, so this is what most rows say) or
    profiling was enabled and produced none, which the run warnings name; *no
    profile* means profiling ran and produced profiles but not for this pose,
    which is a gap worth chasing; *not recorded* means the run predates the flag
    and the export cannot tell -- stated rather than guessed.

    ``manifest.workflow.plip_requested`` would split the first of those into
    "nobody asked" and "asked and got nothing", and this could gain a fourth
    answer. It deliberately does not -- but NOT for the reason an earlier draft
    of this docstring gave. That draft said the key "is not on ``main``", which
    was simply false: ``542264f`` put ``plip_requested`` in the manifest before
    this branch was cut, and nobody re-checked the claim before writing it down
    as the justification. Recorded here rather than quietly deleted, because a
    wrong reason attached to a right decision is how the next person inherits
    the wrongness.

    The reasons that do hold: this change was asked to key the cell off what the
    run RECORDED rather than what it was ASKED for, and ``plip_requested`` is
    the request; and the cause a fourth answer would name already reaches the
    artefact through ``plip_tier_downgrade_warning`` and
    ``plip_unavailable_warning``, so the cell would be restating a disclosure
    rather than adding one. A sixth status word also changes a user-facing
    vocabulary that ``limitations.py`` and ``SCIENTIFIC_LIMITATIONS.md`` now
    pin, so it wants its own PR and its own review.
    """
    run_id = _row_run_id(row)
    if not run_id:
        return PLIP_STATUS_UNRECORDED
    if run_id not in cache:
        cache[run_id] = build_run_caveats(run_id).get("plip_profiled")
    profiled = cache[run_id]
    if profiled is False:
        return PLIP_STATUS_NOT_MEASURED
    if profiled is True:
        return PLIP_STATUS_NO_PROFILE
    return PLIP_STATUS_UNRECORDED


def plip_cell_text(value: Any) -> str:
    """An interaction cell's text, with every "nothing here" spelling flattened.

    ``interaction_profile.csv`` stores the literal string ``"None"`` for an
    absent contact (``analysis.key_interactions_from_row``), and ``"None"`` is
    in pandas' default NA list -- so it is read back as ``NaN``. ``NaN`` is
    truthy, which is why ``pl.get("Key_Interactions") or <fallback>`` used to
    put a bare ``NaN`` in the export and never reach its own fallback.
    """
    if value is None:
        return ""
    if isinstance(value, float) and pd.isna(value):
        return ""
    text = str(value).strip()
    return "" if text.lower() in {"", "none", "nan", "<na>"} else text


def plip_cell_is_empty(value: Any) -> bool:
    """True when an interaction cell has no residue to show.

    Includes :data:`PLIP_NONE_DETECTED`, which is a measured absence and so has
    nothing to render. Shared with ``pdf_export`` so this vocabulary is defined
    once: it used to be a ``{"none", "nan", ""}`` literal in two PDF helpers,
    and a third spelling would have read as a contact and printed "yes".
    """
    text = plip_cell_text(value)
    return not text or text.lower() == PLIP_NONE_DETECTED


def _row_status(row: Any, cache: dict[str, str | None]) -> str:
    """Ligand status, qualified by its run's status when that run did not complete."""
    base = "Success" if row.get("success", True) else "Failed"
    run_id = _row_run_id(row)
    if not run_id:
        return base
    if run_id not in cache:
        cache[run_id] = build_run_caveats(run_id).get("status")
    status = cache[run_id]
    if status and status != "completed":
        return f"{base} (run {status})"
    return base


EXPORT_COLUMNS = [
    "Ligand_ID",
    "Parent_Ligand_ID",
    "Enum_Type",
    "Docking_Score_kcal_mol",
    "Heuristic_Binder_Band",
    # Registry-driven derived ranking metrics (ligand efficiency and friends).
    # They are spliced in here, next to the score they normalise, so that adding
    # an entry to DERIVED_COLUMNS is the whole of adding a column — see
    # docking_pro/export/derived_columns.py.
    *derived_column_names(),
    # The encoded check map the derived Pose_* columns are computed from. It
    # travels with them so a reader of the CSV can see exactly which checks ran
    # and which were skipped, not only the verdict.
    POSE_VALIDITY_CHECKS_COLUMN,
    "Key_Interactions_PLIP",
    "H_Bond_Residues",
    "Weighted_Contact_Count",
    "Interaction_Score",
    "Num_Total_Contacts",
    "ADMET_Ranking_Note",
    "PLIP_Status",
    "MW",
    "LogP",
    "QED",
    "Lipinski_Pass",
    "SA_Score",
    "SA_Pass",
    "PAINS_Alert",
    "PAINS_Pass",
    "heuristic_hERG_risk",
    "heuristic_cyp_inhibition_risk",
    "heuristic_logS_estimate",
    "HBD",
    "HBA",
    "TPSA",
    "SMILES",
    "Stereocenters",
    "Stereo_Warning",
    "Target",
    "Status",
    "Scoring_Engine",
    "CNN_Score",
    "GNINA_Ranking_Score_pK",
    "CNN_Affinity_pK",
    "run_id",
]

BINDER_BAND_COLUMN = "Heuristic_Binder_Band"
LEGACY_BINDER_BAND_COLUMN = "Binder_Strength"


def resolve_binder_band_column(df: pd.DataFrame) -> str | None:
    """Return the binder-band column present in *df* (export or legacy name)."""
    for name in (BINDER_BAND_COLUMN, LEGACY_BINDER_BAND_COLUMN):
        if name in df.columns:
            return name
    return None


def binder_band_value(row: pd.Series) -> str:
    """Read strong/medium/weak band from export or legacy column names."""
    for name in (BINDER_BAND_COLUMN, LEGACY_BINDER_BAND_COLUMN):
        value = row.get(name)
        if value is not None and not (isinstance(value, float) and pd.isna(value)):
            return str(value)
    return "Unknown"

_PRO_ONLY_EXPORT_COLUMNS = frozenset({"CNN_Score", "CNN_Affinity_pK", "GNINA_Ranking_Score_pK"})


def neutralize_spreadsheet_formulas(value: Any) -> Any:
    """Prefix Excel-triggering cell text so IDs cannot become formulas."""
    if not isinstance(value, str):
        return value
    trimmed = value.lstrip()
    if trimmed[:1] in {"=", "+", "-", "@"}:
        return "'" + value
    return value


def _may_hold_text(series: pd.Series) -> bool:
    """True for columns that can carry cell text.

    pandas 3 stores text as the ``str`` (StringDtype) dtype, so a bare
    ``dtype == object`` test misses every text column there.
    """
    dtype = series.dtype
    return (
        pd.api.types.is_object_dtype(dtype)
        or pd.api.types.is_string_dtype(dtype)
        or isinstance(dtype, pd.CategoricalDtype)
    )


def _neutralize_export_frame(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    working = df.copy()
    for column in working.columns:
        if _may_hold_text(working[column]):
            working[column] = working[column].map(neutralize_spreadsheet_formulas)
    return working
_ADMET_EXPORT_COLUMNS = frozenset(
    {
        "MW",
        "LogP",
        "QED",
        "Lipinski_Pass",
        "SA_Score",
        "SA_Pass",
        "PAINS_Alert",
        "PAINS_Pass",
        "heuristic_hERG_risk",
        "heuristic_cyp_inhibition_risk",
        "heuristic_logS_estimate",
        "HBD",
        "HBA",
        "TPSA",
    }
)


def _row_primary_score(row: pd.Series, *, gnina_enabled: bool) -> float | None:
    """Return the engine-appropriate primary ranking score for one screening row."""
    engine = str(row.get("scoring_engine", "vina")).lower().strip()
    if engine == "gnina" and gnina_enabled:
        cnn = row.get("best_cnn_affinity")
        if cnn is not None and not (isinstance(cnn, float) and pd.isna(cnn)):
            return float(cnn)
    score = row.get("best_affinity")
    if score is None or (isinstance(score, float) and pd.isna(score)):
        return None
    return float(score)


def docking_score_column_label(df: pd.DataFrame) -> str:
    """Header for the docking score column, named from what the column holds.

    Used by the Streamlit results table and its filters.  Keyed off the set of
    engine *labels* this called a GNINA-labelled frame "GNINA CNN affinity
    (kcal/mol)" whatever was in it — which is wrong twice over on the rows
    where it matters.  A ``cnn_scoring: none`` run, and GNINA results read on
    a tier without ``Feature.GNINA``, both hold a genuine Vina kcal/mol score
    under a ``gnina`` label; and CNN affinity is a predicted pK, never
    kcal/mol (``shared/score_direction.py``, ``limitations.py``), so the old
    string named two different quantities at once.

    The question is per row — ``ranks_on_cnn_affinity`` — and the header is
    only allowed to name a quantity that is true of every row under it.
    """
    if df.empty or ENGINE_COLUMN not in df.columns:
        return "Docking score (kcal/mol)"
    engines = {str(value).lower().strip() for value in df[ENGINE_COLUMN].dropna().unique()}
    engines.discard("")
    if GNINA_ENGINE in engines:
        # Only a GNINA row can be ranked on a CNN affinity, so only then is
        # the per-row pass worth its cost on a screening-sized frame.
        cnn_ranked = [ranks_on_cnn_affinity(record) for record in df.to_dict("records")]
        if all(cnn_ranked):
            return "Docking score — GNINA CNN affinity (predicted pK)"
        if any(cnn_ranked):
            return "Docking score — see Scoring_Engine column"
    if engines == {"vinardo"}:
        return "Docking score — Vinardo (kcal/mol)"
    if engines == {GNINA_ENGINE}:
        # Labelled GNINA, holding the Vina affinity GNINA still reports. The
        # same sentence Efficiency_Basis puts on these rows.
        return "Docking score — Vina (kcal/mol) from a GNINA run"
    if (engines - {"vina", GNINA_ENGINE}) or len(engines) > 1:
        return "Docking score (kcal/mol) — see Scoring_Engine column"
    return "Docking score — Vina (kcal/mol)"


def _export_rank_key(df: pd.DataFrame) -> pd.Series:
    """Docking score as a key where ascending means best-first.

    ``Docking_Score_kcal_mol`` holds GNINA CNN affinity (higher is better) on
    GNINA rows that have one, and Vina kcal/mol (lower is better) otherwise
    (see ``_row_primary_score``), so CNN rows are negated before sorting.
    """
    from docking_pro.shared.score_direction import CNN_SCORE_COLUMN, lower_is_better_key

    score = pd.to_numeric(df["Docking_Score_kcal_mol"], errors="coerce")
    if "CNN_Affinity_pK" not in df.columns or "Scoring_Engine" not in df.columns:
        return score
    cnn = pd.to_numeric(df["CNN_Affinity_pK"], errors="coerce")
    engine = df["Scoring_Engine"].astype(str).str.lower().str.strip()
    is_cnn = engine.eq("gnina") & cnn.notna() & cnn.eq(score)
    return score.where(~is_cnn, lower_is_better_key(score, CNN_SCORE_COLUMN))


def sort_export_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Sort export rows by the primary docking score used for ranking.

    When multiple scoring engines are present, sort *within* each engine
    group rather than across engines (Vina kcal/mol and GNINA CNN affinity
    are not interchangeable).
    """
    if df.empty or "Docking_Score_kcal_mol" not in df.columns:
        return df
    scored = df.assign(_sort_score=_export_rank_key(df))
    if "Scoring_Engine" in scored.columns:
        engines = {str(value).lower().strip() for value in scored["Scoring_Engine"].dropna().unique()}
        if len(engines) > 1:
            return (
                scored.sort_values(
                    ["Scoring_Engine", "_sort_score"],
                    na_position="last",
                )
                .drop(columns="_sort_score")
                .reset_index(drop=True)
            )
    return (
        scored.sort_values("_sort_score", na_position="last")
        .drop(columns="_sort_score")
        .reset_index(drop=True)
    )


def _resolve_manifest_scoring_engine(run_id: str | None) -> str:
    if not run_id:
        return "vina"
    manifest_path = rel("runs", str(run_id), "manifest.json")
    if not manifest_path.is_file():
        return "vina"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "vina"
    dock_params = (manifest.get("inputs") or {}).get("docking_params") or {}
    return str(dock_params.get("scoring_engine", "vina")).lower().strip()


def _collapse_export_by_parent(df: pd.DataFrame) -> pd.DataFrame:
    """Keep the best-scoring row per parent ligand and target for hit counting."""
    if df.empty or "Parent_Ligand_ID" not in df.columns:
        return df
    working = sort_export_dataframe(df.copy())
    subset = ["Parent_Ligand_ID", "Target"] if "Target" in working.columns else ["Parent_Ligand_ID"]
    return working.drop_duplicates(subset=subset, keep="first").reset_index(drop=True)


#: The band is withheld, never guessed, when the row is not on the Vina scale.
BINDER_BAND_WITHHELD = "n/a — heuristic Vina band only"


def _row_is_on_the_vina_band_scale(record: Mapping[str, Any]) -> bool:
    """True when this row's score is the quantity the -8.0 / -6.0 cuts describe.

    Decided from what the row *contains*, not from what its run calls itself —
    the bug class PR #102 named.  Three cases, and they are not the same test:

    - Vina (or an unlabelled row, which the export defaults to Vina): yes.
    - Vinardo: **no, deliberately.** ``row_has_kcal_score`` says yes, and is
      right to for the efficiency metrics, but Vinardo re-weights Vina's terms
      and scored every ligand 0.86-3.22 kcal/mol less negative on this app's
      own probe (docs/VALIDATION.md).  The thresholds have never been
      re-derived for that scale, so reusing them would relabel the molecule.
      This suppression is documented in docs/SCIENTIFIC_LIMITATIONS.md.
    - GNINA: per row.  ``cnn_scoring: none``, and GNINA results read on a tier
      without ``Feature.GNINA``, both leave a genuine Vina affinity in the
      score column with no CNN affinity beside it — those rows are on the Vina
      scale and get a band.  A row ranked on the CNN affinity, a predicted pK,
      does not.  That is exactly ``row_has_kcal_score``.

    Anything else fails closed.
    """
    engine = str(record.get(ENGINE_COLUMN) or "vina").lower().strip()
    if engine == "vinardo":
        return False
    if engine in {"", "vina"}:
        return True
    if engine == GNINA_ENGINE:
        return row_has_kcal_score(record)
    return False


def _binder_band(
    score: float | None,
    scoring_engine: str | None = None,
    record: Mapping[str, Any] | None = None,
) -> str:
    """Strong / Medium / Weak, or the withheld string.

    *record* is the whole row where the caller has one; both shipped callers
    do.  Without it the engine label and the score are all there is, which for
    a GNINA row means no CNN affinity is visible — the same reading
    ``row_has_kcal_score`` gives such a row.
    """
    if record is None:
        record = {ENGINE_COLUMN: scoring_engine, SCORE_COLUMN: score}
    if not _row_is_on_the_vina_band_scale(record):
        return BINDER_BAND_WITHHELD
    if score is None or pd.isna(score):
        return "Unknown"
    if score <= -8.0:
        return "Strong"
    if score <= -6.0:
        return "Medium"
    return "Weak"


def _active_export_columns() -> list[str]:
    manager = get_tier_manager()
    columns = list(EXPORT_COLUMNS)
    if not manager.is_feature_enabled(Feature.ADMET_DASHBOARD):
        columns = [column for column in columns if column not in _ADMET_EXPORT_COLUMNS]
    if not manager.is_feature_enabled(Feature.GNINA):
        columns = [column for column in columns if column not in _PRO_ONLY_EXPORT_COLUMNS]
    return columns


def _load_screening_results(*, include_all_enumerants: bool = False) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    if include_all_enumerants:
        runs_root = rel("runs")
        if runs_root.is_dir():
            for run_dir in sorted(runs_root.iterdir()):
                if not run_dir.is_dir():
                    continue
                for csv_path in sorted(run_dir.glob("*_pre_collapse_screening.csv")):
                    try:
                        df = pd.read_csv(csv_path)
                        target_name = csv_path.name.replace("_pre_collapse_screening.csv", "")
                        df["Target"] = target_name
                        if "run_id" not in df.columns:
                            df["run_id"] = run_dir.name
                        frames.append(df)
                    except Exception as exc:
                        logger.warning("Skipping unreadable pre-collapse CSV %s: %s", csv_path, exc)
    pattern = rel("results", "docked_poses", "*", "*_screening_results.csv")
    for csv_path in glob.glob(str(pattern)):
        try:
            df = pd.read_csv(csv_path)
            df["Target"] = Path(csv_path).parent.name
            frames.append(df)
        except Exception as exc:
            logger.warning("Skipping unreadable screening CSV %s: %s", csv_path, exc)
    if not frames:
        return pd.DataFrame()
    combined = pd.concat(frames, ignore_index=True)
    if include_all_enumerants and not combined.empty:
        combined = combined.drop_duplicates(
            subset=[column for column in ("ligand_name", "Target", "run_id") if column in combined.columns],
            keep="last",
        )
    return combined


def build_export_dataframe(
    ligand_filter: set[str] | None = None,
    *,
    view_scope: str = "comparable",
    selected_run_id: str | None = None,
    collapse_by_parent: bool = True,
    include_all_enumerants: bool = False,
) -> pd.DataFrame:
    """Merge docking, PLIP, and ADMET tables into one export-ready DataFrame."""
    screening = _load_screening_results(include_all_enumerants=include_all_enumerants)
    from docking_pro.workflow.results_view import ranking_gate_reasons

    gates: list[str] = []
    if (view_scope or "comparable") == "comparable":
        try:
            from docking_pro.pipeline.config_utils import load_config

            gates = ranking_gate_reasons(config=load_config())
        except Exception:
            gates = ranking_gate_reasons()
    screening = filter_dataframe_by_scope(
        screening, view_scope, selected_run_id, ranking_gates=gates
    )
    export_columns = _active_export_columns()
    if screening.empty:
        return pd.DataFrame(columns=export_columns)

    gnina_enabled = get_tier_manager().is_feature_enabled(Feature.GNINA)
    if not gnina_enabled:
        screening = screening.drop(
            columns=[column for column in screening.columns if "cnn" in str(column).lower()],
            errors="ignore",
        )

    if ligand_filter:
        screening = screening[screening["ligand_name"].astype(str).isin(ligand_filter)]

    scoped_ligands = set(screening["ligand_name"].astype(str)) if "ligand_name" in screening.columns else set()

    admet_path = rel("results", "admet_profile.csv")
    plip_path = rel("results", "interaction_profile.csv")
    admet = pd.DataFrame()
    plip = pd.DataFrame()
    admet_enabled = get_tier_manager().is_feature_enabled(Feature.ADMET_DASHBOARD)
    if admet_enabled and admet_path.exists():
        try:
            admet = pd.read_csv(admet_path)
        except Exception as exc:
            logger.warning("Skipping unreadable ADMET profile %s: %s", admet_path, exc)
    if plip_path.exists():
        try:
            plip = pd.read_csv(plip_path)
        except Exception as exc:
            logger.warning("Skipping unreadable PLIP profile %s: %s", plip_path, exc)
    plip = filter_dataframe_by_scope(plip, view_scope, selected_run_id)

    pose_ids: set[str] = set()
    if not screening.empty and "docked_pdbqt" in screening.columns:
        for _, srow in screening.iterrows():
            target = str(srow.get("Target") or srow.get("target_name") or "")
            pose_id = ligand_id_from_docked_pdbqt(srow.get("docked_pdbqt"), target or None)
            if pose_id:
                pose_ids.add(pose_id)

    if not admet.empty and scoped_ligands and "Name" in admet.columns:
        scoped = {str(x) for x in scoped_ligands}
        scoped_parents = {resolve_parent_ligand_id(n) for n in scoped}
        keep = admet["Name"].astype(str).map(
            lambda n: (
                n in scoped
                or n in pose_ids
                or resolve_parent_ligand_id(n) in scoped
                or resolve_parent_ligand_id(n) in scoped_parents
                or any(is_enumerant_of(s, n) for s in scoped)
            )
        )
        admet = admet[keep]
        if view_scope != "all" or (
            "run_id" in screening.columns and screening["run_id"].notna().any()
        ):
            admet = admet.drop_duplicates(subset=["Name"], keep="last")

    manifest_engine = _resolve_manifest_scoring_engine(selected_run_id)
    smiles_by_ligand = _ligand_smiles_lookup()

    rows: list[dict] = []
    run_status_cache: dict[str, str | None] = {}
    plip_profiled_cache: dict[str, bool | None] = {}
    for _, row in screening.iterrows():
        ligand_id = str(row.get("ligand_name", ""))
        parent_id, enum_type = derive_ligand_provenance(ligand_id)
        if row.get("parent_ligand_id"):
            parent_id = str(row.get("parent_ligand_id"))
        if row.get("enum_type"):
            enum_type = str(row.get("enum_type"))
        target_name = str(row.get("Target") or row.get("target_name") or "")
        pose_ligand_id = ligand_id_from_docked_pdbqt(row.get("docked_pdbqt"), target_name or None)
        score = _row_primary_score(row, gnina_enabled=gnina_enabled)
        engine = str(row.get("scoring_engine") or manifest_engine or "vina").lower().strip()
        record = {
            "Ligand_ID": ligand_id,
            "Parent_Ligand_ID": parent_id,
            "Enum_Type": enum_type,
            "Docking_Score_kcal_mol": score,
            # Banded from what the row holds, not from the engine label: a
            # GNINA run with the CNN off, or read on a tier without
            # Feature.GNINA, carries a genuine Vina score. See
            # _row_is_on_the_vina_band_scale.
            "Heuristic_Binder_Band": _binder_band(
                score,
                engine,
                record={
                    ENGINE_COLUMN: engine,
                    SCORE_COLUMN: score,
                    CNN_AFFINITY_COLUMN: (
                        row.get("best_cnn_affinity") if gnina_enabled else None
                    ),
                },
            ),
            "Target": target_name,
            "Status": _row_status(row, run_status_cache),
            "Scoring_Engine": engine,
            "CNN_Score": row.get("best_cnn_score") if gnina_enabled else None,
            "GNINA_Ranking_Score_pK": row.get("best_cnn_affinity") if gnina_enabled else None,
            "CNN_Affinity_pK": row.get("best_cnn_affinity") if gnina_enabled else None,
            "ADMET_Ranking_Note": "",
            "SMILES": "",
            "Stereocenters": "",
            "Stereo_Warning": "",
            # Seeded EMPTY, never "None". A row reaches the overwrite below only
            # when an interaction profile covers it; for every other row these
            # cells are unmeasured, and "None" asserted a measured absence --
            # which a lab reads as "we looked and found no contacts". The shipped
            # default is ``run_enable_plip: False`` on every tier, so that
            # assertion was on by default, on a paying customer's hit list.
            # ``PLIP_Status`` carries which of the three absences this is; same
            # rule as ``Pose_Valid``, where a check that could not be run is
            # named rather than left to a blank that reads as a pass.
            "Key_Interactions_PLIP": "",
            "H_Bond_Residues": "",
            "Weighted_Contact_Count": None,
            "Interaction_Score": None,
            "Num_Total_Contacts": None,
            "PLIP_Status": _plip_absent_status(row, plip_profiled_cache),
            # The pipeline's raw pose-validity output. The derived columns
            # below turn it into Pose_Valid / Pose_Validity_Failures; it is
            # exported alongside them so a re-read of the CSV can derive the
            # same verdict instead of trusting a stored one.
            POSE_VALIDITY_CHECKS_COLUMN: row.get(POSE_VALIDITY_CHECKS_COLUMN),
            POSE_STRAIN_COLUMN: row.get(POSE_STRAIN_COLUMN),
            "MW": None,
            "LogP": None,
            "QED": None,
            "Lipinski_Pass": None,
            "HBD": None,
            "HBA": None,
            "TPSA": None,
            "run_id": row.get("run_id"),
        }

        if not admet.empty and "Name" in admet.columns:
            names = admet["Name"].astype(str)
            match = admet[names == ligand_id]
            if match.empty and pose_ligand_id:
                match = admet[names == pose_ligand_id]
            if match.empty and parent_id and parent_id != ligand_id:
                match = admet[names == parent_id]
            if match.empty:
                enum_match = admet[
                    names.map(
                        lambda n: is_enumerant_of(ligand_id, n)
                        or (bool(parent_id) and is_enumerant_of(parent_id, n))
                    )
                ]
                if not enum_match.empty and pose_ligand_id:
                    exact_pose = enum_match[enum_match["Name"].astype(str) == pose_ligand_id]
                    if not exact_pose.empty:
                        enum_match = exact_pose
                match = enum_match
            run_id = row.get("run_id")
            if run_id is not None and not match.empty and "run_id" in match.columns:
                run_match = match[match["run_id"].astype(str) == str(run_id)]
                if not run_match.empty:
                    match = run_match
            if not match.empty:
                ad = match.iloc[-1]
                record.update(
                    {
                        "SMILES": ad.get("SMILES", ""),
                        # Not an EXPORT_COLUMNS entry, so it adds no column to
                        # the schema: ``apply_derived_columns`` runs on this
                        # record before the frame is cut to ``export_columns``,
                        # and ``Efficiency_Basis`` reads it to name the molecule
                        # MW/LogP describe. Absent on an ``admet_profile.csv``
                        # written before the key existed, which that column
                        # reports as unrecorded rather than assuming.
                        "Descriptor_Basis": ad.get("Descriptor_Basis"),
                        "MW": ad.get("MW"),
                        "LogP": ad.get("LogP"),
                        "QED": ad.get("QED"),
                        "Lipinski_Pass": ad.get("Lipinski"),
                        "SA_Score": ad.get("SA_Score"),
                        "SA_Pass": ad.get("SA_Pass"),
                        "PAINS_Alert": ad.get("PAINS_Alert"),
                        "PAINS_Pass": ad.get("PAINS_Pass"),
                        "heuristic_hERG_risk": ad.get("heuristic_hERG_risk", ad.get("hERG_risk")),
                        "heuristic_cyp_inhibition_risk": ad.get(
                            "heuristic_cyp_inhibition_risk", ad.get("cyp_inhibition_risk")
                        ),
                        "heuristic_logS_estimate": ad.get("heuristic_logS_estimate", ad.get("logS_estimate")),
                        "HBD": ad.get("HBD"),
                        "HBA": ad.get("HBA"),
                        "TPSA": ad.get("TPSA"),
                    }
                )

        smiles = str(record.get("SMILES") or smiles_by_ligand.get(ligand_id) or "").strip()
        if smiles and not record.get("SMILES"):
            record["SMILES"] = smiles
        # The stereo columns describe the molecule that was DOCKED. When the row
        # was matched to its parent's descriptors (so ``smiles`` is the parent's,
        # often with no stereo marked), prefer the structure the station holds
        # for the docked species itself, so an R/S stereoisomer keeps its label.
        species_smiles = str(
            smiles_by_ligand.get(ligand_id) or smiles_by_ligand.get(pose_ligand_id or "") or ""
        ).strip()
        stereo_summary, stereo_warning = _stereo_export_fields(species_smiles or smiles or None)
        record["Stereocenters"] = stereo_summary
        record["Stereo_Warning"] = stereo_warning
        kept_id = pose_ligand_id or ligand_id
        if include_all_enumerants and parent_id and ligand_id != parent_id:
            record["ADMET_Ranking_Note"] = "non-ranking descriptor state"
        elif parent_id and (ligand_id == parent_id or str(enum_type) == "original"):
            record["ADMET_Ranking_Note"] = f"ranking score from kept protomer {kept_id}"
        else:
            record["ADMET_Ranking_Note"] = ""

        if not plip.empty and "Ligand" in plip.columns:
            match = match_plip_rows(
                plip,
                ligand_id,
                target_name or None,
                pose_ligand_id=pose_ligand_id,
            )
            if not match.empty:
                pl = match.iloc[-1].to_dict()
                status = plip_cell_text(pl.get("PLIP_Status")) or "ok"
                record["PLIP_Status"] = status
                if status == "ok":
                    # Profiling ran and reported on this pose, so an empty cell
                    # here IS a measurement: say so instead of leaving a blank
                    # that is indistinguishable from never having looked.
                    key = plip_cell_text(pl.get("Key_Interactions")) or plip_cell_text(
                        key_interactions_from_row(pl)
                    )
                    record["Key_Interactions_PLIP"] = key or PLIP_NONE_DETECTED
                    record["H_Bond_Residues"] = (
                        plip_cell_text(pl.get("H_Bond_Residues")) or PLIP_NONE_DETECTED
                    )
                else:
                    # "failed" and anything else: the profile row exists but
                    # records that nothing was measured, so assert nothing. The
                    # status is the finding, and PLIP_Error is in the profile.
                    record["Key_Interactions_PLIP"] = ""
                    record["H_Bond_Residues"] = ""
                record["Weighted_Contact_Count"] = pl.get("Weighted_Contact_Count", pl.get("Interaction_Score"))
                record["Interaction_Score"] = record["Weighted_Contact_Count"]
                record["Num_Total_Contacts"] = pl.get("Num_Total_Contacts")

        # Derived ranking metrics last: they read the score, engine, SMILES, MW
        # and LogP this record has just collected, and never recompute them.
        apply_derived_columns(record)

        rows.append(record)

    export_df = pd.DataFrame(rows)
    # Scaffold grouping and fingerprint clustering are whole-list properties, so
    # they are filled once here rather than per row: the parent SMILES each row
    # resolves to is also what the clustering runs on, so an enumerant and its
    # parent land in the same cluster.
    export_df = annotate_diversity(export_df, smiles_lookup=smiles_by_ligand)
    for column in export_columns:
        if column not in export_df.columns:
            export_df[column] = None
    export_df = export_df[export_columns]
    if collapse_by_parent:
        export_df = _collapse_export_by_parent(export_df)
    return sort_export_dataframe(export_df)


def resolve_scope_run_id(
    view_scope: str | None,
    selected_run_id: str | None = None,
    df: pd.DataFrame | None = None,
) -> str | None:
    """Return the one run an export scope describes (``None`` for all runs).

    CSV, Excel, PDF and the methods paragraph all call this so they report
    the same run — including its status when it was cancelled or is still
    in progress.  For ``comparable`` the run is the single run left in the
    scoped frame; when the frame is empty or mixed it falls back to the run
    the comparable filter anchors on (the selected run, else the latest).
    """
    from docking_pro.workflow.results_view import latest_run_id, unique_frame_run_id

    scope = (view_scope or "comparable").strip().lower()
    if scope == "all":
        return None
    if scope == "selected":
        return selected_run_id or None
    if scope == "latest":
        return latest_run_id()
    frame_run = unique_frame_run_id(df) if df is not None else None
    return frame_run or selected_run_id or latest_run_id()


def _resolve_export_run_id(kwargs: dict, df: pd.DataFrame | None = None) -> str | None:
    """Resolve the run id an export call is scoped to.

    For ``view_scope=="all"`` return ``None`` so callers stamp a campaign banner
    instead of silently attributing the whole export to the latest run.
    """
    return resolve_scope_run_id(kwargs.get("view_scope"), kwargs.get("selected_run_id"), df)


def run_caveats_csv_comment_lines(run_id: str | None, *, prefix: str = "#") -> list[str]:
    """Return run caveats as CSV comment lines (always present, even when empty).

    Explicitly stating "none recorded" (rather than omitting the section)
    lets a reader distinguish "this run is fully valid" from "nobody checked
    for caveats" — see failure-transparency requirement (d).
    """
    lines = run_caveats_lines(build_run_caveats(run_id))
    if not lines:
        return [f"{prefix} Run caveats: none recorded for this run."]
    header = [f"{prefix} Run caveats ({len(lines)}) — see docs before relying on these results:"]
    body: list[str] = []
    for line in lines:
        # A caveat can carry exception text, which can span lines. Every
        # physical line of the block needs the comment prefix: one without it
        # lands ahead of the header row, so ``read_csv(comment="#")`` and any
        # reader that takes the first non-comment line as the header read it as
        # the header. ``splitlines`` is used because it splits on every break
        # a reader might (\n, \r\n, \r, and the Unicode separators).
        pieces = [piece for piece in line.splitlines() if piece.strip()] or [""]
        body.append(f"{prefix} - {pieces[0]}")
        body.extend(f"{prefix}   {piece}" for piece in pieces[1:])
    return header + body


#: Cluster-aware export modes. "off" is the default everywhere: an export is a
#: record of a run, and quietly dropping rows from one would be a lie by
#: omission. The diversified modes are an explicit choice the caller makes.
DIVERSITY_EXPORT_MODES = ("off", "per_scaffold", "per_cluster")


def select_diverse_frame(
    df: pd.DataFrame | None,
    *,
    mode: str = "off",
    per_group: int = 1,
    top_n: int = 0,
) -> tuple[pd.DataFrame | None, str | None]:
    """Return (frame, note): the hit list, thinned to distinct chemotypes.

    ``mode`` is one of :data:`DIVERSITY_EXPORT_MODES`. ``per_scaffold`` groups
    by ``Murcko_Scaffold``, ``per_cluster`` by ``Scaffold_Cluster_ID``; both
    keep the frame's existing ranking order and take at most *per_group* rows
    from each group before taking a second from any, so the purchasing list a
    chemist builds from the CSV is diversified rather than twenty analogues of
    whatever scored best.

    ``top_n`` of 0 means "all rows, re-ordered"; a positive value truncates.
    The note is the sentence the CSV must carry saying what was dropped — an
    export that silently omits rows is not a record of a run.
    """
    selected_mode = (mode or "off").strip().lower()
    if selected_mode in {"", "off"} or df is None or getattr(df, "empty", True):
        return df, None
    if selected_mode not in DIVERSITY_EXPORT_MODES:
        raise ValueError(f"diversity_mode must be one of {'|'.join(DIVERSITY_EXPORT_MODES)}")

    from docking_pro.chemistry.diversity import diverse_top_n

    group_by = "scaffold" if selected_mode == "per_scaffold" else "cluster"
    records = df.to_dict("records")
    limit = int(top_n) if int(top_n or 0) > 0 else len(records)
    chosen = diverse_top_n(records, limit, group_by=group_by, per_group=max(1, int(per_group)))
    frame = pd.DataFrame(chosen, columns=list(df.columns)) if chosen else df.iloc[0:0]
    grouping = "Murcko scaffold" if group_by == "scaffold" else "fingerprint cluster"
    note = (
        f"Cluster-aware export: rows re-ordered and thinned to at most {max(1, int(per_group))} "
        f"per {grouping}"
        + (f", capped at {limit} rows" if int(top_n or 0) > 0 else "")
        + f" — {len(chosen)} of {len(records)} rows kept. The ranking itself is unchanged; this "
        "is a selection, and the full list is the same export with diversity_mode=off."
    )
    return frame, note


def diversity_csv_comment_lines(
    df: pd.DataFrame | None,
    *,
    selection_note: str | None = None,
    prefix: str = "#",
) -> list[str]:
    """Run-level chemotype diversity as CSV comment lines.

    Present in every CSV, on every tier: "your top 50 is really 3 ideas" is
    worth more to a chemist than the columns it is derived from, and a reader
    opening the file months later cannot recompute it.
    """
    lines: list[str] = []
    try:
        from docking_pro.chemistry.diversity import diversity_summary, summary_lines

        if df is None or getattr(df, "empty", True):
            lines = ["Chemotype diversity: no ranked rows."]
        else:
            lines = summary_lines(diversity_summary(df.to_dict("records")))
    except Exception as exc:  # pragma: no cover - defensive
        # The summary and the selection note are independent facts that happened
        # to share one failure path: ``return []`` here threw away an already
        # computed, already correct note saying how many rows the selection left
        # out, so a thinned CSV went out saying nothing about having been
        # thinned. The summary is a nicety; the note is the record of what was
        # dropped, and an export that silently omits rows is not a record of a
        # run. Losing the summary must not take the note with it.
        logger.warning("Diversity summary omitted from CSV: %s", exc)
        lines = []
    if selection_note:
        lines = [*lines, selection_note]
    if not lines:
        return []
    return [f"{prefix} {line}" for line in lines]


def export_csv_bytes(df: pd.DataFrame | None = None, **kwargs) -> bytes:
    timezone_name = kwargs.pop("timezone_name", None)
    diversity_selection = kwargs.pop("diversity_selection", None)
    data = df if df is not None else build_export_dataframe(**kwargs)
    view_scope = kwargs.get("view_scope")
    if view_scope == "all":
        from docking_pro.workflow.results_view import latest_run_id

        scope_banner = (
            "# Scope: all runs (campaign); metadata below is latest run for reference only\n"
        )
        metadata_run_id = "all"
        caveat_run_id = latest_run_id()
    else:
        scope_banner = ""
        metadata_run_id = _resolve_export_run_id(kwargs, data)
        caveat_run_id = metadata_run_id
    metadata_header = "\n".join(
        export_metadata_csv_comment_lines(run_id=metadata_run_id, timezone_name=timezone_name)
    ) + "\n"
    limitations_header = "\n".join(limitations_csv_comment_lines()) + "\n"
    # Derived ranking columns carry their own captions: a reader opening the CSV
    # months later must be able to see that LE came from a docking score.
    derived_header = "\n".join(derived_columns_csv_comment_lines()) + "\n"
    bias_note = score_size_bias_note(data)
    bias_header = f"# {bias_note}\n" if bias_note else ""
    diversity_lines = diversity_csv_comment_lines(data, selection_note=diversity_selection)
    diversity_header = ("\n".join(diversity_lines) + "\n") if diversity_lines else ""
    caveats_header = "\n".join(run_caveats_csv_comment_lines(caveat_run_id)) + "\n"
    safe = _neutralize_export_frame(data)
    return (
        scope_banner
        + metadata_header
        + limitations_header
        + derived_header
        + bias_header
        + diversity_header
        + caveats_header
        + safe.to_csv(index=False)
    ).encode("utf-8")


def export_excel_bytes(df: pd.DataFrame | None = None, **kwargs) -> bytes:
    timezone_name = kwargs.pop("timezone_name", None)
    data = df if df is not None else build_export_dataframe(**kwargs)
    view_scope = kwargs.get("view_scope")
    if view_scope == "all":
        from docking_pro.workflow.results_view import latest_run_id

        metadata_run_id = "all"
        caveat_run_id = latest_run_id()
        caveat_lines = [
            "Scope: all runs (campaign) — caveats below reflect the latest run for reference only."
        ]
        caveat_lines.extend(
            run_caveats_lines(build_run_caveats(caveat_run_id))
            or ["No warnings recorded for the latest run."]
        )
    else:
        run_id = _resolve_export_run_id(kwargs, data)
        metadata_run_id = run_id
        caveat_lines = run_caveats_lines(build_run_caveats(run_id)) or ["No warnings recorded for this run."]
    from docking_pro.export.limitations import build_export_metadata

    metadata = build_export_metadata(run_id=metadata_run_id, timezone_name=timezone_name)
    buffer = BytesIO()
    from openpyxl.utils import get_column_letter

    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        safe = _neutralize_export_frame(data)
        safe.to_excel(writer, index=False, sheet_name="Docking Results")
        worksheet = writer.sheets["Docking Results"]
        for idx, column in enumerate(data.columns, start=1):
            width = max(len(column), 12)
            worksheet.column_dimensions[get_column_letter(idx)].width = min(width + 2, 40)

        caveats_df = _neutralize_export_frame(pd.DataFrame({"Run Caveats": caveat_lines}))
        caveats_df.to_excel(writer, index=False, sheet_name="Run Caveats")
        caveats_worksheet = writer.sheets["Run Caveats"]
        caveats_worksheet.column_dimensions["A"].width = 110

        from docking_pro.export.derived_columns import (
            DERIVED_COLUMNS,
            DERIVED_COLUMNS_SUMMARY,
        )

        derived_df = _neutralize_export_frame(
            pd.DataFrame(
                [
                    {
                        "Column": column.name,
                        "Label": column.label,
                        "Units": column.units,
                        "Better": {
                            "higher_is_better": "higher",
                            "lower_is_better": "lower",
                            "none": "n/a",
                        }[column.sort],
                        "What it means": column.caption,
                    }
                    for column in DERIVED_COLUMNS
                ]
            )
        )
        derived_df.to_excel(writer, index=False, sheet_name="Derived Columns")
        derived_worksheet = writer.sheets["Derived Columns"]
        for letter, width in (("A", 32), ("B", 32), ("C", 26), ("D", 10), ("E", 110)):
            derived_worksheet.column_dimensions[letter].width = width

        metadata_rows = dict(metadata)
        metadata_rows["derived_columns"] = DERIVED_COLUMNS_SUMMARY
        bias_note = score_size_bias_note(data)
        if bias_note:
            metadata_rows["score_size_bias"] = bias_note
        metadata_df = pd.DataFrame(
            {"Field": list(metadata_rows.keys()), "Value": [str(v) for v in metadata_rows.values()]}
        )
        metadata_df.to_excel(writer, index=False, sheet_name="Export Metadata")
        metadata_worksheet = writer.sheets["Export Metadata"]
        metadata_worksheet.column_dimensions["A"].width = 18
        metadata_worksheet.column_dimensions["B"].width = 60
    buffer.seek(0)
    return buffer.read()


def save_export_files(output_dir: str | Path | None = None, **kwargs) -> tuple[Path, Path]:
    target = Path(output_dir) if output_dir else rel("results")
    target.mkdir(parents=True, exist_ok=True)
    df = build_export_dataframe(**kwargs)
    csv_path = target / "docking_pro_export.csv"
    xlsx_path = target / "docking_pro_export.xlsx"
    csv_path.write_bytes(export_csv_bytes(df))
    xlsx_path.write_bytes(export_excel_bytes(df))
    return csv_path, xlsx_path
