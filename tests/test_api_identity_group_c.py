"""Group C of the review's findings: 05#4, 01#5, 01#7.

One silent data-loss bug in an export, and two check-then-act races in identity.
"""

from __future__ import annotations

import csv
import io
import json
import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

HEADERS = {"X-API-Key": "test-workspace-key"}


def _isolate(monkeypatch, tmp_path) -> None:
    """Point every path at tmp_path, caches included.

    Setting DOCKING_PRO_ROOT alone leaves get_project_root's cache in place, so
    the team DB — and with it the users table and the spent-token store — stays
    wherever the previous test put it.
    """
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    set_active_station(None)
    get_project_root.cache_clear()
    clear_paths_cache()


# ──────────────────────────────────────────────────────────────────────────
# 05#4 — the screening CSV stopped at 2,000 rows, losing whole targets
# ──────────────────────────────────────────────────────────────────────────


def _client(monkeypatch, tmp_path) -> TestClient:
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    return TestClient(app)


def _station(client: TestClient, name: str) -> str:
    created = client.post("/stations", json={"name": name, "description": "t"}, headers=HEADERS)
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _write_screening(root: Path, station_id: str, target: str, rows: list[dict[str, Any]]) -> None:
    folder = root / "workspaces" / station_id / "results" / "docked_poses" / target
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{target}_screening_results.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)




def test_screening_export_keeps_every_row_and_every_target(monkeypatch, tmp_path) -> None:
    """05#4: the export went through the paged handler, which clamps a page to
    2,000 rows. Rows arrive in target-directory order, so a station with three
    targets of 900 lost most of the third and all of nothing else — with no
    header to say the file was cut short."""
    client = _client(monkeypatch, tmp_path)
    sid = _station(client, "Big Screen")
    for target in ("AAA_target", "BBB_target", "CCC_target"):
        rows = [
            {"ligand_name": f"{target}_lig{i}", "affinity": f"-{7 + i % 3}.0"}
            for i in range(900)
        ]
        _write_screening(tmp_path, sid, target, rows)

    res = client.get(f"/stations/{sid}/exports/screening.csv", headers=HEADERS)
    assert res.status_code == 200, res.text
    parsed = list(csv.DictReader(io.StringIO(res.text)))
    assert len(parsed) == 2700, f"expected every row, got {len(parsed)}"
    targets = {row["target"] for row in parsed}
    assert targets == {"AAA_target", "BBB_target", "CCC_target"}, (
        "a whole target went missing from the export"
    )


def test_screening_export_survives_targets_with_different_columns(monkeypatch, tmp_path) -> None:
    """05#4's second half: fieldnames came from rows[0] with the default
    extrasaction="raise", so two targets with different columns turned a
    download the user had already asked for into a 500."""
    client = _client(monkeypatch, tmp_path)
    sid = _station(client, "Mixed Columns")
    # Directory order matters, which is why the names are deliberate: the
    # narrow target must sort first, so rows[0] lacks the later target's columns.
    # With the wide one first, rows[0] already held every key and the old code
    # happened not to raise — that is why this needs naming rather than luck.
    _write_screening(tmp_path, sid, "a_narrow", [{"ligand_name": "a", "affinity": "-7.0"}])
    _write_screening(
        tmp_path,
        sid,
        "b_wide",
        [{"ligand_name": "b", "affinity": "-8.0", "plip_contacts": "3", "sa_score": "2.1"}],
    )

    res = client.get(f"/stations/{sid}/exports/screening.csv", headers=HEADERS)
    assert res.status_code == 200, res.text
    parsed = list(csv.DictReader(io.StringIO(res.text)))
    assert len(parsed) == 2
    header = set(parsed[0].keys())
    assert {"ligand_name", "affinity", "plip_contacts", "sa_score", "target"} <= header
    by_name = {row["ligand_name"]: row for row in parsed}
    assert by_name["a"]["plip_contacts"] == "", "a missing column must be blank, not an error"
    assert by_name["b"]["plip_contacts"] == "3"


# ──────────────────────────────────────────────────────────────────────────
# 01#5 — an id_token could be exchanged more than once
# ──────────────────────────────────────────────────────────────────────────


def test_an_id_token_can_only_be_spent_once(monkeypatch, tmp_path) -> None:
    """01#5: /desktop/auth is unauthenticated apart from a rate limit and checks
    the token's nonce against a value from the same request, so the replay
    branch could never fire for the caller presenting the token."""
    _isolate(monkeypatch, tmp_path)
    from docking_pro.db.workspace_db import claim_desktop_id_token

    import time

    expiry = time.time() + 3600
    assert claim_desktop_id_token("jti:token-one", expiry) is True
    assert claim_desktop_id_token("jti:token-one", expiry) is False, (
        "the second exchange of the same token must be refused"
    )
    assert claim_desktop_id_token("jti:token-two", expiry) is True


def test_spent_tokens_are_forgotten_once_they_expire(monkeypatch, tmp_path) -> None:
    """The store must not grow without bound: once a token has expired, replay
    is moot and the row goes."""
    _isolate(monkeypatch, tmp_path)
    from docking_pro.db.workspace_db import _connect, claim_desktop_id_token

    import time

    assert claim_desktop_id_token("jti:short", time.time() - 1) is True
    # Any later claim prunes expired rows first.
    assert claim_desktop_id_token("jti:other", time.time() + 3600) is True
    with _connect() as conn:
        rows = conn.execute(
            "SELECT token_id FROM desktop_id_token_uses ORDER BY token_id"
        ).fetchall()
    assert [row["token_id"] for row in rows] == ["jti:other"]


def test_handle_desktop_auth_request_rejects_a_replayed_token(monkeypatch, tmp_path) -> None:
    """The endpoint's own handler, not just the store: the same verified claims
    presented twice must fail the second time."""
    _isolate(monkeypatch, tmp_path)
    from docking_pro.shared import desktop_sso

    claims = {
        "jti": "abc-123",
        "iss": "https://idp.example.com",
        "sub": "user-1",
        "iat": 1_700_000_000,
        "exp": 9_999_999_999,
        "email": "user@example.com",
    }
    monkeypatch.setattr(
        desktop_sso, "verify_desktop_id_token", lambda provider, token, nonce: claims
    )
    monkeypatch.setattr(desktop_sso, "_store_desktop_auth_code", lambda c: "code-1")
    monkeypatch.setattr(
        desktop_sso, "issue_desktop_session_token", lambda provider, c: "session-1"
    )

    code, session = desktop_sso.handle_desktop_auth_request(
        "okta", "the-token", "the-nonce", remember_me=True
    )
    assert code == "code-1" and session == "session-1"

    with pytest.raises(desktop_sso.IdTokenVerificationError) as caught:
        desktop_sso.handle_desktop_auth_request(
            "okta", "the-token", "the-nonce", remember_me=True
        )
    assert "already been used" in str(caught.value)


def test_token_identity_never_uses_the_caller_supplied_nonce(monkeypatch, tmp_path) -> None:
    """The nonce is exactly what the caller controls, so it cannot be what
    identifies the token. Two logins by one user differ by iat."""
    from docking_pro.shared.desktop_sso import _id_token_identity

    with_jti = {"jti": "J", "iss": "I", "sub": "S", "iat": 1, "nonce": "N"}
    assert _id_token_identity(with_jti) == "jti:J"

    first = {"iss": "I", "sub": "S", "iat": 1, "nonce": "N1"}
    second = {"iss": "I", "sub": "S", "iat": 2, "nonce": "N2"}
    assert _id_token_identity(first) != _id_token_identity(second)
    same_token_different_nonce = {"iss": "I", "sub": "S", "iat": 1, "nonce": "WHATEVER"}
    assert _id_token_identity(first) == _id_token_identity(same_token_different_nonce)


# ──────────────────────────────────────────────────────────────────────────
# 01#7 — concurrent SCIM provisioning could exceed the seat count
# ──────────────────────────────────────────────────────────────────────────


def _set_seats(monkeypatch, seats: int) -> None:
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SEATS", str(seats))
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    from docking_pro.identity_gov import metering

    monkeypatch.setattr(metering, "metering_enforcement_active", lambda: True)


def test_provisioning_past_the_seat_limit_is_refused(monkeypatch, tmp_path) -> None:
    _isolate(monkeypatch, tmp_path)
    _set_seats(monkeypatch, 2)
    from docking_pro.db.workspace_db import provision_user_checking_seats

    provision_user_checking_seats(email="a@x.com", role="chemist", consumes_seat=True)
    provision_user_checking_seats(email="b@x.com", role="chemist", consumes_seat=True)
    with pytest.raises(PermissionError) as caught:
        provision_user_checking_seats(email="c@x.com", role="chemist", consumes_seat=True)
    assert "seat limit reached" in str(caught.value)


def test_non_billable_provisioning_ignores_the_seat_limit(monkeypatch, tmp_path) -> None:
    _isolate(monkeypatch, tmp_path)
    _set_seats(monkeypatch, 1)
    from docking_pro.db.workspace_db import get_user, provision_user_checking_seats

    provision_user_checking_seats(email="a@x.com", role="chemist", consumes_seat=True)
    # Pending users are not billable: provisioning them must still work at limit.
    provision_user_checking_seats(email="p@x.com", role="pending", consumes_seat=False)
    assert get_user("p@x.com") is not None


def test_concurrent_provisioning_cannot_exceed_the_seat_limit(monkeypatch, tmp_path) -> None:
    """01#7: Okta and Entra provision in parallel. Each request used to count
    seats on its own connection and then write in a separate transaction, so at
    limit-1 every concurrent request passed the check and all of them wrote."""
    _isolate(monkeypatch, tmp_path)
    _set_seats(monkeypatch, 3)
    from docking_pro.db.workspace_db import (
        count_users_by_role,
        init_team_db,
        provision_user_checking_seats,
    )

    init_team_db()
    provision_user_checking_seats(email="seat1@x.com", role="chemist", consumes_seat=True)
    provision_user_checking_seats(email="seat2@x.com", role="chemist", consumes_seat=True)

    # One seat left, eight provisions racing for it.
    start = threading.Barrier(8)
    refused: list[str] = []
    accepted: list[str] = []
    lock = threading.Lock()

    def provision(index: int) -> None:
        start.wait(timeout=20)
        try:
            provision_user_checking_seats(
                email=f"race{index}@x.com", role="chemist", consumes_seat=True
            )
        except PermissionError:
            with lock:
                refused.append(f"race{index}")
        else:
            with lock:
                accepted.append(f"race{index}")

    threads = [threading.Thread(target=provision, args=(i,)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    billable = sum(count_users_by_role(role) for role in ("admin", "manager", "chemist"))
    assert billable <= 3, (
        f"seat entitlement exceeded: {billable} billable users for 3 seats "
        f"(accepted={sorted(accepted)}, refused={sorted(refused)})"
    )
    assert len(accepted) == 1, f"exactly one racer may take the last seat, got {accepted}"
    assert len(refused) == 7


def test_an_unreadable_seat_quota_refuses_billable_provisioning(monkeypatch, tmp_path) -> None:
    """KNOWN-PROBLEMS #169: a quota that could not be read is unknown, not unlimited."""
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", "{not json")
    from docking_pro.db.workspace_db import get_user, provision_user_checking_seats
    from docking_pro.identity_gov import metering

    monkeypatch.setattr(metering, "_metering_feature_on", lambda: True)
    with pytest.raises(PermissionError) as caught:
        provision_user_checking_seats(email="a@x.com", role="chemist", consumes_seat=True)
    assert "cannot be determined" in str(caught.value)
    assert get_user("a@x.com") is None
    # Non-billable provisioning is untouched.
    provision_user_checking_seats(email="p@x.com", role="pending", consumes_seat=False)
    assert get_user("p@x.com") is not None
