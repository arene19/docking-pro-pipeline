"""Ligand 2D structure preview (RDKit SVG)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pathlib import Path
import pytest

from docking_pro.chemistry.ligand_preview import render_structure_preview
from docking_pro.chemistry.reference_ligands import WARFARIN_S_SMILES


ROOT = Path(__file__).resolve().parents[1]
ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
INVALID = "not-a-smiles("
CHARGED = "CC(=O)[O-]"
ISOTOPE = "C[13CH3]"
SALT = "CC(=O)O.[Na+]"


def test_valid_smiles_returns_svg_and_formula() -> None:
    drawn = render_structure_preview(ASPIRIN, name="aspirin")
    assert drawn["ok"] is True
    assert drawn["svg"] and "<svg" in drawn["svg"]
    assert not str(drawn["svg"]).lstrip().startswith("<?xml")
    assert drawn["canonical_smiles"]
    assert drawn["formula"] == "C9H8O4"
    assert drawn["molecular_weight"] == pytest.approx(180.16, abs=0.2)
    assert drawn["name"] == "aspirin"
    assert drawn["fragment_count"] == 1
    assert "prepared for docking" in drawn["confirmation"]
    assert drawn["width"] == 520


def test_render_structure_preview_warfarin_svg() -> None:
    drawn = render_structure_preview(WARFARIN_S_SMILES, name="warfarin_S", large=True)
    assert drawn["ok"] is True
    assert "<svg" in str(drawn["svg"]).lower()
    assert "@" in (drawn["canonical_smiles"] or "")
    assert drawn["width"] == 900


def test_invalid_smiles_has_no_structure() -> None:
    drawn = render_structure_preview(INVALID)
    assert drawn["ok"] is False
    assert drawn["svg"] is None
    assert drawn["canonical_smiles"] is None
    assert drawn["formula"] is None
    assert "parenthes" in drawn["message"].lower() or "parse" in drawn["message"].lower()


def test_empty_smiles_has_no_structure() -> None:
    drawn = render_structure_preview("   ")
    assert drawn["ok"] is False
    assert drawn["svg"] is None
    assert "empty" in drawn["message"].lower()


def test_stereo_charge_isotope_and_fragments() -> None:
    charged = render_structure_preview(CHARGED)
    assert charged["ok"] is True
    assert charged["canonical_smiles"]
    assert "-" in charged["canonical_smiles"] or "[O-]" in charged["canonical_smiles"]

    isotope = render_structure_preview(ISOTOPE)
    assert isotope["ok"] is True
    assert "13" in (isotope["canonical_smiles"] or "") or "13" in (isotope["formula"] or "")

    salt = render_structure_preview(SALT)
    assert salt["ok"] is True
    assert salt["fragment_count"] >= 2
    assert any("fragment" in w.lower() or "salt" in w.lower() for w in salt["warnings"])


@pytest.fixture()
def ligand_client(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-ligand-key")
    from docking_pro.api.workspace_routes import create_workspace_router
    from docking_pro.paths import clear_paths_cache, set_active_station

    set_active_station(None)
    clear_paths_cache()
    app = FastAPI()
    app.include_router(create_workspace_router())
    client = TestClient(app)
    headers = {"X-API-Key": "test-ligand-key"}
    created = client.post("/stations", json={"name": "Preview", "description": ""}, headers=headers)
    assert created.status_code == 201
    yield client, created.json()["id"], headers
    set_active_station(None)
    clear_paths_cache()


def test_structure_preview_api(ligand_client) -> None:
    client, station_id, headers = ligand_client
    res = client.post(
        f"/stations/{station_id}/ligands/structure-preview",
        headers=headers,
        json={"smiles": "CCO", "name": "ethanol", "large": False},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ok"] is True
    assert "<svg" in body["svg"].lower()
    assert body["name"] == "ethanol"
    assert body["formula"]
    assert body["molecular_weight"]


def test_structure_preview_api_invalid(ligand_client) -> None:
    client, station_id, headers = ligand_client
    res = client.post(
        f"/stations/{station_id}/ligands/structure-preview",
        headers=headers,
        json={"smiles": INVALID},
    )
    assert res.status_code == 400
    assert "parenthes" in res.json()["detail"].lower() or "parse" in res.json()["detail"].lower()


def test_saved_ligand_preview_api(ligand_client) -> None:
    client, station_id, headers = ligand_client
    put = client.put(
        f"/stations/{station_id}/config",
        headers=headers,
        json={"ligands": {"aspirin": {"smiles": ASPIRIN, "active": True}}},
    )
    assert put.status_code == 200, put.text
    res = client.get(
        f"/stations/{station_id}/ligands/aspirin/structure-preview",
        headers=headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ok"] is True
    assert body["name"] == "aspirin"
    assert "<svg" in body["svg"].lower()
    assert body["formula"] == "C9H8O4"


def test_saved_ligand_preview_missing(ligand_client) -> None:
    client, station_id, headers = ligand_client
    res = client.get(
        f"/stations/{station_id}/ligands/nope/structure-preview",
        headers=headers,
    )
    assert res.status_code == 404


def test_preview_available_on_academic_tier(ligand_client) -> None:
    """Structure preview is not a Pro-gated feature."""
    client, station_id, headers = ligand_client
    res = client.post(
        f"/stations/{station_id}/ligands/structure-preview",
        headers=headers,
        json={"smiles": ASPIRIN, "name": "aspirin"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["ok"] is True


def test_react_preview_and_library_table_use_portable_svg_images() -> None:
    """Keep both UI entry points wired to a WebView-compatible renderer."""
    component = (ROOT / "web/src/components/StructurePreviewCard.tsx").read_text()
    page = (ROOT / "web/src/pages/LigandsPage.tsx").read_text()
    tauri = (ROOT / "desktop/src-tauri/tauri.conf.json").read_text()

    assert "return <img" in component
    assert "svgPreviewSrc(preview.svg)" in component
    assert "dangerouslySetInnerHTML" not in component
    assert "data:image/svg+xml" in component
    assert "<StructurePreviewCard" in page
    assert "<LigandThumb" in page
    assert "previewTableLigand" in page
    assert "Structure preview: {tablePreviewName}" in page
    assert "arene-row-preview-detail" in page
    assert "Show the 2D structure under this ligand" in page
    assert 'data-arene-page="ligands"' in page
    assert 'name="arene-ui" content="ligand-drawings"' in (ROOT / "web/index.html").read_text()
    assert "img-src 'self' data:" in tauri
