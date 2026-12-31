"""The methods paragraph must say when the receptor's side chains were flexible.

``build_methods_paragraph`` had no clause about the receptor at all beyond its
grid box and preparation toolchain, so a run docked with flexible side chains
(the Run tab's default; the first-run wizard docks rigid) read exactly like a
rigid one in the paragraph this product builds to be pasted into a paper.

The paragraph is given a config and a run id, never the result rows, and the
manifest recorded the engine that produced the rows but not the receptor
treatment they were docked under. So the fix is the one ``scoring_engines_used``
already is: the writer (``build_run_manifest``) aggregates the rows'
``docking_mode_used`` column into ``outputs.docking_modes_used``, and the reader
turns a recorded ``FLEX`` into one sentence. The request
(``workflow.run_enable_flexible``, ``flexible_residues``) is never read.

Every paragraph-level test here goes writer -> ``manifest.json`` -> reader, so a
key the writer does not write cannot be papered over by a hand-written manifest.
"The paragraph is unchanged" is asserted against a baseline built in the same
test by switching the new clause off, never by comparing the fix with itself.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest
import yaml

from docking_pro.export import methods_export
from docking_pro.export.methods_export import build_methods_paragraph

FLEX_ALL = "Selected receptor side chains were treated as flexible during docking."
FLEX_SOME = (
    "Selected receptor side chains were treated as flexible for some dockings; "
    "the remaining dockings used a rigid receptor."
)
METHODS_END = "Size-normalised ranking metrics"
_ABSENT = object()


@pytest.fixture(autouse=True)
def _fixed_environment(monkeypatch):
    """Pin the tool-version snapshot so paragraphs are comparable and no CLI is probed."""
    monkeypatch.setattr(
        "docking_pro.workflow.run_manager.snapshot_environment_versions",
        lambda: {"python": "3.12.0", "platform": "TestOS"},
    )


@pytest.fixture()
def station(monkeypatch, tmp_path):
    """A workspace on an empty root, the way the other methods tests build one."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "FlexReceptor")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("FlexReceptor")
    root = tmp_path / "workspaces" / "FlexReceptor"
    yield root
    get_project_root.cache_clear()
    clear_paths_cache()


def _row(mode_used, *, success=True, docking_mode="standard") -> dict:
    return {
        "ligand_name": "l1",
        "best_affinity": -7.0,
        "success": success,
        "scoring_engine": "vina",
        "docking_mode": docking_mode,
        "docking_mode_used": mode_used,
    }


def _frames(modes_by_target: dict, *, docking_mode="standard") -> dict:
    return {
        target: pd.DataFrame([_row(m, docking_mode=docking_mode) for m in modes])
        for target, modes in modes_by_target.items()
    }


def _config(frames: dict, *, docking_mode="standard") -> dict:
    return {
        "project_name": "Flex",
        "receptors": {
            t: {"active": True, "flexible_residues": ["A:1", "A:2"]} for t in frames
        },
        "ligands": {"l1": {"smiles": "CCO"}},
        "docking_params": {"scoring_engine": "vina", "docking_mode": docking_mode},
    }


def _write_run(station, run_id, modes_by_target, *, docking_mode="standard", row_mode="standard"):
    """A finished run, written by the real manifest writer, plus its config snapshot."""
    from docking_pro.workflow.run_manager import finalize_run_manifest

    frames = _frames(modes_by_target, docking_mode=row_mode)
    config = _config(frames, docking_mode=docking_mode)
    run_dir = station / "runs" / run_id
    run_dir.mkdir(parents=True)
    finalize_run_manifest(
        run_dir,
        config,
        frames,
        status="completed",
        started_at="2026-12-31T00:00:00+00:00",
        active_ligands=["l1"],
    )
    (run_dir / "config_snapshot.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    return run_dir


def _set_record(run_dir, value) -> None:
    """Rewrite the recorded modes the way an older or damaged manifest would hold them."""
    path = run_dir / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if value is _ABSENT:
        manifest["outputs"].pop("docking_modes_used", None)
    else:
        manifest["outputs"]["docking_modes_used"] = value
    path.write_text(json.dumps(manifest), encoding="utf-8")


def _methods(run_id: str) -> str:
    """The methods sentences only: the limitations block below them mentions flexibility generically."""
    return build_methods_paragraph(None, run_id=run_id).split(METHODS_END)[0]


def _baseline(monkeypatch, run_id: str) -> str:
    """The same run's paragraph with the new clause switched off.

    ``raising=False`` so that on a tree without the clause this is simply that
    tree's own paragraph; ``test_the_flexibility_clause_exists`` is what fails
    there, and what stops a rename from turning every comparison into a
    comparison of the fix with itself.
    """
    with monkeypatch.context() as patch:
        patch.setattr(
            methods_export, "_receptor_flexibility_clause", lambda *a, **k: "", raising=False
        )
        return _methods(run_id)


# ---------------------------------------------------------------------------
# The writer: rows -> outputs.docking_modes_used
# ---------------------------------------------------------------------------


def _recorded(tmp_path, frames) -> dict:
    from docking_pro.workflow.run_manager import build_run_manifest

    run_dir = tmp_path / "runs" / "run_rec"
    run_dir.mkdir(parents=True, exist_ok=True)
    return build_run_manifest(run_dir, {"docking_params": {}}, frames)["outputs"]


def test_the_manifest_records_the_modes_the_rows_carry(tmp_path) -> None:
    frames = {
        "T1": pd.DataFrame([_row("FLEX"), _row("flex"), _row("RIGID")]),
        "T2": pd.DataFrame([_row(" rigid ")]),
    }
    # Upper-cased, trimmed and de-duplicated across rows and targets.
    assert _recorded(tmp_path, frames)["docking_modes_used"] == ["FLEX", "RIGID"]


def test_a_failed_row_does_not_count(tmp_path) -> None:
    """A failed row carries the REQUESTED mode, so it is not evidence of what ran.

    Positive on purpose: without the success filter this is ``["FLEX", "RIGID"]``.
    """
    frames = {"T1": pd.DataFrame([_row("FLEX", success=False), _row("RIGID")])}
    assert _recorded(tmp_path, frames)["docking_modes_used"] == ["RIGID"]


@pytest.mark.parametrize(
    ("success", "counts"),
    [
        (True, True),
        (np.True_, True),
        ("True", True),
        ("true", True),
        (False, False),
        (np.False_, False),
        ("False", False),
        (float("nan"), False),
        (None, False),
    ],
    ids=lambda v: repr(v),
)
def test_the_success_filter_reads_every_spelling_of_success(tmp_path, success, counts) -> None:
    frames = {"T1": pd.DataFrame([_row("FLEX", success=success), _row("RIGID")])}
    expected = ["FLEX", "RIGID"] if counts else ["RIGID"]
    assert _recorded(tmp_path, frames)["docking_modes_used"] == expected


def test_a_frame_with_no_success_column_counts_every_row(tmp_path) -> None:
    """With no ``success`` column there is nothing to filter on, so every row counts."""
    frame = pd.DataFrame([_row("FLEX")]).drop(columns=["success"])
    assert _recorded(tmp_path, {"T1": frame})["docking_modes_used"] == ["FLEX"]


def test_a_column_that_yields_no_counted_rows_gives_no_key(tmp_path) -> None:
    frames = {"T1": pd.DataFrame([_row("FLEX", success=False), _row("RIGID", success="False")])}
    assert "docking_modes_used" not in _recorded(tmp_path, frames)


def test_no_rows_or_no_column_means_no_key_not_rigid(tmp_path) -> None:
    """Guard (passes on a tree without the fix too): unrecorded is absent, never ``["RIGID"]``."""
    no_column = pd.DataFrame([_row("FLEX")]).drop(columns=["docking_mode_used"])
    for frames in ({}, {"T1": pd.DataFrame()}, {"T1": None}, {"T1": no_column}):
        assert "docking_modes_used" not in _recorded(tmp_path, frames)


def test_the_column_the_record_reads_is_the_canonical_one() -> None:
    """A rename in the engines' schema must fail here, not empty the record."""
    from docking_pro.pipeline.docking_engine import SCREENING_COLUMNS
    from docking_pro.workflow.run_manager import DOCKING_MODE_USED_COLUMN

    assert DOCKING_MODE_USED_COLUMN == "docking_mode_used"
    assert DOCKING_MODE_USED_COLUMN in SCREENING_COLUMNS


# ---------------------------------------------------------------------------
# The reader: the record, and the sentence it backs
# ---------------------------------------------------------------------------


def test_the_flexibility_clause_exists() -> None:
    assert callable(getattr(methods_export, "_receptor_flexibility_clause", None))
    assert callable(getattr(methods_export, "_docking_mode_record", None))


@pytest.mark.parametrize(
    ("outputs", "expected"),
    [
        ({"docking_modes_used": ["FLEX"]}, ["FLEX"]),
        ({"docking_modes_used": ["flex", " Rigid ", "FLEX"]}, ["FLEX", "RIGID"]),
        ({"docking_modes_used": []}, None),
        ({"docking_modes_used": ["FLEX", "MAGIC"]}, None),
        ({"docking_modes_used": ["MAGIC"]}, None),
        ({"docking_modes_used": "FLEX"}, None),
        ({"docking_modes_used": {"FLEX": 1}}, None),
        ({"docking_modes_used": 1}, None),
        ({"docking_modes_used": None}, None),
        ({}, None),
        (None, None),
        ([], None),
    ],
    ids=lambda v: repr(v),
)
def test_the_reader_keeps_only_a_record_it_understands(outputs, expected) -> None:
    """Unknown token or wrong shape -> unrecorded: a record not understood backs no claim."""
    record = methods_export._docking_mode_record({"outputs": outputs})
    assert record == {"docking_modes_used": expected}


def test_the_clause_for_each_record() -> None:
    clause = methods_export._receptor_flexibility_clause
    assert clause(None, {}) == ""
    assert clause([], {}) == ""
    assert clause(["RIGID"], {}) == ""
    assert clause(["FLEX"], {}) == FLEX_ALL
    assert clause(["FLEX", "RIGID"], {}) == FLEX_SOME
    assert clause(["FLEX"], {"docking_mode": "standard"}) == FLEX_ALL


def test_a_flex_run_says_side_chains_were_flexible(station, monkeypatch) -> None:
    _write_run(station, "run_flex", {"T1": ["FLEX"]})
    text = _methods("run_flex")
    assert text.count(FLEX_ALL) == 1
    # Exactly one sentence more than the same run without the clause, after the
    # sentence that says what was docked against what.
    assert text.replace(" " + FLEX_ALL, "", 1) == _baseline(monkeypatch, "run_flex")
    assert text.index("docked against T1.") < text.index(FLEX_ALL)


def test_a_mixed_run_says_so(station, monkeypatch) -> None:
    _write_run(station, "run_mixed", {"T1": ["FLEX"], "T2": ["RIGID"]})
    text = _methods("run_mixed")
    assert text.count(FLEX_SOME) == 1
    assert FLEX_ALL not in text
    assert text.replace(" " + FLEX_SOME, "", 1) == _baseline(monkeypatch, "run_mixed")


def test_a_rigid_run_is_the_baseline_paragraph(station, monkeypatch) -> None:
    _write_run(station, "run_rigid", {"T1": ["RIGID"]})
    text = _methods("run_rigid")
    assert text == _baseline(monkeypatch, "run_rigid")
    assert "flexible" not in text.lower()


def test_an_unrecorded_run_says_nothing_even_when_the_config_lists_residues(
    station, monkeypatch
) -> None:
    """An older manifest has no record. The snapshot's residues are a request: not read."""
    run_dir = _write_run(station, "run_old", {"T1": ["FLEX"]})
    _set_record(run_dir, _ABSENT)
    snapshot = yaml.safe_load((run_dir / "config_snapshot.yaml").read_text(encoding="utf-8"))
    assert snapshot["receptors"]["T1"]["flexible_residues"] == ["A:1", "A:2"]
    text = _methods("run_old")
    assert text == _baseline(monkeypatch, "run_old")
    assert "flexible" not in text.lower()


@pytest.mark.parametrize("recorded", [["FLEX", "MAGIC"], "FLEX", {"FLEX": 1}, []])
def test_a_record_that_is_not_understood_claims_nothing(station, monkeypatch, recorded) -> None:
    run_dir = _write_run(station, "run_odd", {"T1": ["FLEX"]})
    _set_record(run_dir, recorded)
    assert _methods("run_odd") == _baseline(monkeypatch, "run_odd")


@pytest.mark.parametrize("docking_mode", ["covalent", " Covalent "])
def test_a_covalent_run_gets_no_flexible_sentence(station, monkeypatch, docking_mode) -> None:
    """``covalent_engine`` stamps every row FLEX; that is the conjugate, not the user's residues."""
    run_dir = _write_run(
        station, "run_cov", {"T1": ["FLEX"]}, docking_mode=docking_mode, row_mode="covalent"
    )
    # The writer records what the rows say, covalent or not ...
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["outputs"]["docking_modes_used"] == ["FLEX"]
    text = _methods("run_cov")
    # ... control: the covalent path really is the one under test ...
    assert "covalent docking restraints were applied" in text.lower()
    # ... and the reader says nothing more than it did before.
    assert text == _baseline(monkeypatch, "run_cov")
    assert "flexible" not in text.lower()
