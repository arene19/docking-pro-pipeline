"""Tests for Compliance pack electronic signatures."""

from __future__ import annotations

import json
from dataclasses import asdict

import pytest

from docking_pro.compliance.audit_trail import AuditIntegrityError, write_audit_trail
from docking_pro.compliance.pack.esign import (
    ESIGN_STATEMENT,
    EsignRecord,
    SignatureMeaning,
    append_esign_sidecar,
    compute_artifact_sha256,
    create_esign_record,
    sign_audit_certificate,
    verify_esign_record,
)
from docking_pro.db.workspace_db import init_team_db, query_audit_events
from docking_pro.licensing.rbac import Role, UserIdentity


@pytest.fixture
def enterprise_tier(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")


@pytest.fixture
def team_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import get_project_root

    get_project_root.cache_clear()
    init_team_db()
    yield tmp_path


def _manager_identity() -> UserIdentity:
    return UserIdentity(email="manager@example.com", role=Role.MANAGER, display_name="Pat Manager")


def _chemist_identity() -> UserIdentity:
    return UserIdentity(email="chemist@example.com", role=Role.CHEMIST, display_name="Casey Chemist")


def test_create_and_verify_esign_round_trip(enterprise_tier) -> None:
    digest = compute_artifact_sha256(b"certificate-bytes")
    record = create_esign_record(
        signer_user_id="admin@example.com",
        signer_display_name="Ada Admin",
        meaning=SignatureMeaning.APPROVED,
        artifact_sha256=digest,
        artifact_kind="audit_certificate_pdf",
        run_id="run_esign_rt",
        station_id=None,
    )
    assert record.meaning == "approved"
    assert record.statement == ESIGN_STATEMENT
    assert record.hmac
    assert verify_esign_record(record) is True
    assert verify_esign_record(asdict(record)) is True


def test_tampered_esign_record_fails(enterprise_tier) -> None:
    digest = compute_artifact_sha256(b"payload")
    record = create_esign_record(
        signer_user_id="admin@example.com",
        signer_display_name="Ada Admin",
        meaning=SignatureMeaning.REVIEWED,
        artifact_sha256=digest,
        artifact_kind="audit_certificate_text",
        run_id="run_esign_tamper",
    )
    tampered = asdict(record)
    tampered["meaning"] = "approved"
    with pytest.raises(AuditIntegrityError):
        verify_esign_record(tampered)


@pytest.mark.parametrize("tier", ["academic", "pro"])
def test_esign_rejected_when_compliance_pack_off(monkeypatch, tier: str) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    digest = compute_artifact_sha256(b"x")
    with pytest.raises(PermissionError, match="COMPLIANCE_PACK"):
        create_esign_record(
            signer_user_id="admin@example.com",
            signer_display_name="Ada",
            meaning=SignatureMeaning.REVIEWED,
            artifact_sha256=digest,
            artifact_kind="audit_certificate_pdf",
            run_id="run_denied",
        )


def test_sign_audit_certificate_writes_sidecar_and_event(
    tmp_path, monkeypatch, enterprise_tier, team_db
) -> None:
    monkeypatch.setattr("docking_pro.compliance.audit_trail.rel", lambda *parts: tmp_path.joinpath(*parts))
    monkeypatch.setattr("docking_pro.compliance.pack.esign.rel", lambda *parts: tmp_path.joinpath(*parts))

    runs_dir = tmp_path / "runs" / "run_esign_cert"
    runs_dir.mkdir(parents=True)
    config = {
        "project_name": "Esign Cert",
        "ligands": {"warfarin": {"smiles": "CCO", "active": True}},
        "receptors": {"VKORC1": {"active": True}},
        "docking_params": {},
    }
    write_audit_trail(runs_dir, config, authenticated_user="session:manager@example.com")

    pdf_bytes, record = sign_audit_certificate(
        "run_esign_cert",
        identity=_manager_identity(),
        meaning=SignatureMeaning.RELEASED_FOR_ARCHIVE,
        fmt="pdf",
    )

    assert isinstance(pdf_bytes, bytes)
    assert pdf_bytes.startswith(b"%PDF")
    assert record.meaning == "released_for_archive"
    assert record.signer_user_id == "manager@example.com"
    assert record.reauth_method == "sso_identity"
    assert verify_esign_record(record) is True

    sidecar = runs_dir / "esign.jsonl"
    assert sidecar.is_file()
    lines = sidecar.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    envelope = json.loads(lines[0])
    assert envelope["hmac"] == record.hmac
    assert envelope["record"]["artifact_sha256"] == record.artifact_sha256
    verify_esign_record({**envelope["record"], "hmac": envelope["hmac"]})

    events = query_audit_events(event_type="esign_applied")
    assert len(events) == 1
    detail = json.loads(events[0]["detail_json"])["detail"]
    assert detail["run_id"] == "run_esign_cert"
    assert detail["meaning"] == "released_for_archive"
    assert detail["artifact_sha256"] == record.artifact_sha256


def test_sign_requires_view_audit_trail_permission(
    tmp_path, monkeypatch, enterprise_tier, team_db
) -> None:
    monkeypatch.setattr("docking_pro.compliance.audit_trail.rel", lambda *parts: tmp_path.joinpath(*parts))
    monkeypatch.setattr("docking_pro.compliance.pack.esign.rel", lambda *parts: tmp_path.joinpath(*parts))
    runs_dir = tmp_path / "runs" / "run_esign_chemist"
    runs_dir.mkdir(parents=True)
    write_audit_trail(
        runs_dir,
        {"project_name": "No", "ligands": {}, "receptors": {}, "docking_params": {}},
    )
    with pytest.raises(PermissionError, match="view_audit_trail"):
        sign_audit_certificate("run_esign_chemist", identity=_chemist_identity())


def test_sign_requires_authenticated_identity(
    tmp_path, monkeypatch, enterprise_tier, team_db
) -> None:
    monkeypatch.setattr("docking_pro.compliance.audit_trail.rel", lambda *parts: tmp_path.joinpath(*parts))
    monkeypatch.setattr("docking_pro.compliance.pack.esign.rel", lambda *parts: tmp_path.joinpath(*parts))
    runs_dir = tmp_path / "runs" / "run_esign_noid"
    runs_dir.mkdir(parents=True)
    write_audit_trail(
        runs_dir,
        {"project_name": "No", "ligands": {}, "receptors": {}, "docking_params": {}},
    )
    with pytest.raises(PermissionError, match="authenticated SSO"):
        sign_audit_certificate("run_esign_noid", identity=None)


def test_verify_esign_reauth_sso_only_in_dev(monkeypatch, enterprise_tier) -> None:
    from docking_pro.compliance.pack.esign import verify_esign_reauth

    monkeypatch.delenv("DOCKING_PRO_ESIGN_REAUTH_SECRET", raising=False)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "dev")
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    monkeypatch.setattr(
        "docking_pro.compliance.pack.esign.is_production_deploy",
        lambda: False,
    )
    assert verify_esign_reauth(None) == "sso_identity"


def test_verify_esign_reauth_requires_secret_in_production(monkeypatch, enterprise_tier) -> None:
    from docking_pro.compliance.pack.esign import verify_esign_reauth

    monkeypatch.delenv("DOCKING_PRO_ESIGN_REAUTH_SECRET", raising=False)
    monkeypatch.setattr(
        "docking_pro.compliance.pack.esign.is_production_deploy",
        lambda: True,
    )
    with pytest.raises(PermissionError, match="DOCKING_PRO_ESIGN_REAUTH_SECRET"):
        verify_esign_reauth("anything")


def test_verify_esign_reauth_validates_pin(monkeypatch, enterprise_tier) -> None:
    from docking_pro.compliance.pack.esign import verify_esign_reauth

    monkeypatch.setenv("DOCKING_PRO_ESIGN_REAUTH_SECRET", "correct-horse")
    assert verify_esign_reauth("correct-horse") == "esign_reauth_secret"
    with pytest.raises(PermissionError, match="invalid PIN"):
        verify_esign_reauth("wrong-pin")
    with pytest.raises(PermissionError, match="PIN is required"):
        verify_esign_reauth(None)


def test_sign_audit_certificate_with_reauth_pin(
    tmp_path, monkeypatch, enterprise_tier, team_db
) -> None:
    monkeypatch.setenv("DOCKING_PRO_ESIGN_REAUTH_SECRET", "pin-secret")
    monkeypatch.setattr("docking_pro.compliance.audit_trail.rel", lambda *parts: tmp_path.joinpath(*parts))
    monkeypatch.setattr("docking_pro.compliance.pack.esign.rel", lambda *parts: tmp_path.joinpath(*parts))

    runs_dir = tmp_path / "runs" / "run_esign_pin"
    runs_dir.mkdir(parents=True)
    write_audit_trail(
        runs_dir,
        {
            "project_name": "Esign Pin",
            "ligands": {"warfarin": {"smiles": "CCO", "active": True}},
            "receptors": {"VKORC1": {"active": True}},
            "docking_params": {},
        },
        authenticated_user="session:manager@example.com",
    )

    with pytest.raises(PermissionError, match="PIN is required"):
        sign_audit_certificate(
            "run_esign_pin",
            identity=_manager_identity(),
            fmt="text",
        )

    text_bytes, record = sign_audit_certificate(
        "run_esign_pin",
        identity=_manager_identity(),
        password_or_reauth_token="pin-secret",
        fmt="text",
    )
    assert b"Electronic signature" in text_bytes
    assert record.reauth_method == "esign_reauth_secret"


def test_append_esign_sidecar_is_append_only(tmp_path, enterprise_tier) -> None:
    run_dir = tmp_path / "runs" / "run_append_esign"
    run_dir.mkdir(parents=True)
    digest = compute_artifact_sha256(b"a")
    first = create_esign_record(
        signer_user_id="a@example.com",
        signer_display_name="A",
        meaning=SignatureMeaning.REVIEWED,
        artifact_sha256=digest,
        artifact_kind="audit_certificate_text",
        run_id="run_append_esign",
    )
    second = create_esign_record(
        signer_user_id="b@example.com",
        signer_display_name="B",
        meaning=SignatureMeaning.APPROVED,
        artifact_sha256=compute_artifact_sha256(b"b"),
        artifact_kind="audit_certificate_text",
        run_id="run_append_esign",
    )
    append_esign_sidecar(run_dir, first)
    append_esign_sidecar(run_dir, second)
    lines = (run_dir / "esign.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert isinstance(first, EsignRecord)
