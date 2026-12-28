"""``DOCKING_PRO_AUDIT_STRICT=1`` must propagate audit write failures everywhere.

``compliance/audit_events.py`` documents the contract in one line:

    def is_audit_strict() -> bool:
        \"\"\"True when audit write failures must propagate (``DOCKING_PRO_AUDIT_STRICT=1``).\"\"\"

``record_audit_event`` keeps its half of it -- it does not swallow -- so the
decision has always belonged to the caller. Twelve callers made it; two
(``shared/sso.py`` and ``ui/components/user_management.py``) consulted
``is_audit_strict`` and ten did not, so with the variable set a customer's QA
was still told an action had been recorded when its record was lost. The worst
was ``ui/components/admin_tab.py``: ``except Exception: pass``, no log line, and
the next statement rendered "Purged bulk artifacts from N run(s) ... Audit
envelopes and manifests were preserved." for a purge that had just deleted a
lab's run artifacts.

Two kinds of test here, because one alone would not have caught it:

* behavioural -- each helper raises under strict mode and logs otherwise;
* structural -- the list of modules allowed to call ``record_audit_event``
  directly is pinned, so an eleventh site cannot quietly reintroduce its own
  ``try``/``except`` and a defensible exception has to be argued in this file.
"""

from __future__ import annotations

import ast
import types
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "docking_pro"


class _AlwaysOn:
    """Force ``Feature.AUDIT_TRAIL`` on, so the tier gate is not what makes a
    call a no-op: the point is what happens when the write itself fails."""

    def is_feature_enabled(self, *_a, **_k) -> bool:
        return True

    @property
    def tier(self):
        return types.SimpleNamespace(value="enterprise")


@pytest.fixture()
def broken_store(monkeypatch):
    """The audit store raising, as a locked, corrupt or full SQLite file does."""
    from docking_pro.compliance import audit_events

    def _boom(**_kw):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(audit_events, "insert_audit_event", _boom)
    return audit_events


def _force_tier(monkeypatch, module_name: str) -> None:
    import importlib

    module = importlib.import_module(module_name)
    if hasattr(module, "get_tier_manager"):
        monkeypatch.setattr(module, "get_tier_manager", lambda: _AlwaysOn())


# --------------------------------------------------------------------------
# behaviour
# --------------------------------------------------------------------------


def test_record_audit_event_still_does_not_swallow(broken_store) -> None:
    """The primitive's own contract, which the helper depends on."""
    with pytest.raises(RuntimeError, match="database is locked"):
        broken_store.record_audit_event("probe", "a@b.c", {})


def test_helper_swallows_when_strict_is_off(broken_store, monkeypatch, caplog) -> None:
    monkeypatch.delenv("DOCKING_PRO_AUDIT_STRICT", raising=False)
    with caplog.at_level("WARNING"):
        result = broken_store.record_audit_event_best_effort(
            "probe", "a@b.c", {}, context="unit test"
        )
    assert result is None
    assert "Could not record audit event probe" in caplog.text, (
        "a swallowed audit failure that leaves no log line cannot be traced to "
        "the action it was recording"
    )
    assert "unit test" in caplog.text


def test_helper_raises_when_strict_is_on(broken_store, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_AUDIT_STRICT", "1")
    with pytest.raises(RuntimeError, match="database is locked"):
        broken_store.record_audit_event_best_effort("probe", "a@b.c", {})


@pytest.mark.parametrize(
    ("module_name", "call"),
    [
        (
            "docking_pro.api.scim_router",
            lambda m: m._safe_audit("scim_user_created", {"id": "u1"}),
        ),
        (
            "docking_pro.api.auth",
            lambda m: m._record_station_access_denied(
                types.SimpleNamespace(email="api@lab.org"), "lab-01", context="probe"
            ),
        ),
        (
            "docking_pro.ui.components.station_selector",
            lambda m: m._record_station_event("station_created", "lab-01"),
        ),
        (
            "docking_pro.integrations.eln.dispatch",
            lambda m: m._maybe_audit_eln_push(
                run_id="r1",
                station_id="s1",
                connector_key="benchling",
                result=types.SimpleNamespace(ok=True, external_id="x", error=None),
                user_id="u@lab.org",
                user_source="authenticated",
            ),
        ),
        (
            "docking_pro.shared.sso",
            lambda m: m._record_login_event(
                "sso_login",
                types.SimpleNamespace(
                    email="admin@lab.org", role=types.SimpleNamespace(value="ADMIN")
                ),
            ),
        ),
        (
            "docking_pro.ui.components.user_management",
            lambda m: m._record_admin_event("role_changed", "admin@lab.org", {"role": "ADMIN"}),
        ),
    ],
    ids=[
        "scim_router",
        "api_auth",
        "station_selector",
        "eln_dispatch",
        "sso",
        "user_management",
    ],
)
def test_every_audit_helper_propagates_under_strict(
    broken_store, monkeypatch, module_name, call
) -> None:
    """Four of these six swallowed the failure in strict mode before this change."""
    import importlib

    monkeypatch.setenv("DOCKING_PRO_AUDIT_STRICT", "1")
    module = importlib.import_module(module_name)
    _force_tier(monkeypatch, module_name)
    if module_name == "docking_pro.ui.components.station_selector":
        monkeypatch.setattr(module, "current_identity", lambda: None)

    with pytest.raises(RuntimeError, match="database is locked"):
        call(module)


@pytest.mark.parametrize(
    ("module_name", "call"),
    [
        (
            "docking_pro.api.scim_router",
            lambda m: m._safe_audit("scim_user_created", {"id": "u1"}),
        ),
        (
            "docking_pro.ui.components.station_selector",
            lambda m: m._record_station_event("station_created", "lab-01"),
        ),
    ],
    ids=["scim_router", "station_selector"],
)
def test_audit_failure_still_does_not_break_the_action_by_default(
    broken_store, monkeypatch, module_name, call
) -> None:
    """Strict mode is opt-in: with it unset, bookkeeping must not break the
    action it was recording. That half of the design is deliberate and stays."""
    import importlib

    monkeypatch.delenv("DOCKING_PRO_AUDIT_STRICT", raising=False)
    module = importlib.import_module(module_name)
    _force_tier(monkeypatch, module_name)
    if module_name == "docking_pro.ui.components.station_selector":
        monkeypatch.setattr(module, "current_identity", lambda: None)
    call(module)  # must not raise


# --------------------------------------------------------------------------
# structure
# --------------------------------------------------------------------------

#: Modules allowed to call ``record_audit_event`` directly, and why. Everything
#: else must go through ``record_audit_event_best_effort``, which is where the
#: strict-mode decision lives. Adding a name here means arguing the exception.
DIRECT_CALLERS_ALLOWED = {
    # defines both functions; the helper calls the primitive
    "compliance/audit_events.py": "the module that owns the rule",
    # deliberately unwrapped: an e-signature whose audit event is lost must
    # fail, in every mode, not only under strict
    "compliance/pack/esign.py": "fail-closed by design for 21 CFR 11 e-signing",
    # held by other open PRs at the time of writing; one-line follow-up each
    "pipeline/orchestrator.py": "held by PR #156 — follow-up",
    "workflow/run_manager.py": "held by PR #145 — follow-up",
}


def _modules_calling(name: str) -> set[str]:
    found: set[str] = set()
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id == name:
                    found.add(path.relative_to(SRC).as_posix())
    return found


def test_no_new_module_calls_the_primitive_directly() -> None:
    callers = _modules_calling("record_audit_event")
    unexpected = sorted(callers - set(DIRECT_CALLERS_ALLOWED))
    assert not unexpected, (
        "these modules call record_audit_event directly and so decide for "
        "themselves whether DOCKING_PRO_AUDIT_STRICT is honoured. Ten of twelve "
        "sites got that decision wrong. Use record_audit_event_best_effort, or "
        "add the module to DIRECT_CALLERS_ALLOWED with the reason:\n  "
        + "\n  ".join(unexpected)
    )


def test_the_allowlist_has_not_gone_stale() -> None:
    """An entry that no longer calls the primitive is a stale exemption, and a
    stale exemption is how an allowlist stops being a constraint."""
    callers = _modules_calling("record_audit_event")
    stale = sorted(set(DIRECT_CALLERS_ALLOWED) - callers)
    assert not stale, (
        "DIRECT_CALLERS_ALLOWED exempts modules that no longer call "
        "record_audit_event; drop them:\n  " + "\n  ".join(stale)
    )
