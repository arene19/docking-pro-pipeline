"""One bug class: behaviour keyed off what a run *calls itself*, not what a row holds.

PR #102 named it and fixed the first instance by introducing
``row_has_kcal_score``.  The 2026-12-27 verification audit
(``docs/reviews/VERIFICATION-2026-12-27.md``) found three more live instances —
D1, D4 and D5 — and these are their tests.

The shared fact behind all three: a run **labelled** ``gnina`` very often holds
a genuine AutoDock Vina kcal/mol score and no CNN affinity at all.  Two shipped
configurations produce exactly that — ``cnn_scoring: none``, and GNINA results
read back on a tier without ``Feature.GNINA`` (the CNN columns are stripped,
the stored ``scoring_engine`` label is not rewritten).  Keying off the label
makes the app state something about those rows that is not true of them.
"""

from __future__ import annotations

import pandas as pd
import pytest

from docking_pro.export.methods_export import _engine_clause
from docking_pro.export.report_export import _binder_band, docking_score_column_label

RESCORING_CLAIM = "AI-augmented rescoring"


# ---------------------------------------------------------------------------
# D1 — the methods paragraph asserts CNN rescoring on every GNINA path
# ---------------------------------------------------------------------------
#
# Why this one matters most of the eight: the paragraph is built to be pasted
# into a paper, and docs/VALIDATION.md:299-319 is the product's own published
# finding that *every GNINA run failed* and that there is no GNINA accuracy
# number for this app.  A false positive claim in a methods section is worse
# than a withheld number.


@pytest.fixture()
def gnina_licensed(monkeypatch):
    """A tier where ``Feature.GNINA`` is on.

    The tier no longer reaches this clause at all -- see
    ``_recorded_engine`` below and A3/F2 -- but it is left set because these
    tests are about what a GNINA *run* claims, and a reader should be able to
    see at a glance that the licence is not what makes the claim appear.
    """
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setattr("docking_pro.export.methods_export.latest_run_id", lambda: None)


def _recorded_engine(dock_params: dict) -> list[str] | None:
    """What a run that did what it was asked would have recorded.

    ``_engine_clause`` takes the engine from ``outputs.scoring_engines_used``,
    the run's own record, instead of re-deriving it from the request plus the
    licence resolved at export time (A3/F2). D1 is about the *CNN rescoring*
    claim, which still keys off the recorded ``cnn_scoring`` mode, so these
    cases supply the engine record a matching run would carry and go on asking
    the question they were written to ask.
    """
    engine = dock_params.get("scoring_engine")
    return [str(engine)] if engine else None


#: Every GNINA input the audit measured, and whether the CNN actually rescored.
#: ``none`` is the documented "Vina only — classic scoring, no AI" mode; an
#: absent, ``None`` or empty mode is simply not recorded by the run, and an
#: unrecorded mode is not evidence that rescoring happened.
D1_MATRIX: tuple[tuple[str, dict, bool], ...] = (
    ("cnn_scoring='none'", {"scoring_engine": "gnina", "cnn_scoring": "none"}, False),
    ("cnn_scoring=None", {"scoring_engine": "gnina", "cnn_scoring": None}, False),
    ("cnn_scoring absent", {"scoring_engine": "gnina"}, False),
    ("cnn_scoring=''", {"scoring_engine": "gnina", "cnn_scoring": ""}, False),
    ("cnn_scoring='rescore'", {"scoring_engine": "gnina", "cnn_scoring": "rescore"}, True),
    ("cnn_scoring='refinement'", {"scoring_engine": "gnina", "cnn_scoring": "refinement"}, True),
    ("cnn_scoring='all'", {"scoring_engine": "gnina", "cnn_scoring": "all"}, True),
    ("engine=vina", {"scoring_engine": "vina"}, False),
    ("no engine key", {}, False),
)


@pytest.mark.parametrize(
    ("label", "dock_params", "rescoring_ran"),
    [pytest.param(label, params, ran, id=label) for label, params, ran in D1_MATRIX],
)
def test_the_rescoring_claim_tracks_the_cnn_mode(
    gnina_licensed, label, dock_params, rescoring_ran
) -> None:
    """The parenthetical appears if and only if the CNN actually rescored.

    Before the fix this is red on four of the nine: ``'none'``, ``None``,
    absent and ``''`` all assert rescoring.  The cause is the parenthetical,
    written unconditionally at both returns — excluding the string ``"none"``
    from the truthy test alone would still leave three of them wrong.
    """
    clause = _engine_clause(dock_params, _recorded_engine(dock_params))
    assert (RESCORING_CLAIM in clause) is rescoring_ran, clause


def test_the_whole_d1_matrix_at_once(gnina_licensed) -> None:
    """The audit's headline number, as an assertion: 2 of 7 GNINA inputs, not 6 of 6."""
    claiming = [
        label
        for label, params, _ in D1_MATRIX
        if params.get("scoring_engine") == "gnina"
        and RESCORING_CLAIM in _engine_clause(params, _recorded_engine(params))
    ]
    assert claiming == [
        "cnn_scoring='rescore'",
        "cnn_scoring='refinement'",
        "cnn_scoring='all'",
    ]


def test_cnn_scoring_none_says_the_score_is_vinas(gnina_licensed) -> None:
    """Not merely silent about rescoring — explicit that the numbers are Vina's.

    A methods paragraph that just drops the clause leaves the reader to assume
    the default.  ``cnn_scoring: none`` is a positive fact about the run.
    """
    clause = _engine_clause({"scoring_engine": "gnina", "cnn_scoring": "none"}, ["gnina"])
    assert "none" in clause
    assert "Vina" in clause
    assert RESCORING_CLAIM not in clause


def test_an_unrecorded_cnn_mode_claims_nothing_either_way(gnina_licensed) -> None:
    """Silence in the manifest is not evidence of rescoring, nor of its absence."""
    clause = _engine_clause({"scoring_engine": "gnina"}, ["gnina"])
    assert "GNINA" in clause
    assert RESCORING_CLAIM not in clause
    assert "not record" in clause


def test_an_unknown_cnn_mode_fails_closed(gnina_licensed) -> None:
    """A mode this module does not know is never upgraded into a claim."""
    clause = _engine_clause({"scoring_engine": "gnina", "cnn_scoring": "teleport"}, ["gnina"])
    assert RESCORING_CLAIM not in clause


def test_the_rescoring_mode_set_has_not_drifted_from_the_engine() -> None:
    """The modes that rescore, plus ``none``, are exactly GNINA's valid modes.

    If ``gnina_engine`` gains a mode and this set does not, a real rescoring
    run would silently stop being described as one.
    """
    from docking_pro.export.methods_export import CNN_RESCORING_MODES
    from docking_pro.pipeline.gnina_engine import CNN_SCORING_MODES

    assert CNN_RESCORING_MODES | {"none"} == CNN_SCORING_MODES


def test_the_tier_at_export_time_does_not_touch_the_engine_sentence(monkeypatch) -> None:
    """Retires ``test_an_unlicensed_tier_was_already_correct``, which pinned a defect.

    That test asserted the ``gnina`` -> ``vina`` rewrite this clause performed
    when ``Feature.GNINA`` was off at export, "pinned so it cannot be lost".
    The rewrite was correct about one thing -- a GNINA request an Academic run
    would refuse is not a GNINA run -- and wrong about which question it was
    answering: it resolved the licence at **export** time, so one manifest
    rendered two different methods paragraphs, and
    ``DOCKING_PRO_FORCE_DOWNGRADE`` alone was enough to make a run that really
    used GNINA print AutoDock Vina into a paragraph built to be pasted into a
    paper (A3/F2, and ``tests/test_methods_engine_is_the_run_not_the_licence.py``).

    The behaviour it was guarding against losing -- the pipeline refusing GNINA
    on a tier that does not license it -- is a run-time gate and still exists in
    ``dry_run``, which errors on exactly that configuration. What is retired is
    the idea that the export can reconstruct it afterwards.
    """
    monkeypatch.setattr("docking_pro.export.methods_export.latest_run_id", lambda: None)
    params = {"scoring_engine": "gnina", "cnn_scoring": "rescore"}
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    on_academic = _engine_clause(params, ["gnina"])
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    on_enterprise = _engine_clause(params, ["gnina"])
    assert on_academic == on_enterprise
    assert RESCORING_CLAIM in on_academic
    # Control: the clause can still say Vina -- when the run recorded Vina.
    assert "AutoDock Vina" in _engine_clause(params, ["vina"])


# ---------------------------------------------------------------------------
# D4 — Heuristic_Binder_Band withheld with a false explanation
# ---------------------------------------------------------------------------

BAND_WITHHELD = "n/a — heuristic Vina band only"


def test_a_gnina_row_carrying_a_vina_score_gets_its_band() -> None:
    """The defect, stated as the row it fires on, at the call the shipped code makes.

    ``cnn_scoring: none`` — GNINA reports the Vina affinity and no CNN
    affinity at all.  -9.0 kcal/mol is a Vina number on the Vina scale, and
    #102's gate already computes ligand efficiency from it.  Withholding the
    band here prints a false explanation beside a number it is false about.

    This is the straight application of #102's precedent: a row labelled
    ``gnina`` with no CNN affinity beside the score is a Vina-scored row, as
    ``row_has_kcal_score`` already decides for the efficiency metrics.
    """
    assert _binder_band(-9.0, "gnina") == "Strong"


def test_the_band_and_the_efficiency_gate_agree_on_the_same_row() -> None:
    """One rule, two surfaces — the point of the #102 migration.

    Before the fix these two disagreed on the identical record: the row was
    good enough to compute a ligand efficiency from and not good enough to
    band.
    """
    from docking_pro.export.derived_columns import row_has_kcal_score

    record = {
        "Scoring_Engine": "gnina",
        "Docking_Score_kcal_mol": -9.0,
        "CNN_Affinity_pK": None,
    }
    assert row_has_kcal_score(record) is True
    assert _binder_band(-9.0, "gnina", record=record) == "Strong"


def test_a_gnina_row_ranked_on_cnn_affinity_is_still_withheld() -> None:
    """The row the band genuinely must not be applied to.

    ``Docking_Score_kcal_mol`` equals ``CNN_Affinity_pK``, which is how
    a row says it is ranked on the CNN affinity — a predicted pK, not an
    energy, so the -8.0 / -6.0 cut points mean nothing on it.  This is the
    intent the older ``test_binder_band_is_not_applied_to_gnina_cnn_score``
    was reaching for with a label alone.
    """
    record = {
        "Scoring_Engine": "gnina",
        "Docking_Score_kcal_mol": 7.4,
        "CNN_Affinity_pK": 7.4,
    }
    assert _binder_band(7.4, "gnina", record=record) == BAND_WITHHELD


def test_vinardo_rows_are_still_suppressed() -> None:
    """The regression this fix could plausibly cause, and must not.

    Vinardo's suppression is deliberate and documented: the thresholds were
    derived for Vina, and Vinardo scores the same complex 0.86-3.22 kcal/mol
    less negative (docs/VALIDATION.md).  A contents-based gate that merely
    asked "is this a kcal/mol score?" would start banding these, because
    ``row_has_kcal_score`` says yes for Vinardo — correctly, for efficiency
    metrics, and wrongly for this band.
    """
    from docking_pro.export.derived_columns import row_has_kcal_score

    for score in (-8.5, -6.5, -3.0):
        record = {"Scoring_Engine": "vinardo", "Docking_Score_kcal_mol": score}
        assert row_has_kcal_score(record) is True  # and yet:
        assert _binder_band(score, "vinardo") == BAND_WITHHELD
        assert _binder_band(score, "vinardo", record=record) == BAND_WITHHELD


def test_an_unknown_engine_is_still_suppressed() -> None:
    """Fail closed: a scale nobody has calibrated gets no band."""
    assert _binder_band(-9.0, "glide") == BAND_WITHHELD
    record = {"Scoring_Engine": "glide", "Docking_Score_kcal_mol": -9.0}
    assert _binder_band(-9.0, "glide", record=record) == BAND_WITHHELD


def test_vina_rows_are_unchanged() -> None:
    for score, expected in ((-8.5, "Strong"), (-6.5, "Medium"), (-3.0, "Weak")):
        assert _binder_band(score, "vina") == expected
        record = {"Scoring_Engine": "vina", "Docking_Score_kcal_mol": score}
        assert _binder_band(score, "vina", record=record) == expected
    assert _binder_band(None, "vina") == "Unknown"


def test_the_export_bands_a_cnn_scoring_none_row(monkeypatch) -> None:
    """End to end through the export's own record, not just the helper.

    A GNINA run with the CNN off writes ``best_cnn_affinity`` empty, so the
    record the export builds carries a Vina score and no CNN affinity.
    """
    from docking_pro.export import report_export

    record = {
        "Scoring_Engine": "gnina",
        "Docking_Score_kcal_mol": -9.3,
        "CNN_Affinity_pK": None,
    }
    record["Heuristic_Binder_Band"] = report_export._binder_band(
        record["Docking_Score_kcal_mol"], record["Scoring_Engine"], record=record
    )
    assert record["Heuristic_Binder_Band"] == "Strong"


def test_the_pdf_band_agrees_with_the_export_band() -> None:
    """``pdf_export._score_band`` must not reach a different verdict.

    It recomputes the band when the column is missing; if it keyed off the
    label while the CSV keyed off contents, the two shipped surfaces would
    print different bands for one row.
    """
    from docking_pro.export.pdf_export import _heuristic_band

    row = pd.Series(
        {
            "Scoring_Engine": "gnina",
            "Docking_Score_kcal_mol": -9.0,
            "CNN_Affinity_pK": None,
        }
    )
    assert _heuristic_band(row) == "Strong"

    cnn_row = pd.Series(
        {
            "Scoring_Engine": "gnina",
            "Docking_Score_kcal_mol": 7.4,
            "CNN_Affinity_pK": 7.4,
        }
    )
    assert _heuristic_band(cnn_row) == BAND_WITHHELD


# ---------------------------------------------------------------------------
# D5 — a false score label in the Streamlit results table and filter
# ---------------------------------------------------------------------------
#
# Scope: src/docking_pro/ui/components/results_table.py:104 and
# results_filters.py:10 — the Streamlit UI, not the CSV or the PDF.

CNN_LABEL_FRAGMENT = "CNN affinity"


def test_a_gnina_frame_holding_vina_scores_is_not_called_cnn_affinity() -> None:
    """The defect: the header names a quantity the column does not hold."""
    frame = pd.DataFrame(
        [
            {
                "Scoring_Engine": "gnina",
                "Docking_Score_kcal_mol": -9.0,
                "CNN_Affinity_pK": None,
            },
            {
                "Scoring_Engine": "gnina",
                "Docking_Score_kcal_mol": -8.1,
                "CNN_Affinity_pK": None,
            },
        ]
    )
    label = docking_score_column_label(frame)
    assert CNN_LABEL_FRAGMENT not in label
    assert "kcal/mol" in label
    # And it still says GNINA ran — the engine is not erased, only the claim
    # about what the number is. Same sentence Efficiency_Basis uses.
    assert label == "Docking score — Vina (kcal/mol) from a GNINA run"


def test_a_frame_actually_ranked_on_cnn_affinity_says_so_and_drops_the_unit() -> None:
    """CNN affinity is a predicted pK, not kcal/mol.

    ``shared/score_direction.py:6`` and ``limitations.py:38`` both say so, and
    the old label asserted both at once.
    """
    frame = pd.DataFrame(
        [
            {"Scoring_Engine": "gnina", "Docking_Score_kcal_mol": 7.4, "CNN_Affinity_pK": 7.4},
            {"Scoring_Engine": "gnina", "Docking_Score_kcal_mol": 6.2, "CNN_Affinity_pK": 6.2},
        ]
    )
    label = docking_score_column_label(frame)
    assert CNN_LABEL_FRAGMENT in label
    assert "kcal/mol" not in label
    assert "pK" in label


def test_a_mixed_frame_points_at_the_engine_column() -> None:
    """Some rows CNN-ranked, some not: no single header is true of all of them."""
    frame = pd.DataFrame(
        [
            {"Scoring_Engine": "gnina", "Docking_Score_kcal_mol": 7.4, "CNN_Affinity_pK": 7.4},
            {
                "Scoring_Engine": "gnina",
                "Docking_Score_kcal_mol": -9.0,
                "CNN_Affinity_pK": None,
            },
        ]
    )
    assert docking_score_column_label(frame) == "Docking score — see Scoring_Engine column"


def test_a_vinardo_frame_is_named_vinardo_not_vina() -> None:
    """The label-keyed version called every non-GNINA frame "Vina"."""
    frame = pd.DataFrame(
        [{"Scoring_Engine": "vinardo", "Docking_Score_kcal_mol": -7.2}]
    )
    label = docking_score_column_label(frame)
    assert "Vinardo" in label
    assert label != "Docking score — Vina (kcal/mol)"


def test_a_vina_frame_is_unchanged() -> None:
    frame = pd.DataFrame([{"Scoring_Engine": "vina", "Docking_Score_kcal_mol": -7.2}])
    assert docking_score_column_label(frame) == "Docking score — Vina (kcal/mol)"


def test_an_empty_or_unlabelled_frame_is_unchanged() -> None:
    assert docking_score_column_label(pd.DataFrame()) == "Docking score (kcal/mol)"
    assert (
        docking_score_column_label(pd.DataFrame([{"Ligand_ID": "x"}]))
        == "Docking score (kcal/mol)"
    )


# ---------------------------------------------------------------------------
# The documented scope must match the widened behaviour
# ---------------------------------------------------------------------------


def test_the_withheld_string_has_one_spelling() -> None:
    """The bullets, the doc and the code must print the same words."""
    from docking_pro.export.limitations import LIMITATIONS_BULLETS
    from docking_pro.export.report_export import BINDER_BAND_WITHHELD

    assert BINDER_BAND_WITHHELD == BAND_WITHHELD
    bullets = " ".join(" ".join(b.split()) for b in LIMITATIONS_BULLETS)
    assert BAND_WITHHELD in bullets


def test_the_documented_suppression_scope_matches_the_code() -> None:
    """D4 widened the band's scope; the lockstep pair has to say so.

    Before this change both documents said the band was suppressed "for
    Vinardo rows" while the code suppressed it for everything that was not
    Vina — the documented scope was narrower than the behaviour. Now the
    behaviour is per row, and both have to carry that, or the next reader
    takes "for Vinardo rows" as the whole rule again.
    """
    from pathlib import Path

    from docking_pro.export.limitations import LIMITATIONS_BULLETS

    bullets = " ".join(" ".join(b.split()) for b in LIMITATIONS_BULLETS)
    doc = " ".join(
        (Path(__file__).resolve().parents[1] / "docs" / "SCIENTIFIC_LIMITATIONS.md")
        .read_text(encoding="utf-8")
        .split()
    )
    for blob in (bullets, doc):
        assert "per row, not per engine name" in blob
        assert "CNN scoring off" in blob or "cnn_scoring: none" in blob
        assert "Vinardo" in blob
