"""Tests for shared Enterprise ELN/LIMS connector dispatch (Chat 0)."""

from __future__ import annotations

import pytest

from docking_pro.integrations.eln.base import ElnConnector, ElnPushResult
from docking_pro.integrations.eln.config import ELN_ENABLED_ENV, parse_enabled_connectors
from docking_pro.integrations.eln.dispatch import (
    maybe_push_eln_hits,
    register_connector,
)
from docking_pro.integrations.eln.payload import ELN_MAX_LIGANDS_ENV, HitExportPayload
from docking_pro.licensing.tier_manager import Feature, TierManager


@pytest.fixture(autouse=True)
def _isolate_eln_registry():
    from docking_pro.integrations.eln import dispatch as eln_dispatch

    original = dict(eln_dispatch._CONNECTOR_REGISTRY)
    eln_dispatch._CONNECTOR_REGISTRY.clear()
    yield
    eln_dispatch._CONNECTOR_REGISTRY.clear()
    eln_dispatch._CONNECTOR_REGISTRY.update(original)


class _FakeConnector(ElnConnector):
    name = "fake"

    def __init__(self, *, configured: bool = True, result: ElnPushResult | None = None) -> None:
        self._configured = configured
        self._result = result or ElnPushResult(ok=True, external_id="ext-1")
        self.calls: list[HitExportPayload] = []

    def is_configured(self) -> bool:
        return self._configured

    def push_hits(self, payload: HitExportPayload) -> ElnPushResult:
        self.calls.append(payload)
        return self._result


class _RaisingConnector(ElnConnector):
    name = "raising"

    def is_configured(self) -> bool:
        return True

    def push_hits(self, payload: HitExportPayload) -> ElnPushResult:
        raise RuntimeError("boom")


def test_eln_connectors_is_enterprise_feature(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    assert TierManager.from_env().is_feature_enabled(Feature.ELN_CONNECTORS) is True
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    assert TierManager.from_env().is_feature_enabled(Feature.ELN_CONNECTORS) is False


@pytest.mark.parametrize("tier", ["academic", "pro"])
def test_maybe_push_eln_hits_skips_on_non_enterprise_tier(monkeypatch, tier: str) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    fake = _FakeConnector()
    register_connector("benchling", fake)
    results = maybe_push_eln_hits(
        run_id="run_1",
        station_id="StationA",
        project_name="Test",
        status="completed",
    )
    assert results == []
    assert fake.calls == []


def test_maybe_push_eln_hits_skips_non_success_status(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    fake = _FakeConnector()
    register_connector("benchling", fake)
    results = maybe_push_eln_hits(
        run_id="run_1",
        station_id="StationA",
        project_name="Test",
        status="failed",
    )
    assert results == []
    assert fake.calls == []


def test_maybe_push_eln_hits_success_path_with_fake_connector(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    run_dir = tmp_path / "run_ok"
    poses = run_dir / "docked_poses" / "VKORC1"
    poses.mkdir(parents=True)
    (poses / "VKORC1_screening_results.csv").write_text(
        "ligand_name,best_affinity,best_cnn_affinity,SMILES,target_name\n"
        "lig_a,-9.5,-8.1,CCO,VKORC1\n"
        "lig_b,-7.0,,CCN,VKORC1\n",
        encoding="utf-8",
    )
    manifest_path = run_dir / "manifest.json"
    manifest_path.write_text(
        '{"project_name": "ELN Screen", "completed_at": "2026-07-10T12:00:00+00:00",'
        f' "artifact_dir": "{run_dir.as_posix()}"}}',
        encoding="utf-8",
    )
    fake = _FakeConnector()
    register_connector("benchling", fake)
    results = maybe_push_eln_hits(
        run_id="run_ok",
        station_id="StationA",
        project_name=None,
        status="completed",
        manifest_path=str(manifest_path),
    )
    assert len(results) == 1
    assert results[0].ok is True
    assert results[0].external_id == "ext-1"
    assert len(fake.calls) == 1
    payload = fake.calls[0]
    assert payload.station_id == "StationA"
    assert payload.run_id == "run_ok"
    assert payload.project_name == "ELN Screen"
    assert payload.source == "arene_docking"
    assert payload.schema_version == 1
    assert len(payload.ligands) == 2
    assert payload.ligands[0].ligand_name == "lig_a"
    assert payload.ligands[0].best_affinity == pytest.approx(-9.5)
    assert payload.ligands[0].smiles == "CCO"


def test_maybe_push_eln_hits_failure_does_not_raise(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    register_connector("benchling", _RaisingConnector())
    results = maybe_push_eln_hits(
        run_id="run_1",
        station_id="StationA",
        project_name="Test",
        status="completed",
    )
    assert len(results) == 1
    assert results[0].ok is False
    assert "boom" in (results[0].error or "")


def _push_two_connectors(monkeypatch, tmp_path, *, strict: bool, audit_down: bool):
    """Run the automatic push with connectors ``alpha`` then ``beta``.

    Returns ``(results, manifest, alpha, beta, audit_attempts)``. ``audit_attempts``
    counts calls to the audit write, so a test can tell "audit not reached" from
    "audit reached and failed".
    """
    import json

    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv(ELN_ENABLED_ENV, "alpha,beta")
    if strict:
        monkeypatch.setenv("DOCKING_PRO_AUDIT_STRICT", "1")
    else:
        monkeypatch.delenv("DOCKING_PRO_AUDIT_STRICT", raising=False)
    attempts: list[str] = []

    def _audit(event_type, user, detail, *, user_source=None):
        attempts.append(event_type)
        if audit_down:
            raise OSError("audit db down")

    monkeypatch.setattr("docking_pro.compliance.audit_events.record_audit_event", _audit)
    monkeypatch.setattr("docking_pro.identity.resolve_run_user", lambda: "server-process")

    alpha = _FakeConnector(result=ElnPushResult(ok=True, external_id="ALPHA-1"))
    beta = _FakeConnector(result=ElnPushResult(ok=True, external_id="BETA-1"))
    register_connector("alpha", alpha)
    register_connector("beta", beta)
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"project_name": "ELN Screen"}), encoding="utf-8")

    results = maybe_push_eln_hits(
        run_id="run_1",
        station_id="StationA",
        project_name=None,
        status="completed",
        manifest_path=str(manifest_path),
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    return results, manifest, alpha, beta, attempts


def test_strict_audit_failure_still_records_the_push_that_happened(
    monkeypatch, tmp_path, caplog
) -> None:
    """#164: under STRICT a failing audit write raised BEFORE the manifest stamp, so a push
    that had already reached the ELN left no external id on the run manifest."""
    results, manifest, alpha, beta, attempts = _push_two_connectors(
        monkeypatch, tmp_path, strict=True, audit_down=True
    )

    assert [(r.ok, r.external_id) for r in results] == [(True, "ALPHA-1")]
    stamp = manifest["eln_push"]["alpha"]
    assert (stamp["ok"], stamp["external_id"]) == (True, "ALPHA-1")
    # Strictness is not weakened: the audit failure still stops the loop (fail closed,
    # no further unaudited push) and is still reported in the log.
    assert attempts == ["eln_push"]
    assert len(beta.calls) == 0 and "beta" not in manifest["eln_push"]
    assert "audit db down" in caplog.text


@pytest.mark.parametrize(
    ("strict", "audit_down"), [(True, False), (False, False), (False, True)]
)
def test_every_connector_is_stamped_unless_strict_audit_fails(
    monkeypatch, tmp_path, strict: bool, audit_down: bool
) -> None:
    """Controls for the test above: audit healthy, or not strict, nothing changes."""
    results, manifest, alpha, beta, attempts = _push_two_connectors(
        monkeypatch, tmp_path, strict=strict, audit_down=audit_down
    )

    assert [r.external_id for r in results] == ["ALPHA-1", "BETA-1"]
    assert manifest["eln_push"]["alpha"]["external_id"] == "ALPHA-1"
    assert manifest["eln_push"]["beta"]["external_id"] == "BETA-1"
    assert attempts == ["eln_push", "eln_push"]


def test_payload_omits_smiles_when_redaction_enabled(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_API_REDACT_JOBS", "1")
    run_dir = tmp_path / "run_redact"
    poses = run_dir / "docked_poses" / "T1"
    poses.mkdir(parents=True)
    (poses / "T1_screening_results.csv").write_text(
        "ligand_name,best_affinity,SMILES\nlig_a,-8.0,CCO\n",
        encoding="utf-8",
    )
    payload = HitExportPayload.from_run_artifacts(
        "StationA",
        "run_redact",
        manifest={"artifact_dir": str(run_dir), "project_name": "Redact"},
    )
    assert len(payload.ligands) == 1
    assert payload.ligands[0].smiles is None


def test_payload_caps_max_ligands(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv(ELN_MAX_LIGANDS_ENV, "2")
    run_dir = tmp_path / "run_cap"
    poses = run_dir / "docked_poses" / "T1"
    poses.mkdir(parents=True)
    rows = ["ligand_name,best_affinity"]
    for i in range(5):
        rows.append(f"lig_{i},{-10.0 + i}")
    (poses / "T1_screening_results.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    payload = HitExportPayload.from_run_artifacts(
        "StationA",
        "run_cap",
        manifest={"artifact_dir": str(run_dir)},
    )
    assert len(payload.ligands) == 2
    assert payload.ligands[0].ligand_name == "lig_0"
    assert payload.ligands[1].ligand_name == "lig_1"


def test_parse_enabled_connectors_empty_and_list() -> None:
    assert parse_enabled_connectors("") == []
    assert parse_enabled_connectors("benchling, Dotmatics ,cdd,benchling") == [
        "benchling",
        "dotmatics",
        "cdd",
    ]


def test_unconfigured_connector_skipped(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    fake = _FakeConnector(configured=False)
    register_connector("benchling", fake)
    results = maybe_push_eln_hits(
        run_id="run_1",
        station_id="StationA",
        project_name="Test",
        status="completed",
    )
    assert len(results) == 1
    assert results[0].ok is False
    assert fake.calls == []
