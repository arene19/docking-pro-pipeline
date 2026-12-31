"""The warhead chosen on the Ligands screen must reach the run (tier test 2.09, 8.09).

``POST /jobs`` and ``/jobs/validate`` take ``ligands`` as ``{name: SMILES}``; the run config
built from them used to hold ``{active, smiles}`` only, so the covalent dry run said
"warhead is (none)" for a ligand whose saved record said ``acrylamide``.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from docking_pro.api.ligand_records import build_ligand_entries, stored_ligand_fields

ACRYLAMIDE = "C=CC(=O)Nc1ccccc1"
OTHER = "CCOC(=O)c1ccccc1"

MASTER = {
    "ligands": {
        "inhibitor": {"active": True, "smiles": ACRYLAMIDE, "warhead": "acrylamide", "notes": "do not copy"},
        "custom_one": {
            "smiles": "CC(=O)C=C",
            "warhead": "custom",
            "tether_smarts": "SCC",
            "tether_smarts_indices": [3, 2],
        },
        "plain": {"active": True, "smiles": OTHER},
        "no_structure": {"warhead": "chloroacetamide"},
    }
}


def test_the_saved_warhead_is_carried_for_the_same_structure() -> None:
    fields = stored_ligand_fields("s1", {"inhibitor": ACRYLAMIDE}, master=MASTER)
    assert fields == {"inhibitor": {"warhead": "acrylamide"}}  # only the covalent fields, not "notes"


def test_a_custom_warhead_brings_its_tether_with_it() -> None:
    fields = stored_ligand_fields("s1", {"custom_one": "CC(=O)C=C"}, master=MASTER)
    assert fields["custom_one"] == {
        "warhead": "custom",
        "tether_smarts": "SCC",
        "tether_smarts_indices": [3, 2],
    }


def test_a_different_molecule_under_the_same_name_does_not_inherit_the_warhead() -> None:
    assert stored_ligand_fields("s1", {"inhibitor": OTHER}, master=MASTER) == {}
    entries = build_ligand_entries("s1", {"inhibitor": OTHER}, master=MASTER)
    assert entries == {"inhibitor": {"active": True, "smiles": OTHER}}


def test_whitespace_around_the_smiles_is_not_a_different_molecule() -> None:
    fields = stored_ligand_fields("s1", {"inhibitor": f"  {ACRYLAMIDE}\n"}, master=MASTER)
    assert fields == {"inhibitor": {"warhead": "acrylamide"}}


def test_a_saved_record_without_a_structure_still_passes_its_warhead_on() -> None:
    fields = stored_ligand_fields("s1", {"no_structure": "CC(=O)CCl"}, master=MASTER)
    assert fields == {"no_structure": {"warhead": "chloroacetamide"}}


def test_ligands_without_a_saved_warhead_or_record_are_left_alone() -> None:
    entries = build_ligand_entries("s1", {"plain": OTHER, "never_saved": "CCO"}, master=MASTER)
    assert entries == {
        "plain": {"active": True, "smiles": OTHER},
        "never_saved": {"active": True, "smiles": "CCO"},
    }


def test_the_request_can_never_be_overridden_by_the_saved_record() -> None:
    master = {"ligands": {"x": {"smiles": "CCO", "active": False, "warhead": "acrylamide"}}}
    entries = build_ligand_entries("s1", {"x": "CCO"}, master=master)
    assert entries["x"] == {"warhead": "acrylamide", "active": True, "smiles": "CCO"}


@pytest.mark.parametrize("master", [{}, {"ligands": None}, {"ligands": []}, {"ligands": {"x": "not a record"}}])
def test_a_config_without_usable_ligand_records_changes_nothing(master) -> None:
    assert stored_ligand_fields("s1", {"x": "CCO"}, master=master) == {}


def test_no_station_means_nothing_is_read(monkeypatch) -> None:
    def boom(*_a, **_k):
        raise AssertionError("must not read a config without a station id")

    monkeypatch.setattr("docking_pro.pipeline.config_utils.load_master_config", boom)
    assert stored_ligand_fields(None, {"x": "CCO"}) == {}
    assert stored_ligand_fields("s1", {}) == {}


def test_an_unreadable_station_config_degrades_to_the_old_behaviour(monkeypatch, caplog) -> None:
    from docking_pro.pipeline.config_utils import MasterConfigLoadError

    def broken(_station_id):
        raise MasterConfigLoadError("config_master.yaml is not valid YAML")

    monkeypatch.setattr("docking_pro.pipeline.config_utils.load_master_config", broken)
    entries = build_ligand_entries("s1", {"inhibitor": ACRYLAMIDE})
    assert entries == {"inhibitor": {"active": True, "smiles": ACRYLAMIDE}}  # the dry run will say why


def test_the_station_record_is_read_through_load_master_config(monkeypatch) -> None:
    seen: list[str] = []

    def fake(station_id):
        seen.append(station_id)
        return MASTER

    monkeypatch.setattr("docking_pro.pipeline.config_utils.load_master_config", fake)
    entries = build_ligand_entries("station-7", {"inhibitor": ACRYLAMIDE})
    assert seen == ["station-7"]
    assert entries["inhibitor"]["warhead"] == "acrylamide"


# --- the dry run, end to end through the real validator (host-runnable) -------------------------


def _covalent_config(ligand_entries: dict) -> dict:
    return {
        "project_name": "Covalent Test",
        "docking_params": {"docking_mode": "covalent", "scoring_engine": "vina"},
        "ligands": ligand_entries,
        "receptors": {
            "EGFR": {
                "active": True,
                "pdb_id": "6WV3",
                "chain": "A",
                "native_ligand_resname": "SWF",
                "padding": 6.0,
                "covalent_residue": "A:1",
                "covalent_residue_type": "ALA",
            }
        },
    }


@pytest.fixture
def covalent_root(tmp_path, monkeypatch):
    from docking_pro.paths import clear_paths_cache

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    clear_paths_cache()
    fixture = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    raw = tmp_path / "proteins" / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    (raw / "6WV3.pdb").write_text(fixture.read_text(encoding="utf-8"), encoding="utf-8")
    yield tmp_path
    clear_paths_cache()


def test_the_covalent_dry_run_no_longer_says_none_for_a_saved_warhead(covalent_root) -> None:
    from docking_pro.pipeline.dry_run import validate_pipeline_config

    before = {"inhibitor": {"active": True, "smiles": ACRYLAMIDE}}  # what the request used to become
    after = build_ligand_entries("s1", {"inhibitor": ACRYLAMIDE}, master=MASTER)
    red = validate_pipeline_config(_covalent_config(before), download_missing_pdb=False)
    green = validate_pipeline_config(_covalent_config(after), download_missing_pdb=False)
    assert any("warhead is (none)" in err for err in red.errors)  # the defect, reproduced
    assert not any("warhead" in err for err in green.errors), green.errors


def test_a_ligand_with_no_saved_warhead_is_still_refused_by_the_covalent_dry_run(covalent_root) -> None:
    from docking_pro.pipeline.dry_run import validate_pipeline_config

    entries = build_ligand_entries("s1", {"plain": OTHER}, master=MASTER)
    result = validate_pipeline_config(_covalent_config(entries), download_missing_pdb=False)
    assert any("Ligand plain: warhead is (none)" in err for err in result.errors)  # nothing is invented


def test_a_custom_warhead_passes_the_dry_run_with_its_tether(covalent_root) -> None:
    from docking_pro.pipeline.dry_run import validate_pipeline_config

    entries = build_ligand_entries("s1", {"custom_one": "CC(=O)C=C"}, master=MASTER)
    result = validate_pipeline_config(_covalent_config(entries), download_missing_pdb=False)
    assert not any("custom warhead" in err or "warhead is" in err for err in result.errors), result.errors


# --- the server wiring (needs the API stack, so container-only like test_start_path_validation) ---


@pytest.mark.skipif(
    importlib.util.find_spec("fcntl") is None,
    reason="api.server imports api/job_store.py, which needs POSIX fcntl",
)
def test_the_job_request_gets_the_stations_saved_warhead(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")
    from docking_pro.api import server
    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.pipeline.config_utils import load_master_config, save_master_config
    from docking_pro.workspace.manager import create_station

    get_project_root.cache_clear()
    clear_paths_cache()
    try:
        station_id = create_station("Covalent")
        master = dict(load_master_config(station_id))
        master["ligands"] = {"inhibitor": {"active": True, "smiles": ACRYLAMIDE, "warhead": "acrylamide"}}
        save_master_config(master, station_id=station_id)

        payload = server.DockJobRequestModel.model_validate(
            {
                "station_id": station_id,
                "ligands": {"inhibitor": ACRYLAMIDE},
                "receptor_name": "T1",
                "receptor_info": {"chain": "A", "active": True},
            }
        )
        config = server._build_runtime_config(payload)
        assert config["ligands"]["inhibitor"]["warhead"] == "acrylamide"
        other = payload.model_copy(update={"ligands": {"inhibitor": OTHER}})
        assert "warhead" not in server._build_runtime_config(other)["ligands"]["inhibitor"]
    finally:
        get_project_root.cache_clear()
        clear_paths_cache()
