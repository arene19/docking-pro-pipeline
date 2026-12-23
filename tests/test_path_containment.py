"""PR 6 — path containment (review clusters D3 and D7).

Regression tests for user-controlled names and paths that reached file
writes, reads and deletes outside their directory: 04#2, 04#3, 04#9, 05#1,
06#6, 11#6, 11#11, 15#4 and the 07 below-cap covalent-prep item.

Every test uses ``ValueError`` (the base of ``UnsafePathError``) and imports
new helpers inside the test body, so the module still collects on the old
code and each test fails there on its own assertion.
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import pytest
import yaml

from docking_pro.paths import clear_paths_cache, get_project_root, rel, set_active_station, station_root
from docking_pro.workspace.manager import create_station

API_KEY = "test-path-key"
HEADERS = {"X-API-Key": API_KEY}
WINDOWS = os.name == "nt"


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


def _seed_root(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    get_project_root.cache_clear()
    clear_paths_cache()
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")


@pytest.fixture
def two_stations(tmp_path, monkeypatch):
    """Active station ``a`` and a second station ``b`` the caller must not reach."""
    _seed_root(tmp_path, monkeypatch)
    a = create_station("Attacker")
    b = create_station("Victim")
    set_active_station(a)
    yield a, b
    set_active_station(None)


@pytest.fixture
def client(tmp_path, monkeypatch):
    _seed_root(tmp_path, monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", API_KEY)
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    yield TestClient(app)
    set_active_station(None)


def _new_station(client, name: str) -> str:
    res = client.post("/stations", json={"name": name, "description": "t"}, headers=HEADERS)
    assert res.status_code == 201, res.text
    return res.json()["id"]


def _plant(path: Path, text: str = "victim\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# paths.rel() containment and the central validator (D3 shape of the fix)
# ---------------------------------------------------------------------------


def test_rel_refuses_parent_traversal_into_another_station(two_stations) -> None:
    _a, b = two_stations
    with pytest.raises(ValueError):
        rel("pdbqt_ligands", f"../../{b}/pdbqt_ligands/lig1.pdbqt")


def test_rel_refuses_an_absolute_part(two_stations, tmp_path) -> None:
    with pytest.raises(ValueError):
        rel("results", str(tmp_path / "elsewhere.txt"))


@pytest.mark.skipif(not WINDOWS, reason="drive and root-relative forms only exist on Windows")
@pytest.mark.parametrize("part", ["D:evil.pdb", "\\evil.pdb", "..\\..\\..\\..\\evil.pdb"])
def test_rel_refuses_windows_drive_root_and_backslash_forms(two_stations, part) -> None:
    with pytest.raises(ValueError):
        rel("proteins", "custom", part)


def test_rel_keeps_paths_that_stay_inside_the_station(two_stations) -> None:
    a, _b = two_stations
    root = station_root(a)
    assert rel("results", "x", "..", "y.csv") == root / "results" / "x" / ".." / "y.csv"
    assert rel("results", "ligands", "lig 1.sdf") == root / "results" / "ligands" / "lig 1.sdf"
    assert rel("results", "ligands", "Café (R)-2.sdf").name == "Café (R)-2.sdf"
    assert rel("results", "docked_poses", "*", "x_*_docked.pdbqt").parent.parent.name == "docked_poses"


@pytest.mark.parametrize(
    "name",
    ["../x", "..", ".", "a/b", "a\\b", "C:x", "c:\\x", "/etc/passwd", "x\x00y", "line\nbreak", "  "],
)
def test_validate_path_component_rejects_path_like_names(name) -> None:
    from docking_pro.paths import validate_path_component

    with pytest.raises(ValueError):
        validate_path_component(name)


@pytest.mark.parametrize("name", ["warfarin_S", "lig 1", "Café (R)", "a.b.c", "a..b", "cmpd[1]", "CHEMBL25-2"])
def test_validate_path_component_keeps_names_already_in_use(name) -> None:
    from docking_pro.paths import validate_path_component

    assert validate_path_component(name) == name


# ---------------------------------------------------------------------------
# 04#2 / 11#6 — ligand cache preview and clear
# ---------------------------------------------------------------------------


def test_cache_clear_traversal_name_does_not_delete_other_station_files(two_stations) -> None:
    from docking_pro.workflow.cache_manager import clear_ligand_cache, find_ligand_cache_files

    _a, b = two_stations
    victim = _plant(station_root(b) / "pdbqt_ligands" / "lig1.pdbqt")
    name = f"../../{b}/pdbqt_ligands/lig1"

    assert find_ligand_cache_files(name) == []
    manifest, errors = clear_ligand_cache(name, clear_input=True, clear_docked=True, clear_csv_rows=True)

    assert victim.is_file()
    assert manifest == []
    assert errors


def test_cache_clear_star_does_not_delete_every_docked_pose(two_stations) -> None:
    from docking_pro.workflow.cache_manager import clear_ligand_cache

    pose = _plant(rel("results", "docked_poses", "T1", "aspirin_T1_docked.pdbqt"))
    other = _plant(rel("results", "docked_poses", "T2", "ibuprofen_T2_docked.pdbqt"))

    clear_ligand_cache("*", clear_input=False, clear_docked=True, clear_csv_rows=False)

    assert pose.is_file()
    assert other.is_file()


def test_cache_lookup_finds_poses_of_a_name_with_glob_brackets(two_stations) -> None:
    """``cmpd[1]`` is a legal name; unescaped it globbed as a character class."""
    from docking_pro.workflow.cache_manager import find_ligand_cache_files

    pose = _plant(rel("results", "docked_poses", "T1", "cmpd[1]_T1_docked.pdbqt"))
    paths = {entry["path"] for entry in find_ligand_cache_files("cmpd[1]")}
    assert str(pose) in paths


def test_api_cache_clear_rejects_traversal_id_and_keeps_victim(client) -> None:
    a = _new_station(client, "Cache Attacker")
    b = _new_station(client, "Cache Victim")
    victim = _plant(station_root(b) / "pdbqt_ligands" / "lig1.pdbqt")

    res = client.post(
        f"/stations/{a}/ligands/cache/clear",
        headers=HEADERS,
        json={"ligand_ids": [f"../../{b}/pdbqt_ligands/lig1"], "clear_input": True},
    )

    assert res.status_code == 400, res.text
    assert victim.is_file()


# ---------------------------------------------------------------------------
# 04#3 / 06#6 — ligand names stored unsanitised, then unlinked/written by the run
# ---------------------------------------------------------------------------


def test_api_validate_add_rejects_path_like_ligand_name(client) -> None:
    station = _new_station(client, "Add Names")
    res = client.post(
        f"/stations/{station}/ligands/validate-add",
        headers=HEADERS,
        json={"entries": [{"name": "../../../../x", "smiles": "CCO"}]},
    )
    assert res.status_code == 400, res.text
    master = yaml.safe_load((station_root(station) / "config_master.yaml").read_text(encoding="utf-8")) or {}
    assert "../../../../x" not in (master.get("ligands") or {})


def test_api_validate_add_still_accepts_spaces_and_unicode(client) -> None:
    station = _new_station(client, "Add Unicode")
    res = client.post(
        f"/stations/{station}/ligands/validate-add",
        headers=HEADERS,
        json={"entries": [{"name": "Café lig 1.2", "smiles": "CCO"}]},
    )
    assert res.status_code == 200, res.text
    assert res.json()["added"][0]["name"] == "Café lig 1.2"


def test_api_put_config_rejects_traversal_ligand_and_receptor_names(client) -> None:
    station = _new_station(client, "Put Names")
    for payload in (
        {"ligands": {"../../Other/results/ligands/x": {"smiles": "CCO", "active": True}}},
        {"receptors": {"../../../Other/proteins/custom/T": {"pdb_id": "1OYT", "active": True}}},
    ):
        res = client.put(f"/stations/{station}/config", headers=HEADERS, json=payload)
        assert res.status_code == 400, res.text


def test_save_master_config_refuses_new_unsafe_name_but_keeps_legacy_one(two_stations) -> None:
    from docking_pro.pipeline.config_utils import save_master_config

    a, _b = two_stations
    with pytest.raises(ValueError):
        save_master_config({"ligands": {"a/b": {"smiles": "CCO"}}}, station_id=a)

    # A name already on disk (stored before this fix) must not lock the station:
    # other edits still save, so the user can rename or remove it.
    master_path = station_root(a) / "config_master.yaml"
    master_path.write_text(yaml.safe_dump({"ligands": {"old/name": {"smiles": "CCO"}}}), encoding="utf-8")
    save_master_config(
        {"ligands": {"old/name": {"smiles": "CCO"}, "fresh": {"smiles": "CCN"}}},
        station_id=a,
    )
    assert "fresh" in yaml.safe_load(master_path.read_text(encoding="utf-8"))["ligands"]


def test_ligand_csv_rows_with_path_like_ids_are_rejected(tmp_path) -> None:
    from docking_pro.batch.queue_runner import parse_ligand_csv

    csv_path = tmp_path / "ligs.csv"
    csv_path.write_text(
        "ligand_id,smiles\n../../evil,CCO\nok lig,CCN\nC:drive,CCC\n", encoding="utf-8"
    )
    ligands, errors, _warnings = parse_ligand_csv(csv_path)
    assert set(ligands) == {"ok lig"}
    assert len(errors) == 2


def test_orchestrator_refuses_traversal_ligand_before_touching_other_station(two_stations, monkeypatch) -> None:
    """06#6: the run refuses the name before it can unlink ``victim.sdf``.

    This drives the guard through ``run_pipeline``, with pre-dock PAINS and
    protonation turned OFF in the config and ``prepare_ligand_library``
    monkeypatched — so it does **not** show that the name survives filtering
    and expansion, which is the separate question 04#3 / 06#6 asked.
    ``test_unsafe_ligand_name_survives_real_filtering_and_expansion`` below
    covers that over the real functions.
    """
    from rdkit import Chem

    from docking_pro.pipeline import orchestrator as orch

    _a, b = two_stations
    victim = _plant(station_root(b) / "results" / "ligands" / "victim.sdf")
    evil = f"../../../{b}/results/ligands/victim"
    smiles = "CC(=O)C[C@@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O"

    rel("results", "ligands", ".cache").mkdir(parents=True, exist_ok=True)
    runs = rel("runs", "run_test")
    runs.mkdir(parents=True, exist_ok=True)
    config_path = rel("config.yaml")
    config_path.write_text(
        yaml.safe_dump(
            {
                "project_name": "Containment",
                "workflow": {"physiological_protonation": False, "pre_dock_filter_pains": False},
                "docking_params": {"exhaustiveness": 8, "num_modes": 9, "num_conformers": 5},
                "receptors": {"VKORC1_Human": {"active": True, "pdb_id": "6WV3", "chain": "A"}},
                "ligands": {evil: {"active": True, "smiles": smiles}},
            }
        ),
        encoding="utf-8",
    )
    mol = Chem.MolFromSmiles(smiles)
    monkeypatch.setattr(orch, "prepare_ligand_library", lambda _d: pd.DataFrame({"Name": [evil], "Mol": [mol]}))
    monkeypatch.setattr(
        orch, "generate_3d_conformers", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("stop"))
    )
    monkeypatch.setattr(orch, "apply_results_policy_before_run", lambda *a, **k: None)
    monkeypatch.setattr(orch, "create_run_folder", lambda *a, **k: runs)

    def _stop(*_a, **_k):
        raise RuntimeError("stop")

    # Stop the old code right after ligand prep, before receptor download.
    monkeypatch.setattr(orch, "batch_convert_ligands", _stop)

    raised: BaseException | None = None
    try:
        orch.run_pipeline(config_path=config_path, enable_flexible=False)
    except (ValueError, RuntimeError) as exc:
        raised = exc

    assert victim.is_file(), "the run unlinked a file in another station"
    assert isinstance(raised, ValueError) and "Unsafe name" in str(raised)


def test_unsafe_ligand_name_survives_real_filtering_and_expansion(monkeypatch) -> None:
    """04#3 / 06#6: the reachability question, over the real filter and expanders.

    The guard in ``orchestrator`` runs on ``flat_ligands`` *after* pre-dock
    filtering and stereoisomer / protomer / tautomer expansion, so it only
    protects the unlink and write sites if an unsafe name is still unsafe when
    it gets there. Every expander derives variant keys from the parent
    (``f"{base}_R"``, ``f"{base}_prot_1"``, ``f"{base}_taut_1"``), so a
    traversal parent yields traversal children and the guard still sees them.

    Protonation is driven through a stubbed ``apply_dimorphite`` because
    Dimorphite-DL is not installed in every checkout; without the stub that
    stage is a pass-through and would prove nothing about its naming. The
    pre-dock filter, stereoisomer expansion, tautomer expansion and dedupe all
    run for real here.
    """
    from docking_pro.chemistry import protonation as proto
    from docking_pro.chemistry.enantiomer_tools import expand_ligands_with_stereoisomers
    from docking_pro.chemistry.tautomer_tools import expand_ligands_with_tautomers
    from docking_pro.paths import is_safe_path_component
    from docking_pro.workflow.duplicate_ligands import dedupe_ligands_by_canonical_smiles
    from docking_pro.workflow.pre_dock_filter import filter_ligands_pre_dock

    evil = "../../../Victim/results/ligands/victim"
    smiles = "CC(=O)CC(c1ccccc1)C1=C(O)c2ccccc2OC1=O"
    assert not is_safe_path_component(evil)

    staged, skips = filter_ligands_pre_dock(
        {evil: smiles}, skip_pains=True, max_sa_score=6.0, skip_sa=False
    )
    assert list(staged) == [evil], f"the pre-dock filter dropped it, so the trace ends early: {skips}"

    staged, _stereo_map = expand_ligands_with_stereoisomers(staged, max_isomers=8, only_undefined=True)
    assert len(staged) > 1, "stereoisomer expansion did not expand, so it is not under test here"

    monkeypatch.setattr(proto, "apply_dimorphite", lambda smi, **_kw: [smi, smi.replace("O)", "[O-])", 1)])
    staged = proto.expand_ligands_with_protonation(staged, pH=7.4, max_states=2)
    assert any(name.endswith("_prot_1") for name in staged), "protonation stub did not expand"

    staged, _taut_map = expand_ligands_with_tautomers(staged, max_tautomers=3)
    staged, _dupes = dedupe_ligands_by_canonical_smiles(staged)

    assert staged, "every variant was filtered out, so the guard was never reached"
    unsafe = [name for name in staged if not is_safe_path_component(name)]
    assert unsafe == list(staged), f"a traversal parent produced a name the guard accepts: {staged}"
    assert all(name.startswith(evil) for name in staged)


def test_ligand_prep_writes_at_the_raw_name(tmp_path) -> None:
    """04#3: the write sink — ligand prep keeps the name verbatim in its output filename.

    ``ligand_prep.py:182`` is ``target_dir / f"{mol_name}.sdf"`` with no
    sanitisation, which is the step 04#3 recorded as unproven. Demonstrated
    inside ``tmp_path`` only: the "escape" is from a nested output directory to
    its parent, so nothing outside the temporary tree is touched. This is why
    the orchestrator has to refuse the name before prep runs, rather than
    relying on prep to be careful.
    """
    from rdkit import Chem

    from docking_pro.pipeline.ligand_prep import generate_3d_conformers

    inner = tmp_path / "station" / "results" / "ligands"
    inner.mkdir(parents=True, exist_ok=True)
    mol = Chem.MolFromSmiles("CCO")

    written = Path(generate_3d_conformers(mol, "../escaped", output_dir=inner, num_confs=1))

    # The returned path is not normalised (``.../ligands/../escaped.sdf``), so
    # resolve it before judging where the bytes actually landed.
    assert written.resolve().parent == inner.parent.resolve(), "prep did not write at the raw name"
    assert written.name == "escaped.sdf"
    assert written.is_file()
    assert not (inner / "escaped.sdf").exists()


def test_dry_run_reports_unsafe_ligand_name() -> None:
    from docking_pro.pipeline.dry_run import validate_pipeline_config

    result = validate_pipeline_config(
        {"ligands": {"../x": {"smiles": "CCO", "active": True}}, "receptors": {}},
        download_missing_pdb=False,
    )
    assert any("../x" in err for err in result.errors)


def test_covalent_prep_refuses_traversal_name_before_any_work(tmp_path) -> None:
    from docking_pro.pipeline.covalent_prep import prepare_covalent_ligand_for_target

    with pytest.raises(ValueError, match="ligand name"):
        prepare_covalent_ligand_for_target(
            "../../escape",
            "C=CC(=O)N",
            {"warhead": "acrylamide"},
            receptor_pdb=tmp_path / "missing.pdb",
            covalent_residue="A:797",
            work_dir=tmp_path / "work",
        )
    assert not (tmp_path / "escape_covalent.sdf").exists()


# ---------------------------------------------------------------------------
# 15#4 — receptor upload named after an unchecked target
# ---------------------------------------------------------------------------


def test_receptor_upload_refuses_traversal_target_name(two_stations) -> None:
    from docking_pro.pipeline.protein_prep import save_uploaded_receptor

    _a, b = two_stations
    with pytest.raises(ValueError):
        save_uploaded_receptor(b"ATOM\n", "x.pdb", target_name=f"../../../{b}/proteins/custom/T")
    assert not (station_root(b) / "proteins" / "custom" / "T.pdb").exists()


def test_receptor_upload_filename_keeps_only_last_component(two_stations) -> None:
    from docking_pro.pipeline.protein_prep import save_uploaded_receptor

    saved = Path(save_uploaded_receptor(b"ATOM\n", "..\\..\\evil.pdb", target_name=None))
    assert saved.parent == rel("proteins", "custom")


def test_receptor_upload_keeps_spaced_unicode_target_name(two_stations) -> None:
    from docking_pro.pipeline.protein_prep import save_uploaded_receptor

    saved = Path(save_uploaded_receptor(b"ATOM\n", "x.pdb", target_name="Récepteur 2"))
    assert saved == rel("proteins", "custom", "Récepteur 2.pdb")
    assert saved.is_file()


# ---------------------------------------------------------------------------
# 04#9 / 11#11 — ensemble_members not confined to the station
# ---------------------------------------------------------------------------


def test_ensemble_member_absolute_path_into_other_station_is_refused(two_stations) -> None:
    from docking_pro.workflow.ensemble_io import resolve_ensemble_member_path

    _a, b = two_stations
    secret = _plant(station_root(b) / "proteins" / "custom" / "secret.pdb")
    with pytest.raises(ValueError):
        resolve_ensemble_member_path(str(secret))


def test_ensemble_member_relative_traversal_is_refused(two_stations) -> None:
    from docking_pro.workflow.ensemble_io import resolve_ensemble_member_path

    _a, b = two_stations
    _plant(station_root(b) / "proteins" / "ensemble" / "T" / "frame_001.pdb")
    with pytest.raises(ValueError):
        resolve_ensemble_member_path(f"../{b}/proteins/ensemble/T/frame_001.pdb")


def test_ensemble_member_inside_station_still_resolves(two_stations) -> None:
    from docking_pro.workflow.ensemble_io import resolve_ensemble_member_path

    frame = _plant(rel("proteins", "ensemble", "T", "frame_001.pdb"))
    assert resolve_ensemble_member_path("proteins/ensemble/T/frame_001.pdb") == frame.resolve()
    assert resolve_ensemble_member_path(str(frame)) == frame.resolve()


def test_api_patch_grid_rejects_ensemble_member_in_other_station(client) -> None:
    a = _new_station(client, "Grid Attacker")
    b = _new_station(client, "Grid Victim")
    secret = _plant(station_root(b) / "proteins" / "custom" / "x.pdb")
    put = client.put(
        f"/stations/{a}/config",
        headers=HEADERS,
        json={"receptors": {"TARGET_A": {"pdb_id": "1OYT", "active": True}}},
    )
    assert put.status_code == 200, put.text

    res = client.patch(
        f"/stations/{a}/receptors/TARGET_A/grid",
        headers=HEADERS,
        json={"ensemble_members": [str(secret), str(secret)]},
    )
    assert res.status_code == 400, res.text

    ok = client.patch(
        f"/stations/{a}/receptors/TARGET_A/grid",
        headers=HEADERS,
        json={"ensemble_members": ["proteins/ensemble/TARGET_A/f1.pdb", "proteins/ensemble/TARGET_A/f2.pdb"]},
    )
    assert ok.status_code == 200, ok.text


def test_hand_edited_ensemble_member_is_stored_and_synced_but_refused_at_run_time(two_stations) -> None:
    """04#9 / 11#11: does a planted ensemble member reach an output file? No — but it is stored.

    The API routes validate members (``setup_ligands_routes`` on PATCH grid,
    ``workspace_routes._check_ensemble_members`` on PUT config), so the route a
    planted path actually takes is a hand-edited ``config_master.yaml``. This
    pins the whole boundary, because the two halves point opposite ways:

    * the write side does **not** confine it (11#11's "never confined"). Nothing
      in ``save_master_config`` validates member paths — ``_check_library_names``
      checks ligand and receptor *names* only — and ``build_active_config``
      copies the receptor entry verbatim, so a later unrelated edit of the
      station syncs the planted path into the ``config.yaml`` a run reads.
      The edit is done here as load-then-save because that is what every API
      route does (``_load_master`` then ``_save_master``). Saving *without*
      loading takes a different branch: with no snapshot ``_merge_with_disk``
      writes the caller's document as given and the hand edit is discarded
      wholesale — deliberate, per its docstring, but it means a save-without-load
      would not exercise this route at all.
    * the read side refuses it before opening anything. Every consumer that
      turns members into paths goes through ``list_configured_ensemble_members``
      (``orchestrator.py:1045``, ``dry_run.py:449``, ``complexity_estimate.py:56``);
      the other three readers take only ``len(members)``.

    What this test does NOT do: drive ``run_pipeline``. The orchestrator reaches
    member paths only through the same ``list_configured_ensemble_members`` call
    asserted here, so the refusal is the same one, but a full run is not
    exercised. Note also that the orchestrator creates the target's own output
    folder (``results/docked_poses/<target>``, named from the guarded target
    name) at :1030, *before* the ensemble block at :1043 — so "no output file"
    means no member is read and nothing is written from the planted path, not
    that the run leaves no directory behind.
    """
    from docking_pro.pipeline.config_utils import (
        build_active_config,
        load_master_config,
        save_master_config,
    )
    from docking_pro.workflow.ensemble_io import list_configured_ensemble_members

    a, b = two_stations
    secret = _plant(station_root(b) / "proteins" / "custom" / "secret.pdb", "VICTIM SECRET\n")
    before = (secret.read_text(encoding="utf-8"), secret.stat().st_mtime_ns)
    victim_files_before = sorted(p.name for p in (station_root(b) / "proteins" / "custom").iterdir())

    entry = {
        "active": True,
        "pdb_id": "1OYT",
        "ensemble_enabled": True,
        "ensemble_members": [str(secret), str(secret)],
    }
    master_path = station_root(a) / "config_master.yaml"
    master_path.write_text(
        yaml.safe_dump({"project_name": "Hand Edited", "receptors": {"TARGET_A": entry}}),
        encoding="utf-8",
    )

    # The write side lets it through, and syncs it into the run config.
    loaded = load_master_config(a)
    assert "TARGET_A" in (loaded.get("receptors") or {}), "the hand edit was not loaded"
    loaded["project_name"] = "Renamed By An Unrelated Edit"
    save_master_config(loaded, station_id=a)
    synced = yaml.safe_load((station_root(a) / "config.yaml").read_text(encoding="utf-8"))
    assert synced["receptors"]["TARGET_A"]["ensemble_members"] == [str(secret), str(secret)], (
        "the planted member did not reach config.yaml, so this test is not covering the route it claims"
    )
    assert build_active_config(yaml.safe_load(master_path.read_text(encoding="utf-8")))["receptors"][
        "TARGET_A"
    ]["ensemble_members"] == [str(secret), str(secret)]

    # The read side refuses it: this is the call the orchestrator makes at :1045.
    with pytest.raises(ValueError) as excinfo:
        list_configured_ensemble_members(synced["receptors"]["TARGET_A"])
    assert "secret.pdb" in str(excinfo.value)

    # And the dry run reports it per target instead of dying.
    from docking_pro.pipeline.dry_run import validate_pipeline_config

    result = validate_pipeline_config(synced, download_missing_pdb=False)
    assert not result.ok
    assert any("TARGET_A" in err and "secret.pdb" in err for err in result.errors), result.errors

    # Nothing in the victim station was read into an output or altered.
    assert (secret.read_text(encoding="utf-8"), secret.stat().st_mtime_ns) == before
    assert sorted(p.name for p in (station_root(b) / "proteins" / "custom").iterdir()) == victim_files_before


# ---------------------------------------------------------------------------
# 05#1 — station transfer
# ---------------------------------------------------------------------------


def _write_master(station_id: str, master: dict) -> None:
    """Write config as an older build (or hand edit) could have stored it."""
    (station_root(station_id) / "config_master.yaml").write_text(yaml.safe_dump(master), encoding="utf-8")


def test_transfer_traversal_receptor_name_cannot_write_into_third_station(client) -> None:
    a = _new_station(client, "Xfer Source")
    b = _new_station(client, "Xfer Dest")
    c = _new_station(client, "Xfer Locked")
    upload = _plant(station_root(a) / "proteins" / "custom" / "mine.pdb", "HEADER    ATTACKER\n")
    evil = f"../../../{c}/proteins/custom/Target"
    _write_master(a, {"receptors": {evil: {"active": True, "custom_pdb_path": str(upload)}}})

    res = client.post(
        f"/stations/{b}/transfer",
        headers=HEADERS,
        json={"source_station_id": a, "proteins": [evil], "overwrite": True},
    )

    assert not (station_root(c) / "proteins" / "custom" / "Target.pdb").exists(), res.text


def test_transfer_does_not_copy_files_from_outside_the_source_station(two_stations, tmp_path) -> None:
    from docking_pro.workspace.transfer import transfer_station_assets

    a, b = two_stations
    dest = create_station("XferDest")
    outside = _plant(tmp_path / "server_secret.pdb", "SECRET\n")
    other_station_file = _plant(station_root(b) / "ligands" / "theirs.sdf", "THEIRS\n")
    _write_master(
        a,
        {
            "receptors": {"Good": {"active": True, "custom_pdb_path": str(outside)}},
            "ligands": {"Lig": {"smiles": "CCO", "active": True, "sdf_path": str(other_station_file)}},
        },
    )

    report = transfer_station_assets(a, dest, proteins=["Good"], ligands=["Lig"], overwrite=True)

    dest_root = station_root(dest)
    assert not (dest_root / "proteins" / "custom" / "Good.pdb").exists()
    assert not (dest_root / "ligands" / "theirs.sdf").exists()
    assert report.errors


def test_transfer_still_copies_files_inside_the_source_station(two_stations) -> None:
    from docking_pro.workspace.transfer import transfer_station_assets

    a, _b = two_stations
    dest = create_station("XferDestOk")
    custom = _plant(station_root(a) / "proteins" / "custom" / "My Target.pdb", "HEADER    OK\n")
    lig = _plant(station_root(a) / "ligands" / "Lig 1.sdf", "lig\n")
    _write_master(
        a,
        {
            "receptors": {"My Target": {"active": True, "custom_pdb_path": str(custom)}},
            "ligands": {"Lig 1": {"smiles": "CCO", "active": True, "sdf_path": str(lig)}},
        },
    )

    report = transfer_station_assets(a, dest, proteins=["My Target"], ligands=["Lig 1"])

    assert report.copied_proteins == ["My Target"]
    assert report.copied_ligands == ["Lig 1"]
    assert (station_root(dest) / "proteins" / "custom" / "My Target.pdb").read_text() == "HEADER    OK\n"
    assert (station_root(dest) / "ligands" / "Lig 1.sdf").is_file()


# ---------------------------------------------------------------------------
# 05#1 — the read-back route, traced 2026-12-23
#
# §3c asked "which route hands a copied file back to the caller?". It is
# GET /stations/{id}/poses/{target}/{stem}/pdb with include_receptor, which
# returns the receptor file's whole text as ``receptor_pdb`` plus its absolute
# server path as ``receptor_path``. It gets there through
# results_export_routes._receptor_for_target -> resolve_protonated_receptor,
# whose documented tie-break step 2 is the configured ``custom_pdb_path``.
# GET /stations/{id}/exports/pymol.pml is the second such route: it hands the
# same text to viz.pose_interactions.pymol_script, which embeds it in a
# cmd.read_pdbstr(...) line ("Receptor and poses are embedded", its docstring).
#
# The first test pins that the route really does hand the file back, so the
# question is answered rather than argued. The second pins what stops it: with
# a station active, resolve_custom_receptor_pdb -> _custom_path_allowed refuses
# a custom_pdb_path outside that station, and every API route runs inside
# active_station_context. Transfer's own _source_inside guard is pinned by
# test_transfer_does_not_copy_files_from_outside_the_source_station above.
# ---------------------------------------------------------------------------

CANARY = "SECRET-CANARY-7f3a"
_CANARY_PDB = (
    f"REMARK {CANARY}\n"
    "ATOM      1  N   LYS A   1       0.000   0.000   0.000  1.00  0.00           N\n"
    "ATOM      2  CA  LYS A   1       1.500   0.000   0.000  1.00  0.00           C\n"
    "END\n"
)
_POSE_PDBQT = (
    "MODEL 1\n"
    "REMARK VINA RESULT:    -7.500      0.000      0.000\n"
    "ATOM      1  C   UNL     1       1.000   1.000   1.000  1.00  0.00     0.000 C \n"
    "ENDMDL\n"
)


def _station_with_pose_and_custom_receptor(client, custom_pdb_path: str) -> str:
    """A station holding one pose file and a master config naming a custom receptor."""
    station_id = _new_station(client, "Readback")
    _plant(station_root(station_id) / "results" / "docked_poses" / "T1" / "lig_T1_docked.pdbqt", _POSE_PDBQT)
    master = yaml.safe_load((station_root(station_id) / "config_master.yaml").read_text(encoding="utf-8")) or {}
    master["receptors"] = {
        "T1": {"active": True, "chain": "A", "source": "upload", "custom_pdb_path": custom_pdb_path}
    }
    _write_master(station_id, master)
    clear_paths_cache()
    return station_id


def test_pose_pdb_route_hands_an_in_station_custom_receptor_back_to_the_caller(client) -> None:
    """05#1 read side: the pose route returns the receptor file verbatim."""
    station_id = _new_station(client, "Readback")
    _plant(station_root(station_id) / "results" / "docked_poses" / "T1" / "lig_T1_docked.pdbqt", _POSE_PDBQT)
    custom = _plant(station_root(station_id) / "proteins" / "custom" / "T1.pdb", _CANARY_PDB)
    master = yaml.safe_load((station_root(station_id) / "config_master.yaml").read_text(encoding="utf-8")) or {}
    master["receptors"] = {
        "T1": {"active": True, "chain": "A", "source": "upload", "custom_pdb_path": str(custom)}
    }
    _write_master(station_id, master)
    clear_paths_cache()

    res = client.get(
        f"/stations/{station_id}/poses/T1/lig_T1_docked/pdb?include_receptor=true", headers=HEADERS
    )

    assert res.status_code == 200, res.text
    body = res.json()
    assert CANARY in (body.get("receptor_pdb") or ""), "the route did not return the receptor text"
    assert body.get("receptor_path") == str(custom)


def test_pose_pdb_route_refuses_a_custom_receptor_outside_the_station(client, tmp_path) -> None:
    """05#1: an out-of-station custom_pdb_path reaches no response field.

    ``_custom_path_allowed`` confines it whenever a station is active, which is
    every API route. Without that guard the test above becomes an arbitrary-file
    read through the same two response fields.
    """
    outside = _plant(tmp_path / "server_secret.pdb", _CANARY_PDB)
    station_id = _station_with_pose_and_custom_receptor(client, str(outside))
    # No proteins/custom/T1.pdb, so the canonical in-station fallback cannot mask this.
    assert not (station_root(station_id) / "proteins" / "custom" / "T1.pdb").exists()

    res = client.get(
        f"/stations/{station_id}/poses/T1/lig_T1_docked/pdb?include_receptor=true", headers=HEADERS
    )

    assert res.status_code == 200, res.text
    body = res.json()
    assert CANARY not in (body.get("receptor_pdb") or ""), "the out-of-station file leaked"
    assert body.get("receptor_path") is None
