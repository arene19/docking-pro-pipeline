"""Focused regressions for Low audit findings N-018 and N-019."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from docking_pro.api.auth import caller_request_identity
from docking_pro.licensing.rbac import Role, UserIdentity

APP_PY = Path(__file__).resolve().parents[1] / "src" / "docking_pro" / "ui" / "app.py"


def test_caller_request_identity_includes_desktop_client_when_present() -> None:
    """Desktop ids are bucketed under the IP (bounded cardinality per host)."""
    a = caller_request_identity(
        None,
        client_host="10.0.0.1",
        api_key=None,
        desktop_client_id="desk-a",
    )
    a2 = caller_request_identity(
        None,
        client_host="10.0.0.1",
        api_key=None,
        desktop_client_id="desk-a",
    )
    assert a == a2
    assert a.startswith("ip:10.0.0.1|desktop_bucket:")
    # Spoofed unique desktop ids cannot create unbounded distinct keys.
    keys = {
        caller_request_identity(
            None,
            client_host="10.0.0.1",
            api_key=None,
            desktop_client_id=f"spoof-{i}",
        )
        for i in range(500)
    }
    assert len(keys) <= 64


def test_caller_request_identity_falls_back_to_ip_without_desktop_header() -> None:
    assert (
        caller_request_identity(None, client_host="10.0.0.1", api_key=None)
        == "ip:10.0.0.1"
    )


def test_desktop_auth_rate_limit_buckets_same_ip(monkeypatch) -> None:
    """Two desktop clients on one IP that land in different buckets do not share a tiny limit."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    monkeypatch.setenv("DOCKING_PRO_API_RATE_LIMIT_DESKTOP", "1")
    monkeypatch.setenv("DOCKING_PRO_API_RATE_LIMIT_WINDOW_SECONDS", "60")
    from docking_pro.api import server
    from fastapi.testclient import TestClient

    # Pick two desktop ids that hash to different buckets.
    id_a = "client-one"
    id_b = "client-two"
    for i in range(200):
        cand = f"client-alt-{i}"
        if caller_request_identity(
            None, client_host="testclient", api_key=None, desktop_client_id=cand
        ) != caller_request_identity(
            None, client_host="testclient", api_key=None, desktop_client_id=id_a
        ):
            id_b = cand
            break

    server._reset_job_runtime()
    client = TestClient(server.create_app())

    first = client.post(
        "/desktop/auth",
        json={"provider": "google", "id_token": "t", "nonce": "n"},
        headers={"X-Arene-Desktop": id_a},
    )
    second = client.post(
        "/desktop/auth",
        json={"provider": "google", "id_token": "t", "nonce": "n"},
        headers={"X-Arene-Desktop": id_b},
    )
    third_same = client.post(
        "/desktop/auth",
        json={"provider": "google", "id_token": "t", "nonce": "n"},
        headers={"X-Arene-Desktop": id_a},
    )
    assert first.status_code != 429
    assert second.status_code != 429
    assert third_same.status_code == 429


def test_desktop_rate_limit_default_higher_than_jobs_submit() -> None:
    """N-018: desktop burst default is higher than POST /jobs default (30)."""
    source = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "docking_pro"
        / "api"
        / "server.py"
    ).read_text(encoding="utf-8")
    assert 'DOCKING_PRO_API_RATE_LIMIT_POST_JOBS", default=30' in source
    assert 'DOCKING_PRO_API_RATE_LIMIT_DESKTOP", default=45' in source


def test_webhook_url_for_save_chemist_keeps_existing() -> None:
    """N-019: Chemist save must ignore a client-supplied webhook change."""
    from docking_pro.ui import app as ui_app

    chemist = UserIdentity(email="chemist@example.com", role=Role.CHEMIST)
    with patch("docking_pro.ui.app.current_identity", return_value=chemist), patch(
        "docking_pro.ui.app.can",
        side_effect=lambda perm: chemist.has_permission(perm),
    ):
        kept = ui_app._webhook_url_for_save(
            proposed="https://evil.example.com/hook",
            existing="https://hooks.slack.com/services/T000/B000/XXXXXXXX",
        )
    assert kept == "https://hooks.slack.com/services/T000/B000/XXXXXXXX"


@pytest.mark.parametrize("role", [Role.MANAGER, Role.ADMIN])
def test_webhook_url_for_save_manager_admin_can_change(role: Role) -> None:
    """N-019: Manager/Admin may persist a new webhook URL."""
    from docking_pro.ui import app as ui_app

    identity = UserIdentity(email=f"{role.value}@example.com", role=role)
    proposed = "https://hooks.slack.com/services/T000/B000/NEWTOKEN"
    with patch("docking_pro.ui.app.current_identity", return_value=identity), patch(
        "docking_pro.ui.app.can",
        side_effect=lambda perm: identity.has_permission(perm),
    ):
        saved = ui_app._webhook_url_for_save(
            proposed=proposed,
            existing="https://hooks.slack.com/services/T000/B000/OLD",
        )
    assert saved == proposed


def test_save_run_settings_rechecks_webhook_permission() -> None:
    """N-019: save handler must call the permission-aware webhook resolver."""
    source = APP_PY.read_text(encoding="utf-8")
    assert "_webhook_url_for_save(" in source
    assert "Permission.MANAGE_CLOUD_BATCH" in source
    start = source.index("if save_clicked:")
    end = source.index("st.session_state[\"_workspace_ctx\"]", start)
    block = source[start:end]
    assert "_webhook_url_for_save(" in block
    assert "webhook_url=webhook_to_save" in block
