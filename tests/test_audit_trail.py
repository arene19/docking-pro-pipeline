"""Tests for Enterprise audit certificate export."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from docking_pro.compliance.audit_trail import (
    AuditIntegrityError,
    build_audit_record,
    export_audit_certificate_bytes,
    export_audit_certificate_pdf_bytes,
    load_audit_trail,
    load_audit_trail_verified,
    validate_run_id,
    write_audit_trail,
)


def test_export_audit_certificate_pdf_bytes(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("docking_pro.compliance.audit_trail.rel", lambda *parts: tmp_path.joinpath(*parts))
    runs_dir = tmp_path / "runs" / "run_001"
    runs_dir.mkdir(parents=True)
    config = {
        "project_name": "Audit Test",
        "ligands": {"warfarin": {"smiles": "CCO", "active": True}},
        "receptors": {"VKORC1": {"active": True, "pdb_id": "6WV3"}},
        "docking_params": {"exhaustiveness": 8},
    }
    write_audit_trail(runs_dir, config)
    pdf = export_audit_certificate_pdf_bytes("run_001")
    assert isinstance(pdf, bytes)
    assert type(pdf) is not bytearray
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 200

    audit = load_audit_trail_verified("run_001")
    assert audit["inputs"]["project_name"] == "Audit Test"
    assert (runs_dir / "audit.jsonl").is_file()


def test_write_audit_trail_appends_jsonl_without_overwriting(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("docking_pro.compliance.audit_trail.rel", lambda *parts: tmp_path.joinpath(*parts))
    runs_dir = tmp_path / "runs" / "run_append"
    runs_dir.mkdir(parents=True)
    config = {"project_name": "Append Test", "ligands": {}, "receptors": {}, "docking_params": {}}

    write_audit_trail(runs_dir, config)
    first_size = (runs_dir / "audit.jsonl").stat().st_size
    write_audit_trail(runs_dir, {**config, "project_name": "Append Test 2"})
    lines = (runs_dir / "audit.jsonl").read_text(encoding="utf-8").strip().splitlines()

    assert len(lines) == 2
    assert (runs_dir / "audit.jsonl").stat().st_size > first_size
    assert load_audit_trail_verified("run_append")["inputs"]["project_name"] == "Append Test 2"


def test_tampered_audit_log_is_rejected(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("docking_pro.compliance.audit_trail.rel", lambda *parts: tmp_path.joinpath(*parts))
    runs_dir = tmp_path / "runs" / "run_tamper"
    runs_dir.mkdir(parents=True)
    config = {"project_name": "Tamper Test", "ligands": {}, "receptors": {}, "docking_params": {}}
    write_audit_trail(runs_dir, config)

    log_path = runs_dir / "audit.jsonl"
    envelope = json.loads(log_path.read_text(encoding="utf-8").strip())
    envelope["record"]["inputs"]["project_name"] = "Evil Edit"
    log_path.write_text(json.dumps(envelope) + "\n", encoding="utf-8")

    assert load_audit_trail("run_tamper") is None
    with pytest.raises(AuditIntegrityError):
        load_audit_trail_verified("run_tamper")
    assert export_audit_certificate_pdf_bytes("run_tamper") == b""


@pytest.mark.parametrize(
    "bad_id",
    [
        "../../config.yaml",
        "foo/../OtherRun",
        "..",
        "run/id",
        "run\\id",
        "",
        "   ",
    ],
)
def test_load_audit_trail_rejects_traversal(bad_id: str) -> None:
    with pytest.raises(ValueError):
        validate_run_id(bad_id)
    assert load_audit_trail(bad_id) is None


def test_audit_record_uses_authenticated_identity_over_env_var(monkeypatch) -> None:
    """P11-006: an authenticated identity passed by the caller must win over
    the spoofable DOCKING_PRO_USER env var, and be flagged as authenticated."""
    monkeypatch.setenv("DOCKING_PRO_USER", "someone-claiming-to-be-admin")
    config = {"project_name": "Auth Test", "ligands": {}, "receptors": {}, "docking_params": {}}
    record = build_audit_record(
        Path("run_auth"),
        config,
        authenticated_user="api-key:alice",
    )
    assert record["user"] == "api-key:alice"
    assert record["user_source"] == "authenticated"


def test_audit_record_falls_back_to_env_var_when_unauthenticated(monkeypatch) -> None:
    """Without an authenticated identity, the env var is used only as a
    clearly-labeled dev fallback, never presented as authoritative."""
    monkeypatch.setenv("DOCKING_PRO_USER", "dev-user")
    config = {"project_name": "Fallback Test", "ligands": {}, "receptors": {}, "docking_params": {}}
    record = build_audit_record(Path("run_fallback"), config)
    assert record["user"] == "dev-user"
    assert record["user_source"] == "env_fallback"


def test_audit_record_defaults_to_local_when_no_identity_available(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_USER", raising=False)
    config = {"project_name": "Default Test", "ligands": {}, "receptors": {}, "docking_params": {}}
    record = build_audit_record(Path("run_default"), config)
    assert record["user"] == "local"
    assert record["user_source"] == "env_fallback"


def test_write_audit_trail_persists_authenticated_user(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("docking_pro.compliance.audit_trail.rel", lambda *parts: tmp_path.joinpath(*parts))
    monkeypatch.setenv("DOCKING_PRO_USER", "spoofed-name")
    runs_dir = tmp_path / "runs" / "run_auth_persist"
    runs_dir.mkdir(parents=True)
    config = {"project_name": "Auth Persist", "ligands": {}, "receptors": {}, "docking_params": {}}

    write_audit_trail(runs_dir, config, authenticated_user="session:bob")

    record = load_audit_trail_verified("run_auth_persist")
    assert record["user"] == "session:bob"
    assert record["user_source"] == "authenticated"

    certificate = export_audit_certificate_bytes("run_auth_persist").decode("utf-8")
    assert "User: session:bob" in certificate
    assert "env fallback" not in certificate

    pdf = export_audit_certificate_pdf_bytes("run_auth_persist")
    assert pdf.startswith(b"%PDF")


def test_export_audit_certificate_flags_unauthenticated_env_fallback_user(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("docking_pro.compliance.audit_trail.rel", lambda *parts: tmp_path.joinpath(*parts))
    monkeypatch.setenv("DOCKING_PRO_USER", "dev-user")
    runs_dir = tmp_path / "runs" / "run_env_fallback"
    runs_dir.mkdir(parents=True)
    config = {"project_name": "Env Fallback Cert", "ligands": {}, "receptors": {}, "docking_params": {}}

    write_audit_trail(runs_dir, config)

    certificate = export_audit_certificate_bytes("run_env_fallback").decode("utf-8")
    assert "User: dev-user (unauthenticated - env fallback)" in certificate

    pdf = export_audit_certificate_pdf_bytes("run_env_fallback")
    assert pdf.startswith(b"%PDF")
