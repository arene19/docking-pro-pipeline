"""Regression coverage for the 1.0.2.1 laptop-overlay port (P/M items)."""

from __future__ import annotations

import os
import time
from urllib.parse import quote
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from docking_pro.pipeline.docking_engine import (
    DockingResult,
    _pose_belongs_to_current_batch,
    _recover_completed_vina_rows,
    write_and_trim_vina_poses,
)
from docking_pro.pipeline.gnina_engine import (
    _recover_gnina_timeout_partial,
    gnina_job_succeeded,
)
from docking_pro.workflow.pre_dock_filter import _pains_catalog


def _vina_remark_pdbqt(path: Path, *scores: float) -> Path:
    models = []
    for score in scores:
        models.append(f"MODEL 1\nREMARK VINA RESULT: {score} 0.0 0.0\nENDMDL\n")
    path.write_text("".join(models), encoding="utf-8")
    return path


def test_stale_vina_remark_is_not_recovered_when_stamped(tmp_path: Path) -> None:
    leftover = _vina_remark_pdbqt(tmp_path / "old.pdbqt", -9.9)
    aged = time.time() - 120
    os.utime(leftover, (aged, aged))
    rows = _recover_completed_vina_rows(
        [{"ligand_name": "old", "output_pdbqt": str(leftover)}],
        "T",
        "timeout",
        batch_started_at=time.time(),
    )
    assert rows[0]["success"] is False


def test_recover_uses_min_affinity_and_trims_energy_window(tmp_path: Path) -> None:
    pose = tmp_path / "done.pdbqt"
    pose.write_text(
        "MODEL 1\nREMARK VINA RESULT: -6.0 0.0 0.0\nENDMDL\n"
        "MODEL 2\nREMARK VINA RESULT: -8.4 0.0 0.0\nENDMDL\n"
        "MODEL 3\nREMARK VINA RESULT: -4.0 0.0 0.0\nENDMDL\n",
        encoding="utf-8",
    )
    rows = _recover_completed_vina_rows(
        [{"ligand_name": "done", "output_pdbqt": str(pose)}],
        "T",
        "timeout",
        batch_started_at=pose.stat().st_mtime,
        energy_range=3.0,
        scoring_engine="vina",
        docking_mode_used="FLEX",
    )
    row = rows[0]
    assert row["success"] is True
    assert row["best_affinity"] == pytest.approx(-8.4)
    assert row["all_affinities"] == pytest.approx([-6.0, -8.4])
    assert row["scoring_engine"] == "vina"
    assert row["docking_mode_used"] == "FLEX"
    kept = pose.read_text(encoding="utf-8")
    assert "REMARK VINA RESULT: -8.4" in kept
    assert "REMARK VINA RESULT: -6.0" in kept
    assert "REMARK VINA RESULT: -4.0" not in kept


def test_write_and_trim_success_requires_energy_window(tmp_path: Path) -> None:
    class _FakeVina:
        def write_poses(self, path, n_poses, overwrite=True):
            Path(path).write_text("MODEL 1\nENDMDL\n", encoding="utf-8")

    kept = write_and_trim_vina_poses(_FakeVina(), tmp_path / "out.pdbqt", [], 3.0, 9)
    assert kept == []
    result = DockingResult(
        ligand_name="x",
        target_name="t",
        best_affinity=float("inf"),
        all_affinities=kept,
        success=bool(kept),
    )
    assert result.success is False


def test_gnina_cnn_zero_is_a_real_score() -> None:
    assert gnina_job_succeeded(
        pose_exists=True,
        affinities=[],
        best_cnn_score=0.0,
        best_cnn_affinity=None,
    )
    assert not gnina_job_succeeded(
        pose_exists=True,
        affinities=[],
        best_cnn_score=None,
        best_cnn_affinity=None,
    )


def test_gnina_timeout_keeps_this_invocation_pose_only(tmp_path: Path) -> None:
    leftover = tmp_path / "old.pdbqt"
    leftover.write_text(
        "MODEL 1\nREMARK VINA RESULT: -7.2 0.0 0.0\nREMARK CNNscore 0.91\n",
        encoding="utf-8",
    )
    aged = time.time() - 120
    os.utime(leftover, (aged, aged))
    result = DockingResult("lig", "t", float("inf"), scoring_engine="gnina")
    _recover_gnina_timeout_partial(result, str(leftover), "", 3.0, time.time(), 30)
    assert result.success is False

    fresh = tmp_path / "fresh.pdbqt"
    fresh.write_text(
        "MODEL 1\nREMARK VINA RESULT: -7.2 0.0 0.0\nREMARK CNNscore 0.91\n",
        encoding="utf-8",
    )
    started = fresh.stat().st_mtime
    result2 = DockingResult("lig", "t", float("inf"), scoring_engine="gnina")
    _recover_gnina_timeout_partial(result2, str(fresh), "", 3.0, started, 30)
    assert result2.success is True
    assert result2.best_cnn_score == pytest.approx(0.91)


def test_pose_belongs_to_current_batch_slop(tmp_path: Path) -> None:
    path = tmp_path / "p.pdbqt"
    path.write_text("x", encoding="utf-8")
    started = path.stat().st_mtime
    assert _pose_belongs_to_current_batch(path, started)
    assert _pose_belongs_to_current_batch(path, None)


def test_pains_catalog_is_cached() -> None:
    first = _pains_catalog()
    second = _pains_catalog()
    assert first is second


def test_finalize_run_manifest_cleans_vina_maps(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, set_active_station
    from docking_pro.workflow.run_manager import (
        begin_run_tracking,
        create_run_folder,
        finalize_run_manifest,
    )
    from docking_pro.workspace.manager import create_station, delete_station

    clear_paths_cache()
    station_id = create_station("MapsCleanup")
    set_active_station(station_id)
    try:
        from docking_pro.paths import rel

        maps = rel("results", "vina_maps", "target")
        maps.mkdir(parents=True)
        (maps / "junk.map").write_text("x", encoding="utf-8")
        config = {"project_name": "Test", "ligands": {}, "receptors": {}}
        run_dir = create_run_folder("Test", config)
        started = begin_run_tracking(run_dir, config)
        finalize_run_manifest(run_dir, config, {}, status="completed", started_at=started)
        assert not (maps / "junk.map").exists()
    finally:
        set_active_station(None)
        delete_station(station_id)


def test_sweep_keeps_live_lock_owner(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, set_active_station
    from docking_pro.workflow.run_manager import sweep_stale_in_progress_runs
    from docking_pro.workspace.manager import create_station, delete_station

    clear_paths_cache()
    station_id = create_station("SweepKeep")
    set_active_station(station_id)
    try:
        from docking_pro.paths import rel

        live = rel("runs") / "run_live"
        ghost = rel("runs") / "run_ghost"
        for folder, started in (
            (live, "2020-01-01T00:00:00+00:00"),
            (ghost, "2020-01-01T00:00:00+00:00"),
        ):
            folder.mkdir(parents=True)
            (folder / "manifest.json").write_text(
                '{"status": "in_progress", "started_at": "%s"}' % started,
                encoding="utf-8",
            )
        recovered = sweep_stale_in_progress_runs(stale_after_seconds=0, keep_run_id="run_live")
        assert "run_ghost" in recovered
        assert "run_live" not in recovered
        import json

        assert json.loads((live / "manifest.json").read_text())["status"] == "in_progress"
        assert json.loads((ghost / "manifest.json").read_text())["status"] == "failed"
    finally:
        set_active_station(None)
        delete_station(station_id)


def test_execute_job_does_not_mark_running_before_inner_try(
    tmp_path: Path, monkeypatch
) -> None:
    from docking_pro.api import server as api_server

    job_id = "job-pre-try"
    cfg = tmp_path / "job.yaml"
    cfg.write_text("project_name: test\n", encoding="utf-8")
    api_server._jobs[job_id] = {"job_id": job_id, "status": "queued"}
    stored: list[dict] = []

    def _store(_job_id: str, job: dict) -> None:
        stored.append(dict(job))

    monkeypatch.setattr(api_server, "upsert_job", _store)
    monkeypatch.setattr(api_server, "store_get_job", lambda _job_id: None)

    def _boom(_station_id):
        raise RuntimeError("station context failed")

    monkeypatch.setattr("docking_pro.paths.active_station_context", _boom)
    try:
        with pytest.raises(RuntimeError, match="station context failed"):
            api_server._execute_job(job_id, str(cfg), SimpleNamespace(), "demo")
        job = api_server._jobs[job_id]
        assert job.get("status") != "running"
        assert not any(str(item.get("status", "")) == "running" for item in stored)
    finally:
        api_server._jobs.pop(job_id, None)


def test_worker_loop_marks_job_failed_on_execute_exception(
    tmp_path: Path, monkeypatch
) -> None:
    from docking_pro.api import server as api_server

    job_id = "job-worker-boom"
    cfg = tmp_path / "job.yaml"
    cfg.write_text("project_name: test\n", encoding="utf-8")
    api_server._jobs[job_id] = {"job_id": job_id, "status": "queued"}
    monkeypatch.setattr(api_server, "upsert_job", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        api_server,
        "_execute_job",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("worker exploded")),
    )
    previous_shutdown = api_server._api_shutdown_requested
    previous_queue = api_server._job_queue
    api_server._api_shutdown_requested = False
    api_server._job_queue = api_server._FairJobQueue()
    try:
        api_server._job_queue.put(
            (job_id, str(cfg), SimpleNamespace(), "demo"),
            "demo",
        )
        api_server._job_queue.request_shutdown()
        api_server._worker_loop()
        job = api_server._jobs[job_id]
        assert job["status"] == "failed"
        assert "worker exploded" in str(job.get("error", ""))
        assert job.get("completed_at")
    finally:
        api_server._api_shutdown_requested = previous_shutdown
        api_server._job_queue = previous_queue
        api_server._jobs.pop(job_id, None)
        api_server._current_job_id = None


def _stub_station_guard(module, monkeypatch) -> None:
    monkeypatch.setattr(module, "_station_guard", lambda station_id, _caller: station_id)
    monkeypatch.setattr(module, "assert_station_id_required", lambda _caller, _station_id: None)
    monkeypatch.setattr(module, "assert_station_access", lambda _caller, _station_id: None)


def test_vs_metrics_upload_above_csv_cap_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient

    from docking_pro.api import results_export_routes
    from docking_pro.licensing.rbac import Role

    _stub_station_guard(results_export_routes, monkeypatch)
    monkeypatch.setattr(results_export_routes, "batch_csv_max_bytes", lambda: 64)
    caller = SimpleNamespace(
        email="chemist@lab.edu",
        role=Role.CHEMIST,
        granted_station_ids=frozenset({"mine"}),
        rbac_enforced=True,
    )
    router = APIRouter()
    results_export_routes.register_results_export_routes(router, auth_fn=lambda _key: caller)
    app = FastAPI()
    app.include_router(router)
    oversized = b"ligand,score,label\n" + b"x,1,1\n" * 20
    assert len(oversized) > 64
    response = TestClient(app).post(
        "/stations/mine/results/vs-metrics",
        headers={"X-API-Key": "chemist-key"},
        files={"file": ("labels.csv", oversized, "text/csv")},
    )
    assert response.status_code in {413, 400}
    assert response.status_code != 200


def test_no_export_data_forbidden_on_methods_poses_and_export_zip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient

    from docking_pro.api import results_export_routes
    from docking_pro.licensing.rbac import Permission, Role, has_permission

    _stub_station_guard(results_export_routes, monkeypatch)
    real = has_permission

    def _patched(role, permission):
        if permission == Permission.EXPORT_DATA:
            return False
        return real(role, permission)

    monkeypatch.setattr("docking_pro.api.auth.has_permission", _patched)
    caller = SimpleNamespace(
        email="chemist@lab.edu",
        role=Role.CHEMIST,
        granted_station_ids=frozenset({"mine"}),
        rbac_enforced=True,
    )
    router = APIRouter()
    results_export_routes.register_results_export_routes(router, auth_fn=lambda _key: caller)
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    headers = {"X-API-Key": "chemist-key"}
    for url in (
        "/stations/mine/exports/methods.txt",
        "/stations/mine/exports/methods.txt/download",
        "/stations/mine/poses/target/lig_docked/pdb",
        "/stations/mine/poses/target/lig_docked/pdbqt",
        "/stations/mine/export.zip",
        "/stations/mine/results/overview",
    ):
        response = client.get(url, headers=headers)
        assert response.status_code == 403, url


def test_tautomer_apply_rejects_path_name_and_invalid_smiles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient

    from docking_pro.api import setup_ligands_routes
    from docking_pro.licensing.rbac import Role

    saved: dict = {"ligands": {}}
    _stub_station_guard(setup_ligands_routes, monkeypatch)
    monkeypatch.setattr(setup_ligands_routes, "active_station_context", lambda _sid: nullcontext())
    monkeypatch.setattr(setup_ligands_routes, "clear_paths_cache", lambda: None)
    monkeypatch.setattr(setup_ligands_routes, "_load_master", lambda _sid: saved)
    monkeypatch.setattr(
        setup_ligands_routes, "_save_master", lambda master, station_id: saved.update(master)
    )
    monkeypatch.setattr(
        setup_ligands_routes,
        "get_tier_manager",
        lambda: SimpleNamespace(is_feature_enabled=lambda _feature: True),
    )
    caller = SimpleNamespace(
        email="chemist@lab.edu",
        role=Role.CHEMIST,
        granted_station_ids=frozenset({"mine"}),
        rbac_enforced=True,
    )
    router = APIRouter()
    setup_ligands_routes.register_setup_ligands_routes(router, auth_fn=lambda _key: caller)
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    headers = {"X-API-Key": "chemist-key"}
    evil = client.post(
        "/stations/mine/ligands/chemistry/tautomers/apply",
        headers=headers,
        json={"rows": [{"name": "../evil", "smiles": "CCO"}]},
    )
    assert evil.status_code == 400
    assert "../evil" not in (saved.get("ligands") or {})
    invalid = client.post(
        "/stations/mine/ligands/chemistry/tautomers/apply",
        headers=headers,
        json={"rows": [{"name": "bad_smi", "smiles": "not-a-smiles("}]},
    )
    assert invalid.status_code == 400
    assert "bad_smi" not in (saved.get("ligands") or {})


def test_spa_fallback_rejects_absolute_host_files(tmp_path: Path, monkeypatch) -> None:
    dist = tmp_path / "web" / "dist"
    dist.mkdir(parents=True)
    (dist / "index.html").write_text("<html>spa-shell</html>", encoding="utf-8")
    secret = tmp_path / "secret.txt"
    secret.write_text("host-secret", encoding="utf-8")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from docking_pro.api.react_static import mount_react_static

    app = FastAPI()
    mount_react_static(app)
    client = TestClient(app)
    encoded = quote(str(secret.resolve()), safe="")
    response = client.get(f"/app/{encoded}")
    assert response.status_code == 200
    assert "host-secret" not in response.text
    assert "spa-shell" in response.text


def test_non_admin_backup_excludes_other_station(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.api.backup_routes import backup_station_scope, create_projects_backup
    from docking_pro.licensing.rbac import Role
    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.workspace.manager import create_station, delete_station

    get_project_root.cache_clear()
    clear_paths_cache()
    mine = create_station("Mine")
    other = create_station("Other")
    try:
        (tmp_path / "workspaces" / mine / "note.txt").write_text("mine", encoding="utf-8")
        (tmp_path / "workspaces" / other / "note.txt").write_text("other", encoding="utf-8")
        caller = SimpleNamespace(
            email="chemist@lab.edu",
            role=Role.CHEMIST,
            granted_station_ids=frozenset({mine}),
            rbac_enforced=True,
        )
        monkeypatch.setattr(
            "docking_pro.db.workspace_db.list_granted_station_ids",
            lambda _email: [mine],
        )
        from docking_pro.workspace.manager import list_stations

        scope = backup_station_scope(caller, list_stations())
        assert scope == {mine}
        dest = create_projects_backup(scope)
        names = ZipFile(dest).namelist()
        assert any(mine in name for name in names)
        assert not any(other in name for name in names)
    finally:
        delete_station(mine)
        delete_station(other)


def test_sdk_requests_pin() -> None:
    text = (Path(__file__).resolve().parents[1] / "sdk" / "python" / "pyproject.toml").read_text(
        encoding="utf-8"
    )
    assert "requests==2.33.1" in text
    assert "requests>=2.28" not in text


def test_looks_like_gnina_gpu_error_ignores_bare_device_words() -> None:
    from docking_pro.pipeline.gnina_engine import looks_like_gnina_gpu_error

    assert looks_like_gnina_gpu_error("CUDA out of memory on device 0")
    assert not looks_like_gnina_gpu_error("ligand failed on this device grid")


def test_audit_csv_export_keeps_user_source() -> None:
    """KNOWN-PROBLEMS #52: the CSV export must carry whether the name was verified."""
    from docking_pro.compliance.audit_events import _records_to_csv_bytes

    out = _records_to_csv_bytes(
        [{"recorded_at": "t", "event_type": "e", "user": "u", "user_source": "authenticated", "detail": {}}]
    ).decode("utf-8")
    header, row = out.strip().splitlines()[:2]
    assert "user_source" in header.split(",")
    assert "authenticated" in row
