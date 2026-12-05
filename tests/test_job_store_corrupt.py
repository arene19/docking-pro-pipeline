"""BETA-REL-003: corrupt API job store must quarantine and refuse wipe-writes."""

from __future__ import annotations

import pytest

from docking_pro.api.job_store import CorruptJobStoreError, get_job, upsert_job
from docking_pro.paths import clear_paths_cache, get_project_root


def test_corrupt_job_store_quarantines_and_refuses_upsert(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    clear_paths_cache()
    store = tmp_path / "workspaces" / ".api_jobs.json"
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text("{not-json", encoding="utf-8")

    with pytest.raises(CorruptJobStoreError):
        upsert_job("job1", {"job_id": "job1", "status": "queued", "station_id": None})

    assert not store.is_file()
    quarantined = list(store.parent.glob(".api_jobs.json.corrupt.*"))
    assert quarantined, "corrupt store should be renamed aside"
    assert get_job("job1") is None
