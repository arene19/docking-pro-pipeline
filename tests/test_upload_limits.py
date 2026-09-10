"""Upload size caps for multipart REST endpoints."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi import HTTPException
from starlette.datastructures import Headers

from docking_pro.api.upload_limits import (
    batch_csv_max_bytes,
    ensemble_zip_max_bytes,
    read_upload_capped,
    receptor_upload_max_bytes,
)
from docking_pro.paths import clear_paths_cache, set_active_station
from docking_pro.pipeline.protein_prep import save_uploaded_receptor
from docking_pro.validation.pdb_validator import MAX_PDB_BYTES
from docking_pro.workflow.ensemble_io import extract_ensemble_zip
from docking_pro.workspace.manager import create_station, delete_station


class _FakeUpload:
    def __init__(self, data: bytes, *, content_length: int | None = None) -> None:
        self._data = data
        self._offset = 0
        headers: dict[str, str] = {}
        if content_length is not None:
            headers["content-length"] = str(content_length)
        self.headers = Headers(headers)

    async def read(self, size: int = -1) -> bytes:
        if size < 0 or size >= len(self._data) - self._offset:
            chunk = self._data[self._offset :]
            self._offset = len(self._data)
            return chunk
        end = self._offset + size
        chunk = self._data[self._offset : end]
        self._offset = end
        return chunk


@pytest.fixture
def upload_station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "config" / "default.yaml").write_text(
        template.read_text(encoding="utf-8"), encoding="utf-8"
    )
    station_id = create_station("UploadLimits")
    set_active_station(station_id)
    yield station_id
    set_active_station(None)
    delete_station(station_id)


def test_read_upload_capped_rejects_content_length(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_RECEPTOR_UPLOAD_MAX_MB", "1")
    upload = _FakeUpload(b"x" * 10, content_length=2 * 1024 * 1024)

    async def _run() -> None:
        with pytest.raises(HTTPException) as exc:
            await read_upload_capped(
                upload, max_bytes=receptor_upload_max_bytes(), label="Receptor"
            )
        assert exc.value.status_code == 413

    asyncio.run(_run())


def test_read_upload_capped_rejects_stream_overage(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_BATCH_CSV_MAX_MB", "1")
    upload = _FakeUpload(b"y" * (1024 * 1024 + 10))

    async def _run() -> None:
        with pytest.raises(HTTPException) as exc:
            await read_upload_capped(
                upload, max_bytes=batch_csv_max_bytes(), label="Batch CSV"
            )
        assert exc.value.status_code == 413

    asyncio.run(_run())


def test_read_upload_capped_accepts_under_limit(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ENSEMBLE_ZIP_MAX_MB", "1")
    payload = b"zip-bytes"
    upload = _FakeUpload(payload)

    async def _run() -> bytes:
        return await read_upload_capped(
            upload, max_bytes=ensemble_zip_max_bytes(), label="Ensemble ZIP"
        )

    assert asyncio.run(_run()) == payload


def test_save_uploaded_receptor_rejects_oversized(upload_station) -> None:
    with pytest.raises(ValueError, match="too large"):
        save_uploaded_receptor(b"Z" * (MAX_PDB_BYTES + 1), "big.pdb", target_name="T")


def test_extract_ensemble_zip_rejects_oversized(upload_station, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ENSEMBLE_ZIP_MAX_MB", "1")
    with pytest.raises(ValueError, match="too large"):
        extract_ensemble_zip(b"0" * (1024 * 1024 + 1), "EGFR")


def test_dockerfile_gpu_copies_web_dist() -> None:
    text = Path("Dockerfile.gpu").read_text(encoding="utf-8")
    assert "RUN npm run build" in text
    assert "COPY --from=web-builder /web/dist ./web/dist" in text


def test_customer_compose_omits_license_secret() -> None:
    for path in ("docker-compose.customer.yml", "docker-compose.customer.gpu.yml"):
        text = Path(path).read_text(encoding="utf-8")
        assert "DOCKING_PRO_LICENSE_SECRET" not in text


def test_enforce_production_rejects_allow_unverified_email(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_SSO_ALLOW_UNVERIFIED_EMAIL", "1")
    from docking_pro.licensing.license_manager import enforce_production_deploy

    with pytest.raises(RuntimeError, match="SSO_ALLOW_UNVERIFIED_EMAIL"):
        enforce_production_deploy()
