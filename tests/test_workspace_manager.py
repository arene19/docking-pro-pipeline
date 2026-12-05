"""Tests for Docking Station workspace manager."""

import pytest

from docking_pro.paths import clear_paths_cache, get_active_station, rel, set_active_station
from docking_pro.workspace.manager import (
    create_station,
    delete_station,
    list_stations,
    load_station_config,
    load_station_meta,
    sanitize_station_id,
    save_station_config,
    save_station_meta,
    station_exists,
    validate_station_id,
)


def test_sanitize_station_id():
    assert sanitize_station_id("VKORC1 Screening") == "VKORC1_Screening"
    assert sanitize_station_id("  ") == "Station"


def test_create_list_delete_station(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    set_active_station(None)

    station_id = create_station("Test Project", "Demo station")
    assert station_id == "Test_Project"
    assert station_exists(station_id)
    assert (tmp_path / "workspaces" / station_id / "station.yaml").exists()
    assert (tmp_path / "workspaces" / station_id / "config.yaml").exists()

    stations = list_stations()
    assert len(stations) == 1
    assert stations[0]["name"] == "Test Project"

    config = load_station_config(station_id)
    assert "docking_params" in config

    delete_station(station_id)
    assert not station_exists(station_id)


def test_delete_station_refuses_when_pipeline_lock_active(monkeypatch, tmp_path) -> None:
    """N-004: locked station delete must raise StationBusyError."""
    import os

    from docking_pro.pipeline.run_lock import acquire_lock, release_lock
    from docking_pro.workspace.manager import StationBusyError

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    set_active_station(None)

    station_id = create_station("Busy Station")
    set_active_station(station_id)
    acquire_lock(os.getpid(), station_id, run_id="run_busy")
    try:
        with pytest.raises(StationBusyError, match="Pipeline already running"):
            delete_station(station_id)
        assert station_exists(station_id)
    finally:
        release_lock(os.getpid())
        set_active_station(None)
        delete_station(station_id)


def test_submitted_stub_cloud_job_does_not_block_station_delete(monkeypatch, tmp_path) -> None:
    """Failed local cloud stubs (AWS/Slurm unavailable) are terminal, not active."""
    import json

    from docking_pro.workspace.manager import station_delete_blockers

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    set_active_station(None)

    station_id = create_station("Stub Cloud")
    jobs_dir = tmp_path / "workspaces" / station_id / "results" / "cloud_jobs"
    jobs_dir.mkdir(parents=True)
    (jobs_dir / "batch_stub_aws.json").write_text(
        json.dumps(
            {
                "job_id": "batch_stub_aws",
                "backend": "aws",
                "status": "submitted_stub",
                "message": "AWS Batch is not configured.",
            }
        ),
        encoding="utf-8",
    )

    assert station_delete_blockers(station_id) == []
    delete_station(station_id)
    assert not station_exists(station_id)


def test_submitted_cloud_job_blocks_station_delete(monkeypatch, tmp_path) -> None:
    """A real submitted cloud batch job must block station deletion."""
    import json

    from docking_pro.workspace.manager import StationBusyError, station_delete_blockers

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    set_active_station(None)

    station_id = create_station("Live Cloud")
    jobs_dir = tmp_path / "workspaces" / station_id / "results" / "cloud_jobs"
    jobs_dir.mkdir(parents=True)
    (jobs_dir / "batch_live_aws.json").write_text(
        json.dumps(
            {
                "job_id": "batch_live_aws",
                "backend": "aws",
                "status": "submitted",
                "aws_job_id": "aws-123",
            }
        ),
        encoding="utf-8",
    )

    blockers = station_delete_blockers(station_id)
    assert any("cloud batch" in b.lower() for b in blockers)
    with pytest.raises(StationBusyError, match="cloud batch"):
        delete_station(station_id)
    assert station_exists(station_id)


def test_create_station_suggests_alternate_on_collision(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()

    create_station("Collision Test")
    with pytest.raises(ValueError, match="Try 'Collision_Test_"):
        create_station("Collision Test")


def test_delete_station_cascades_team_db(monkeypatch, tmp_path) -> None:
    from docking_pro.db.workspace_db import (
        grant_station_access,
        init_team_db,
        list_station_grants,
        list_team_runs,
        upsert_run_record,
    )

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    init_team_db()

    station_id = create_station("Cascade Test")
    grant_station_access("chemist@example.com", station_id, granted_by="admin@example.com")
    upsert_run_record(
        run_id="run_cascade",
        station_id=station_id,
        user_id="chemist@example.com",
        project_name="Cascade run",
        status="completed",
        manifest_path=f"runs/run_cascade/manifest.json",
    )

    delete_station(station_id)

    assert list_station_grants(station_id=station_id) == []
    rows = list_team_runs(station_id=station_id, limit=10)
    assert rows == []
    assert not station_exists(station_id)



def test_station_scoped_paths(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()

    station_id = create_station("Path Test")
    set_active_station(station_id)

    results_path = rel("results", "docked_poses")
    assert results_path == tmp_path / "workspaces" / station_id / "results" / "docked_poses"
    assert get_active_station() == station_id

    config = {"project_name": "Updated", "docking_params": {"exhaustiveness": 8}, "receptors": {}, "ligands": {}}
    save_station_config(station_id, config)
    loaded = load_station_config(station_id)
    assert loaded["docking_params"]["exhaustiveness"] == 8

    set_active_station(None)
    clear_paths_cache()


def test_validate_station_id_rejects_traversal() -> None:
    with pytest.raises(ValueError):
        validate_station_id("../../escape")


@pytest.mark.parametrize(
    "bad_id",
    [
        "../../escape",
        "foo/../OtherStation",
        "..",
        "a/b",
        "a\\b",
        "",
        "   ",
        "a/../../../etc",
    ],
)
def test_validate_station_id_rejects_various_traversals(bad_id: str) -> None:
    with pytest.raises(ValueError):
        validate_station_id(bad_id)


def test_delete_station_rejects_traversal_and_does_not_escape(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    set_active_station(None)

    victim_id = create_station("Victim")
    assert station_exists(victim_id)

    with pytest.raises(ValueError):
        delete_station(f"foo/../{victim_id}")
    with pytest.raises(ValueError):
        delete_station("../escape")

    # The victim station must survive, and nothing must have been created/removed
    # outside the workspaces/ tree.
    assert station_exists(victim_id)
    assert not (tmp_path / "escape").exists()

    delete_station(victim_id)
    assert not station_exists(victim_id)


def test_load_save_station_meta_and_config_reject_traversal(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    set_active_station(None)

    for bad_id in ("../escape", "foo/../OtherStation"):
        with pytest.raises(ValueError):
            load_station_meta(bad_id)
        with pytest.raises(ValueError):
            save_station_meta(bad_id, {"name": "x"})
        with pytest.raises(ValueError):
            load_station_config(bad_id)
        with pytest.raises(ValueError):
            save_station_config(bad_id, {})

    assert not (tmp_path / "escape").exists()
    assert not (tmp_path / "OtherStation").exists()


def test_load_demo_project_rejects_traversal_and_cannot_escape_workspaces(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    set_active_station(None)

    from docking_pro.workspace.demo_loader import is_demo_station, load_demo_project

    for bad_id in ("../../escape_demo", "foo/../OtherStation"):
        with pytest.raises(ValueError):
            load_demo_project(bad_id)
        # is_demo_station must fail closed on invalid ids rather than raising.
        assert is_demo_station(bad_id) is False

    assert not (tmp_path / "escape_demo").exists()
    assert not (tmp_path / "OtherStation").exists()
    assert not (tmp_path.parent / "escape_demo").exists()


def test_is_demo_station_uses_explicit_flag_not_name_heuristic(monkeypatch, tmp_path):
    from pathlib import Path

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    set_active_station(None)

    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"))

    from docking_pro.workspace.demo_loader import is_demo_station, load_demo_project

    # A station whose name happens to contain "demo" must NOT be flagged just
    # because of its name — only load_demo_project() should set the flag.
    demo_named_id = create_station("Demo Sounding Name")
    assert is_demo_station(demo_named_id) is False

    load_demo_project(demo_named_id, include_sample_results=False)
    assert is_demo_station(demo_named_id) is True

    non_demo_id = create_station("Regular Project")
    assert is_demo_station(non_demo_id) is False


def test_load_demo_project_uses_target_station_not_active_station(monkeypatch, tmp_path) -> None:
    from pathlib import Path

    from docking_pro.workspace.demo_loader import load_demo_project

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    set_active_station(None)

    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")

    pack = tmp_path / "data" / "examples" / "sample_report_pack" / "plots"
    pack.mkdir(parents=True)
    marker = pack / "demo_marker.txt"
    marker.write_text("demo-only", encoding="utf-8")

    target_id = create_station("Target Station")
    other_id = create_station("Other Station")
    set_active_station(other_id)

    load_demo_project(target_id, include_sample_results=True)

    target_marker = tmp_path / "workspaces" / target_id / "results" / "plots" / "demo_marker.txt"
    other_marker = tmp_path / "workspaces" / other_id / "results" / "plots" / "demo_marker.txt"
    root_marker = tmp_path / "results" / "plots" / "demo_marker.txt"

    assert target_marker.is_file()
    assert not other_marker.exists()
    assert not root_marker.exists()

    set_active_station(None)


def test_list_team_runs_requires_scope(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import init_team_db, list_team_runs, upsert_run_record
    from docking_pro.paths import get_project_root

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    init_team_db()

    upsert_run_record(
        run_id="run_a",
        station_id="StationA",
        user_id="alice",
        project_name="Alice run",
        status="completed",
        manifest_path="runs/run_a/manifest.json",
    )
    upsert_run_record(
        run_id="run_b",
        station_id="StationB",
        user_id="bob",
        project_name="Bob run",
        status="completed",
        manifest_path="runs/run_b/manifest.json",
    )

    with pytest.raises(ValueError, match="user_id or station_id is required"):
        list_team_runs(limit=10)

    alice_rows = list_team_runs(user_id="alice", limit=10)
    assert {row["run_id"] for row in alice_rows} == {"run_a"}

    station_b_rows = list_team_runs(station_id="StationB", limit=10)
    assert {row["run_id"] for row in station_b_rows} == {"run_b"}


def _init_users_db(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import init_team_db
    from docking_pro.paths import get_project_root

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    init_team_db()


def test_upsert_user_creates_new_row(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import get_user, upsert_user

    _init_users_db(tmp_path, monkeypatch)

    upsert_user(email="Alice@Example.com", role="pending", display_name="Alice", touch_login=True)
    user = get_user("alice@example.com")

    assert user is not None
    assert user["email"] == "alice@example.com"
    assert user["role"] == "pending"
    assert user["display_name"] == "Alice"
    assert user["created_at"]
    assert user["updated_at"]
    assert user["last_login_at"]


def test_upsert_user_is_case_insensitive_on_email(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import list_users, upsert_user

    _init_users_db(tmp_path, monkeypatch)

    upsert_user(email="Bob@Example.com", role="pending")
    upsert_user(email="bob@example.com", role="pending", touch_login=True)

    users = list_users()
    assert len(users) == 1
    assert users[0]["email"] == "bob@example.com"


def test_upsert_user_without_touch_login_preserves_last_login(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import get_user, upsert_user

    _init_users_db(tmp_path, monkeypatch)

    upsert_user(email="carol@example.com", role="pending", touch_login=True)
    first_login = get_user("carol@example.com")["last_login_at"]

    # An admin-only edit (no login event) must not fabricate a login timestamp.
    upsert_user(email="carol@example.com", role="chemist", touch_login=False)
    after_promotion = get_user("carol@example.com")

    assert after_promotion["role"] == "chemist"
    assert after_promotion["last_login_at"] == first_login


def test_upsert_user_touch_login_does_not_bump_updated_at(tmp_path, monkeypatch) -> None:
    """Remember-me binds to updated_at — login-only touches must not invalidate it."""
    from docking_pro.db.workspace_db import get_user, set_user_role, upsert_user

    _init_users_db(tmp_path, monkeypatch)

    upsert_user(email="erin@example.com", role="chemist", touch_login=True)
    before = get_user("erin@example.com")["updated_at"]

    upsert_user(email="erin@example.com", role="chemist", display_name="Erin", touch_login=True)
    after_login = get_user("erin@example.com")
    assert after_login["updated_at"] == before
    assert after_login["last_login_at"] is not None

    set_user_role("erin@example.com", "manager")
    after_role = get_user("erin@example.com")
    assert after_role["updated_at"] != before


def test_upsert_user_requires_nonempty_email(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import upsert_user

    _init_users_db(tmp_path, monkeypatch)

    with pytest.raises(ValueError):
        upsert_user(email="   ", role="pending")


def test_set_user_role_updates_existing_user(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import get_user, set_user_role, upsert_user

    _init_users_db(tmp_path, monkeypatch)

    upsert_user(email="dave@example.com", role="pending", touch_login=True)
    set_user_role("dave@example.com", "manager")

    user = get_user("dave@example.com")
    assert user["role"] == "manager"


def test_set_user_role_raises_for_unknown_user(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import set_user_role

    _init_users_db(tmp_path, monkeypatch)

    with pytest.raises(ValueError):
        set_user_role("ghost@example.com", "admin")


def test_set_user_role_refuses_demoting_last_admin(tmp_path, monkeypatch) -> None:
    """N-006: demoting the sole Admin must fail closed."""
    from docking_pro.db.workspace_db import get_user, set_user_role, upsert_user

    _init_users_db(tmp_path, monkeypatch)
    upsert_user(email="sole@example.com", role="admin", touch_login=True)

    with pytest.raises(ValueError, match="last Admin"):
        set_user_role("sole@example.com", "manager")

    assert get_user("sole@example.com")["role"] == "admin"


def test_set_user_role_allows_demoting_non_last_admin(tmp_path, monkeypatch) -> None:
    """N-006: demoting an Admin is OK when another Admin remains."""
    from docking_pro.db.workspace_db import get_user, set_user_role, upsert_user

    _init_users_db(tmp_path, monkeypatch)
    upsert_user(email="admin1@example.com", role="admin", touch_login=True)
    upsert_user(email="admin2@example.com", role="admin", touch_login=True)

    set_user_role("admin2@example.com", "manager")
    assert get_user("admin2@example.com")["role"] == "manager"
    assert get_user("admin1@example.com")["role"] == "admin"


def test_get_user_returns_none_for_unknown_email(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import get_user

    _init_users_db(tmp_path, monkeypatch)

    assert get_user("nobody@example.com") is None


def test_list_users_filters_by_role_and_orders_by_created_at(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import list_users, upsert_user

    _init_users_db(tmp_path, monkeypatch)

    upsert_user(email="pending1@example.com", role="pending", touch_login=True)
    upsert_user(email="admin1@example.com", role="admin", touch_login=True)
    upsert_user(email="pending2@example.com", role="pending", touch_login=True)

    pending_users = list_users(role="pending")
    assert [u["email"] for u in pending_users] == ["pending1@example.com", "pending2@example.com"]

    all_users = list_users()
    assert len(all_users) == 3


def test_count_users_by_role(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import count_users_by_role, upsert_user

    _init_users_db(tmp_path, monkeypatch)

    assert count_users_by_role("pending") == 0

    upsert_user(email="p1@example.com", role="pending", touch_login=True)
    upsert_user(email="p2@example.com", role="pending", touch_login=True)
    upsert_user(email="a1@example.com", role="admin", touch_login=True)

    assert count_users_by_role("pending") == 2
    assert count_users_by_role("admin") == 1
    assert count_users_by_role("manager") == 0


# ── station_access CRUD (Task 1: per-station RBAC) ───────────────────────────


def test_grant_station_access_then_list_granted_station_ids(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import grant_station_access, list_granted_station_ids

    _init_users_db(tmp_path, monkeypatch)

    assert list_granted_station_ids("chemist@example.com") == frozenset()

    grant_station_access("Chemist@Example.com", "StationA", granted_by="admin@example.com")
    grant_station_access("chemist@example.com", "StationB", granted_by="admin@example.com")

    granted = list_granted_station_ids("chemist@example.com")
    assert granted == frozenset({"StationA", "StationB"})


def test_grant_station_access_is_idempotent(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import grant_station_access, list_granted_station_ids

    _init_users_db(tmp_path, monkeypatch)

    grant_station_access("chemist@example.com", "StationA", granted_by="admin1@example.com")
    grant_station_access("chemist@example.com", "StationA", granted_by="admin2@example.com")

    assert list_granted_station_ids("chemist@example.com") == frozenset({"StationA"})


def test_revoke_station_access_removes_grant(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import (
        grant_station_access,
        list_granted_station_ids,
        revoke_station_access,
    )

    _init_users_db(tmp_path, monkeypatch)

    grant_station_access("chemist@example.com", "StationA", granted_by="admin@example.com")
    grant_station_access("chemist@example.com", "StationB", granted_by="admin@example.com")
    revoke_station_access("chemist@example.com", "StationA")

    assert list_granted_station_ids("chemist@example.com") == frozenset({"StationB"})


def test_revoke_station_access_is_a_no_op_when_ungranted(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import revoke_station_access

    _init_users_db(tmp_path, monkeypatch)

    revoke_station_access("nobody@example.com", "StationA")  # must not raise


def test_list_station_grants_scoping(tmp_path, monkeypatch) -> None:
    from docking_pro.db.workspace_db import grant_station_access, list_station_grants

    _init_users_db(tmp_path, monkeypatch)

    grant_station_access("alice@example.com", "StationA", granted_by="admin@example.com")
    grant_station_access("bob@example.com", "StationA", granted_by="admin@example.com")
    grant_station_access("alice@example.com", "StationB", granted_by="admin@example.com")

    all_grants = list_station_grants()
    assert len(all_grants) == 3

    alice_grants = list_station_grants(email="alice@example.com")
    assert {g["station_id"] for g in alice_grants} == {"StationA", "StationB"}

    station_a_grants = list_station_grants(station_id="StationA")
    assert {g["email"] for g in station_a_grants} == {"alice@example.com", "bob@example.com"}

    scoped = list_station_grants(email="alice@example.com", station_id="StationA")
    assert len(scoped) == 1
    assert scoped[0]["granted_by"] == "admin@example.com"



def test_set_user_role_pending_revokes_credentials(tmp_path, monkeypatch) -> None:
    """N-010: demoting to pending must revoke API keys and desktop sessions."""
    from docking_pro.db.workspace_db import (
        get_user,
        list_user_api_keys,
        mint_user_api_key,
        set_user_role,
        store_desktop_session_token,
        upsert_user,
    )

    _init_users_db(tmp_path, monkeypatch)
    upsert_user(email="chemist@example.com", role="chemist", touch_login=True)
    mint_user_api_key("chemist@example.com", created_by="admin@example.com")
    store_desktop_session_token(
        "deadbeef" * 8,
        provider="oidc",
        claims={"email": "chemist@example.com"},
        expires_at=9_999_999_999.0,
    )
    assert list_user_api_keys("chemist@example.com")

    counts = set_user_role("chemist@example.com", "pending")
    assert get_user("chemist@example.com")["role"] == "pending"
    assert counts is not None
    assert counts["api_keys"] >= 1
    assert list_user_api_keys("chemist@example.com") == []


def test_pending_demotion_key_gets_pending_detail(tmp_path, monkeypatch) -> None:
    """A key revoked by pending demotion answers 401 with the pending sentence."""
    from fastapi import HTTPException

    from docking_pro.api import auth
    from docking_pro.db.workspace_db import mint_user_api_key, set_user_role, upsert_user

    _init_users_db(tmp_path, monkeypatch)
    monkeypatch.setattr(auth, "api_rbac_active", lambda: True)
    upsert_user(email="admin@example.com", role="admin", touch_login=True)
    upsert_user(email="chem@example.com", role="chemist", touch_login=True)
    key = mint_user_api_key("chem@example.com", created_by="admin@example.com")
    assert auth.verify_and_resolve_api_caller(key).email == "chem@example.com"

    set_user_role("chem@example.com", "pending")
    with pytest.raises(HTTPException) as exc:
        auth.verify_and_resolve_api_caller(key)
    assert exc.value.status_code == 401
    assert exc.value.detail == auth.PENDING_APPROVAL_KEY_MSG

    with pytest.raises(HTTPException) as exc:
        auth.verify_and_resolve_api_caller("adp_not-a-real-key")
    assert exc.value.detail == "Invalid API key"
