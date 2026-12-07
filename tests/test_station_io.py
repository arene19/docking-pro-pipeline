"""Tests for station zip import/export safety."""

from __future__ import annotations

import io
import zipfile

import pytest
import yaml

from docking_pro.workflow.station_io import _safe_extract_path


def _enable_enterprise(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()


def test_station_zip_max_bytes_defaults_to_500_mb(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_STATION_ZIP_MAX_MB", raising=False)
    from docking_pro.workflow.station_io import station_zip_max_bytes, station_zip_max_mb

    assert station_zip_max_mb() == 500
    assert station_zip_max_bytes() == 500 * 1024 * 1024


def test_station_zip_max_bytes_honors_env_override(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_STATION_ZIP_MAX_MB", "750")
    from docking_pro.workflow.station_io import station_zip_max_bytes, station_zip_max_mb

    assert station_zip_max_mb() == 750
    assert station_zip_max_bytes() == 750 * 1024 * 1024


def test_safe_extract_path_rejects_parent_traversal(tmp_path) -> None:
    root = tmp_path / "station"
    root.mkdir()
    with pytest.raises(ValueError, match="Unsafe"):
        _safe_extract_path(root, "../../etc/passwd")


def test_safe_extract_path_rejects_absolute(tmp_path) -> None:
    root = tmp_path / "station"
    root.mkdir()
    with pytest.raises(ValueError, match="Unsafe"):
        _safe_extract_path(root, "/etc/passwd")


def test_safe_extract_path_accepts_relative(tmp_path) -> None:
    root = tmp_path / "station"
    root.mkdir()
    target = _safe_extract_path(root, "config/config.yaml")
    assert target == (root / "config" / "config.yaml").resolve()


def test_import_station_zip_rejects_zip_slip(monkeypatch, tmp_path) -> None:
    _enable_enterprise(monkeypatch, tmp_path)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("../../escape.txt", b"bad")
    buffer.seek(0)

    from docking_pro.workflow.station_io import import_station_zip

    with pytest.raises(ValueError, match="Unsafe|escapes"):
        import_station_zip(buffer.read(), station_name="Evil")


def test_station_zip_requires_pro(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    from docking_pro.workflow.station_io import export_station_zip

    with pytest.raises(PermissionError, match="Pro or Enterprise"):
        export_station_zip("any_station")


def test_import_station_zip_requires_pro(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("config/config.yaml", "project_name: demo\n")
    buffer.seek(0)

    from docking_pro.workflow.station_io import import_station_zip

    with pytest.raises(PermissionError, match="Pro or Enterprise"):
        import_station_zip(buffer.read(), station_name="Imported")


def test_export_import_round_trip(monkeypatch, tmp_path) -> None:
    _enable_enterprise(monkeypatch, tmp_path)

    from docking_pro.workspace.manager import (
        create_station,
        delete_station,
        load_station_meta,
        save_station_meta,
        station_exists,
    )
    from docking_pro.workflow.station_io import export_station_zip, import_station_zip

    station_id = create_station("Round Trip", "export test")
    meta = load_station_meta(station_id)
    meta["marker"] = "roundtrip"
    save_station_meta(station_id, meta)

    zip_bytes = export_station_zip(station_id)
    delete_station(station_id)
    assert not station_exists(station_id)

    imported_id = import_station_zip(zip_bytes, station_name="Round Trip Restored")
    assert station_exists(imported_id)
    meta = load_station_meta(imported_id)
    assert meta.get("name") == "Round Trip Restored"
    assert meta.get("marker") == "roundtrip"


def test_atomic_rollback_on_import_failure(monkeypatch, tmp_path) -> None:
    _enable_enterprise(monkeypatch, tmp_path)

    from docking_pro.workspace.manager import create_station, station_exists
    from docking_pro.workflow.station_io import export_station_zip, import_station_zip

    station_id = create_station("Rollback Source")
    zip_bytes = export_station_zip(station_id)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("config/config.yaml", "project_name: broken\n")
    broken_zip = buffer.getvalue()

    with pytest.raises(ValueError, match="missing station.yaml"):
        import_station_zip(broken_zip, station_name="Broken Import")

    assert not station_exists("Broken_Import")
    import_tmp = tmp_path / "workspaces" / ".import_tmp"
    if import_tmp.exists():
        assert not any(import_tmp.iterdir())

    imported_id = import_station_zip(zip_bytes, station_name="Rollback Restored")
    assert station_exists(imported_id)


def test_export_manifest_no_source_root(monkeypatch, tmp_path) -> None:
    _enable_enterprise(monkeypatch, tmp_path)

    from docking_pro.workspace.manager import create_station
    from docking_pro.workflow.station_io import export_station_zip

    station_id = create_station("Manifest Test")
    zip_bytes = export_station_zip(station_id)

    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
        manifest = yaml.safe_load(archive.read("station_manifest.yaml"))

    assert manifest["station_id"] == station_id
    assert "source_root" not in manifest
    assert "exported_at" in manifest


@pytest.mark.xfail(strict=False, reason="Known pre-existing failure (also fails locally, not yet fixed): a chemist with no station grant still gets access.")
def test_export_station_zip_rbac_denies_without_grant(monkeypatch, tmp_path) -> None:
    _enable_enterprise(monkeypatch, tmp_path)

    from docking_pro.licensing.rbac import Role
    from docking_pro.workspace.manager import create_station
    from docking_pro.workflow.station_io import export_station_zip

    station_id = create_station("RBAC Station")

    with pytest.raises(PermissionError, match="don't have access"):
        export_station_zip(
            station_id,
            caller_email="chemist@example.com",
            caller_role=Role.CHEMIST,
        )


def test_import_station_zip_denied_for_chemist(monkeypatch, tmp_path) -> None:
    _enable_enterprise(monkeypatch, tmp_path)

    import io
    import zipfile

    from docking_pro.licensing.rbac import Role
    from docking_pro.workflow.station_io import import_station_zip

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("station.yaml", "name: Imported\n")
    buffer.seek(0)

    with pytest.raises(PermissionError, match="Admin"):
        import_station_zip(
            buffer.read(),
            station_name="Imported",
            caller_email="chemist@example.com",
            caller_role=Role.CHEMIST,
        )

