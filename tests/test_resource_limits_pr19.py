"""Regression tests for the PR 19 group: resource limits.

Findings covered (docs/reviews/02-api-core.md, 03-results-export.md, 11-integrations-workflow.md):

* 02#2 upload caps ran after the whole body had been spooled to disk, and after auth.
* 02#3 each open SSE stream held an anyio threadpool thread for up to an hour.
* 02#8 the in-memory ``_jobs`` dict was never pruned.
* 02#5 backup filenames had one-second resolution, so concurrent backups collided.
* 02#6 a partial backup was reported as the latest good one, and none were ever pruned.
* 03#9 the pose SDF export had no size cap.
* 03#10 every export download left a permanent copy, and nothing deleted them.
* 11#15 station export built the whole station in memory.
"""

from __future__ import annotations

import os
import importlib.util
import inspect
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from unittest.mock import patch

HEADERS = {"X-API-Key": "test-workspace-key"}

# docking_pro.api.server imports the job store, which needs POSIX fcntl for its
# file locks. The Docker container leg runs on Linux and collects them there;
# on Windows these three tests cannot import the module at all, exactly like
# the existing test_api_server.py suite.
needs_fcntl = pytest.mark.skipif(
    importlib.util.find_spec("fcntl") is None,
    reason="the API job store needs POSIX fcntl",
)


# --------------------------------------------------------------------------- 02#2


def _echo_app_with_limit(max_bytes: int, seen: list[int]):
    from docking_pro.api.body_limit import BodyLimitMiddleware

    app = FastAPI()

    @app.post("/sink")
    async def sink(request: Request):
        body = await request.body()
        seen.append(len(body))
        return {"received": len(body)}

    app.add_middleware(BodyLimitMiddleware, max_bytes=max_bytes)
    return TestClient(app)


def test_declared_oversize_body_is_rejected_before_the_app_reads_it() -> None:
    """02#2: a declared Content-Length over the cap never reaches the handler."""
    seen: list[int] = []
    client = _echo_app_with_limit(1024, seen)

    too_big = client.post("/sink", content=b"x" * 4096)
    assert too_big.status_code == 413
    assert "too large" in too_big.json()["detail"].lower()
    assert seen == [], "the request body was read even though it was over the cap"

    ok = client.post("/sink", content=b"x" * 512)
    assert ok.status_code == 200
    assert seen == [512]


def test_undeclared_oversize_body_is_cut_off_mid_stream() -> None:
    """02#2: a chunked body with no Content-Length is counted as it arrives."""
    seen: list[int] = []
    client = _echo_app_with_limit(2048, seen)

    def chunks():
        for _ in range(8):
            yield b"y" * 1024

    response = client.post("/sink", content=chunks())
    assert response.status_code == 413
    assert seen == [] or seen[0] <= 2048


def test_get_requests_are_not_touched() -> None:
    from docking_pro.api.body_limit import BodyLimitMiddleware

    app = FastAPI()

    @app.get("/ping")
    async def ping():
        return {"ok": True}

    app.add_middleware(BodyLimitMiddleware, max_bytes=1)
    assert TestClient(app).get("/ping").status_code == 200


def test_request_cap_follows_the_configured_upload_caps(monkeypatch) -> None:
    """02#2: the station zip import may be large; nothing else may."""
    from docking_pro.api.body_limit import max_request_bytes

    generic = max_request_bytes("/stations/abc/results/vs-metrics")
    station_zip = max_request_bytes("/stations/import-zip")
    assert station_zip > generic

    monkeypatch.setenv("DOCKING_PRO_STATION_ZIP_MAX_MB", "10")
    assert max_request_bytes("/stations/import-zip") < station_zip

    monkeypatch.setenv("DOCKING_PRO_MAX_REQUEST_MB", "7")
    assert max_request_bytes("/stations/import-zip") == 7 * 1024 * 1024
    assert max_request_bytes("/anything") == 7 * 1024 * 1024


# --------------------------------------------------------------------------- 02#3


@needs_fcntl
def test_sse_stream_does_not_hold_a_threadpool_thread() -> None:
    """02#3: the event stream must be an async generator, not a sync one.

    A sync generator is iterated in the shared anyio threadpool, one thread per
    open stream, and each tick slept a second inside it — about 40 streams on
    long jobs froze every other sync route.
    """
    from docking_pro.api import server

    source = inspect.getsource(server)
    start = source.index("def job_events(")
    end = source.index("@app.post(\"/jobs/dry-run\")", start)
    stream_block = source[start:end]

    assert "async def event_stream()" in stream_block, "the SSE body is still a sync generator"
    assert "await asyncio.sleep(1)" in stream_block, "the per-tick wait still blocks a thread"
    code_lines = [
        line.strip()
        for line in stream_block.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert "time.sleep(1)" not in code_lines, "the stream still sleeps on a threadpool thread"


# --------------------------------------------------------------------------- 02#8


@needs_fcntl
def test_jobs_dict_is_bounded(monkeypatch) -> None:
    """02#8: finished jobs must not accumulate in memory for ever.

    The fixture's timestamps are relative to now, and must stay that way. This
    test was written with a literal date in it, and on the day that date passed
    the job TTL (7 days) every fixture job became expired: the expiry pass
    dropped all 50 before the surplus pass ran, so the test asserted on an
    empty list and failed every day thereafter. A fresh job is what this test
    is about; ageing has its own test below.
    """
    from docking_pro.api import server

    monkeypatch.setenv("DOCKING_PRO_MAX_TERMINAL_JOBS_IN_MEMORY", "10")
    saved = dict(server._jobs)
    recent = datetime.now(timezone.utc)
    try:
        server._jobs.clear()
        for index in range(50):
            server._jobs[f"done-{index:03d}"] = {
                "job_id": f"done-{index:03d}",
                "status": "completed",
                # Newest last, so done-049 is the most recent and done-000 the
                # oldest, which is what the assertions below turn on.
                "completed_at": (recent - timedelta(seconds=50 - index)).isoformat(),
                "ligands": {"lig": "CCO"},
            }
        server._jobs["busy"] = {"job_id": "busy", "status": "running"}
        server._jobs["waiting"] = {"job_id": "waiting", "status": "queued"}

        with server._jobs_lock:
            server._prune_jobs_in_memory()

        terminal = [j for j in server._jobs.values() if j.get("status") == "completed"]
        assert len(terminal) == 10, f"terminal jobs were not bounded: {len(terminal)}"
        assert "busy" in server._jobs, "an active job was evicted"
        assert "waiting" in server._jobs, "a queued job was evicted"
        # The newest are the ones kept.
        assert "done-049" in server._jobs
        assert "done-000" not in server._jobs
    finally:
        server._jobs.clear()
        server._jobs.update(saved)


@needs_fcntl
def test_expired_jobs_are_pruned_from_memory_too(monkeypatch) -> None:
    """02#8: memory and the store agree on what has aged out."""
    from docking_pro.api import server

    monkeypatch.setenv("DOCKING_PRO_JOB_TTL_DAYS", "1")
    saved = dict(server._jobs)
    try:
        server._jobs.clear()
        server._jobs["old"] = {
            "job_id": "old",
            "status": "completed",
            "completed_at": "2020-01-01T00:00:00+00:00",
        }
        server._jobs["fresh"] = {"job_id": "fresh", "status": "running"}
        with server._jobs_lock:
            server._prune_jobs_in_memory()
        assert "old" not in server._jobs, "a job past its TTL stayed in memory"
        assert "fresh" in server._jobs
    finally:
        server._jobs.clear()
        server._jobs.update(saved)


# --------------------------------------------------------------------------- 02#5, 02#6


@pytest.fixture
def backup_root(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    (tmp_path / "workspaces" / "st-1").mkdir(parents=True, exist_ok=True)
    (tmp_path / "workspaces" / "st-1" / "note.txt").write_text("hello", encoding="utf-8")
    yield tmp_path
    get_project_root.cache_clear()
    clear_paths_cache()


def test_two_backups_in_the_same_second_are_two_files(backup_root) -> None:
    """02#5: the second backup must not overwrite the first."""
    from docking_pro.api.backup_routes import create_projects_backup

    first = create_projects_backup(None)
    second = create_projects_backup(None)
    assert first != second, "both backups wrote the same path"
    assert first.is_file() and second.is_file()
    for path in (first, second):
        with zipfile.ZipFile(path) as archive:
            assert archive.testzip() is None, f"{path.name} is not a valid zip"


def test_scoped_and_unscoped_backups_do_not_share_a_path(backup_root) -> None:
    """02#5: a station-scoped caller must never be served the install-wide zip."""
    from docking_pro.api.backup_routes import create_projects_backup

    scoped = create_projects_backup({"st-1"})
    everything = create_projects_backup(None)
    assert scoped != everything


def test_failed_backup_is_not_reported_as_a_backup(backup_root, monkeypatch) -> None:
    """02#6: a partial zip must not be presented as the latest good backup."""
    import zipfile as zipfile_module

    from docking_pro.api import backup_routes

    original_write = zipfile_module.ZipFile.write

    def exploding_write(self, filename, *args, **kwargs):
        raise OSError("No space left on device")

    monkeypatch.setattr(zipfile_module.ZipFile, "write", exploding_write)
    with pytest.raises(OSError):
        backup_routes.create_projects_backup(None)
    monkeypatch.setattr(zipfile_module.ZipFile, "write", original_write)

    status = backup_routes.last_backup_status()
    assert status["exists"] is False, "a failed backup was reported as a backup"
    leftovers = list((backup_root / "backups").glob("*"))
    assert not [path for path in leftovers if path.name.endswith(".partial")], leftovers


def test_old_backups_are_pruned(backup_root, monkeypatch) -> None:
    """02#6: backups must not grow without bound."""
    from docking_pro.api.backup_routes import backup_dir, create_projects_backup

    monkeypatch.setenv("DOCKING_PRO_BACKUP_RETENTION", "3")
    made = [create_projects_backup(None) for _ in range(6)]
    remaining = sorted(backup_dir().glob("arene-projects-*.zip"))
    assert len(remaining) == 3, f"retention ignored: {[p.name for p in remaining]}"
    assert made[-1].is_file(), "the newest backup was pruned"


def test_backups_are_kept_by_default(backup_root, monkeypatch) -> None:
    """Pruning is opt-in: nothing is deleted unless an admin asks for it.

    PR #7 brings a time-based retention model with legal holds and a compliance
    gate; a count-based sweep here cannot see any of it, so this change must not
    be the one that starts deleting an install's backups.
    """
    from docking_pro.api.backup_routes import backup_dir, create_projects_backup

    monkeypatch.delenv("DOCKING_PRO_BACKUP_RETENTION", raising=False)
    for _ in range(4):
        create_projects_backup(None)
    remaining = sorted(backup_dir().glob("arene-projects-*.zip"))
    assert len(remaining) == 4, f"a backup was deleted without being asked: {remaining}"


def test_backup_status_reports_what_the_backup_covers(backup_root) -> None:
    """02#6: a station-scoped backup is not an install backup."""
    from docking_pro.api.backup_routes import create_projects_backup, last_backup_status

    create_projects_backup({"st-1"})
    status = last_backup_status()
    assert status["scope"] == "stations"
    assert status["stations"] == ["st-1"]

    create_projects_backup(None)
    assert last_backup_status()["scope"] == "all"


def test_two_backups_that_tie_on_mtime_report_the_newer_one(backup_root) -> None:
    """The long-standing flake in the test above, pinned.

    ``last_backup_status`` picked the newest zip with a strict ``>`` on
    ``st_mtime``. Two backups written inside one filesystem timestamp tick tie,
    and the comparison then keeps whichever ``glob`` yielded first - so the scope
    reported for "the latest backup" was decided by directory order. The names
    carry a random suffix (02#5), so that order is not creation order and the
    answer was not even reproducible run to run.

    It hardly ever fires where mtimes are sub-second, which is why this lived as
    an intermittent failure rather than a bug report. The tie is forced here
    instead of waited for.
    """
    from docking_pro.api.backup_routes import create_projects_backup, last_backup_status

    first = create_projects_backup({"st-1"})
    second = create_projects_backup(None)
    os.utime(first, ns=(second.stat().st_atime_ns, second.stat().st_mtime_ns))
    assert first.stat().st_mtime_ns == second.stat().st_mtime_ns, "the fixture failed to tie"

    status = last_backup_status()
    assert status["filename"] == second.name, (
        "a tie reported the older backup: "
        f"{status['filename']} rather than {second.name}"
    )
    assert status["scope"] == "all"


@pytest.mark.parametrize("sidecar_names_the_first", [True, False])
def test_a_tie_is_broken_by_the_sidecar_not_by_name_or_directory_order(
    backup_root, sidecar_names_the_first: bool
) -> None:
    """Isolates the sidecar key from the other two things that could decide a tie.

    Both parameters matter, and each one kills a different wrong implementation:

    * ``True`` - the sidecar names the zip that sorts **first**, so breaking the
      tie by filename (which would take the larger name) picks the other one.
    * ``False`` - the sidecar names the zip that sorts **last**, so breaking the
      tie by directory order (which is what the old strict ``>`` did, keeping
      whichever ``glob`` yielded first) picks the other one.

    Either case alone can pass against one of those two mistakes by luck; the
    pair cannot pass against either.
    """
    import json

    from docking_pro.api.backup_routes import backup_dir, last_backup_status

    folder = backup_dir()
    folder.mkdir(parents=True, exist_ok=True)
    sorts_first = folder / "arene-projects-20260101_000000-aaaaaaaa.zip"
    sorts_last = folder / "arene-projects-20260101_000000-zzzzzzzz.zip"
    for path in (sorts_first, sorts_last):
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("note.txt", "hello")
    os.utime(sorts_last, ns=(sorts_first.stat().st_atime_ns, sorts_first.stat().st_mtime_ns))
    assert sorts_first.stat().st_mtime_ns == sorts_last.stat().st_mtime_ns, "fixture failed to tie"
    assert sorts_first.name < sorts_last.name, "the fixture no longer orders these by name"

    described = sorts_first if sidecar_names_the_first else sorts_last
    (folder / "last_backup.json").write_text(
        json.dumps({"filename": described.name, "scope": "stations", "stations": ["st-1"]}),
        encoding="utf-8",
    )

    status = last_backup_status()
    assert status["filename"] == described.name, (
        "the tie was decided by name or directory order rather than by the sidecar: got "
        f"{status['filename']}, expected {described.name}"
    )
    assert status["scope"] == "stations"
    assert status["stations"] == ["st-1"]


# --------------------------------------------------------------------------- 03#9


def test_sdf_export_refuses_an_unbounded_request(monkeypatch, tmp_path) -> None:
    """03#9: a request for more poses than the cap is refused, not attempted."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    monkeypatch.setenv("DOCKING_PRO_SDF_MAX_POSES", "100")
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    client = TestClient(app)

    created = client.post("/stations", json={"name": "Caps", "description": "t"}, headers=HEADERS)
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]

    response = client.get(
        f"/stations/{station_id}/exports/poses.sdf",
        params={"top_n": 10000, "poses_per_ligand": 5},
        headers=HEADERS,
    )
    assert response.status_code == 413, response.text
    assert "limit is 100" in response.json()["detail"].lower()


def test_sdf_pose_cap_is_configurable(monkeypatch) -> None:
    from docking_pro.api import results_export_routes

    monkeypatch.delenv("DOCKING_PRO_SDF_MAX_POSES", raising=False)
    assert results_export_routes._sdf_pose_cap() == 5000
    monkeypatch.setenv("DOCKING_PRO_SDF_MAX_POSES", "42")
    assert results_export_routes._sdf_pose_cap() == 42


# --------------------------------------------------------------------------- 03#10


def test_station_export_streams_files_instead_of_reading_them(tmp_path, monkeypatch) -> None:
    """11#15: the archive must be written from disk, not assembled in memory."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    from docking_pro.workflow import station_io
    from docking_pro.workspace.manager import create_station, delete_station

    station_id = create_station("ExportStream")
    try:
        root = station_io.station_root(station_id)
        (root / "results").mkdir(parents=True, exist_ok=True)
        (root / "results" / "big.pdbqt").write_bytes(b"ATOM\n" * 1000)

        real_payload = station_io._read_export_payload

        def payload_guard(path: Path) -> bytes:
            if not station_io._needs_sanitizing(path):
                raise AssertionError(f"{path.name} was read into memory instead of streamed")
            return real_payload(path)

        monkeypatch.setattr(station_io, "_read_export_payload", payload_guard)

        dest = tmp_path / "out" / "station.zip"
        station_io.export_station_zip_to_path(station_id, dest)
        assert dest.is_file()
        with zipfile.ZipFile(dest) as archive:
            names = archive.namelist()
            assert "station_manifest.yaml" in names
            assert any(name.endswith("big.pdbqt") for name in names)
            assert archive.testzip() is None
    finally:
        delete_station(station_id)
        get_project_root.cache_clear()
        clear_paths_cache()


def test_a_download_no_longer_writes_a_copy_into_the_station(tmp_path, monkeypatch) -> None:
    """03#10: every export download used to write a second, permanent copy into
    workspaces/<station>/results/exports/, and nothing ever deleted one. Capping
    it was the other option; not writing it is what was chosen."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    client = TestClient(app)
    created = client.post("/stations", json={"name": "NoCopy", "description": "t"}, headers=HEADERS)
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]

    frame = pd.DataFrame(
        [{"Ligand_ID": "aspirin", "Target": "EGFR", "Docking_Score_kcal_mol": -8.1}]
    )
    with patch("docking_pro.export.report_export.build_export_dataframe", return_value=frame):
        response = client.get(f"/stations/{station_id}/exports/report.csv", headers=HEADERS)

    assert response.status_code == 200, response.text
    assert b"aspirin" in response.content, "the download itself must still work"
    assert "X-Arene-Export-Path" not in response.headers, (
        "the header announcing a project copy must go with the copy"
    )
    assert response.headers.get("X-Arene-Export-Filename"), "the filename header stays"

    exports = tmp_path / "workspaces" / station_id / "results" / "exports"
    written = sorted(path.name for path in exports.iterdir()) if exports.exists() else []
    assert written == [], f"a copy was still written: {written}"


def test_an_explicit_save_still_writes_into_the_exports_folder(tmp_path, monkeypatch) -> None:
    """Only the automatic copy stops. The Streamlit export panel writes into the
    same folder on an explicit Save, which is a feature and must survive: the
    directory and its helper are not what was removed."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "SaveStation")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    from docking_pro.ui.components.export_panel import export_output_dir

    out_dir = export_output_dir()
    assert out_dir.is_dir()
    (out_dir / "saved_by_the_user.csv").write_bytes(b"ligand\naspirin\n")
    assert (out_dir / "saved_by_the_user.csv").is_file()


def test_backup_pruning_is_not_defeated_by_a_timestamp_tie(tmp_path, monkeypatch) -> None:
    """The tie fix covered both pruners, and the export one has gone with the
    export copy. This keeps the backup half covered: zips written in the same
    instant tie on mtime, and the file being kept must not consume a slot in the
    delete slice, or the sweep does nothing at all."""
    monkeypatch.setenv("DOCKING_PRO_BACKUP_RETENTION", "2")
    from docking_pro.api.backup_routes import _prune_old_backups

    dest = tmp_path / "backups"
    dest.mkdir(parents=True, exist_ok=True)
    for index in range(4):
        (dest / f"arene-projects-2026121{index}-120000.zip").write_bytes(b"zip")
    keep = dest / "arene-projects-20261219-120000.zip"
    keep.write_bytes(b"newest")
    for path in dest.iterdir():
        os.utime(path, (1_700_000_000, 1_700_000_000))  # every zip ties

    _prune_old_backups(dest, keep)

    remaining = sorted(path.name for path in dest.glob("arene-projects-*.zip"))
    assert keep.name in remaining, "the file being kept was deleted"
    assert len(remaining) == 2, remaining


def test_retention_would_reach_the_launcher_s_own_zips(backup_root, monkeypatch) -> None:
    """Why the default is 0: the hand-run backup-projects scripts write the same
    name into the same folder, so a count cap deletes files this application
    never wrote. Pinned as a test because the glob cannot tell them apart and a
    future reader will otherwise trust the old docstring."""
    from docking_pro.api.backup_routes import backup_dir, create_projects_backup

    monkeypatch.delenv("DOCKING_PRO_BACKUP_RETENTION", raising=False)
    folder = backup_dir()
    # What backup-projects.bat:14 / backup-projects.sh:8 write: no uuid suffix.
    launcher_zip = folder / "arene-projects-20260101_120000.zip"
    launcher_zip.write_bytes(b"PK\x05\x06" + b"\x00" * 18)

    for _ in range(3):
        create_projects_backup(None)
    assert launcher_zip.is_file(), "the default must not touch the launcher's zip"

    monkeypatch.setenv("DOCKING_PRO_BACKUP_RETENTION", "1")
    create_projects_backup(None)
    assert not launcher_zip.exists(), (
        "if this ever passes, the pruner has learned to tell the two writers "
        "apart and the warning on _DEFAULT_BACKUP_RETENTION can be softened"
    )


