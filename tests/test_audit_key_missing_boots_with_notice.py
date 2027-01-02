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
    # It must not promise more than the code does: holds and purges refuse first, other admin actions can fail after acting.
    assert "legal holds" in strict["message"] and "already taken effect" in strict["message"]

    enterprise_pack.mp.setenv("DOCKING_PRO_AUDIT_STRICT", "0")
    (loose,) = deploy_notices()
    assert "OFF" in loose["message"]
    assert "refused" not in loose["message"]


def test_no_notice_once_the_key_is_set(enterprise_pack) -> None:
    """The control: the notice is satisfiable, so the banner test can go red."""
    assert _notice_codes() == ["audit_hmac_key_missing"]
    enterprise_pack.mp.setenv(VAR, "s3cret-audit-key-not-for-the-screen")
    lm.enforce_production_deploy()
    assert deploy_notices() == []


def test_the_notice_never_echoes_an_environment_value(enterprise_pack) -> None:
    """The notice is on every page load: no secret from the environment may ride in it.

    It can fail: the notice is present (the key is missing) and several secret-looking
    values are in the environment while it is built, in both strict modes.
    """
    secrets = {
        "DOCKING_PRO_SSO_COOKIE_SECRET": "cookie-secret-value-not-for-the-screen-0123456789",
        "DOCKING_PRO_API_KEY": "api-key-value-not-for-the-screen-0123456789",
        "DOCKING_PRO_WEBHOOK_SECRET": "webhook-secret-value-not-for-the-screen-0123",
    }
    for name, value in secrets.items():
        enterprise_pack.mp.setenv(name, value)
    for strict in ("", "1"):
        enterprise_pack.mp.setenv("DOCKING_PRO_AUDIT_STRICT", strict)
        notices = [n for n in deploy_notices() if n["code"] == "audit_hmac_key_missing"]
        assert len(notices) == 1
        for value in (*secrets.values(), enterprise_pack.enterprise_key):
            assert value not in notices[0]["message"]


def test_a_blank_key_counts_as_missing(enterprise_pack) -> None:
    """``DOCKING_PRO_AUDIT_HMAC_KEY=   `` (an .env line with nothing after the =) is no key."""
    enterprise_pack.mp.setenv(VAR, "   ")
    assert audit_trail.audit_signing_key_missing() is True
    assert _notice_codes() == ["audit_hmac_key_missing"]
    with pytest.raises(lm.ProductionDeployError, match=VAR):
        audit_trail._sign_record({"x": 1})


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
    # The pack ships DOCKING_PRO_AUDIT_STRICT=1, so the log has to say what strict does.
    assert any(VAR in w and "DOCKING_PRO_AUDIT_STRICT=1" in w and "refused" in w for w in warnings)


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


# --- the two places a run meets the missing key ---------------------------------


def _start_run(pack, *, dry_run: bool) -> None:
    """Enter the orchestrator's locked body with a config path that does not exist.

    The strict guard sits before the config is read, so a refusal shows as
    ``ProductionDeployError`` and anything else shows as ``FileNotFoundError``: the
    absent file is the probe that the guard did not fire.
    """
    from docking_pro.pipeline import orchestrator

    orchestrator._run_pipeline_locked(
        str(pack.root / "absent.yaml"),
        enable_plip=False,
        plip_requested=None,
        dry_run=dry_run,
        report_all=False,
        force_reprotonation=False,
        enable_flexible=False,
        progress_callback=None,
        outcome=None,
        skip_pre_dock_filter=False,
    )


def test_strict_refuses_a_run_before_any_compute(enterprise_pack) -> None:
    enterprise_pack.mp.setenv("DOCKING_PRO_AUDIT_STRICT", "1")
    with pytest.raises(lm.ProductionDeployError, match=VAR):
        _start_run(enterprise_pack, dry_run=False)


@pytest.mark.parametrize(
    "case",
    ["loose", "dry_run_under_strict", "key_set_under_strict", "academic_under_strict"],
)
def test_the_run_guard_does_not_fire_where_it_should_not(enterprise_pack, case) -> None:
    """Controls: each of these reaches the config read (FileNotFoundError), so the
    refusal above is specific to strict + no key + a real run on an audited tier."""
    mp = enterprise_pack.mp
    dry_run = case == "dry_run_under_strict"
    if case != "loose":
        mp.setenv("DOCKING_PRO_AUDIT_STRICT", "1")
    if case == "key_set_under_strict":
        mp.setenv(VAR, "a" * 64)
    if case == "academic_under_strict":
        mp.setenv("DOCKING_PRO_TIER", "academic")
        mp.delenv("DOCKING_PRO_LICENSE_KEY")
    with pytest.raises(FileNotFoundError):
        _start_run(enterprise_pack, dry_run=dry_run)


def test_a_finished_run_says_on_itself_that_it_has_no_audit_record(enterprise_pack) -> None:
    """Not strict, no key: the run completes, writes no audit files, and says why."""
    import json

    from docking_pro.pipeline import orchestrator

    run_dir = enterprise_pack.root / "runs" / "run_nokey"
    run_dir.mkdir(parents=True)
    manifest_path = run_dir / "manifest.json"
    manifest_path.write_text(json.dumps({"run_id": "run_nokey", "status": "completed"}), encoding="utf-8")

    wrote = orchestrator._write_run_audit_or_note_why_not(
        run_dir, {"project_name": "No Key"}, receptor_paths=[], manifest_path=manifest_path
    )

    assert wrote is False
    assert not (run_dir / "audit.jsonl").exists()
    assert not (run_dir / "audit.head.json").exists()
    (warning,) = json.loads(manifest_path.read_text(encoding="utf-8"))["warnings"]
    assert VAR in warning and ".env" in warning

    # Control: with the key the same call writes the record and adds no warning.
    enterprise_pack.mp.setenv(VAR, "a" * 64)
    manifest_path.write_text(json.dumps({"run_id": "run_nokey", "status": "completed"}), encoding="utf-8")
    wrote = orchestrator._write_run_audit_or_note_why_not(
        run_dir,
        {"project_name": "No Key", "ligands": {}, "receptors": {}, "docking_params": {}},
        receptor_paths=[],
        manifest_path=manifest_path,
    )
    assert wrote is True
    assert (run_dir / "audit.jsonl").is_file()
    assert "warnings" not in json.loads(manifest_path.read_text(encoding="utf-8"))


def test_the_startup_sweep_recovers_every_orphan_under_strict_with_no_key(enterprise_pack) -> None:
    """Strict + no key must not stop the sweep at the first orphaned run.

    Three runs left ``in_progress``; the audit event each one's failure would record
    cannot be signed. The sweep must still mark all three failed (and reach each one's
    webhook) rather than raising out of the first.
    """
    import json

    from docking_pro.workflow import run_manager

    enterprise_pack.mp.setenv("DOCKING_PRO_AUDIT_STRICT", "1")
    runs = enterprise_pack.root / "runs"
    names = ["run_001", "run_002", "run_003"]
    for name in names:
        (runs / name).mkdir(parents=True)
        (runs / name / "manifest.json").write_text(
            json.dumps({"run_id": name, "status": "in_progress", "started_at": "2020-01-01T00:00:00+00:00"}),
            encoding="utf-8",
        )

    recovered = run_manager.sweep_stale_in_progress_runs(stale_after_seconds=0)

    assert recovered == names
    for name in names:
        assert json.loads((runs / name / "manifest.json").read_text(encoding="utf-8"))["status"] == "failed"

    # Control: the same call from the UI/API path (may_raise left at its default) still
    # refuses under strict, so the flag above is what changed the sweep and nothing else.
    (runs / "run_004").mkdir()
    (runs / "run_004" / "manifest.json").write_text(
        json.dumps({"run_id": "run_004", "status": "in_progress"}), encoding="utf-8"
    )
    with pytest.raises(lm.ProductionDeployError, match=VAR):
        run_manager.mark_run_failed(runs / "run_004", "cancelled from the UI")


# --- strict refuses BEFORE the change, where the change is not undoable -----------
#
# ``record_audit_event_best_effort`` runs after the action it records. Under strict
# with no key the action would already have happened when the 503 arrived (the
# review's F1). These sites therefore refuse first; each test also shows the
# unguarded path (not strict) does the work, so the refusal is what stopped it.


def _station_then_strict(pack) -> str:
    from docking_pro.db.workspace_db import init_team_db
    from docking_pro.workspace.manager import create_station

    init_team_db()
    station = create_station("NoKey")  # before strict: creating a station is itself audited
    pack.mp.setenv("DOCKING_PRO_AUDIT_STRICT", "1")
    return station


def test_strict_refuses_legal_holds_before_touching_the_store(enterprise_pack) -> None:
    from docking_pro.compliance.pack.retention_policy import clear_legal_hold, list_holds, set_legal_hold

    station = _station_then_strict(enterprise_pack)
    with pytest.raises(lm.ProductionDeployError, match=VAR):
        set_legal_hold(station, None, reason="litigation", user_id="admin@example.com")
    assert list_holds() == [], "the hold must not exist when the call was refused"

    # Control: without strict the same call goes ahead (the audit trail is off, not the feature).
    enterprise_pack.mp.setenv("DOCKING_PRO_AUDIT_STRICT", "0")
    set_legal_hold(station, None, reason="litigation", user_id="admin@example.com")
    assert len(list_holds()) == 1

    enterprise_pack.mp.setenv("DOCKING_PRO_AUDIT_STRICT", "1")
    with pytest.raises(lm.ProductionDeployError, match=VAR):
        clear_legal_hold(station, None, user_id="admin@example.com")
    assert len(list_holds()) == 1, "a refused clear must leave the hold in place"


def test_an_audit_event_purge_refuses_with_no_key_and_deletes_nothing(enterprise_pack) -> None:
    """Strict or not, with no key: the purge verifies each matched row first, which needs the key.

    That refusal comes before the archive is written and before anything is deleted, so no
    extra strict guard is needed (and none can be reached: the verification raises first).
    """
    from datetime import datetime, timedelta, timezone

    from docking_pro.compliance.pack.retention_policy import purge_old_audit_events
    from docking_pro.db.workspace_db import init_team_db, query_audit_events

    init_team_db()
    enterprise_pack.mp.setenv(VAR, "a" * 64)
    audit_events.record_audit_event("login_success", "alice@example.com", {})
    enterprise_pack.mp.delenv(VAR)
    later = datetime.now(timezone.utc) + timedelta(days=30)

    for strict in ("0", "1"):
        enterprise_pack.mp.setenv("DOCKING_PRO_AUDIT_STRICT", strict)
        with pytest.raises(lm.ProductionDeployError, match=VAR):
            purge_old_audit_events(1, user="admin@example.com", now=later)
        assert len(query_audit_events()) == 1, "a refused purge must delete nothing"
        assert not list(enterprise_pack.root.rglob("audit_events_archive")), "and must write no archive"

    # Control: with the key the same call deletes the row, so the refusal above is about the key.
    enterprise_pack.mp.setenv(VAR, "a" * 64)
    enterprise_pack.mp.setenv("DOCKING_PRO_AUDIT_STRICT", "1")
    assert purge_old_audit_events(1, user="admin@example.com", now=later).events_deleted == 1


def _seed_old_run(station: str) -> Path:
    """A finished run far older than any retention window, with a bulk artifact to purge."""
    import json

    from docking_pro.paths import active_station_context, rel

    with active_station_context(station):
        run_dir = rel("runs", "run_old")
        run_dir.mkdir(parents=True, exist_ok=True)
        manifest = {
            "run_id": "run_old",
            "project_name": "Old",
            "started_at": "2020-01-01T00:00:00+00:00",
            "completed_at": "2020-01-01T01:00:00+00:00",
            "status": "completed",
        }
        (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (run_dir / "config_snapshot.yaml").write_text("project_name: Old\n", encoding="utf-8")
        (run_dir / "batch_results.csv").write_text("ligand,score\na,-7.0\n", encoding="utf-8")
        return run_dir.resolve()


def test_strict_refuses_a_retention_purge_before_deleting_anything(enterprise_pack) -> None:
    """The function every caller uses (API route, legacy Streamlit button) refuses first.

    With real data to delete, so the test fails if the guard is removed: the audit call
    after the purge would still raise, but the run's artifacts would already be gone.
    """
    from docking_pro.compliance.retention import apply_retention_policy

    station = _station_then_strict(enterprise_pack)
    results = _seed_old_run(station) / "batch_results.csv"
    assert results.is_file()

    with pytest.raises(lm.ProductionDeployError, match=VAR):
        apply_retention_policy(30, station_id=station, dry_run=False)
    assert results.is_file(), "a refused purge must delete nothing"

    # A dry run deletes nothing, so strict does not refuse it (IQ/OQ uses it).
    preview = apply_retention_policy(30, station_id=station, dry_run=True)
    assert preview.purged == [] and results.is_file()

    # Control: not strict, the same call purges the bulk artifact.
    enterprise_pack.mp.setenv("DOCKING_PRO_AUDIT_STRICT", "0")
    apply_retention_policy(30, station_id=station, dry_run=False)
    assert not results.exists()


def test_strict_does_not_refuse_a_retention_purge_on_a_tier_without_an_audit_trail(enterprise_pack) -> None:
    """Academic has no audit trail to keep: the guard must leave its purge alone."""
    from docking_pro.compliance.retention import apply_retention_policy

    station = _station_then_strict(enterprise_pack)
    results = _seed_old_run(station) / "batch_results.csv"
    enterprise_pack.mp.setenv("DOCKING_PRO_TIER", "academic")
    enterprise_pack.mp.delenv("DOCKING_PRO_LICENSE_KEY")

    apply_retention_policy(30, station_id=station, dry_run=False)
    assert not results.exists()


def test_the_retention_route_answers_503_and_deletes_nothing_under_strict(enterprise_pack) -> None:
    from fastapi.testclient import TestClient

    from docking_pro.api.server import create_app

    station = _station_then_strict(enterprise_pack)
    results = _seed_old_run(station) / "batch_results.csv"
    enterprise_pack.mp.setenv("DOCKING_PRO_UI", "react")
    enterprise_pack.mp.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    enterprise_pack.mp.setenv("DOCKING_PRO_API_KEY", "k" * 24)
    client = TestClient(create_app(), raise_server_exceptions=False)
    headers = {"X-API-Key": "k" * 24}
    body = {"retention_days": 30, "station_id": station}

    strict = client.post("/admin/retention/apply", json=body, headers=headers)
    assert strict.status_code == 503, strict.text
    assert VAR in strict.json()["detail"]
    assert results.is_file(), "the 503 must not be the answer to a purge that already happened"

    enterprise_pack.mp.setenv("DOCKING_PRO_AUDIT_STRICT", "0")
    loose = client.post("/admin/retention/apply", json=body, headers=headers)
    assert loose.status_code == 200, loose.text  # control: the route itself works
    assert not results.exists()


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
