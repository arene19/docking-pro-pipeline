"""A configured target is not a downloaded one.

``build_first_run_status`` reported ``has_targets`` — ``bool(active receptors)``
read out of ``config_master.yaml`` — and nothing about the files on disk, so the
guided wizard announced "Demo project loaded — structure and sample compounds
are ready." on a station holding no PDB at all. A fresh demo station is
configuration only: ``load_demo_project`` writes the config and copies a sample
*report* pack into ``results/``, and no clean install ships a 6WV3 file. The
structure arrives in step 2, where pocket detection runs with
``download_if_missing``.

``structure_targets`` is what the screen needs to say which of those two states
it is in. These tests pin it against the file, not the entry.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from docking_pro.shared.onboarding import build_first_run_status

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "first_run"


@pytest.fixture()
def station(tmp_path, monkeypatch):
    """A real station under a temp project root, with no structure staged yet."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.workspace.manager import create_station

    get_project_root.cache_clear()
    clear_paths_cache()
    station_id = create_station("Structure Presence Station")
    clear_paths_cache()
    yield station_id
    get_project_root.cache_clear()
    clear_paths_cache()


def _stage(station_id: str, fixture: str, as_name: str = "6WV3.pdb") -> Path:
    from docking_pro.paths import station_root

    raw = station_root(station_id) / "proteins" / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    target = raw / as_name
    shutil.copy2(FIXTURES / fixture, target)
    return target


def _master(**receptor_overrides) -> dict:
    """The shipped demo's receptor, as ``config/default.yaml`` writes it."""
    receptor = {
        "active": True,
        "pdb_id": "6WV3",
        "chain": "A",
        "native_ligand_resname": "SWF",
        "padding": 6.0,
    }
    receptor.update(receptor_overrides)
    return {
        "receptors": {"VKORC1_Human": receptor},
        "ligands": {"warfarin_S": {"active": True, "smiles": "CCO"}},
    }


def test_a_fresh_demo_station_has_a_target_and_no_structure(station) -> None:
    """The state the first screen described as "structure ... ready"."""
    status = build_first_run_status(station, master=_master(), has_results=False)

    assert status["has_targets"] is True
    assert status["structure_targets"] == []


def test_a_staged_structure_is_reported(station) -> None:
    """Control: the flag must be able to say yes, off the same config."""
    _stage(station, "6WV3_swf_excerpt.pdb")
    status = build_first_run_status(station, master=_master(), has_results=False)

    assert status["structure_targets"] == ["VKORC1_Human"]


def test_the_file_decides_and_not_the_binding_site(station) -> None:
    """A structure with no SWF in it is still a structure that is here.

    ``has_binding_site`` is false for this file, and reusing it as a stand-in
    for "the structure is downloaded" would be a different quantity: it is also
    false for a target whose file simply lacks the configured co-crystal ligand.
    """
    _stage(station, "6WV3_no_ligand.pdb")
    status = build_first_run_status(station, master=_master(), has_results=False)

    assert status["structure_targets"] == ["VKORC1_Human"]
    assert status["has_binding_site"] is False


def test_a_file_under_another_name_is_not_this_target(station) -> None:
    """Control: a PDB in the station that is not the configured id does not count."""
    _stage(station, "6WV3_swf_excerpt.pdb", as_name="1HSG.pdb")
    status = build_first_run_status(station, master=_master(), has_results=False)

    assert status["structure_targets"] == []


def test_inactive_targets_are_not_reported(station) -> None:
    """It answers about the same receptors ``has_targets`` counts."""
    _stage(station, "6WV3_swf_excerpt.pdb")
    status = build_first_run_status(
        station, master=_master(active=False), has_results=False
    )

    assert status["has_targets"] is False
    assert status["structure_targets"] == []
