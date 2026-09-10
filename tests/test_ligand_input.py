"""Tests for ligand structure upload naming and SMILES normalization."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from rdkit import Chem

from docking_pro.chemistry.enantiomer_tools import canonicalize_ligand_smiles
from docking_pro.ui.components.ligand_input import (
    _library_smiles_from_mol,
    _resolve_structure_ligand_id,
    _structure_stale_ligand_keys,
    merge_structure_imports,
    parse_structure_bytes,
    render_csv_batch_upload,
)


def test_canonicalize_aspirin_uses_kekule_form() -> None:
    assert canonicalize_ligand_smiles("CC(=O)Oc1ccccc1C(=O)O") == "CC(=O)OC1=CC=CC=C1C(=O)O"


def test_resolve_structure_ligand_id_prefers_filename_over_pubchem_cid(tmp_path) -> None:
    sdf_path = Path(__file__).resolve().parents[1] / "test_data" / "smoke_test" / "aspirin.sdf"
    if not sdf_path.is_file():
        pytest.skip("smoke_test aspirin.sdf not present")
    mol = next(iter(Chem.SDMolSupplier(str(sdf_path))))
    assert mol is not None
    assert _resolve_structure_ligand_id(mol, 1, "aspirin.sdf") == "aspirin"


def test_library_smiles_from_mol_matches_station_convention(tmp_path) -> None:
    sdf_path = Path(__file__).resolve().parents[1] / "test_data" / "smoke_test" / "aspirin.sdf"
    if not sdf_path.is_file():
        pytest.skip("smoke_test aspirin.sdf not present")
    mol = next(iter(Chem.SDMolSupplier(str(sdf_path))))
    assert mol is not None
    assert _library_smiles_from_mol(mol) == "CC(=O)OC1=CC=CC=C1C(=O)O"


def test_parse_aspirin_sdf_returns_single_named_entry() -> None:
    sdf_path = Path(__file__).resolve().parents[1] / "test_data" / "smoke_test" / "aspirin.sdf"
    if not sdf_path.is_file():
        pytest.skip("smoke_test aspirin.sdf not present")
    ligands, errors, drop_keys = parse_structure_bytes(sdf_path.read_bytes(), "aspirin.sdf")
    assert errors == []
    assert ligands == {"aspirin": "CC(=O)OC1=CC=CC=C1C(=O)O"}
    assert "2244" in drop_keys


def test_merge_structure_imports_replaces_cid_alias() -> None:
    existing = {
        "2244": {"smiles": "CC(=O)Oc1ccccc1C(=O)O", "active": True},
    }
    merged = merge_structure_imports(
        existing,
        {"aspirin": "CC(=O)OC1=CC=CC=C1C(=O)O"},
        drop_keys=["2244"],
    )
    assert "2244" not in merged
    assert merged["aspirin"]["smiles"] == "CC(=O)OC1=CC=CC=C1C(=O)O"


class _FakeUploadedFile:
    def __init__(self, content: bytes, name: str = "batch.csv", file_id: str = "id-1") -> None:
        self._content = content
        self.name = name
        self.size = len(content)
        self.file_id = file_id

    def getvalue(self) -> bytes:
        return self._content


class _FakeSessionState(dict):
    """Minimal stand-in for st.session_state supporting attribute/item access."""


def _make_fake_session_state() -> _FakeSessionState:
    return _FakeSessionState()


@patch("docking_pro.ui.components.ligand_input.st")
def test_reupload_csv_writes_fresh_temp_file_and_removes_stale_one(mock_st) -> None:
    """Re-uploading a batch CSV must not silently reuse a stale temp file (regression)."""
    mock_st.session_state = _make_fake_session_state()
    mock_st.expander.return_value.__enter__ = MagicMock(return_value=None)
    mock_st.expander.return_value.__exit__ = MagicMock(return_value=None)

    first_upload = _FakeUploadedFile(b"ligand_id,smiles\nfoo,CCO\n", file_id="upload-1")
    mock_st.file_uploader.return_value = first_upload
    render_csv_batch_upload(key="test_csv_upload")

    first_temp_path = mock_st.session_state.get("test_csv_upload_path")
    assert first_temp_path is not None
    assert os.path.exists(first_temp_path)
    assert Path(first_temp_path).read_text(encoding="utf-8") == "ligand_id,smiles\nfoo,CCO\n"

    second_upload = _FakeUploadedFile(b"ligand_id,smiles\nbar,CCC\n", file_id="upload-2")
    mock_st.file_uploader.return_value = second_upload
    render_csv_batch_upload(key="test_csv_upload")

    second_temp_path = mock_st.session_state.get("test_csv_upload_path")
    assert second_temp_path is not None
    assert second_temp_path != first_temp_path, "Re-upload must write to a fresh temp path"
    assert not os.path.exists(first_temp_path), "Stale temp file from prior upload must be removed"
    assert Path(second_temp_path).read_text(encoding="utf-8") == "ligand_id,smiles\nbar,CCC\n"

    os.remove(second_temp_path)


@patch("docking_pro.ui.components.ligand_input.st")
def test_reupload_same_file_reuses_temp_path(mock_st) -> None:
    """Re-rendering with the identical upload (same rerun) should not create a new temp file."""
    mock_st.session_state = _make_fake_session_state()
    mock_st.expander.return_value.__enter__ = MagicMock(return_value=None)
    mock_st.expander.return_value.__exit__ = MagicMock(return_value=None)

    upload = _FakeUploadedFile(b"ligand_id,smiles\nfoo,CCO\n", file_id="upload-same")
    mock_st.file_uploader.return_value = upload
    render_csv_batch_upload(key="test_csv_upload_same")
    first_temp_path = mock_st.session_state.get("test_csv_upload_same_path")

    render_csv_batch_upload(key="test_csv_upload_same")
    second_temp_path = mock_st.session_state.get("test_csv_upload_same_path")

    assert first_temp_path == second_temp_path
    os.remove(first_temp_path)


def test_structure_stale_keys_flags_pubchem_cid_title() -> None:
    sdf_path = Path(__file__).resolve().parents[1] / "test_data" / "smoke_test" / "aspirin.sdf"
    if not sdf_path.is_file():
        pytest.skip("smoke_test aspirin.sdf not present")
    mol = next(iter(Chem.SDMolSupplier(str(sdf_path))))
    assert mol is not None
    assert _structure_stale_ligand_keys(mol, "aspirin") == ["2244"]
