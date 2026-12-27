"""The tautomer and collapse clauses of the methods paragraph.

Two linked defects: ``_ligand_prep_clause`` watched config keys the pipeline
never writes (``enumerate_tautomers``, ``collapse_to_parent`` /
``collapse_enumerants``), so the paragraph customers paste into papers left
out steps that happened; and ``LigandPrepPolicy`` recorded the tautomer
*request* rather than the outcome, so the manifest could not have told it
otherwise.
"""

from __future__ import annotations

import json

import pytest
import yaml

from docking_pro.export.methods_export import build_methods_paragraph
from docking_pro.pipeline.prep_policy import TAUTOMER_ENUM_TIER_MESSAGE, LigandPrepPolicy

CLAIM = "tautomers were enumerated within configured limits"
COLLAPSE_CLAIM = "enumerants were collapsed to parent compound ids for ranking"


def _methods(text: str) -> str:
    """The methods paragraph alone, lowercased.

    The clause capitalises whichever bit lands first, and the boilerplate that
    follows the paragraph (derived columns, limitations) talks about tautomers
    in its own right -- neither is a claim about this run.
    """
    return text.split("Size-normalised ranking metrics")[0].lower()


def _station(monkeypatch, tmp_path, name: str):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", name)
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station(name)
    return tmp_path / "workspaces" / name


def _write_run(station_root, run_id: str, *, ligand_prep=None, workflow=None):
    run_dir = station_root / "runs" / run_id
    run_dir.mkdir(parents=True)
    manifest = {
        "run_id": run_id,
        "inputs": {
            "active_ligands": ["lig1"],
            "active_receptors": ["T1"],
            "docking_params": {"scoring_engine": "vina", "exhaustiveness": 8},
        },
    }
    if ligand_prep is not None:
        manifest["ligand_prep"] = ligand_prep
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (run_dir / "config_snapshot.yaml").write_text(
        yaml.safe_dump(
            {
                "receptors": {"T1": {"active": True}},
                "workflow": workflow or {},
            }
        ),
        encoding="utf-8",
    )


# --------------------------------------------------------------------------
# The tautomer clause
# --------------------------------------------------------------------------


def test_clause_claims_enumeration_when_the_run_recorded_it(monkeypatch, tmp_path) -> None:
    """A licensed run that enumerated says so — on main the clause was silent."""
    root = _station(monkeypatch, tmp_path, "TautRan")
    _write_run(
        root,
        "run_taut_ran",
        ligand_prep={"policy": {"tautomers": True, "tautomers_requested": True, "tautomer_note": None}},
        workflow={"tautomer_enum": True},
    )
    assert CLAIM in _methods(build_methods_paragraph(None, run_id="run_taut_ran"))


def test_clause_reports_requested_but_unlicensed(monkeypatch, tmp_path) -> None:
    root = _station(monkeypatch, tmp_path, "TautDropped")
    _write_run(
        root,
        "run_taut_dropped",
        ligand_prep={
            "policy": {
                "tautomers": False,
                "tautomers_requested": True,
                "tautomer_note": TAUTOMER_ENUM_TIER_MESSAGE,
            }
        },
        workflow={"tautomer_enum": True},
    )
    text = _methods(build_methods_paragraph(None, run_id="run_taut_dropped"))
    assert CLAIM not in text
    assert (
        "tautomer enumeration was requested but not performed because it is not "
        "licensed on this tier"
    ) in text
    # The paper-ready paragraph must not quote the tier/env-var message itself.
    assert "docking_pro_tier" not in text.lower()


def test_clause_says_unrecorded_when_the_manifest_predates_the_record(monkeypatch, tmp_path) -> None:
    root = _station(monkeypatch, tmp_path, "TautUnrecorded")
    _write_run(root, "run_taut_old", ligand_prep=None, workflow={"tautomer_enum": True})
    text = _methods(build_methods_paragraph(None, run_id="run_taut_old"))
    assert CLAIM not in text
    assert "whether it ran was not recorded for this run" in text


# What ``LigandPrepPolicy.as_dict()`` wrote before PR #112: ``tautomers`` was
# the config request, and there was no ``tautomers_requested`` key at all.
PRE_112_REQUESTED = {"tautomers": True, "tautomer_engine": "rdkit-MolStandardize", "max_tautomers": 3}


def test_pre_112_manifest_request_is_not_read_as_the_outcome(monkeypatch, tmp_path) -> None:
    """An old Academic run with ``tautomer_enum: true`` did not enumerate, yet its
    manifest says ``tautomers: true``; the paragraph must not claim it ran."""
    root = _station(monkeypatch, tmp_path, "TautPre112")
    _write_run(
        root,
        "run_taut_pre112",
        ligand_prep={"policy": dict(PRE_112_REQUESTED)},
        workflow={"tautomer_enum": True},
    )
    text = _methods(build_methods_paragraph(None, run_id="run_taut_pre112"))
    assert CLAIM not in text
    assert "tautomer enumeration was configured; whether it ran was not recorded for this run" in text


def test_pre_112_manifest_without_a_request_stays_silent(monkeypatch, tmp_path) -> None:
    root = _station(monkeypatch, tmp_path, "TautPre112Off")
    _write_run(
        root,
        "run_taut_pre112_off",
        ligand_prep={"policy": {"tautomers": False, "tautomer_engine": None, "max_tautomers": 3}},
        workflow={"tautomer_enum": False},
    )
    assert "tautomer" not in _methods(build_methods_paragraph(None, run_id="run_taut_pre112_off"))


def test_clause_is_silent_when_nothing_was_asked_for(monkeypatch, tmp_path) -> None:
    root = _station(monkeypatch, tmp_path, "TautOff")
    _write_run(
        root,
        "run_taut_off",
        ligand_prep={"policy": {"tautomers": False, "tautomers_requested": False, "tautomer_note": None}},
        workflow={"tautomer_enum": False},
    )
    assert "tautomer" not in _methods(build_methods_paragraph(None, run_id="run_taut_off"))


def test_request_alone_never_claims_enumeration(monkeypatch) -> None:
    """Config-only context: the request can never evidence the run."""
    monkeypatch.setattr("docking_pro.export.methods_export.latest_run_id", lambda: None)
    text = build_methods_paragraph(
        {
            "ligands": {"a": {"smiles": "CCO"}},
            "receptors": {"T1": {"active": True}},
            "docking_params": {"scoring_engine": "vina"},
            "workflow": {"tautomer_enum": True},
        }
    )
    assert CLAIM not in _methods(text)


# --------------------------------------------------------------------------
# The collapse clause
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "collapse,expected",
    [(True, True), (False, False), (None, False)],
)
def test_collapse_claim_follows_the_caller_not_the_config(monkeypatch, collapse, expected) -> None:
    monkeypatch.setattr("docking_pro.export.methods_export.latest_run_id", lambda: None)
    text = build_methods_paragraph(
        {
            "ligands": {"a": {"smiles": "CCO"}},
            "receptors": {"T1": {"active": True}},
            "docking_params": {"scoring_engine": "vina"},
            "workflow": {},
        },
        collapse_by_parent=collapse,
    )
    assert (COLLAPSE_CLAIM in _methods(text)) is expected


def test_collapse_default_makes_no_claim(monkeypatch) -> None:
    monkeypatch.setattr("docking_pro.export.methods_export.latest_run_id", lambda: None)
    text = build_methods_paragraph(
        {
            "ligands": {"a": {"smiles": "CCO"}},
            "receptors": {"T1": {"active": True}},
            "docking_params": {"scoring_engine": "vina"},
        }
    )
    assert COLLAPSE_CLAIM not in _methods(text)


# --------------------------------------------------------------------------
# The manifest record
# --------------------------------------------------------------------------


def test_policy_records_the_outcome_when_licensed(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.delenv("DOCKING_PRO_FORCE_DOWNGRADE", raising=False)
    policy = LigandPrepPolicy.from_config({"tautomer_enum": True}, {})
    assert policy.tautomers is True
    assert policy.tautomers_requested is True
    assert policy.tautomer_note is None
    assert policy.as_dict()["tautomers"] is True


def test_policy_records_the_outcome_when_unlicensed(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_FORCE_DOWNGRADE", "1")
    policy = LigandPrepPolicy.from_config({"tautomer_enum": True}, {})
    assert policy.tautomers is False
    assert policy.tautomers_requested is True
    assert policy.tautomer_note == TAUTOMER_ENUM_TIER_MESSAGE
    serialised = policy.as_dict()
    assert serialised["tautomers"] is False
    assert serialised["tautomers_requested"] is True
    assert serialised["tautomer_engine"] is None


def test_policy_message_is_the_validator_message(monkeypatch) -> None:
    """The dry-run error and the manifest note are one string, not two."""
    from docking_pro.pipeline import dry_run

    assert dry_run.TAUTOMER_ENUM_TIER_MESSAGE is TAUTOMER_ENUM_TIER_MESSAGE
