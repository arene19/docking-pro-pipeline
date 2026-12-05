"""Tests for selective protein/ligand transfer between stations."""

from __future__ import annotations

from pathlib import Path

from docking_pro.paths import clear_paths_cache, get_project_root, station_root
from docking_pro.pipeline.config_utils import load_master_config, save_master_config
from docking_pro.workspace.manager import create_station
from docking_pro.workspace.transfer import station_transfer_inventory, transfer_station_assets


def _reset_root(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    clear_paths_cache()


def _write_source_assets(src_id: str) -> Path:
    root = station_root(src_id)
    raw = root / "proteins" / "raw" / "1HSG.pdb"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_text("HEADER    SOURCE RAW\n", encoding="utf-8")
    custom = root / "proteins" / "custom" / "HIV_Protease.pdb"
    custom.parent.mkdir(parents=True, exist_ok=True)
    custom.write_text("HEADER    CUSTOM\n", encoding="utf-8")
    lig_file = root / "ligands" / "Warfarin.sdf"
    lig_file.parent.mkdir(parents=True, exist_ok=True)
    lig_file.write_text("warfarin-sdf\n", encoding="utf-8")

    master = {
        "project_name": "Source",
        "receptors": {
            "HIV_Protease": {
                "active": True,
                "pdb_id": "1HSG",
                "chain": "A",
                "native_ligand_resname": "MK1",
                "custom_pdb_path": str(custom),
                "detected_pockets": [{"id": 1}],
                "selected_pocket": 1,
            },
            "Other_Target": {
                "active": True,
                "pdb_id": "XXXX",
                "chain": "A",
            },
        },
        "ligands": {
            "Warfarin": {
                "smiles": "CC(=O)CC(C1=CC=CC=C1)C2=C(O)C3=CC=CC=C3OC2=O",
                "active": True,
                "sdf_path": str(lig_file),
            },
            "Aspirin": {"smiles": "CC(=O)OC1=CC=CC=C1C(=O)O", "active": True},
        },
    }
    save_master_config(master, station_id=src_id)
    return custom


def test_inventory_lists_proteins_and_ligands(monkeypatch, tmp_path):
    _reset_root(monkeypatch, tmp_path)
    src = create_station("Src Inv")
    _write_source_assets(src)

    inv = station_transfer_inventory(src)
    names = {p["name"] for p in inv["proteins"]}
    ligs = {l["name"] for l in inv["ligands"]}
    assert names == {"HIV_Protease", "Other_Target"}
    assert ligs == {"Warfarin", "Aspirin"}
    assert any("1HSG" in p["label"] for p in inv["proteins"])


def test_transfer_copies_protein_ligand_and_rewrites_custom_path(monkeypatch, tmp_path):
    _reset_root(monkeypatch, tmp_path)
    src = create_station("Src Copy")
    dest = create_station("Dest Copy")
    _write_source_assets(src)

    report = transfer_station_assets(
        src,
        dest,
        proteins=["HIV_Protease"],
        ligands=["Warfarin"],
        overwrite=False,
    )
    assert report.copied_proteins == ["HIV_Protease"]
    assert report.copied_ligands == ["Warfarin"]
    assert report.omitted_proteins == []
    # Source records a selected pocket and no grid box, and copy drops pocket state.
    assert report.binding_sites_not_copied == ["HIV_Protease"]
    assert not report.errors

    dest_master = load_master_config(dest)
    entry = dest_master["receptors"]["HIV_Protease"]
    assert entry["pdb_id"] == "1HSG"
    assert "detected_pockets" not in entry
    custom_path = Path(entry["custom_pdb_path"])
    assert custom_path.is_file()
    assert str(station_root(dest)) in str(custom_path)
    assert custom_path.read_text(encoding="utf-8").startswith("HEADER    CUSTOM")

    raw_dest = station_root(dest) / "proteins" / "raw" / "1HSG.pdb"
    assert raw_dest.is_file()
    assert raw_dest.read_text(encoding="utf-8").startswith("HEADER    SOURCE RAW")

    lig = dest_master["ligands"]["Warfarin"]
    assert "smiles" in lig
    sdf = Path(lig["sdf_path"])
    assert sdf.is_file()
    assert str(station_root(dest)) in str(sdf)


def test_transfer_skips_existing_unless_overwrite(monkeypatch, tmp_path):
    _reset_root(monkeypatch, tmp_path)
    src = create_station("Src Skip")
    dest = create_station("Dest Skip")
    _write_source_assets(src)

    # Seed destination with same names but different content.
    save_master_config(
        {
            "project_name": "Dest",
            "receptors": {
                "HIV_Protease": {"active": True, "pdb_id": "OLD1", "chain": "A"},
            },
            "ligands": {"Warfarin": {"smiles": "C", "active": True}},
        },
        station_id=dest,
    )

    skipped = transfer_station_assets(
        src,
        dest,
        proteins=["HIV_Protease"],
        ligands=["Warfarin"],
        overwrite=False,
    )
    assert skipped.skipped_proteins == ["HIV_Protease"]
    assert skipped.skipped_ligands == ["Warfarin"]
    assert skipped.copied_proteins == []
    dest_master = load_master_config(dest)
    assert dest_master["receptors"]["HIV_Protease"]["pdb_id"] == "OLD1"
    assert get_smiles_safe(dest_master["ligands"]["Warfarin"]) == "C"

    overwritten = transfer_station_assets(
        src,
        dest,
        proteins=["HIV_Protease"],
        ligands=["Warfarin"],
        overwrite=True,
    )
    assert overwritten.overwritten_proteins == ["HIV_Protease"]
    assert overwritten.overwritten_ligands == ["Warfarin"]
    dest_master = load_master_config(dest)
    assert dest_master["receptors"]["HIV_Protease"]["pdb_id"] == "1HSG"
    assert "CC(=O)CC" in get_smiles_safe(dest_master["ligands"]["Warfarin"])


def get_smiles_safe(entry) -> str:
    if isinstance(entry, dict):
        return str(entry.get("smiles") or "")
    return str(entry or "")


def test_transfer_rejects_same_station_and_missing_source(monkeypatch, tmp_path):
    _reset_root(monkeypatch, tmp_path)
    dest = create_station("Only Dest")
    same = transfer_station_assets(dest, dest, proteins=["X"])
    assert same.errors
    assert "different" in same.errors[0].lower()

    missing = transfer_station_assets("NoSuchStation", dest, proteins=["X"])
    assert any("not found" in e.lower() for e in missing.errors)


def test_transfer_omits_protein_when_pdb_file_missing(monkeypatch, tmp_path):
    _reset_root(monkeypatch, tmp_path)
    src = create_station("Src Missing Pdb")
    dest = create_station("Dest Missing Pdb")
    root = station_root(src)
    save_master_config(
        {
            "project_name": "Source",
            "receptors": {
                "VKORC1": {
                    "active": True,
                    "pdb_id": "6WV3",
                    "force_center": [1.0, 2.0, 3.0],
                    "force_size": [20.0, 20.0, 20.0],
                    "selected_pocket": 1,
                }
            },
            "ligands": {},
        },
        station_id=src,
    )
    assert not (root / "proteins" / "raw" / "6WV3.pdb").is_file()

    report = transfer_station_assets(src, dest, proteins=["VKORC1"])
    assert report.copied_proteins == []
    assert report.omitted_proteins == ["VKORC1"]
    assert report.binding_sites_not_copied == ["VKORC1"]
    assert "VKORC1" not in (load_master_config(dest).get("receptors") or {})


def test_transfer_keeps_binding_site_when_grid_and_file_copy(monkeypatch, tmp_path):
    _reset_root(monkeypatch, tmp_path)
    src = create_station("Src Grid")
    dest = create_station("Dest Grid")
    root = station_root(src)
    raw = root / "proteins" / "raw" / "1HSG.pdb"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_text("HEADER    GRID\n", encoding="utf-8")
    save_master_config(
        {
            "project_name": "Source",
            "receptors": {
                "HIV_Protease": {
                    "active": True,
                    "pdb_id": "1HSG",
                    "force_center": [4.0, 5.0, 6.0],
                    "force_size": [18.0, 18.0, 18.0],
                    "selected_pocket": 2,
                }
            },
            "ligands": {},
        },
        station_id=src,
    )

    report = transfer_station_assets(src, dest, proteins=["HIV_Protease"])
    assert report.copied_proteins == ["HIV_Protease"]
    assert report.omitted_proteins == []
    assert report.binding_sites_not_copied == []
    entry = load_master_config(dest)["receptors"]["HIV_Protease"]
    assert entry["force_center"] == [4.0, 5.0, 6.0]
    assert entry["force_size"] == [18.0, 18.0, 18.0]
    assert (station_root(dest) / "proteins" / "raw" / "1HSG.pdb").is_file()


def test_transfer_unknown_protein_reports_error(monkeypatch, tmp_path):
    _reset_root(monkeypatch, tmp_path)
    src = create_station("Src Err")
    dest = create_station("Dest Err")
    _write_source_assets(src)
    report = transfer_station_assets(src, dest, proteins=["Missing_Protein"], ligands=[])
    assert report.copied_proteins == []
    assert any("Missing_Protein" in e for e in report.errors)
