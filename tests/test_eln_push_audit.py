"""Review 04#10: the ``eln_push`` audit event names who pushed, without the raw vendor error."""

from __future__ import annotations

import pytest

from docking_pro.integrations.eln import dispatch
from docking_pro.integrations.eln.base import ElnPushResult

_VENDOR_ERROR = 'HTTP 400: {"error": {"message": "schema assaySchema_123 rejects tenant acme"}}'


@pytest.fixture
def events(monkeypatch):
    recorded: list[tuple[str, str, dict]] = []
    monkeypatch.setattr(dispatch.get_tier_manager().__class__, "is_feature_enabled", lambda *_a: True)
    monkeypatch.setattr(
        "docking_pro.compliance.audit_events.record_audit_event",
        lambda event_type, user, detail, *, user_source=None: recorded.append(
            (event_type, user, detail)
        ),
    )
    monkeypatch.setattr("docking_pro.identity.resolve_run_user", lambda: "server-process")
    return recorded


@pytest.mark.parametrize(
    "user_id, expected",
    [("chemist@example.com", "chemist@example.com"), (None, "server-process"), ("  ", "server-process")],
)
def test_event_names_the_caller_when_there_is_one(events, user_id, expected) -> None:
    result = ElnPushResult(ok=False, error=_VENDOR_ERROR)

    dispatch._maybe_audit_eln_push("benchling", "run_1", "St1", result, user_id=user_id)

    [(event_type, user, detail)] = events
    assert (event_type, user) == ("eln_push", expected)
    assert detail["error"] == "HTTP 400"


def test_dispatch_passes_its_user_to_the_event(events, monkeypatch) -> None:
    class _Connector:
        def is_configured(self) -> bool:
            return True

        def push_hits(self, _payload) -> ElnPushResult:
            return ElnPushResult(ok=False, error=_VENDOR_ERROR)

    monkeypatch.setattr(dispatch, "resolve_enabled_connectors", lambda: ["benchling"])
    monkeypatch.setattr(dispatch, "_ensure_connectors_loaded", lambda: None)
    monkeypatch.setattr(dispatch, "_CONNECTOR_REGISTRY", {"benchling": _Connector()})

    dispatch.maybe_push_eln_hits(
        run_id="run_1",
        station_id="St1",
        project_name=None,
        status="completed",
        manifest={},
        user_id="chemist@example.com",
    )

    [(_event_type, user, detail)] = events
    assert user == "chemist@example.com"
    assert detail["error"] == "HTTP 400"
