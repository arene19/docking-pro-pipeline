"""An interaction cell must never assert a result nothing measured.

Why this file exists
--------------------
``report_export`` seeded ``Key_Interactions_PLIP`` and ``H_Bond_Residues`` with
the literal string ``"None"`` and ``PLIP_Status`` with ``""``, and only
overwrote them when an interaction profile covered the row. PLIP is off by
default on **every** tier (``run_enable_plip: False``), so the shipped default
for a paying Pro customer was a hit list stating "None" for contacts nobody had
looked for -- which a lab reads as "we checked and found none", not as "we did
not check". It also inverted this project's own ``Pose_Valid`` convention, where
a blank is explicitly *not* a pass and an unrun check is named.

Worse than stating it in one direction: the two outcomes were **inverted**.
``interaction_profile.csv`` stores the literal ``"None"`` for an absent contact,
and ``"None"`` is in pandas' default NA list, so a profile row that genuinely
found nothing was read back as ``NaN``. ``NaN`` is truthy, so
``pl.get("Key_Interactions") or key_interactions_from_row(pl)`` short-circuited
on it and the fallback never ran. Net effect on main:

* PLIP never ran            -> ``"None"``  (a positive assertion)
* PLIP ran, found nothing    -> ``NaN``     (blank)

Exactly backwards. These tests pin all six outcomes apart, and pin that the
status is read from what the run RECORDED rather than from what it asked for --
the same rule as the methods paragraph's PLIP clause and ``used_features``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from docking_pro.export.report_export import (
    PLIP_NONE_DETECTED,
    PLIP_STATUS_NO_PROFILE,
    PLIP_STATUS_NOT_MEASURED,
    PLIP_STATUS_UNRECORDED,
    diversity_csv_comment_lines,
    plip_cell_is_empty,
    plip_cell_text,
)

ROOT = Path(__file__).resolve().parents[1]

INTERACTION_CELLS = ("Key_Interactions_PLIP", "H_Bond_Residues")


def _station(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, tier: str = "pro") -> Path:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "PlipStation")
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("PlipStation")
    station = tmp_path / "workspaces" / "PlipStation"
    poses = station / "results" / "docked_poses" / "T1"
    poses.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "ligand_name": "lig_a",
                "best_affinity": -8.0,
                "success": True,
                "target_name": "T1",
                "run_id": "r1",
            }
        ]
    ).to_csv(poses / "T1_screening_results.csv", index=False)
    return station


def _record_run(
    station: Path,
    *,
    plip_profiled: bool | None,
    run_enable_plip: bool = False,
) -> None:
    """Write the run manifest. ``plip_profiled`` is the RECORD; ``run_enable_plip``
    is the REQUEST, which must never decide what the export says."""
    run_dir = station / "runs" / "r1"
    run_dir.mkdir(parents=True, exist_ok=True)
    workflow: dict[str, Any] = {"run_enable_plip": run_enable_plip}
    if plip_profiled is not None:
        workflow["plip_profiled"] = plip_profiled
    (run_dir / "manifest.json").write_text(
        json.dumps({"status": "completed", "workflow": workflow}), encoding="utf-8"
    )


def _write_profile(station: Path, row: dict[str, Any]) -> None:
    (station / "results").mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{"Receptor": "T1", "Ligand": "lig_a", "run_id": "r1", **row}]).to_csv(
        station / "results" / "interaction_profile.csv", index=False
    )


def _only_row(**kwargs: Any) -> pd.Series:
    from docking_pro.export.report_export import build_export_dataframe

    df = build_export_dataframe(view_scope="all", **kwargs)
    assert len(df) == 1, f"fixture should give exactly one row, got {len(df)}"
    return df.iloc[0]


# ---------------------------------------------------------------------------
# The six outcomes, kept apart
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tier", ["pro", "academic"])
def test_an_unprofiled_row_asserts_nothing(monkeypatch, tmp_path, tier) -> None:
    """The shipped default on every tier. The cells must be empty, not "None"."""
    station = _station(monkeypatch, tmp_path, tier)
    _record_run(station, plip_profiled=False)
    row = _only_row()
    for column in INTERACTION_CELLS:
        assert row[column] == "", f"{column} asserts {row[column]!r} on an unprofiled row"
    assert row["PLIP_Status"] == PLIP_STATUS_NOT_MEASURED


def test_the_status_is_read_from_the_record_not_the_request(monkeypatch, tmp_path) -> None:
    """A run that ASKED for PLIP and did not get it still reads "not measured".

    ``run_enable_plip`` is written into ``config_snapshot.yaml`` before any tier
    gate, so it is a request. ``effective_enable_plip`` can refuse it and records
    the refusal only in ``manifest.workflow.plip_profiled``. Keying off the
    request is the defect class #142 and #147 fixed elsewhere.

    This is also the case that decided the wording: post-#156 a ``plip_profiled``
    of False covers both "nobody asked" and "asked, attempted, produced nothing",
    so the status says ``not measured`` rather than ``not run``.
    """
    station = _station(monkeypatch, tmp_path, "academic")
    _record_run(station, plip_profiled=False, run_enable_plip=True)
    row = _only_row()
    assert row["PLIP_Status"] == PLIP_STATUS_NOT_MEASURED
    for column in INTERACTION_CELLS:
        assert row[column] == ""


def test_profiling_that_ran_but_has_no_row_for_this_pose(monkeypatch, tmp_path) -> None:
    station = _station(monkeypatch, tmp_path, "pro")
    _record_run(station, plip_profiled=True)
    row = _only_row()
    assert row["PLIP_Status"] == PLIP_STATUS_NO_PROFILE
    for column in INTERACTION_CELLS:
        assert row[column] == ""


def test_a_run_that_recorded_nothing_says_so_rather_than_guessing(monkeypatch, tmp_path) -> None:
    station = _station(monkeypatch, tmp_path, "pro")
    _record_run(station, plip_profiled=None)
    row = _only_row()
    assert row["PLIP_Status"] == PLIP_STATUS_UNRECORDED


def test_a_failed_profile_asserts_nothing(monkeypatch, tmp_path) -> None:
    """Profiling ran and errored, so nothing was measured: the status is the finding."""
    station = _station(monkeypatch, tmp_path, "pro")
    _record_run(station, plip_profiled=True, run_enable_plip=True)
    _write_profile(
        station,
        {
            "PLIP_Status": "failed",
            "PLIP_Error": "no poses available",
            "Key_Interactions": "None",
            "Num_Total_Contacts": 0,
            "Interaction_Score": 0.0,
        },
    )
    row = _only_row()
    assert row["PLIP_Status"] == "failed"
    for column in INTERACTION_CELLS:
        assert row[column] == "", f"{column} asserts {row[column]!r} on a failed profile"


def test_a_profiled_row_that_found_nothing_says_none_detected(monkeypatch, tmp_path) -> None:
    """The other half of the inversion: this IS a measurement and must read as one.

    On main this row came back ``NaN`` -- indistinguishable from never having
    looked, and rendered as a blank or an em dash on every surface.
    """
    station = _station(monkeypatch, tmp_path, "pro")
    _record_run(station, plip_profiled=True, run_enable_plip=True)
    _write_profile(
        station,
        {
            "PLIP_Status": "ok",
            "PLIP_Error": "",
            "Key_Interactions": "None",
            "H_Bond_Residues": "None",
            "Num_Total_Contacts": 0,
            "Interaction_Score": 0.0,
        },
    )
    row = _only_row()
    assert row["PLIP_Status"] == "ok"
    for column in INTERACTION_CELLS:
        assert row[column] == PLIP_NONE_DETECTED, f"{column} is {row[column]!r}"


def test_a_profiled_row_with_contacts_still_carries_them(monkeypatch, tmp_path) -> None:
    station = _station(monkeypatch, tmp_path, "pro")
    _record_run(station, plip_profiled=True, run_enable_plip=True)
    _write_profile(
        station,
        {
            "PLIP_Status": "ok",
            "PLIP_Error": "",
            "Key_Interactions": "H-bond: ASP217(2.8A)",
            "H_Bond_Residues": "ASP217(2.8A)",
            "Num_Total_Contacts": 4,
            "Interaction_Score": 7.5,
        },
    )
    row = _only_row()
    assert row["PLIP_Status"] == "ok"
    assert "ASP217" in str(row["Key_Interactions_PLIP"])
    assert "ASP217" in str(row["H_Bond_Residues"])
    assert row["Num_Total_Contacts"] == 4


def test_every_outcome_is_distinguishable_from_every_other(monkeypatch, tmp_path) -> None:
    """No two of the five recorded outcomes may collapse into one reading."""
    seen: set[tuple[str, str, str]] = set()
    cases = [
        (False, None),
        (True, None),
        (None, None),
        (True, {"PLIP_Status": "failed", "Key_Interactions": "None"}),
        (True, {"PLIP_Status": "ok", "Key_Interactions": "None", "H_Bond_Residues": "None"}),
    ]
    for index, (profiled, profile) in enumerate(cases):
        station = _station(monkeypatch, tmp_path / f"case{index}", "pro")
        _record_run(station, plip_profiled=profiled, run_enable_plip=True)
        if profile is not None:
            _write_profile(station, profile)
        row = _only_row()
        key = (
            str(row["PLIP_Status"]),
            str(row["Key_Interactions_PLIP"]),
            str(row["H_Bond_Residues"]),
        )
        assert key not in seen, f"outcome {index} reads identically to an earlier one: {key}"
        seen.add(key)


# ---------------------------------------------------------------------------
# The shared "nothing here" vocabulary
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["", "None", "none", "NaN", "nan", "<NA>", None, float("nan")])
def test_plip_cell_text_flattens_every_nothing_spelling(value) -> None:
    assert plip_cell_text(value) == ""
    assert plip_cell_is_empty(value) is True


def test_a_measured_absence_has_text_but_nothing_to_render() -> None:
    """``none detected`` is a result -- it reads as one -- and has no residue."""
    assert plip_cell_text(PLIP_NONE_DETECTED) == PLIP_NONE_DETECTED
    assert plip_cell_is_empty(PLIP_NONE_DETECTED) is True
    assert plip_cell_is_empty("ASP217(2.8A)") is False


def test_key_interactions_from_row_never_emits_nan() -> None:
    """NaN is truthy and ``str(nan)`` is "nan", so this used to print "H-bond: nan".

    Reached on every read-back of ``interaction_profile.csv``, because this very
    function writes the literal "None" that pandas reads as NaN.
    """
    from docking_pro.pipeline.analysis import key_interactions_from_row

    round_tripped = pd.read_csv(
        pd.io.common.StringIO("H_Bond_Residues,Hydrophobic_Residues\nNone,None\n")
    ).iloc[0].to_dict()
    assert key_interactions_from_row(round_tripped) == "None"
    assert "nan" not in key_interactions_from_row(round_tripped).lower()
    assert key_interactions_from_row({"H_Bond_Residues": "ASP217"}) == "H-bond: ASP217"


def test_the_pdf_does_not_read_a_measured_absence_as_a_contact() -> None:
    """``_plip_compact_counts`` returned "yes" for any text outside its own
    ``{"none", "nan", ""}`` literal, so a new spelling would have printed as a
    contact in the PDF's top-results table."""
    from docking_pro.export.pdf_export import _plip_compact_counts

    assert _plip_compact_counts(pd.Series({"Key_Interactions_PLIP": PLIP_NONE_DETECTED})) == "n/a"
    assert _plip_compact_counts(pd.Series({"Key_Interactions_PLIP": ""})) == "n/a"
    assert _plip_compact_counts(pd.Series({"Key_Interactions_PLIP": "H-bond: ASP217(2.8A)"})) != "n/a"


# ---------------------------------------------------------------------------
# The documentation half, which was wrong with the code
# ---------------------------------------------------------------------------


def test_no_status_claims_more_than_the_record_supports() -> None:
    """No status may assert that profiling was not PART of the run.

    ``manifest.workflow.plip_profiled`` being False does not distinguish "nobody
    asked" from "asked, attempted, produced nothing" -- the second is every
    install without the PLIP package (#156). A status reading "not run" would
    tell that user to go and set a switch they had already set, which is F4's own
    mistake in a new place: a cell asserting what nobody established.
    """
    statuses = {
        PLIP_NONE_DETECTED,
        PLIP_STATUS_NOT_MEASURED,
        PLIP_STATUS_NO_PROFILE,
        PLIP_STATUS_UNRECORDED,
    }
    assert "not run" not in statuses
    assert PLIP_STATUS_NOT_MEASURED == "not measured"


def test_both_halves_carry_the_status_vocabulary() -> None:
    """``limitations.py`` told a Pro reader the PLIP caveat was about Academic.

    Every status word a reader can meet must be explained in the bullets shipped
    with the export *and* in the doc those bullets point at, or the vocabulary is
    undocumented on one of the two surfaces a customer actually reads.
    """
    from docking_pro.export.limitations import LIMITATIONS_BULLETS

    bullets = " ".join(" ".join(b.split()) for b in LIMITATIONS_BULLETS)
    doc = " ".join((ROOT / "docs" / "SCIENTIFIC_LIMITATIONS.md").read_text(encoding="utf-8").split())
    words = (
        PLIP_NONE_DETECTED,
        PLIP_STATUS_NOT_MEASURED,
        PLIP_STATUS_NO_PROFILE,
        PLIP_STATUS_UNRECORDED,
    )
    # Quoted, not as a bare substring. A bare `"not run" in blob` passed while
    # the bullets said "not measured", because "Academic does not run PLIP
    # analysis" contains it -- a test green for a reason unrelated to its claim.
    for word, quoted in ((w, f"'{w}'") for w in words):
        assert quoted in bullets, f"{word!r} is not explained in the shipped bullets"
    for word, quoted in ((w, f"`{w}`") for w in words):
        assert quoted in doc, f"{word!r} is not explained in SCIENTIFIC_LIMITATIONS.md"
    for blob in (bullets, doc):
        assert "run_enable_plip" in blob, "neither half says PLIP is off by default"
    assert "not a finding" in bullets.lower()


# ---------------------------------------------------------------------------
# Sweep A finding 4: a failed summary must not take the selection note with it
# ---------------------------------------------------------------------------


def test_a_failed_diversity_summary_still_carries_the_selection_note(monkeypatch) -> None:
    """The note says how many rows a diversified export left out; the summary is
    a nicety. They shared one ``except`` that returned ``[]``, so a thinned CSV
    went out saying nothing about having been thinned.

    The failure is forced here rather than triggered through a frame: sweep A
    demonstrated the swallow but could NOT demonstrate a trigger reachable from
    the product's own code, and this test does not claim one exists. It pins the
    contract -- losing the summary must not lose the note -- which holds whether
    or not the raise is reachable.
    """
    import docking_pro.chemistry.diversity as diversity

    def _raise(*_args, **_kwargs):
        raise ValueError("could not convert string to float: 'C-1'")

    monkeypatch.setattr(diversity, "diversity_summary", _raise)
    frame = pd.DataFrame([{"Ligand_ID": "a", "Murcko_Scaffold": "c1ccccc1"}])
    note = "Cluster-aware export: 1 of 5 rows kept."
    lines = diversity_csv_comment_lines(frame, selection_note=note)
    assert lines == [f"# {note}"], f"the note was lost with the summary: {lines!r}"


def test_a_failed_summary_with_no_selection_still_returns_nothing(monkeypatch) -> None:
    """No note and no summary means no comment lines -- not a bare "# "."""
    import docking_pro.chemistry.diversity as diversity

    monkeypatch.setattr(diversity, "diversity_summary", lambda *a, **k: (_ for _ in ()).throw(ValueError("x")))
    frame = pd.DataFrame([{"Ligand_ID": "a"}])
    assert diversity_csv_comment_lines(frame) == []


def test_a_working_summary_still_carries_both(monkeypatch) -> None:
    frame = pd.DataFrame([{"Ligand_ID": "a", "SMILES": "c1ccccc1", "Murcko_Scaffold": "c1ccccc1"}])
    note = "Cluster-aware export: 1 of 5 rows kept."
    lines = diversity_csv_comment_lines(frame, selection_note=note)
    assert len(lines) > 1
    assert lines[-1] == f"# {note}"
