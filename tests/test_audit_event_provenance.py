"""Review finding 4: an audit event must say whether the actor's name was verified.

Before this, ``record_audit_event`` stored a flat ``user`` string. A name taken
from ``DOCKING_PRO_USER`` -- which ``identity.py``'s own docstring calls "a
user-editable, unauthenticated hint" -- was stored indistinguishably from an
SSO-authenticated one. The per-run ``audit.jsonl`` has always carried the
distinction as ``user_source``; the cross-run event stream did not, and the
automatic ELN push is the path where that gap is most visible because it has no
caller at all and falls back to ``resolve_run_user()``.

Module scope deliberately imports nothing that reaches ``fcntl``: on Windows
that would error at collection, and a test that is skipped or erroring at
collection reports nothing in either direction.
"""

from __future__ import annotations

import json

import pytest

from docking_pro.compliance.audit_events import (
    record_audit_event,
    resolve_audit_event_user_source,
    verify_audit_event,
)
from docking_pro.compliance.audit_trail import AuditIntegrityError, _sign_record
from docking_pro.db.workspace_db import init_team_db, query_audit_events
from docking_pro.identity import AUTHENTICATED_USER_ENV, LEGACY_USER_ENV


@pytest.fixture
def team_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import get_project_root

    get_project_root.cache_clear()
    init_team_db()
    yield tmp_path


def _only_record() -> dict:
    rows = query_audit_events()
    assert len(rows) == 1, f"expected exactly one row, got {len(rows)}"
    return verify_audit_event(rows[0])


# --- the point of the exercise: the same call, two provenances -----------------


def test_an_sso_actor_and_an_env_actor_are_distinguishable(team_db, monkeypatch) -> None:
    """The two cases must produce DIFFERENT values, not merely a present key."""
    monkeypatch.setenv(AUTHENTICATED_USER_ENV, "alice@example.com")
    record_audit_event("run_started", "alice@example.com", {"run_id": "run_a"})
    assert _only_record()["user_source"] == "authenticated"


def test_an_env_fallback_actor_is_marked_unverified(team_db, monkeypatch) -> None:
    monkeypatch.delenv(AUTHENTICATED_USER_ENV, raising=False)
    monkeypatch.setenv(LEGACY_USER_ENV, "alice@example.com")
    record_audit_event("run_started", "alice@example.com", {"run_id": "run_a"})
    record = _only_record()
    # Same user string as the authenticated case above - only the provenance differs,
    # which is exactly the confusion the finding was about.
    assert record["user"] == "alice@example.com"
    assert record["user_source"] == "env_fallback"


def test_a_name_that_merely_resembles_the_sso_user_is_not_promoted(team_db, monkeypatch) -> None:
    monkeypatch.setenv(AUTHENTICATED_USER_ENV, "alice@example.com")
    record_audit_event("run_started", "mallory@example.com", {"run_id": "run_a"})
    assert _only_record()["user_source"] == "env_fallback"


@pytest.mark.parametrize("sso, user, expected", [
    ("alice@example.com", "alice@example.com", "authenticated"),
    ("alice@example.com", " alice@example.com ", "authenticated"),
    ("alice@example.com", "bob@example.com", "env_fallback"),
    ("", "alice@example.com", "env_fallback"),
    ("", "local", "env_fallback"),
])
def test_resolver_vocabulary_matches_audit_trail(monkeypatch, sso, user, expected) -> None:
    """Only two values, as in audit_trail.py::_resolve_audit_user. There is no
    third value for "local": that module labels the local/env fallback
    env_fallback too, and two stores must not grow two vocabularies."""
    if sso:
        monkeypatch.setenv(AUTHENTICATED_USER_ENV, sso)
    else:
        monkeypatch.delenv(AUTHENTICATED_USER_ENV, raising=False)
    assert resolve_audit_event_user_source(user) == expected


# --- provenance is as tamper-evident as the name it qualifies ------------------


def test_editing_the_provenance_breaks_verification(team_db, monkeypatch) -> None:
    """The whole argument for storing this inside the signed record. If an
    env_fallback row could be relabelled authenticated after the fact, the
    field would be decoration."""
    monkeypatch.delenv(AUTHENTICATED_USER_ENV, raising=False)
    record_audit_event("eln_push", "server", {"run_id": "run_a"})
    row = dict(query_audit_events()[0])

    payload = json.loads(row["detail_json"])
    assert payload["user_source"] == "env_fallback"
    payload["user_source"] = "authenticated"
    row["detail_json"] = json.dumps(payload)

    with pytest.raises(AuditIntegrityError):
        verify_audit_event(row)


def test_rows_written_before_this_field_existed_still_verify() -> None:
    """Backward compatibility, and the reason no migration is needed:
    verify_audit_event re-signs each row's OWN stored payload, which for an old
    row simply has no user_source key."""
    legacy = {
        "event_type": "login_success",
        "user": "alice@example.com",
        "detail": {"role": "chemist"},
        "recorded_at": "2026-01-01T00:00:00+00:00",
    }
    row = {"id": 1, "detail_json": json.dumps(legacy), "hmac": _sign_record(legacy)}
    assert verify_audit_event(row) == legacy
    assert "user_source" not in verify_audit_event(row)


# --- the ELN push paths, which are what the finding was filed about -------------


def test_the_automatic_eln_push_records_an_unverified_actor(team_db, monkeypatch) -> None:
    """No caller, so the actor comes from resolve_run_user() and must be marked
    unverified rather than inheriting anybody's authentication."""
    from docking_pro.integrations.eln import dispatch
    from docking_pro.integrations.eln.base import ElnPushResult

    monkeypatch.setattr(
        dispatch.get_tier_manager().__class__, "is_feature_enabled", lambda *_a: True
    )
    monkeypatch.delenv(AUTHENTICATED_USER_ENV, raising=False)
    monkeypatch.setenv(LEGACY_USER_ENV, "whoever-set-the-env-var")

    dispatch._maybe_audit_eln_push(
        "benchling", "run_a", "St1", ElnPushResult(ok=True, external_id="x")
    )

    record = _only_record()
    assert record["event_type"] == "eln_push"
    assert record["user"] == "whoever-set-the-env-var"
    assert record["user_source"] == "env_fallback"


def test_an_authenticated_caller_is_recorded_as_verified(team_db, monkeypatch) -> None:
    from docking_pro.integrations.eln import dispatch
    from docking_pro.integrations.eln.base import ElnPushResult

    monkeypatch.setattr(
        dispatch.get_tier_manager().__class__, "is_feature_enabled", lambda *_a: True
    )
    dispatch._maybe_audit_eln_push(
        "benchling",
        "run_a",
        "St1",
        ElnPushResult(ok=True, external_id="x"),
        user_id="chemist@example.com",
        user_source="authenticated",
    )

    record = _only_record()
    assert record["user"] == "chemist@example.com"
    assert record["user_source"] == "authenticated"


def test_a_callers_provenance_cannot_be_applied_to_an_actor_it_did_not_supply(
    team_db, monkeypatch
) -> None:
    """The laundering guard. A caller's "authenticated" must not travel with a
    fallback actor: that would stamp a verified label on the env hint, which is
    the precise failure this finding describes."""
    from docking_pro.integrations.eln import dispatch
    from docking_pro.integrations.eln.base import ElnPushResult

    monkeypatch.setattr(
        dispatch.get_tier_manager().__class__, "is_feature_enabled", lambda *_a: True
    )
    monkeypatch.delenv(AUTHENTICATED_USER_ENV, raising=False)
    monkeypatch.setenv(LEGACY_USER_ENV, "server-process")

    dispatch._maybe_audit_eln_push(
        "benchling",
        "run_a",
        "St1",
        ElnPushResult(ok=True, external_id="x"),
        user_id=None,
        user_source="authenticated",
    )

    record = _only_record()
    assert record["user"] == "server-process"
    assert record["user_source"] == "env_fallback"
