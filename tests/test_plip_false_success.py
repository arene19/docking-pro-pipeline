"""A failed PLIP profile must not be reported as a success.

``run_plip_analysis`` does not raise when profiling errors: it returns a failure
dict (``{"PLIP_Status": "failed", "PLIP_Error": ...}``), and it returns ``None``
when PLIP is missing or its worker timed out. Two readers treated "returned
something" as success:

* the Streamlit panel's retry button printed "PLIP retry completed." whenever no
  exception was raised, over a pose whose profiling had just errored again;
* ``validate_receptor`` appended ``optional_plip`` with ``passed=True`` and
  "H-bonds: none | Hydrophobic: none" for the failure dict, i.e. "no contacts"
  for a profile that never ran.

The strict reading (``PLIP_Status == "ok"``) is what ``pipeline/plip_backfill.py``
already used.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from docking_pro.shared.plip_outcome import plip_outcome

rdkit_missing = importlib.util.find_spec("rdkit") is None

FIXTURE_PDB = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"

FAILURE_DICT = {
    "Receptor": "FixtureTarget",
    "Ligand": "lig",
    "PLIP_Status": "failed",
    "PLIP_Error": "No poses available for PLIP",
    "Key_Interactions": "None",
    "Num_Total_Contacts": 0,
    "Interaction_Score": 0.0,
}
OK_WITH_CONTACTS = {
    "Receptor": "FixtureTarget",
    "Ligand": "lig",
    "PLIP_Status": "ok",
    "PLIP_Error": "",
    "H_Bond_Residues": "SER195",
    "Hydrophobic_Residues": "LEU99",
}
OK_NO_CONTACTS = {
    "Receptor": "FixtureTarget",
    "Ligand": "lig",
    "PLIP_Status": "ok",
    "PLIP_Error": "",
    "H_Bond_Residues": "",
    "Hydrophobic_Residues": "",
}


# --------------------------------------------------------------------------
# The decision itself (pure)
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("result", "profiled"),
    [
        (OK_WITH_CONTACTS, True),
        (OK_NO_CONTACTS, True),
        (FAILURE_DICT, False),
        (None, False),
        ({}, False),
        ({"Ligand": "lig"}, False),  # a dict that never says it succeeded
        ([FAILURE_DICT], False),  # json.loads of a child's last line can be a non-dict
        ("ok", False),
        (1, False),
    ],
)
def test_plip_outcome_counts_only_an_ok_status(result, profiled) -> None:
    got, reason = plip_outcome(result)
    assert got is profiled
    if profiled:
        assert reason == ""
    else:
        assert reason.strip(), "a failed outcome must say why"


def test_plip_outcome_reason_carries_the_error_text() -> None:
    assert plip_outcome(FAILURE_DICT) == (False, "No poses available for PLIP")
    # No error text recorded: still a reason, never an empty string.
    assert plip_outcome({"PLIP_Status": "failed", "PLIP_Error": ""})[1]


# --------------------------------------------------------------------------
# Streamlit panel: the retry button
# --------------------------------------------------------------------------


class _RecordingSt:
    """Stands in for the ``streamlit`` module: records every call by name."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple, dict]] = []

    def __getattr__(self, name: str):
        def record(*args, **kwargs):
            self.calls.append((name, args, kwargs))

        return record

    def names(self) -> list[str]:
        return [name for name, _args, _kwargs in self.calls]

    def message(self, kind: str) -> str:
        return next(str(args[0]) for name, args, _ in self.calls if name == kind)


def _retry(monkeypatch, tmp_path, returned):
    """Click "Retry PLIP" for ligand ``lig`` on FixtureTarget with ``run_plip_analysis`` stubbed."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()

    from docking_pro.ui.components import plip_panel

    pose = rel("results", "docked_poses", "FixtureTarget", "lig_FixtureTarget_docked.pdbqt")
    pose.parent.mkdir(parents=True, exist_ok=True)
    pose.write_text("REMARK pose\n", encoding="utf-8")

    fake_st = _RecordingSt()
    monkeypatch.setattr(plip_panel, "st", fake_st)
    monkeypatch.setattr(plip_panel, "resolve_protonated_receptor", lambda name: tmp_path / "rec.pdb")

    def stub(*args, **kwargs):
        if isinstance(returned, BaseException):
            raise returned
        return returned

    monkeypatch.setattr(plip_panel, "run_plip_analysis", stub)
    plip_panel._retry_plip({"Receptor": "FixtureTarget"}, "lig", "FixtureTarget")
    return fake_st


def test_retry_over_a_failure_dict_does_not_say_completed(monkeypatch, tmp_path) -> None:
    st = _retry(monkeypatch, tmp_path, FAILURE_DICT)
    assert "success" not in st.names()
    assert "rerun" not in st.names()
    assert st.names() == ["warning"]
    assert "No poses available for PLIP" in st.message("warning")


def test_retry_when_plip_returns_nothing_does_not_say_completed(monkeypatch, tmp_path) -> None:
    st = _retry(monkeypatch, tmp_path, None)
    assert "success" not in st.names()
    assert st.names() == ["warning"]


def test_retry_that_profiled_still_says_completed_and_reruns(monkeypatch, tmp_path) -> None:
    st = _retry(monkeypatch, tmp_path, OK_WITH_CONTACTS)
    assert st.names() == ["success", "rerun"]
    assert st.message("success") == "PLIP retry completed."


def test_retry_that_raises_is_still_an_error(monkeypatch, tmp_path) -> None:
    st = _retry(monkeypatch, tmp_path, RuntimeError("boom"))
    assert st.names() == ["error"]
    assert "boom" in st.message("error")


# --------------------------------------------------------------------------
# Receptor validation checklist: optional_plip
# --------------------------------------------------------------------------


def _validate_with_plip(monkeypatch, tmp_path, returned):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()

    from docking_pro.validation import receptor_validation as rv

    calls: list[tuple] = []

    def stub(*args, **kwargs):
        calls.append(args)
        return returned

    monkeypatch.setattr(rv, "run_plip_analysis", stub)

    custom = tmp_path / "custom_ok.pdb"
    custom.write_text(FIXTURE_PDB.read_text(encoding="utf-8"), encoding="utf-8")
    pose = rel("results", "docked_poses", "FixtureTarget", "FixtureTarget_ref_out.pdbqt")
    pose.parent.mkdir(parents=True, exist_ok=True)
    pose.write_text("REMARK pose\n", encoding="utf-8")

    report = rv.validate_receptor(
        "FixtureTarget",
        {
            "pdb_id": "XXXX",
            "chain": "A",
            "native_ligand_resname": "SWF",
            "custom_pdb_path": str(custom),
        },
        ref_ligand_name="FixtureTarget_ref",
        ref_ligand_smiles="CC(=O)O",
        docked_pose_path=str(pose),
        download_if_missing=False,
        ligands={"FixtureTarget_ref": {"smiles": "CC(=O)O", "active": True}},
    )
    assert calls, "validate_receptor never reached the PLIP step; the fixture no longer exercises it"
    return report, {c.check_id: c for c in report.checks}


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_failed_plip_profile_is_not_reported_as_no_contacts(monkeypatch, tmp_path) -> None:
    report, by_id = _validate_with_plip(monkeypatch, tmp_path, FAILURE_DICT)
    check = by_id["optional_plip"]
    assert check.passed is False
    assert check.detail.startswith("PLIP profile did not run")
    assert "No poses available for PLIP" in check.detail
    assert "none" not in check.detail.lower()
    assert "H-bonds" not in check.detail


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_failed_plip_profile_does_not_change_the_overall_verdict(monkeypatch, tmp_path) -> None:
    """optional_ checks stay out of overall_pass: only the wording changed."""
    failed_report, _ = _validate_with_plip(monkeypatch, tmp_path, FAILURE_DICT)
    ok_report, _ = _validate_with_plip(monkeypatch, tmp_path, OK_WITH_CONTACTS)
    assert failed_report.overall_pass is ok_report.overall_pass
    required_failed = {c.check_id: c.passed for c in failed_report.checks if not c.check_id.startswith("optional_")}
    required_ok = {c.check_id: c.passed for c in ok_report.checks if not c.check_id.startswith("optional_")}
    assert required_failed == required_ok


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_ok_plip_profile_is_still_reported_with_its_contacts(monkeypatch, tmp_path) -> None:
    _, by_id = _validate_with_plip(monkeypatch, tmp_path, OK_WITH_CONTACTS)
    check = by_id["optional_plip"]
    assert check.passed is True
    assert check.detail == "H-bonds: SER195 | Hydrophobic: LEU99"


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_ok_plip_profile_with_no_contacts_still_reads_none(monkeypatch, tmp_path) -> None:
    """The control: a profile that ran and found nothing is still "none"."""
    _, by_id = _validate_with_plip(monkeypatch, tmp_path, OK_NO_CONTACTS)
    check = by_id["optional_plip"]
    assert check.passed is True
    assert check.detail == "H-bonds: none | Hydrophobic: none"


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_non_dict_plip_result_does_not_abort_the_checklist(monkeypatch, tmp_path) -> None:
    """A truthy non-dict (a child's last stdout line) used to raise AttributeError on ``.get``."""
    report, by_id = _validate_with_plip(monkeypatch, tmp_path, ["unexpected"])
    assert by_id["optional_plip"].passed is False
    assert "unexpected list" in by_id["optional_plip"].detail
    assert "pdb_file" in by_id  # the rest of the checklist was still produced


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_plip_not_installed_still_adds_no_plip_row(monkeypatch, tmp_path) -> None:
    """Unchanged behaviour: ``None`` (PLIP not installed) appends nothing."""
    _, by_id = _validate_with_plip(monkeypatch, tmp_path, None)
    assert "optional_plip" not in by_id
