"""Tests for ensemble ZIP import."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from docking_pro.paths import clear_paths_cache, set_active_station
from docking_pro.workflow.ensemble_io import (
    MAX_ENSEMBLE_MEMBERS,
    MIN_ENSEMBLE_MEMBERS,
    extract_ensemble_zip,
    list_configured_ensemble_members,
    member_frame_label,
    resolve_ensemble_member_path,
)
from docking_pro.workspace.manager import create_station, delete_station


def _make_zip(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


@pytest.fixture
def ensemble_station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"))
    station_id = create_station("EnsembleTest")
    set_active_station(station_id)
    yield station_id
    set_active_station(None)
    delete_station(station_id)


def test_extract_ensemble_zip_writes_members(ensemble_station) -> None:
    pdb_text = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    content = pdb_text.read_text(encoding="utf-8")
    upload = _make_zip({"frame_a.pdb": content, "frame_b.pdb": content})
    members = extract_ensemble_zip(upload, "EGFR")
    assert len(members) == 2
    assert all(path.startswith("proteins/ensemble/EGFR/") for path in members)
    for path in members:
        assert resolve_ensemble_member_path(path).is_file()


def test_extract_ensemble_zip_rejects_single_pdb(ensemble_station) -> None:
    upload = _make_zip({"only.pdb": "ATOM\nEND\n"})
    with pytest.raises(ValueError, match=f"at least {MIN_ENSEMBLE_MEMBERS}"):
        extract_ensemble_zip(upload, "EGFR")


def test_extract_ensemble_zip_rejects_too_many(ensemble_station) -> None:
    files = {f"frame_{index:02d}.pdb": "ATOM\nEND\n" for index in range(MAX_ENSEMBLE_MEMBERS + 1)}
    upload = _make_zip(files)
    with pytest.raises(ValueError, match=f"at most {MAX_ENSEMBLE_MEMBERS}"):
        extract_ensemble_zip(upload, "EGFR")


def test_list_configured_ensemble_members(ensemble_station) -> None:
    pdb_text = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    content = pdb_text.read_text(encoding="utf-8")
    members = extract_ensemble_zip(_make_zip({"a.pdb": content, "b.pdb": content}), "TargetA")
    paths = list_configured_ensemble_members({"ensemble_members": members})
    assert len(paths) == 2
    assert member_frame_label(paths[0])
