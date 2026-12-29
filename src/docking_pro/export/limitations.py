"""Standard scientific-limitations disclaimer, shared across export artifacts.

Mirrors ``docs/SCIENTIFIC_LIMITATIONS.md`` so the methods paragraph, PDF
report, and CSV/Excel exports all carry the same disclaimer language.

Keeping the two in step is **not** left to whoever edits them (that was defect
D8 of the 2026-12-27 verification audit: the only mechanical link compared six
hand-chosen substrings, which could not see a column neither text mentioned).
``tests/test_column_surface_conformance.py`` generates the check from the
column declarations in ``docking_pro.export.derived_columns`` instead: every
declared column must be *named* in this list and in that document, so adding a
column to the registry fails the suite until both texts cover it. Verbatim
bullet-for-paragraph matching was never the contract - the document is prose
with markdown emphasis - and a false claim is still a human judgement; what is
now mechanical is that a column cannot go unmentioned.

See also P7-005 in ``AUDIT_BACKLOG.md``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from docking_pro.export.timezone_utils import resolve_export_timezone

SCIENTIFIC_LIMITATIONS_DOC = "docs/SCIENTIFIC_LIMITATIONS.md"

LIMITATIONS_TITLE = "Scientific limitations"

#: The one sentence every text that names a withheld column must carry.
#:
#: A "withheld" column is one whose surface declaration in
#: ``docking_pro.export.derived_columns`` says it reaches no customer export
#: surface — today, the five consensus columns.  Six texts used to name them as
#: *reported* while they reached nothing (defect D2 of the 2026-12-27 audit),
#: so the rule is now mechanical rather than remembered:
#: ``tests/test_column_surface_conformance.py`` finds every file that names a
#: withheld column and fails unless that file also carries
#: :data:`WITHHELD_COLUMN_SCOPE_MARKER`.  A reader who meets the name therefore
#: meets its scope in the same document.
WITHHELD_COLUMN_SCOPE_NOTE = (
    "Where the consensus columns live: Consensus_Rank, Consensus_Engines, "
    "Rank_Disagreement, Consensus_Score and Consensus_Method are written to the "
    "run's results/docked_poses/<target>/<target>_screening_results.csv and are "
    "reachable through the Python API (docking_pro.pipeline.consensus). They are "
    "not in the exported CSV, the Excel workbook, the PDF report, the "
    "/results/export payload or the results table, because consensus is off by "
    "default and every exported column is materialised on every row - exporting "
    "them would ship permanently-empty columns to runs that never asked for "
    "consensus. See docs/decisions/DERIVED_COLUMN_SURFACES.md."
)

#: The substring the conformance test looks for. Short enough to survive
#: reflowing and markdown emphasis, specific enough that it cannot appear by
#: accident.
WITHHELD_COLUMN_SCOPE_MARKER = "Where the consensus columns live:"

LIMITATIONS_BULLETS: tuple[str, ...] = (
    "Docking scores (AutoDock Vina / Vinardo / GNINA) are approximate free-energy proxies "
    "for ranking, not calibrated binding affinities (Kd, IC50).",
    "heuristic_hERG_risk, heuristic_cyp_inhibition_risk, and heuristic_logS_estimate are "
    "simple rule-based heuristics, not validated QSAR or DMPK models.",
    "PLIP interaction profiles report predicted, not experimentally confirmed, "
    "non-covalent contacts.",
    "Flexible side-chain docking is fail-closed by default: rigid fallback only occurs "
    "when workflow.allow_flexible_rigid_fallback is explicitly enabled.",
    "PLIP interaction profiling is Pro/Enterprise only (up to three ranked poses per ligand); "
    "Academic does not run PLIP analysis. It is also OFF BY DEFAULT on every tier "
    "(workflow.run_enable_plip is False), so a Pro or Enterprise run that did not ask for it "
    "has no interaction profile either: holding the feature is not the same as having run it, "
    "and this caveat is about that run too.",
    "An empty Key_Interactions_PLIP or H_Bond_Residues cell is NOT a finding of no contacts. "
    "PLIP_Status on the same row says which it is: 'ok' means profiling ran and the cell "
    "reports what it found, with 'none detected' where it found nothing; 'failed' means it ran "
    "and errored, so nothing was measured; 'not measured' means no interaction profile exists "
    "for this run at all -- nobody asked for one (the default), or the tier refused the one "
    "that was asked for, or profiling was enabled and produced none; note that an H-bond "
    "pharmacophore filter enables PLIP by itself, so this can reach a run that never asked "
    "for interaction profiling; every case but the default names itself in this run's "
    "warnings; 'no profile' means profiling produced "
    "profiles but "
    "none for this pose; 'not recorded' means the run predates the flag that would say. Only "
    "'none detected' is a measured absence. The status is read from what the run RECORDED, "
    "never from what its config asked for.",
    "Receptor structural quality (resolution, R-free, experimental method) is shown for "
    "informational purposes only and never blocks a run.",
    "Redocking validation (self-docking RMSD to the native co-crystal ligand) is an "
    "optional, per-target sanity check, not run automatically for every target.",
    "Physicochemical descriptors and rule-based filters (MW, LogP, HBD, HBA, TPSA, QED, "
    "SA_Score, PAINS_Alert, Lipinski_Pass, Egan_Pass and the three heuristics) are "
    "computed on the parent compound as supplied, because that is the molecule the "
    "published rules are defined on and the one a reviewer recomputing the row will use. "
    "Ligands are protonated at pH 7.4 before docking by default "
    "(workflow.physiological_protonation), so the species that was docked is usually not "
    "the one the descriptors describe; it is recorded per row in the run's "
    "results/admet_profile.csv (Docked_SMILES), and Efficiency_Basis names the descriptor "
    "molecule on every exported row. Descriptors taken from the pH-7.4 species instead "
    "would bias the score-derived LipE ranking towards ionisable compounds: ionisation of "
    "either sign lowers Crippen cLogP, so their LipE rises while neutral compounds are "
    "unchanged.",
    "Tautomer, stereoisomer, and protonation enumeration inflate docked variants; "
    "the campaign screening CSV collapses to the best-scoring parent ligand after the run "
    "(enumerants remain in run-scoped *_pre_collapse_screening.csv). "
    "Exports may still offer Parent_Ligand_ID columns for provenance.",
    "GNINA CNN affinity, Vinardo score and Vina score are not interchangeable — always "
    "rank within one scoring engine (see Scoring_Engine column). Vinardo re-weights Vina's "
    "terms and scores less negative on the same complex; the Vina-derived "
    "Heuristic_Binder_Band is suppressed for Vinardo rows rather than reused. "
    "Which rows get a band is decided per row, not per engine name: a row is banded when "
    "its score is on the Vina kcal/mol scale, so a GNINA run with CNN scoring off — whose "
    "score column holds the Vina affinity GNINA still reports — is banded, while a row "
    "ranked on the CNN affinity, Vinardo rows and any unrecognised engine read "
    "'n/a — heuristic Vina band only'.",
    "Consensus scoring (Pro) aggregates per-engine ranks, never scores. It improves "
    "enrichment on average in the literature but does not calibrate affinity, and this "
    "app's own single-target probe did not improve on Vina alone (docs/VALIDATION.md). "
    "Rank_Disagreement — the spread of the per-engine ranks — is the uncertainty signal; "
    "it is empty, not 0, when only one engine contributed.",
    WITHHELD_COLUMN_SCOPE_NOTE,
    "Ensemble docking reports the mean across receptor frames by default "
    "(docking_params.ensemble_scoring: best | mean | worst). Best-of-N is optimistic: it "
    "improves as frames are added whether or not the ligand binds better. "
    "ensemble_score_spread and ensemble_aggregation sit next to the headline score.",
    "Raw docking scores scale with heavy-atom count, so a hit list sorted on "
    "Docking_Score_kcal_mol alone is largely a list sorted by molecular size. The "
    "Score_Derived_* columns normalise for size; Heavy_Atom_Count is the denominator.",
    "Score_Derived_LE_kcal_per_HA, Score_Derived_LipE and Score_Derived_BEI are computed "
    "FROM the docking score, not from measured affinity. They are size-normalised scores, "
    "not assay-derived ligand efficiencies, and Score_Derived_BEI substitutes a "
    "score-implied pKd for the measured pIC50 the conventional definition uses. Size "
    "normalisation removes a size bias; it does not turn a score into an affinity, and it "
    "does not fix a wrong pose, a wrong protonation state or a wrong binding site.",
    "Efficiency metrics are computed only from a kcal/mol docking score and are never "
    "comparable across engines. Which rows qualify is decided per row, not per engine "
    "name: Vina and Vinardo rows qualify, and so does a GNINA run with CNN scoring off, "
    "which ranks on the Vina affinity GNINA still reports. Rows ranked on GNINA's CNN "
    "affinity — a predicted pK, not an energy — get blank efficiency cells. "
    "Efficiency_Basis records, per row, which score the metrics came from and which "
    "descriptors were missing.",
    "Murcko_Scaffold is a STRUCTURAL GROUPING (RDKit's Bemis-Murcko scaffold: ring systems "
    "plus linkers, side chains removed), not a medicinal-chemistry series definition. "
    "Compounds a chemist would call one series can carry different scaffolds, and unrelated "
    "compounds can share one. It is computed from the parent SMILES, so protomers, tautomers "
    "and stereoisomers inherit the parent's scaffold; 'ACYCLIC (no ring system)' is a defined "
    "label, and a blank cell means only that the SMILES could not be parsed.",
    "Scaffold_Cluster_ID comes from Butina clustering of Morgan fingerprints (radius 2, 2048 "
    "bits) at Tanimoto 0.6. Tanimoto similarity is FINGERPRINT-DEPENDENT and the cutoff is a "
    "CONVENTION, not a threshold of biological meaning — a different fingerprint or radius "
    "gives different clusters. Cluster IDs are stable across re-exports; Cluster_Size counts "
    "the exported rows in the cluster and therefore changes with the export scope.",
    "Tanimoto_To_Reference is similarity to the target's reference / co-crystal ligand (1.0 "
    "is that ligand itself): a novelty readout, not a ranking metric and not a statement "
    "about shared activity. Blank when no reference ligand is configured for the target. "
    "A diverse top-N export re-orders and thins the hit list; it never re-scores it, and the "
    "file states how many rows the selection left out.",
    "Pose_Valid reports whether the top-ranked pose is physically POSSIBLE (ligand "
    "geometry and aromatic planarity via PoseBusters, internal and receptor steric "
    "clash, stereochemistry against the input SMILES, search-box containment) \u2014 not "
    "whether it is the RIGHT pose. A physically valid pose can still be the wrong "
    "binding mode, the wrong site, or a non-binder. A failing pose is MARKED, never "
    "removed or reordered, on every surface that renders it, and "
    "Pose_Validity_Failures names the checks it failed, each as 'failed: <name>'. "
    "A BLANK Pose_Valid means "
    "the pose was not checked (no input SMILES, unreadable pose, or results predating "
    "this check); blank is not a pass, and a check that could not be run is listed as "
    "'not checked: <name>' rather than left out, so a gap in what was verified shows "
    "on the row.",
    "Pose_Strain_kcal_mol is a heuristic force-field estimate (MMFF94s/UFF energy of the "
    "docked conformer minus the same conformer locally relaxed), not a measurement. It "
    "is a lower bound on true strain, is not comparable between ligands of different "
    "size, and is deliberately NOT part of the Pose_Valid verdict.",
    "The receptor-clash check treats a receptor metal 1.7-3.0 A from a ligand "
    "N/O/S/Se/P/halogen as coordination rather than a clash, so correct metalloprotein "
    "poses are not rejected. Receptor prep still removes metals and cofactors BY "
    "DEFAULT; enable 'keep metals and cofactors' in Setup for a metalloprotein, because "
    "no pose check can repair a pocket docked without its metal.",
    "Screening power (enrichment of actives over decoys) has been measured only on the "
    "shipped pdb_ccd_screen_v1 set, whose decoys are presumed inactive rather than "
    "measured inactive; it is not DUD-E or LIT-PCBA and its figures must not be "
    "compared with published DUD-E numbers. See docs/VALIDATION.md for the per-target "
    "results and docs/validation/latest.json for the machine-readable form.",
)

SCORE_DISCLAIMER = (
    "Docking scores and Heuristic band labels are approximate ranking proxies, not "
    "calibrated binding affinities; see " + SCIENTIFIC_LIMITATIONS_DOC + " for full limitations."
)

ADMET_HEURISTIC_CAPTION = (
    "Early triage only — not experimental ADMET or DMPK predictions. "
    "Lipinski, QED, SA, and PAINS are rule-based filters, computed on the parent "
    "compound as supplied, not on the pH-7.4 species that was docked. "
    "hERG, CYP, and logS are simple heuristics (not validated QSAR). "
    "Flagged compounds need experimental follow-up. "
    "See docs/SCIENTIFIC_LIMITATIONS.md."
)

# UI-only note for the Results developability cards (not used on PDF figures).
ADMET_TRIAGE_LABEL_NOTE = (
    "“Triage OK” / “Triage concern” are early filter flags for med-chem review — "
    "not clinical risk classes or assay outcomes."
)


def limitations_block(*, bullet_prefix: str = "- ", title: str | None = LIMITATIONS_TITLE) -> str:
    """Return the standard limitations disclaimer as a titled bullet-list block."""
    lines = []
    if title:
        lines.append(f"{title} (see {SCIENTIFIC_LIMITATIONS_DOC}):")
    lines.extend(f"{bullet_prefix}{item}" for item in LIMITATIONS_BULLETS)
    return "\n".join(lines)


def limitations_csv_comment_lines(*, prefix: str = "#") -> list[str]:
    """Return the limitations block as CSV comment lines (for a metadata header)."""
    return [f"{prefix} {line}" if line else prefix for line in limitations_block().splitlines()]


def _export_timezone(timezone_name: str | None = None) -> ZoneInfo | timezone:
    """Resolve the timezone used for export timestamps."""
    return resolve_export_timezone(timezone_name)


def _timezone_label(timestamp: datetime) -> str:
    tz = timestamp.tzinfo
    if tz is None:
        return "UTC"
    offset = timestamp.utcoffset()
    if offset is None:
        return getattr(tz, "key", None) or str(tz)
    total_seconds = int(offset.total_seconds())
    hours, remainder = divmod(abs(total_seconds), 3600)
    minutes = remainder // 60
    sign = "+" if total_seconds >= 0 else "-"
    if minutes:
        offset_label = f"UTC{sign}{hours:02d}:{minutes:02d}"
    else:
        offset_label = f"UTC{sign}{hours}"
    tz_name = getattr(tz, "key", None)
    if tz_name:
        return f"{tz_name} ({offset_label})"
    return offset_label


def _read_app_version() -> str:
    """Prefer the repo ``VERSION`` file so exports track the shipped product version."""
    from docking_pro import __version__
    from docking_pro.paths import get_project_root

    version_file = get_project_root() / "VERSION"
    if version_file.is_file():
        text = version_file.read_text(encoding="utf-8").strip()
        if text:
            return text
    return __version__


def build_export_metadata(
    *,
    run_id: str | None = None,
    generated_at: datetime | None = None,
    timezone_name: str | None = None,
) -> dict[str, str]:
    """Return file-level export metadata shared by PDF and tabular exports."""
    from docking_pro.licensing.tier_manager import get_tier_manager
    from docking_pro.workflow.results_view import latest_run_id

    tz = _export_timezone(timezone_name)
    if generated_at is None:
        timestamp = datetime.now(tz)
    elif generated_at.tzinfo is None:
        timestamp = generated_at.replace(tzinfo=timezone.utc).astimezone(tz)
    else:
        timestamp = generated_at.astimezone(tz)
    return {
        "app_version": _read_app_version(),
        "tier": get_tier_manager().tier.value,
        "run_id": run_id or latest_run_id() or "n/a",
        "generated_at": f"{timestamp.strftime('%Y-%m-%d %H:%M:%S')} ({_timezone_label(timestamp)})",
    }


def export_metadata_csv_comment_lines(
    *,
    run_id: str | None = None,
    generated_at: datetime | None = None,
    timezone_name: str | None = None,
    prefix: str = "#",
) -> list[str]:
    """Return export metadata as CSV comment lines."""
    return [f"{prefix} {key}: {value}" for key, value in build_export_metadata(
        run_id=run_id,
        generated_at=generated_at,
        timezone_name=timezone_name,
    ).items()]
