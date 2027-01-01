"""A licensed Enterprise pack with no ``DOCKING_PRO_AUDIT_HMAC_KEY``: boot, say why, sign nothing.

``enforce_production_deploy()`` used to refuse to start an Enterprise customer
install whose ``.env`` lacked the audit signing key. A lab owner met that as a
container restarting in a loop, with the reason only in ``docker logs`` -- the
dead page the licence key (tier test 6.05, 6.06) and the webhook secret gave
too. Owner's call, 2027-01-01: boot, banner, and everything that does not need
the key keeps working.

What made the refusal safe to move is **not** the boot check. It is that
``audit_trail._audit_hmac_key`` will not sign on a customer deploy without the
key, and never falls back to the built-in development key. So this file pins
four things that can drift apart: the boot that must not raise, the notice that
must say why (and say the truth about strict mode), the writers that must still
sign nothing, and the refusal strict mode promises.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from docking_pro.compliance import audit_events, audit_trail
from docking_pro.licensing import license_manager as lm
from docking_pro.licensing.tier_manager import ProductTier
from docking_pro.shared.deploy_notices import deploy_notices
from license_test_keys import install_test_keypair

VAR = "DOCKING_PRO_AUDIT_HMAC_KEY"


@pytest.fixture()
def enterprise_pack(monkeypatch, tmp_path):
    """A licensed Enterprise customer pack whose ``.env`` forgot the audit key.

    The licence key verifies (or ``enforce_production_deploy`` returns at the
    unlicensed-key branch and never reaches the audit check at all), the signing
    private half is removed (the gate refuses a customer pack that carries it,
    several checks earlier), and ``is_production_deploy()`` is asserted true.
    """
    for var in (
        VAR,
        "DOCKING_PRO_AUDIT_STRICT",
        "DOCKING_PRO_SSO_ENABLED",
        "DOCKING_PRO_WEBHOOK_URL",
        "DOCKING_PRO_WEBHOOK_SECRET",
        "DOCKING_PRO_FORCE_DOWNGRADE",
        "DOCKING_PRO_ALLOW_UNVERIFIED_LICENSE",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(lm, "_build_mode_marker_paths", lambda: ())
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import get_project_root

    get_project_root.cache_clear()
    install_test_keypair(monkeypatch)
    enterprise = lm.generate_license_key(ProductTier.ENTERPRISE)
    pro = lm.generate_license_key(ProductTier.PRO)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", enterprise)
    assert lm.is_production_deploy() is True
    assert lm.verify_license(enterprise) is ProductTier.ENTERPRISE

    class Pack:
        mp = monkeypatch
        root = tmp_path
        pro_key = pro
        enterprise_key = enterprise

    yield Pack
    get_project_root.cache_clear()


def _notice_codes() -> list[str]:
    return [n["code"] for n in deploy_notices()]


# --- the boot ------------------------------------------------------------------


def test_the_install_boots_and_the_notice_names_the_variable(enterprise_pack) -> None:
    lm.enforce_production_deploy()  # used to raise ProductionDeployError

    notices = deploy_notices()
    assert [n["code"] for n in notices] == ["audit_hmac_key_missing"]
    notice = notices[0]
    assert notice["severity"] == "error"
    message = notice["message"]
    assert VAR in message
    assert ".env" in message, "a lab has to be told where to set it"
    assert "openssl rand -hex 32" in message
    assert "OFF" in message and "refused" not in message


def test_the_notice_is_true_about_strict_mode(enterprise_pack) -> None:
    """Strict refuses audited actions; non-strict says the trail is off. Never both, never neither."""
    enterprise_pack.mp.setenv("DOCKING_PRO_AUDIT_STRICT", "1")
    lm.enforce_production_deploy()
    (strict,) = deploy_notices()
    assert "DOCKING_PRO_AUDIT_STRICT=1" in strict["message"]
    assert "refused" in strict["message"]
    assert "OFF" not in strict["message"], "strict mode must not claim the trail is simply off"

    enterprise_pack.mp.setenv("DOCKING_PRO_AUDIT_STRICT", "0")
    (loose,) = deploy_notices()
    assert "OFF" in loose["message"]
    assert "refused" not in loose["message"]


def test_no_notice_once_the_key_is_set_and_no_key_value_on_screen(enterprise_pack) -> None:
    """The control: the notice is satisfiable, and a key value never reaches it."""
    enterprise_pack.mp.setenv(VAR, "s3cret-audit-key-not-for-the-screen")
    lm.enforce_production_deploy()
    assert deploy_notices() == []
    enterprise_pack.mp.delenv(VAR)
    assert all("s3cret-audit-key" not in n["message"] for n in deploy_notices())


def test_no_notice_for_installs_that_have_no_audit_trail(enterprise_pack) -> None:
    """Academic and Pro have nothing to sign: the notice would be noise."""
    enterprise_pack.mp.setenv("DOCKING_PRO_TIER", "academic")
    enterprise_pack.mp.delenv("DOCKING_PRO_LICENSE_KEY")
    assert audit_trail.audit_signing_key_missing() is True  # still a customer deploy, still no key
    assert _notice_codes() == []

    enterprise_pack.mp.setenv("DOCKING_PRO_LICENSE_KEY", enterprise_pack.pro_key)
    lm.enforce_production_deploy()
    assert _notice_codes() == []


def test_no_notice_off_a_customer_deploy(enterprise_pack) -> None:
    """A development tree has the dev key on purpose and is not told otherwise."""
    enterprise_pack.mp.setenv("DOCKING_PRO_DEPLOY", "")
    enterprise_pack.mp.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    assert lm.is_production_deploy() is False
    assert audit_trail.audit_signing_key_missing() is False
    assert _notice_codes() == []


def test_the_startup_log_carries_the_same_reason(enterprise_pack) -> None:
    warnings = lm.validate_deploy_secrets()
    assert any(VAR in w and "audit trail is OFF" in w for w in warnings)


# --- nothing is signed with the built-in key -----------------------------------


def _dev_signature(record: dict) -> str:
    import hashlib
    import hmac

    return hmac.new(
        audit_trail._DEV_AUDIT_HMAC_KEY,
        audit_trail._canonical_json(record).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def test_the_probe_can_see_a_dev_key_signature(enterprise_pack) -> None:
    """Control for the test below: off a customer deploy the dev key IS used.

    Without this, "no record carries the dev key" would also pass if the probe
    could not recognise one.
    """
    enterprise_pack.mp.setenv("DOCKING_PRO_DEPLOY", "")
    assert lm.is_production_deploy() is False
    record = {"run_id": "r1", "count": 1}
    assert audit_trail._sign_record(record) == _dev_signature(record)


def test_no_audit_writer_signs_with_the_dev_key_on_a_customer_deploy(enterprise_pack) -> None:
    """Every writer refuses, and what is on disk afterwards carries no signature at all."""
    from docking_pro.db.workspace_db import init_team_db, query_audit_events

    root: Path = enterprise_pack.root
    init_team_db()
    run_dir = root / "runs" / "run_nokey"
    run_dir.mkdir(parents=True)
    config = {"project_name": "No Key", "ligands": {}, "receptors": {}, "docking_params": {}}

    with pytest.raises(lm.ProductionDeployError, match=VAR):
        audit_trail._sign_record({"x": 1})
    with pytest.raises(lm.ProductionDeployError, match=VAR):
        audit_trail.write_audit_trail(run_dir, config)
    with pytest.raises(lm.ProductionDeployError, match=VAR):
        audit_events.record_audit_event("login_success", "alice@example.com", {})

    # Not strict: the best-effort path swallows the refusal, and still writes nothing.
    assert audit_events.record_audit_event_best_effort("login_success", "alice@example.com", {}) is None

    assert query_audit_events() == []
    assert not (run_dir / "audit.jsonl").exists()
    assert not (run_dir / "audit.head.json").exists()
    # Belt and braces: no file under the install carries a dev-key-shaped signature.
    for path in root.rglob("*"):
        if path.is_file() and path.suffix in {".jsonl", ".json"}:
            assert _dev_signature({"x": 1}) not in path.read_text(encoding="utf-8", errors="ignore")
    for db in root.rglob("*.db"):
        with sqlite3.connect(db) as conn:
            tables = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
            if "audit_events" in tables:
                assert conn.execute("select count(*) from audit_events").fetchone()[0] == 0


def test_the_same_writers_work_once_the_key_is_set(enterprise_pack) -> None:
    """Control: the refusals above are about the missing key, not about the writers."""
    from docking_pro.db.workspace_db import init_team_db, query_audit_events

    enterprise_pack.mp.setenv(VAR, "a" * 64)
    init_team_db()
    record = audit_events.record_audit_event("login_success", "alice@example.com", {})
    (row,) = query_audit_events()
    assert row["hmac"] != _dev_signature(record)
    audit_events.verify_audit_event(row)


# --- strict mode ---------------------------------------------------------------


def test_strict_refuses_up_front_and_names_the_variable(enterprise_pack) -> None:
    enterprise_pack.mp.setenv("DOCKING_PRO_AUDIT_STRICT", "1")
    with pytest.raises(lm.ProductionDeployError) as excinfo:
        audit_events.refuse_if_audit_unsigned_under_strict()
    assert VAR in str(excinfo.value)
    assert ".env" in str(excinfo.value)

    with pytest.raises(lm.ProductionDeployError, match=VAR):
        audit_events.record_audit_event_best_effort("login_success", "alice@example.com", {})


def test_without_strict_nothing_refuses_up_front(enterprise_pack) -> None:
    audit_events.refuse_if_audit_unsigned_under_strict()  # must not raise


def test_strict_with_the_key_set_refuses_nothing(enterprise_pack) -> None:
    enterprise_pack.mp.setenv("DOCKING_PRO_AUDIT_STRICT", "1")
    enterprise_pack.mp.setenv(VAR, "a" * 64)
    audit_events.refuse_if_audit_unsigned_under_strict()


# --- the API says it in words --------------------------------------------------


def _app_with_handlers():
    from fastapi import FastAPI

    from docking_pro.api.error_handlers import register_error_handlers

    app = FastAPI()
    register_error_handlers(app)

    @app.get("/needs-key")
    def needs_key():
        audit_trail._sign_record({"x": 1})

    @app.get("/boom")
    def boom():
        raise RuntimeError("secret internals")

    return app


def test_a_request_that_needs_the_key_is_refused_in_words(enterprise_pack) -> None:
    from fastapi.testclient import TestClient

    client = TestClient(_app_with_handlers(), raise_server_exceptions=False)
    response = client.get("/needs-key")
    assert response.status_code == 503
    assert VAR in response.json()["detail"]

    # Control: an ordinary unexpected failure is still the opaque coded one.
    other = client.get("/boom")
    assert other.status_code == 500
    assert "secret internals" not in other.text
    assert VAR not in other.text


def test_client_config_carries_the_notice(enterprise_pack) -> None:
    """The banner reads this: the app is up, and the payload says what is off."""
    from fastapi.testclient import TestClient

    from docking_pro.api.server import create_app

    enterprise_pack.mp.setenv("DOCKING_PRO_UI", "react")
    enterprise_pack.mp.setenv("DOCKING_PRO_API_KEY", "k" * 24)
    body = TestClient(create_app()).get("/ui/client-config").json()
    assert [n["code"] for n in body["deploy_notices"]] == ["audit_hmac_key_missing"]
    assert VAR in body["deploy_notices"][0]["message"]
    assert body["tier"] == "enterprise"
