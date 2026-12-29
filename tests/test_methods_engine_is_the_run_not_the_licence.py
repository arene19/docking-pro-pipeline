"""The methods paragraph's engine sentence must describe the run, not the licence.

A3/F2. ``_resolve_scoring_engine`` read ``docking_params.scoring_engine`` -- the
**request** -- and then called
``get_tier_manager().is_feature_enabled(Feature.GNINA)``, resolving the licence
**at export time**. The manifest recorded no engine outcome at all, so one
manifest rendered two different methods paragraphs:

    Molecular docking used GNINA with CNN scoring mode 'rescore' (...)
    Molecular docking was performed with AutoDock Vina using the Arene Docking pipeline.

One of them is false for any given run, and the dangerous direction needs no
lapsed key: ``DOCKING_PRO_FORCE_DOWNGRADE`` is checked before any key is read
and returns Academic outright -- ``license_manager`` describes it as what
"support pins an install to Academic" with -- so a screen that really ran on
GNINA, re-exported after support sets that variable, printed AutoDock Vina into
the paragraph this product builds to be pasted into a paper. Meanwhile
``report_export``, in the same package, already preferred the row's own
``scoring_engine`` with **no** tier gate, so the table beside that paragraph
said ``gnina``.

**The two-licence reproduction is real here, and this is its scope.** These
tests do not substitute ``get_tier_manager``; they set
``DOCKING_PRO_TIER=enterprise``, which ``tests/conftest.py`` turns into a real
Ed25519-signed key through the session's development issuer, checked by the
production verifier -- and then set ``DOCKING_PRO_FORCE_DOWNGRADE`` beside it.
So both renderings go through the real ``TierManager``. What they are not is a
run on a customer's own vendor-signed key: no such key exists on this machine
and minting one is owner-only.
"""

from __future__ import annotations

import json

import pandas as pd
import pytest
import yaml

from docking_pro.export.methods_export import _engine_clause, build_methods_paragraph
from docking_pro.licensing.tier_manager import Feature, get_tier_manager

RESCORING_CLAIM = "AI-augmented rescoring"
VINA_SENTENCE = "Molecular docking was performed with AutoDock Vina using the Arene Docking pipeline."


@pytest.fixture(autouse=True)
def _no_ambient_customer_licence_key(monkeypatch):
    """Make the licensed half of this file pass off the test issuer, not the machine.

    ``license_manager`` reads ``DOCKING_PRO_LICENSE_KEY`` straight from the
    environment and a real key wins over the development issuer, by design --
    its own words are that a real key "always wins, so a test that installs one
    is never second-guessed by the issuer". This machine has a non-empty one in
    the main
    checkout's ``.env``, gitignored and so invisible from a worktree. Nothing
    auto-loads it into Python, so it reaches a run only from a shell that
    exported it or sourced that file -- which makes this a fragility rather
    than a live defect, and worth one line rather than a redesign.

    What it would cost: the tests below set ``DOCKING_PRO_TIER`` and assert the
    gate state they mean to exercise, so an ambient key cannot make the
    comparison lie. It would make the LICENSED half pass for the wrong reason
    -- off the environment instead of the issuer this file names -- while the
    downgraded half still holds, ``DOCKING_PRO_FORCE_DOWNGRADE`` being checked
    before any key is read. A test name is a claim about which state it
    exercises, and that claim is what an ambient key falsifies.

    It fails loudly rather than quietly: both gate states are asserted in-test,
    so a resolution that changed would take the assertion down with it. That is
    the whole distinction between this and a false green, and the reason this
    file is hardened while nothing else is touched.

    ``DOCKING_PRO_TIER`` needs no such line here: every test that depends on a
    tier sets it with ``monkeypatch.setenv``, which overwrites whatever the
    environment held, the parametrised academic case included.
    """
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)


def _station(monkeypatch, tmp_path, name: str):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", name)
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station(name)
    return tmp_path / "workspaces" / name


def _write_run(station_root, run_id: str, *, requested: str, engines_used, cnn="rescore"):
    run_dir = station_root / "runs" / run_id
    run_dir.mkdir(parents=True)
    manifest = {
        "run_id": run_id,
        "inputs": {
            "active_ligands": ["lig1"],
            "active_receptors": ["T1"],
            "docking_params": {"scoring_engine": requested, "cnn_scoring": cnn},
        },
        "outputs": {},
        "environment": {},
    }
    if engines_used is not None:
        manifest["outputs"]["scoring_engines_used"] = list(engines_used)
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (run_dir / "config_snapshot.yaml").write_text(
        yaml.safe_dump(
            {"receptors": {"T1": {"active": True}}, "workflow": {}, "ligands": {"lig1": {}}}
        ),
        encoding="utf-8",
    )


def _methods(text: str) -> str:
    return text.split("Size-normalised ranking metrics")[0]


def _first_sentence(run_id: str) -> str:
    text = _methods(build_methods_paragraph(None, run_id=run_id))
    prefix = f"Run {run_id}: "
    if text.startswith(prefix):
        text = text[len(prefix):]
    return text.split(". ")[0] + "."


# ---------------------------------------------------------------------------
# The two-licence reproduction the review record could not perform
# ---------------------------------------------------------------------------


def test_the_licence_at_export_time_no_longer_changes_the_sentence(
    monkeypatch, tmp_path
) -> None:
    """One manifest, two real tier states, one paragraph.

    Before the fix these two renderings differed: the first named GNINA and the
    second named AutoDock Vina, for the same run. The controls below establish
    that both tier states are genuinely different (GNINA licensed, then not)
    and that the comparison can still see a difference when there is one.
    """
    root = _station(monkeypatch, tmp_path, "EngineTier")
    _write_run(root, "run_gnina", requested="gnina", engines_used=["gnina"])

    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.delenv("DOCKING_PRO_FORCE_DOWNGRADE", raising=False)
    # Control: this tier state really does license GNINA...
    assert get_tier_manager().is_feature_enabled(Feature.GNINA) is True
    licensed = _methods(build_methods_paragraph(None, run_id="run_gnina"))

    monkeypatch.setenv("DOCKING_PRO_FORCE_DOWNGRADE", "1")
    # ...and this one really does not. Same install, same key, support's switch.
    assert get_tier_manager().is_feature_enabled(Feature.GNINA) is False
    downgraded = _methods(build_methods_paragraph(None, run_id="run_gnina"))

    assert licensed == downgraded, (
        "the engine sentence still moves with the licence present at export time"
    )
    assert "GNINA" in licensed
    assert VINA_SENTENCE not in licensed


def test_the_comparison_above_can_see_a_difference(monkeypatch, tmp_path) -> None:
    """Control for the identity assertion: two runs that differ DO differ.

    Without this, "the two renderings are equal" would be satisfied just as well
    by a paragraph that had stopped describing the engine at all.
    """
    root = _station(monkeypatch, tmp_path, "EngineControl")
    _write_run(root, "run_gnina", requested="gnina", engines_used=["gnina"])
    _write_run(root, "run_vina", requested="gnina", engines_used=["vina"])
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")

    assert _first_sentence("run_gnina") != _first_sentence("run_vina")
    assert "GNINA" in _first_sentence("run_gnina")
    assert _first_sentence("run_vina") == VINA_SENTENCE


def test_a_downgraded_run_that_really_ran_vina_says_vina(monkeypatch, tmp_path) -> None:
    """The other direction: asked for GNINA, Vina produced the rows.

    The record decides, so a licensed tier does not upgrade the sentence back.
    """
    root = _station(monkeypatch, tmp_path, "EngineVinaRows")
    _write_run(root, "run_mixed_up", requested="gnina", engines_used=["vina"])
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    text = _methods(build_methods_paragraph(None, run_id="run_mixed_up"))
    assert VINA_SENTENCE in text
    assert "GNINA" not in text
    assert RESCORING_CLAIM not in text


# ---------------------------------------------------------------------------
# A run that recorded no outcome says so, rather than guessing one
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tier", ["academic", "enterprise"])
def test_an_unrecorded_engine_is_reported_as_unrecorded(monkeypatch, tmp_path, tier) -> None:
    """Every manifest written before this key exists lands here.

    It names the configured engine as a configuration and says the outcome was
    not recorded -- and it says the same thing on both tiers, which is the whole
    point: the sentence stopped being a function of the licence.
    """
    root = _station(monkeypatch, tmp_path, f"EngineOld{tier}")
    _write_run(root, "run_old", requested="gnina", engines_used=None)
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    text = _methods(build_methods_paragraph(None, run_id="run_old"))
    assert "GNINA was the configured scoring engine" in text
    assert "did not record which engine produced the reported scores" in text
    # No record that GNINA ran, so the CNN mode cannot evidence a rescoring.
    assert RESCORING_CLAIM not in text


def test_an_unrecorded_engine_claims_nothing_for_vina_either(monkeypatch, tmp_path) -> None:
    root = _station(monkeypatch, tmp_path, "EngineOldVina")
    _write_run(root, "run_old_vina", requested="vina", engines_used=None)
    text = _methods(build_methods_paragraph(None, run_id="run_old_vina"))
    assert "AutoDock Vina was the configured scoring engine" in text
    assert VINA_SENTENCE not in text


def test_more_than_one_engine_names_them_and_points_at_the_column() -> None:
    """A consensus run docked every ligand with each engine in its own search."""
    clause = _engine_clause({"scoring_engine": "vina"}, ["vinardo", "vina"])
    assert "more than one scoring function (vina, vinardo)" in clause
    assert "Scoring_Engine column" in clause


def test_an_engine_this_report_cannot_characterise_is_named_verbatim() -> None:
    clause = _engine_clause({"scoring_engine": "vina"}, ["vina_covalent"])
    assert clause == "Molecular docking was performed with scoring engine 'vina_covalent'."


# ---------------------------------------------------------------------------
# The record itself: written from the rows, by the one writer that has both
# ---------------------------------------------------------------------------


def test_the_manifest_records_the_engines_the_rows_carry(tmp_path) -> None:
    from docking_pro.workflow.run_manager import build_run_manifest

    run_dir = tmp_path / "runs" / "run_rows"
    run_dir.mkdir(parents=True)
    frames = {
        "T1": pd.DataFrame(
            [
                {"ligand_name": "a", "best_affinity": -7.1, "scoring_engine": "GNINA"},
                {"ligand_name": "b", "best_affinity": -6.2, "scoring_engine": "gnina"},
            ]
        ),
        "T2": pd.DataFrame(
            [{"ligand_name": "a", "best_affinity": -7.4, "scoring_engine": "vinardo"}]
        ),
    }
    manifest = build_run_manifest(
        run_dir, {"docking_params": {"scoring_engine": "gnina"}}, frames
    )
    # Case-folded and de-duplicated; the request is recorded separately and is
    # not what this key holds.
    assert manifest["outputs"]["scoring_engines_used"] == ["gnina", "vinardo"]


def test_a_run_with_no_rows_records_no_engine_rather_than_a_default(tmp_path) -> None:
    """Absent, not ``["vina"]``: a run that docked nothing has no outcome.

    The reader treats an absent key as unrecorded. Writing the request here
    would reintroduce the whole defect inside the record.
    """
    from docking_pro.workflow.run_manager import build_run_manifest

    run_dir = tmp_path / "runs" / "run_empty"
    run_dir.mkdir(parents=True)
    manifest = build_run_manifest(
        run_dir, {"docking_params": {"scoring_engine": "gnina"}}, {}
    )
    assert "scoring_engines_used" not in manifest["outputs"]


def test_the_column_this_record_reads_is_the_canonical_one() -> None:
    """A rename in the engines' schema must fail here, not empty the record."""
    from docking_pro.pipeline.docking_engine import SCREENING_COLUMNS
    from docking_pro.workflow.run_manager import SCORING_ENGINE_COLUMN

    assert SCORING_ENGINE_COLUMN in SCREENING_COLUMNS
