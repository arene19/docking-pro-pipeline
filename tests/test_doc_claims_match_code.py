"""Shipped documentation and the in-app tier table, checked against the code.

Why this file exists
--------------------
Of 130 merged pull requests on this repository, two merged with GitHub Actions
working. A claims audit of ``origin/main`` on 2026-12-28 found six statements in
customer-facing text that the code contradicts, and four of the six are the kind
a test can hold:

* ``README.md`` said GNINA runs on CPU. ``Dockerfile`` ships no GNINA binary in
  the CPU image and :func:`is_gnina_available` requires ``GNINA_GPU=1``.
* the in-app tier table offered Academic a Vinardo/consensus "Teaser" that has
  no teaser surface anywhere and that ``require_pro`` refuses outright, while
  ``docs/TIER_COMPARISON.md`` correctly showed ``-`` for the same row.
* ``README.md`` claimed LipE and BEI on all tiers. Both need MW and cLogP from
  the ADMET profile, which Academic does not export.
* ``docs/VALIDATION_FOR_LABS.md`` told a lab the Tanimoto cluster cutoff was a
  setting it could change. It is a module constant with no config key, no API
  parameter and no UI control.

The checks here are deliberately two-sided: each asserts the behaviour *and*
that the document still describes that behaviour, so the claim cannot drift back
by editing either one alone.

One of the audit's six findings is not held here, and saying so is the point:
whether ``latest.json`` is complete can only be pinned as "the two sections
named as missing are still missing"
(:func:`test_latest_json_claim_matches_the_file`).

The sixth, the stale-preparation caveat on 78.9 %, was retired on 2026-12-30
when the set was re-measured on the current image. The caveat said the figure
had been measured on a weaker receptor-preparation path and should be read as a
floor; re-measurement showed it was right, by +10.6 points, and
:func:`test_labs_guide_explains_why_the_published_figure_fell` now pins the
disclosure that replaced it.

The audit left two of its four "Teaser" rows untraced. Both were traced on
2026-12-28. Medchem was honoured all along - its Academic caption is React and
never uses the word, so ``grep -rni teaser`` could not have found it. Guided
first docking was not a teaser at all: that row carries no ``Feature`` because
nothing is gated, and the table said "Teaser" while the code, both shipped docs
and the Settings page all gave Academic the whole flow. Every tier-claim test
here passed throughout, because the one that compared the table against the doc
compared a single row. It now compares all of them.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from docking_pro.export.derived_columns import (
    BEI_COLUMN,
    EFFICIENCY_BASIS_COLUMN,
    ENGINE_COLUMN,
    HEAVY_ATOM_COLUMN,
    LIGAND_EFFICIENCY_COLUMN,
    LIPE_COLUMN,
    SCORE_COLUMN,
    apply_derived_columns,
)
from docking_pro.licensing.tier_manager import Feature, TierManager
from docking_pro.pipeline.gnina_engine import is_gnina_available, is_gnina_gpu_mode
from docking_pro.shared.upgrade import TIER_COMPARISON_ROWS

ROOT = Path(__file__).resolve().parents[1]

#: Every Academic cell in the in-app table that says "Teaser". A closed set, so
#: that adding one is the deliberate step the consensus row skipped. All three
#: are traced to a real Academic branch below. The audit that produced this file
#: left two of its four untraced; both were traced on 2026-12-28, with opposite
#: results, and the set is three because one of them was not a teaser at all.
ACADEMIC_TEASER_ROWS = {
    "Benchmark / enrichment pack",
    "Medchem / investor pack",
    "Library screening presets",
}

#: Panels with an Academic branch that renders a teaser instead of the feature.
#: ``grep -rni teaser src/ web/src/`` finds no equivalent for consensus scoring,
#: which is why its Academic cell is "-" and not "Teaser".
TRACED_TEASER_PANELS = {
    Feature.BENCHMARK_PACK: "src/docking_pro/ui/components/benchmark_panel.py",
    Feature.LIBRARY_PRESETS: "src/docking_pro/ui/components/library_presets_panel.py",
}

#: The medchem teaser is React and never uses the word "teaser", which is the
#: only reason ``grep -rni teaser`` filed its row as untraced. It is a prop test,
#: so what pins it is the Academic branch itself and the upgrade call to action -
#: the same protection the two Python panels above get, against the same mistake
#: of deleting a teaser while leaving its "Teaser" row in the table.
TRACED_REACT_TEASERS = {
    Feature.MEDCHEM_PACK: (
        "web/src/components/ResultsAnalyticsPanel.tsx",
        "{!medchemEnabled ? (",
    ),
}


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _academic_tier(monkeypatch: pytest.MonkeyPatch) -> TierManager:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    return TierManager.from_env()


# --------------------------------------------------------------------------
# Claim 2 - the in-app tier table offered Academic a feature the gate refuses
# --------------------------------------------------------------------------


def test_consensus_row_is_not_offered_to_academic() -> None:
    row = next(r for r in TIER_COMPARISON_ROWS if r[4] is Feature.CONSENSUS_SCORING)
    label, academic, pro, enterprise = row[0], row[1], row[2], row[3]
    assert label == "Vinardo scoring + consensus rank (CPU)"
    assert academic == "\u2014", (
        "the in-app tier table offers Academic something require_pro refuses; "
        "docs/TIER_COMPARISON.md has always said '-' for this row"
    )
    assert pro == "\u2713" and enterprise == "\u2713"


def test_consensus_is_refused_outright_on_academic(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = _academic_tier(monkeypatch)
    assert manager.is_feature_enabled(Feature.CONSENSUS_SCORING) is False
    for feature_name in ("Vinardo scoring", "Consensus scoring"):
        with pytest.raises(PermissionError):
            manager.require_pro(feature_name)


def test_academic_teaser_rows_are_a_closed_set() -> None:
    claimed = {row[0] for row in TIER_COMPARISON_ROWS if row[1] == "Teaser"}
    assert claimed == ACADEMIC_TEASER_ROWS, (
        "a row's Academic cell changed to or from 'Teaser'. A 'Teaser' says the "
        "tier shows the user something; check a teaser exists before adding one "
        "here - the consensus row claimed one for months and had none"
    )
    assert "Vinardo scoring + consensus rank (CPU)" not in claimed


def test_traced_teaser_panels_still_gate_on_their_feature() -> None:
    for feature, surface in TRACED_TEASER_PANELS.items():
        source = _read(surface)
        assert f"Feature.{feature.name}" in source, (
            f"{surface} no longer gates on {feature}; its 'Teaser' row in "
            "TIER_COMPARISON_ROWS may now be claiming a panel that is gone"
        )
        assert "teaser" in source.lower()


def test_react_fallback_rows_agree_with_the_served_table() -> None:
    """``web/src/tierRows.ts`` is what the React UI shows until (and if)
    ``GET /ui/tier-comparison`` answers, and the endpoint serves
    ``TIER_COMPARISON_ROWS`` verbatim. A label in both must carry the same
    cells, or the same user sees two different tables depending on timing."""
    source = _read("web/src/tierRows.ts")
    pattern = re.compile(
        r'\{\s*feature:\s*"([^"]+)",\s*academic:\s*"([^"]+)",'
        r'\s*pro:\s*"([^"]+)",\s*enterprise:\s*"([^"]+)"\s*\}'
    )
    fallback = {m.group(1): m.group(2, 3, 4) for m in pattern.finditer(source)}
    assert fallback, "could not parse any row out of web/src/tierRows.ts"
    python_rows = {row[0]: (row[1], row[2], row[3]) for row in TIER_COMPARISON_ROWS}
    shared = set(fallback) & set(python_rows)
    assert "Vinardo scoring + consensus rank (CPU)" in shared
    for label in sorted(shared):
        assert fallback[label] == python_rows[label], (
            f"{label!r}: React fallback says {fallback[label]}, the served table "
            f"says {python_rows[label]}"
        )


def test_tier_comparison_doc_agrees_on_the_consensus_row() -> None:
    """Kept beside the per-row comparison below, which would pass if *both*
    surfaces said "Teaser". This one pins the in-app cell itself, because the
    consensus row is a defect that shipped, not a hypothesis."""
    row = next(
        line
        for line in _read("docs/TIER_COMPARISON.md").splitlines()
        if line.startswith("| Vinardo scoring + consensus scoring")
    )
    cells = [cell.strip() for cell in row.strip("|").split("|")]
    assert cells[1] == "\u2014", f"docs/TIER_COMPARISON.md Academic cell is {cells[1]!r}"


def _doc_table_rows() -> dict[str, tuple[str, str, str]]:
    """Every four-column row of docs/TIER_COMPARISON.md, by its first cell."""
    rows: dict[str, tuple[str, str, str]] = {}
    for line in _read("docs/TIER_COMPARISON.md").splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or stripped.count("|") < 5:
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) == 4:
            rows[cells[0]] = (cells[1], cells[2], cells[3])
    return rows


#: A tick the doc qualifies and the in-app table has no room for: "\u2713 (3 poses)"
#: against "\u2713". The qualifier is not the claim under comparison - whether the
#: tier has the capability at all is.
_QUALIFIED_CELL = re.compile(r"^([\u2713\u2014])\s*\(.*\)$")


def _cell(text: str) -> str:
    match = _QUALIFIED_CELL.match(text.strip())
    return match.group(1) if match else text.strip()


#: Each in-app row against the row of docs/TIER_COMPARISON.md that makes the same
#: promise. The doc spells a capability out and the in-app table has to fit a
#: sidebar, so no rule derives one label from the other - mapping them by hand is
#: the point. A new row has to be mapped before the test below will pass, and
#: once mapped its cells are compared, which is what a one-row test could not do.
TABLE_ROW_TO_DOC_ROW = {
    'Vina docking': 'AutoDock Vina scoring',
    'GNINA rescoring (GPU edition)': 'GNINA CNN rescoring (GPU edition only)',
    'P2Rank pockets': 'P2Rank pocket detection',
    'Covalent docking': 'Covalent docking',
    'Ensemble docking': 'Ensemble docking (\u226420 frames)',
    'Tautomer enumeration': 'Tautomer enumeration',
    'Stereoisomer enumeration': 'Stereoisomer enumeration',
    'ADMET dashboard': 'ADMET dashboard',
    'PLIP interaction analysis': 'PLIP interaction analysis',
    'PDB structure quality gate': 'PDB structure quality gate (Setup)',
    'Redocking validation (self-dock RMSD)': 'Redocking validation / self-dock RMSD (Setup)',
    'Batch CSV import / queue': 'Local batch (Docker / desktop)',
    'Run history': 'Run history',
    'Run comparison': 'Run comparison',
    'Publication figures': 'Publication figures (Results)',
    'PDF embedded figures': 'PDF reports with embedded figures',
    'REST API': 'REST API (port 8000)',
    'Benchmark / enrichment pack': (
        'Benchmark / enrichment pack (AUC, EF, redock summary report)'
    ),
    'Vinardo scoring + consensus rank (CPU)': (
        'Vinardo scoring + consensus scoring (rank consensus across both, CPU)'
    ),
    'Medchem / investor pack': 'Medchem / investor pack (slide-ready PDF+ZIP from Results)',
    'Library screening presets': 'Library screening presets (demo mini-libraries)',
    'Compound registry (cross-run compound view, triage decisions)': (
        'Compound registry \u2014 cross-run compound view, triage decisions, backfill, export'
    ),
    '\u2003\u21b3 \u201calready docked here\u201d check at ligand upload': (
        '"Already docked here?" check at ligand upload'
    ),
    'Diverse (cluster-aware) export \u2014 top N per scaffold / per cluster': (
        'Diverse (cluster-aware) export \u2014 top N per scaffold / per cluster'
    ),
    '\u2003\u21b3 scaffold / cluster columns + diversity summary': (
        'Scaffold / cluster columns + chemotype diversity summary'
    ),
    'Guided first docking (first paid hour)': 'Guided first docking (first paid hour)',
    'Cloud batch': 'Cloud batch (Slurm / AWS)',
    'Audit trail': 'Audit trail',
    'Team workspace': 'Team workspace (shared/multi-user)',
    'Job webhooks': 'Job completion/failure webhooks',
    'ELN / LIMS connectors': 'ELN/LIMS connectors (Benchling / Dotmatics / CDD)',
    'Compliance & validation pack': (
        'Compliance & validation pack (e-sign, retention hardening, IQ/OQ)'
    ),
    'Identity & metering': (
        'Identity & metering (SAML bridge readiness, SCIM, seat/job quotas)'
    ),
}


def test_every_in_app_row_is_mapped_to_a_doc_row() -> None:
    """A row nobody mapped is a row nobody compared."""
    labels = {row[0] for row in TIER_COMPARISON_ROWS}
    assert labels == set(TABLE_ROW_TO_DOC_ROW), (
        "TIER_COMPARISON_ROWS and TABLE_ROW_TO_DOC_ROW disagree; map the new row "
        "to its docs/TIER_COMPARISON.md row so its cells are checked too"
    )
    doc_rows = _doc_table_rows()
    missing = sorted(v for v in TABLE_ROW_TO_DOC_ROW.values() if v not in doc_rows)
    assert not missing, f"mapped to rows docs/TIER_COMPARISON.md does not have: {missing}"


def test_in_app_table_agrees_with_the_doc_row_by_row() -> None:
    """The whole table against the whole doc, not one row of it.

    ``test_tier_comparison_doc_agrees_on_the_consensus_row`` checked exactly one
    row, by Feature, and a one-row test is how the guided-first-hour row shipped
    reading "Teaser" in the app and "Academic quick start" in the doc with every
    tier-claim test green. "Teaser" there was not a narrower wording of the same
    promise: that row's Feature is None because nothing is gated, so the app was
    telling Academic that a flow the tier fully includes was bait.
    """
    doc_rows = _doc_table_rows()
    app_rows = {row[0]: (row[1], row[2], row[3]) for row in TIER_COMPARISON_ROWS}
    disagreements = []
    for label, doc_label in sorted(TABLE_ROW_TO_DOC_ROW.items()):
        in_app = tuple(_cell(c) for c in app_rows[label])
        in_doc = tuple(_cell(c) for c in doc_rows[doc_label])
        if in_app != in_doc:
            disagreements.append(
                f"  {label!r}\n    in-app table: {in_app}\n    {doc_label!r}: {in_doc}"
            )
    assert not disagreements, (
        "the in-app tier table and docs/TIER_COMPARISON.md promise Academic "
        "different things, and upgrade.py's own docstring says they stay in "
        "sync:\n" + "\n".join(disagreements)
    )


def test_the_guided_first_hour_row_is_not_sold_as_a_teaser() -> None:
    """Academic runs the whole guided flow, so the table may not call it a taste.

    ``web/src/pages/FirstRunPage.tsx`` picks ``ACADEMIC_STEPS`` for every tier
    that is not Pro+, five steps ending in "Export CSV", and the row carries no
    Feature because there is nothing to gate.
    """
    row = next(r for r in TIER_COMPARISON_ROWS if r[0].startswith("Guided first docking"))
    assert row[4] is None, "the guided row gained a Feature; re-check what is gated"
    assert row[1] == "Academic quick start", (
        f"the in-app table offers Academic {row[1]!r} for a flow it fully includes"
    )
    first_run = _read("web/src/pages/FirstRunPage.tsx")
    assert "const STEPS = isProPlus ? PRO_STEPS : ACADEMIC_STEPS;" in first_run, (
        "FirstRunPage.tsx no longer picks ACADEMIC_STEPS for non-Pro tiers; the "
        "guided row's Academic cell may now be claiming a flow that is gone"
    )
    # "Academic quick start" is not a wording invented for the table: it is what
    # the Settings page already tells an Academic user they have, and what both
    # docs/TIER_COMPARISON.md and docs/UPDATES.md call the same row. Pinned here
    # so the cell and the copy that explains it cannot drift apart again.
    settings = _read("web/src/pages/SettingsPage.tsx")
    assert "Academic includes a guided quick start" in settings, (
        "SettingsPage.tsx no longer tells Academic it has the quick start"
    )
    assert row[1] in settings, (
        f"the table calls the row {row[1]!r} but SettingsPage.tsx does not use "
        "that phrase, so the two surfaces name the same thing differently"
    )


def test_the_medchem_teaser_the_word_grep_missed_is_still_there() -> None:
    """The row says Academic sees something, so something has to render."""
    for feature, (surface, branch) in TRACED_REACT_TEASERS.items():
        source = _read(surface)
        assert branch in source, (
            f"{surface} lost the Academic branch {branch!r}; its 'Teaser' row in "
            f"TIER_COMPARISON_ROWS may now be claiming a caption that is gone"
        )
        assert "Upgrade to Pro" in source, f"{surface} renders no upgrade call to action"
        assert feature.value in _read("src/docking_pro/api/results_export_routes.py"), (
            f"the API no longer reports {feature.value}, which is the prop the "
            f"{surface} branch turns on"
        )


# --------------------------------------------------------------------------
# Claim 1 - GNINA does not run on CPU
# --------------------------------------------------------------------------


def test_gnina_is_unavailable_outside_the_gpu_edition(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GNINA_GPU", "0")
    assert is_gnina_gpu_mode() is False
    assert is_gnina_available() is False, (
        "is_gnina_available() must be False whenever GNINA_GPU != 1, whatever "
        "is on PATH: the CPU image ships no GNINA binary (Dockerfile)"
    )
    monkeypatch.delenv("GNINA_GPU", raising=False)
    assert is_gnina_available() is False


def test_dockerfile_still_ships_no_gnina_in_the_cpu_image() -> None:
    """The README's claim rests on two facts about the images: the CPU one sets
    ``GNINA_GPU=0`` and never runs the installer, and the GPU one does run it."""
    cpu = _read("Dockerfile")
    gpu = _read("Dockerfile.gpu")
    assert "ENV GNINA_GPU=0" in cpu
    assert "install_gnina" not in cpu, (
        "the CPU image now installs GNINA; README says it carries no binary"
    )
    assert "install_gnina" in gpu and "GNINA_GPU=1" in gpu


def test_readme_does_not_claim_gnina_runs_on_cpu() -> None:
    readme = _read("README.md")
    assert "GNINA on CPU" not in readme
    assert "CNN affinity rescoring; CPU or GPU" not in readme
    assert "**GNINA does not run on CPU.**" in readme
    assert "GPU edition only" in readme


# --------------------------------------------------------------------------
# Claim 4 - LipE and BEI are not on all tiers
# --------------------------------------------------------------------------


def _row(**extra: object) -> dict[str, object]:
    """A minimal export row. ``SMILES`` is deliberately present on both tiers:
    it comes from the station ligand library, which is not tier-gated, and
    ``Heavy_Atom_Count`` is derived from it - so heavy atoms and ligand
    efficiency are available on Academic and only MW/cLogP are not."""
    record: dict[str, object] = {
        SCORE_COLUMN: -7.0,
        ENGINE_COLUMN: "vina",
        "SMILES": "Cc1ccccc1",
    }
    record.update(extra)
    return record


def test_lipe_and_bei_are_blank_without_the_admet_descriptors() -> None:
    """``report_export`` merges the ADMET profile only with
    ``Feature.ADMET_DASHBOARD``, so on Academic no MW or LogP reaches the row."""
    academic = apply_derived_columns(_row())
    assert academic[HEAVY_ATOM_COLUMN] == 7, "heavy atoms come from the SMILES"
    assert academic[LIGAND_EFFICIENCY_COLUMN] is not None, "LE is an every-tier column"
    assert academic[LIPE_COLUMN] is None
    assert academic[BEI_COLUMN] is None
    assert "no MW or LogP on this row" in str(academic[EFFICIENCY_BASIS_COLUMN])

    pro = apply_derived_columns(_row(MW=151.16, LogP=0.46))
    assert pro[LIGAND_EFFICIENCY_COLUMN] is not None
    assert pro[LIPE_COLUMN] is not None
    assert pro[BEI_COLUMN] is not None


def test_academic_export_drops_the_columns_lipe_and_bei_need(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from docking_pro.export.report_export import _active_export_columns

    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    academic_columns = set(_active_export_columns())
    assert "MW" not in academic_columns and "LogP" not in academic_columns

    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    pro_columns = set(_active_export_columns())
    assert "MW" in pro_columns and "LogP" in pro_columns


def test_readme_does_not_claim_lipe_and_bei_on_all_tiers() -> None:
    readme = _read("README.md")
    assert "ligand efficiency, LipE and BEI computed from the docking score" not in readme
    assert "**LipE and BEI are Pro and above:**" in readme
    limitations = _read("docs/SCIENTIFIC_LIMITATIONS.md")
    assert "Academic gets ligand efficiency, not LipE or BEI" in limitations


# --------------------------------------------------------------------------
# Claim 5 - the Tanimoto cluster cutoff is fixed, not a setting
# --------------------------------------------------------------------------


def test_tanimoto_cutoff_is_a_constant_with_no_user_surface() -> None:
    from docking_pro.chemistry.diversity import DEFAULT_TANIMOTO_CUTOFF

    assert DEFAULT_TANIMOTO_CUTOFF == 0.6
    assert "export const DEFAULT_TANIMOTO_CUTOFF = 0.6;" in _read("web/src/diversity.ts"), (
        "the TypeScript copy of the cutoff drifted from the Python constant"
    )
    settable = re.compile(r"tanimoto_cutoff|cluster_cutoff|similarity_cutoff|tanimotoCutoff")
    offenders = [
        f"{path.relative_to(ROOT)}"
        for path in (ROOT / "src").rglob("*.py")
        if settable.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == [], (
        "a config key or API parameter for the cluster cutoff appeared; "
        f"docs/VALIDATION_FOR_LABS.md says there is none: {offenders}"
    )


def test_labs_guide_says_the_cutoff_is_not_exposed() -> None:
    guide = _read("docs/VALIDATION_FOR_LABS.md")
    assert "The app exposes the\n  setting" not in guide
    assert "**The app\n  does not expose this setting.**" in guide
    assert "DEFAULT_TANIMOTO_CUTOFF" in guide


# --------------------------------------------------------------------------
# Claims 3 and 6 - held only as "the caveat is present" / "still missing"
# --------------------------------------------------------------------------


def test_labs_guide_explains_why_the_published_figure_fell() -> None:
    """The lab-head guide is the first document a professor reads, and it used
    to quote 78.9 % twice. On 2026-12-30 the figure became 52.6 % because the
    RMSD metric was fixed, not because the software got worse, and a reader who
    meets the old number elsewhere has to be able to find out why it moved.

    This pins that the guide still names the old figure, says a superimposing
    measurement produced it, and does not quietly drop the gate it no longer
    meets. It does not pin that the explanation is correct -- that is what
    ``docs/validation/2026-12-30/`` is for.

    It replaces ``test_labs_guide_carries_the_stale_preparation_caveat``, which
    asserted the guide said the figure "has not been re-measured". It has been.
    """
    guide = _read("docs/VALIDATION_FOR_LABS.md")
    assert "52.6" in guide
    assert "78.9" in guide, "a reader meeting the withdrawn figure must find it here"
    assert "prepare_receptor" in guide
    assert "superimpos" in guide, "the cause of the drop, in the lab head's language"
    assert "has not been re-measured" not in guide, "it has been, on 2026-12-30"
    assert "70 %" in guide, "the guide must not drop the gate the figure no longer meets"
    technical = _read("docs/VALIDATION.md")
    assert "treat 78.9 % as a floor on this set rather than as\n  the current number" in technical
    assert "That has now been measured instead of\n  asserted" in technical


def test_latest_json_claim_matches_the_file() -> None:
    """``latest.json`` is generated by ``scripts/publish_validation_results.py``,
    which now builds five blocks. VALIDATION.md used to call it the
    machine-readable form of *every* number on the page, then named three blocks
    and what was absent; the generator was extended to carry the wall-clock
    baseline and the Vinardo/consensus probe, so this now pins the other
    direction: every key the sentence promises is in the file, and the sentence
    names each one. Both halves are checked, so dropping a block from the file,
    or adding one without naming it, fails here."""
    data = json.loads(_read("docs/validation/latest.json"))
    promised = (
        "docking_power", "screening_power", "reproducibility",
        "screening_wall_clock", "vinardo_consensus",
    )
    validation = _read("docs/VALIDATION.md")
    labs = _read("docs/VALIDATION_FOR_LABS.md")
    for key in promised:
        assert data.get(key), f"VALIDATION.md promises latest.json key {key!r}, which is empty"
        assert f"`{key}`" in validation, f"VALIDATION.md does not name latest.json key {key!r}"
    assert data["screening_wall_clock"]["median_seconds_per_compound"] == 9.049
    assert data["vinardo_consensus"]["raw_results_committed"] is False, (
        "the Vinardo/consensus block is transcribed, not derived; the file must say so"
    )
    assert "`vinardo_consensus`\n> is not derived" in validation.replace("\r\n", "\n")
    assert "The machine-readable form of every number on this page" not in validation
    assert "It does **not** hold every number on" not in validation
    assert "does **not** carry the 2026-12-28 wall-clock baseline" not in labs


# --------------------------------------------------------------------------
# Claim 7 - a pasted API key is NOT remembered in a browser unless ticked
# --------------------------------------------------------------------------

REMEMBER_LABEL = "Remember this device"

#: What the docs say about the key, and the two places the code decides it.
#: Each must match exactly once, and the test shows it can fail on a mutation.
SET_API_KEY_SIGNATURE = r"function setApiKey\(key: string, remember = false\)"
REMEMBER_STATE = r"const \[remember, setRemember\] = useState\(desktop\)"


def test_api_key_docs_match_the_remember_default() -> None:
    """The Academic pack opens in a normal browser, where ``setApiKey`` defaults
    to ``sessionStorage`` and the "Remember this device" box beside the API key
    field starts unticked (only the desktop shell starts it ticked). Both docs
    used to say the key is pasted "once per browser" and "remembered until you
    log out", so a professor re-pasted it on every launch. This pins the docs to
    that default, and the default to the docs: flipping the default to
    remembered is an owner decision, and must come with a doc edit.
    """
    login = _read("web/src/pages/LoginPage.tsx")
    api = _read("web/src/api.ts")

    # The default the docs describe. Anchored on the signature and the state
    # declaration, not on a bare "remember = false". The controls mutate the
    # value and require the pattern to stop matching.
    for pattern, source, mutated in (
        (SET_API_KEY_SIGNATURE, api, api.replace("remember = false", "remember = true")),
        (REMEMBER_STATE, login, login.replace("useState(desktop)", "useState(true)")),
    ):
        assert len(re.findall(pattern, source)) == 1, (
            f"{pattern!r} must match exactly once; if the remember default moved, "
            "docs/START_HERE_ACADEMIC.md and CUSTOMER_INSTALL.md must change with it"
        )
        assert mutated != source and re.findall(pattern, mutated) == [], (
            f"control: {pattern!r} must stop matching when the default is flipped"
        )

    # LoginPage.tsx carries the label twice. The first is the SSO block and only
    # renders in the desktop shell; the one the docs send a professor to is the
    # box after the API key field.
    key_field = login.index("<span>API key</span>")
    assert f"<span>{REMEMBER_LABEL}</span>" in login[key_field:], (
        "the checkbox beside the API key field is no longer labelled "
        f"{REMEMBER_LABEL!r}, which both docs name"
    )

    start_here = " ".join(_read("docs/START_HERE_ACADEMIC.md").split())
    install = " ".join(_read("CUSTOMER_INSTALL.md").split())
    assert REMEMBER_LABEL in start_here, (
        f"docs/START_HERE_ACADEMIC.md must tell a browser user about {REMEMBER_LABEL!r}"
    )

    heading = "### Academic React API key"
    rest = _read("CUSTOMER_INSTALL.md").split(heading, 1)[1]
    ends = [i for i in (rest.find("\n---"), rest.find("\n## ")) if i != -1]
    section = " ".join(rest[: min(ends) if ends else len(rest)].split())
    assert "DOCKING_PRO_API_KEY" in section and "loopback" in section, (
        "sliced the wrong part of CUSTOMER_INSTALL.md"
    )
    assert REMEMBER_LABEL in section, (
        f"{heading!r} must tell a browser user about {REMEMBER_LABEL!r}"
    )

    for stale in ("once per browser", "paste the key once", "remembers it until you log out"):
        assert stale not in start_here, f"docs/START_HERE_ACADEMIC.md still says {stale!r}"
        assert stale not in install, f"CUSTOMER_INSTALL.md still says {stale!r}"
