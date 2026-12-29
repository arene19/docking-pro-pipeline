"""F10: the guided wizard could not pass step 2 on the demo the product ships.

A fresh demo station holds ``config/default.yaml``: VKORC1_Human, PDB 6WV3,
``native_ligand_resname: SWF`` and nothing else. ``resolve_docking_box`` places
the box on that co-crystal ligand — the one binding-site source that is an
observation rather than a prediction — and the dry run and a real run both
succeed on it. ``build_first_run_status`` nevertheless reported
``has_binding_site: false``, so the wizard sat on step 2 with Continue
disabled, and the only control it offers there (fpocket) returns three boxes on
6WV3 that all exceed ``MAX_SAFE_BOX_EDGE_A`` and are refused with a 400.

These tests pin the status flag against the resolver's own three sources, and
pin the shipped demo config as the case that must work.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from docking_pro.shared.onboarding import build_first_run_status

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "first_run"
REPO_ROOT = Path(__file__).resolve().parents[1]
SHIPPED_DEMO_CONFIG = REPO_ROOT / "config" / "default.yaml"


@pytest.fixture()
def station(tmp_path, monkeypatch):
    """A real station under a temp project root, with no structure staged yet."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.workspace.manager import create_station

    get_project_root.cache_clear()
    clear_paths_cache()
    station_id = create_station("Binding Site Station")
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


# --------------------------------------------------------------------------
# The defect


def test_cocrystal_ligand_in_the_structure_is_a_binding_site(station) -> None:
    """The demo's own case: a solved complex, no box typed, no pocket picked."""
    _stage(station, "6WV3_swf_excerpt.pdb")
    status = build_first_run_status(station, master=_master(), has_results=False)

    assert status["has_binding_site"] is True
    assert status["binding_site_targets"] == ["VKORC1_Human"]
    # Step 2 is "choose the binding area"; with a site and ligands the wizard
    # must not stop there.
    assert status["suggested_step"] != 2


def test_the_same_config_without_the_ligand_in_the_file_is_not_a_site(station) -> None:
    """Control: the check must be able to say no, and must read the structure.

    Same config, same resname — only the file differs. If this passed too, the
    check would be reading ``native_ligand_resname`` out of the config and
    telling the user a site exists that no run could resolve.
    """
    _stage(station, "6WV3_no_ligand.pdb")
    status = build_first_run_status(station, master=_master(), has_results=False)

    assert status["has_binding_site"] is False
    assert status["binding_site_targets"] == []
    assert status["suggested_step"] == 2


def test_no_structure_on_disk_is_not_a_site(station) -> None:
    """Nothing staged: the resname alone settles nothing."""
    status = build_first_run_status(station, master=_master(), has_results=False)

    assert status["has_binding_site"] is False
    assert status["binding_site_targets"] == []


def test_the_configured_chain_has_to_hold_the_ligand(station) -> None:
    """``resolve_docking_box`` filters by ``native_ligand_chain``; so does this."""
    _stage(station, "6WV3_swf_chain_b.pdb")

    on_b = build_first_run_status(
        station, master=_master(native_ligand_chain="B"), has_results=False
    )
    assert on_b["has_binding_site"] is True

    on_a = build_first_run_status(
        station, master=_master(native_ligand_chain="A"), has_results=False
    )
    assert on_a["has_binding_site"] is False


def test_the_status_agrees_with_the_box_resolver(station) -> None:
    """The flag and the resolver must not disagree about the same receptor.

    This is the defect in one assertion: the wizard said "no binding site" for
    a receptor on which ``resolve_docking_box`` returns a box, from an observed
    source, inside the size limit.
    """
    pdb = _stage(station, "6WV3_swf_excerpt.pdb")
    from docking_pro.pipeline.grid_box import oversized_grid_error, resolve_docking_box

    entry = _master()["receptors"]["VKORC1_Human"]
    record: dict = {}
    box = resolve_docking_box(str(pdb), dict(entry), record=record, target_name="VKORC1_Human")

    assert record["source"] == "cocrystal_ligand"
    assert record["guessed"] is False
    assert oversized_grid_error("VKORC1_Human", box["size"], entry) is None

    status = build_first_run_status(station, master=_master(), has_results=False)
    assert status["has_binding_site"] is True


# --------------------------------------------------------------------------
# The two branches that already worked, so the fix cannot have cost them


def test_a_typed_box_is_still_a_site_with_no_structure_staged(station) -> None:
    status = build_first_run_status(
        station,
        master=_master(
            native_ligand_resname="",
            force_center=[1.0, 2.0, 3.0],
            force_size=[20.0, 20.0, 20.0],
        ),
        has_results=False,
    )
    assert status["has_binding_site"] is True
    assert status["binding_site_targets"] == ["VKORC1_Human"]


def test_a_selected_pocket_is_still_a_site_with_no_structure_staged(station) -> None:
    status = build_first_run_status(
        station,
        master=_master(native_ligand_resname="", selected_pocket=1),
        has_results=False,
    )
    assert status["has_binding_site"] is True


def test_a_receptor_with_nothing_set_is_not_a_site(station) -> None:
    status = build_first_run_status(
        station, master=_master(native_ligand_resname=""), has_results=False
    )
    assert status["has_binding_site"] is False
    assert status["suggested_step"] == 2


# --------------------------------------------------------------------------
# The shipped demo, as a professor meets it


def test_the_shipped_demo_config_carries_a_cocrystal_ligand() -> None:
    """If this changes, the guided path's first case changes with it."""
    import yaml

    config = yaml.safe_load(SHIPPED_DEMO_CONFIG.read_text(encoding="utf-8"))
    receptor = config["receptors"]["VKORC1_Human"]

    assert receptor["native_ligand_resname"] == "SWF"
    assert receptor["pdb_id"] == "6WV3"
    # No typed box and no pocket: the co-crystal ligand is the only site the
    # shipped demo has, which is why the wizard has to recognise it.
    assert "force_center" not in receptor
    assert "force_size" not in receptor
    assert "selected_pocket" not in receptor


def test_a_station_seeded_from_the_shipped_demo_can_leave_step_two(
    tmp_path, monkeypatch
) -> None:
    """End to end on the real template: seed, stage 6WV3, ask for the status."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, station_root

    get_project_root.cache_clear()
    clear_paths_cache()
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    shutil.copy2(SHIPPED_DEMO_CONFIG, tmp_path / "config" / "default.yaml")

    from docking_pro.pipeline.config_utils import load_master_config
    from docking_pro.workspace.demo_loader import create_demo_station

    station_id = create_demo_station(include_sample_results=False)
    clear_paths_cache()

    raw = station_root(station_id) / "proteins" / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    shutil.copy2(FIXTURES / "6WV3_swf_excerpt.pdb", raw / "6WV3.pdb")

    master = load_master_config(station_id)
    status = build_first_run_status(station_id, master=master, has_results=False)

    assert status["has_targets"] is True
    assert status["has_ligands"] is True
    assert status["can_redock"] is True
    assert status["has_binding_site"] is True, (
        "the guided wizard stops on step 2 whenever this is false"
    )
    assert status["binding_site_targets"] == ["VKORC1_Human"]
    assert status["suggested_step"] != 2

    get_project_root.cache_clear()
    clear_paths_cache()


# --------------------------------------------------------------------------
# The error a user meets when a box really is too big


def test_the_oversized_box_message_names_a_control_the_product_has() -> None:
    """The 400 used to tell the reader to confirm ``forced_grid_confirmed``.

    That is a config key, not a control: nothing a user can see is called
    that, so the message named an escape hatch they could not find. The
    checkbox that sets it is "Use forced grid for this target" in Setup →
    Grid & pockets, and the assertions below are checked against the UI source
    rather than taken on trust, because a message that names a widget is wrong
    the moment the widget is renamed.
    """
    from docking_pro.pipeline.grid_box import MAX_SAFE_BOX_EDGE_A, oversized_grid_error

    message = oversized_grid_error("VKORC1_Human", [40.7, 20.0, 20.0], {})
    assert message is not None
    assert "40.7" in message
    assert f"{MAX_SAFE_BOX_EDGE_A:.0f}" in message

    checkbox_label = "Use forced grid for this target"
    assert checkbox_label in message
    setup_page = (REPO_ROOT / "web" / "src" / "pages" / "SetupPage.tsx").read_text(
        encoding="utf-8"
    )
    assert checkbox_label in setup_page, "the message names a control the React UI does not have"
    streamlit_app = (
        REPO_ROOT / "src" / "docking_pro" / "ui" / "app.py"
    ).read_text(encoding="utf-8")
    assert checkbox_label in streamlit_app, "the message names a control the Streamlit UI does not have"

    # The API field stays discoverable for anyone driving the endpoint, but it
    # is no longer the instruction given to a person.
    assert "forced_grid_confirmed" in message
    assert not message.startswith("forced_grid_confirmed")

    # Control: the same box with the override already confirmed is accepted,
    # so this check can pass as well as fail.
    assert oversized_grid_error(
        "VKORC1_Human", [40.7, 20.0, 20.0], {"forced_grid_confirmed": True}
    ) is None
