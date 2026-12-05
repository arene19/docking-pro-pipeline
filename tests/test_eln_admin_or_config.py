"""Lightweight tests for ELN Admin/config helpers (no Streamlit runtime)."""

from __future__ import annotations

import pytest

from docking_pro.integrations.eln.base import ElnConnector, ElnPushResult
from docking_pro.integrations.eln.config import (
    CONNECTOR_REQUIRED_ENV_VARS,
    ELN_ENABLED_ENV,
    KNOWN_CONNECTOR_KEYS,
    list_connector_statuses,
    parse_enabled_connectors,
    probe_connector_connection,
    resolve_enabled_connectors,
    setup_caption_for,
)
from docking_pro.integrations.eln.dispatch import register_connector
from docking_pro.integrations.eln.payload import HitExportPayload


@pytest.fixture
def _isolate_eln_registry(monkeypatch):
    """Keep fakes from being overwritten by vendor auto-import."""
    from docking_pro.integrations.eln import dispatch as eln_dispatch

    original = dict(eln_dispatch._CONNECTOR_REGISTRY)
    eln_dispatch._CONNECTOR_REGISTRY.clear()
    monkeypatch.setattr(eln_dispatch, "_ensure_connectors_loaded", lambda: None)
    yield
    eln_dispatch._CONNECTOR_REGISTRY.clear()
    eln_dispatch._CONNECTOR_REGISTRY.update(original)


class _StatusFake(ElnConnector):
    name = "status_fake"

    def __init__(self, *, configured: bool = True) -> None:
        self._configured = configured

    def is_configured(self) -> bool:
        return self._configured

    def push_hits(self, payload: HitExportPayload) -> ElnPushResult:
        return ElnPushResult(ok=True)


def test_parse_enabled_connectors_trims_and_dedupes() -> None:
    assert parse_enabled_connectors(None) == []
    assert parse_enabled_connectors("  ") == []
    assert parse_enabled_connectors("Benchling, cdd ,BENCHLING,dotmatics") == [
        "benchling",
        "cdd",
        "dotmatics",
    ]


def test_resolve_enabled_connectors_reads_env(monkeypatch) -> None:
    monkeypatch.delenv(ELN_ENABLED_ENV, raising=False)
    assert resolve_enabled_connectors() == []
    monkeypatch.setenv(ELN_ENABLED_ENV, "cdd,benchling")
    assert resolve_enabled_connectors() == ["cdd", "benchling"]


def test_known_connectors_have_required_env_docs() -> None:
    assert KNOWN_CONNECTOR_KEYS == frozenset({"benchling", "dotmatics", "cdd"})
    for key in KNOWN_CONNECTOR_KEYS:
        assert key in CONNECTOR_REQUIRED_ENV_VARS
        assert CONNECTOR_REQUIRED_ENV_VARS[key]
        caption = setup_caption_for(key)
        assert "Required:" in caption
        assert "DOCKING_PRO_" in caption


def test_setup_caption_unknown_connector() -> None:
    caption = setup_caption_for("acme_eln")
    assert "Unknown connector" in caption
    assert ELN_ENABLED_ENV in caption


def test_list_connector_statuses_enabled_vs_configured(monkeypatch, _isolate_eln_registry) -> None:
    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    register_connector("benchling", _StatusFake(configured=True))
    register_connector("cdd", _StatusFake(configured=False))
    rows = {row.key: row for row in list_connector_statuses()}
    assert rows["benchling"].enabled is True
    assert rows["benchling"].registered is True
    assert rows["benchling"].configured is True
    assert rows["cdd"].enabled is False
    assert rows["cdd"].registered is True
    assert rows["cdd"].configured is False
    assert rows["dotmatics"].enabled is False
    for row in rows.values():
        blob = " ".join(row.required_env_vars + row.optional_env_vars)
        assert "sk-" not in blob


def test_probe_connector_connection_config_only(monkeypatch, _isolate_eln_registry) -> None:
    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    register_connector("benchling", _StatusFake(configured=True))
    result = probe_connector_connection("benchling")
    assert result.ok is True
    assert result.pinged is False
    assert "config looks valid" in result.message


def test_probe_connector_connection_uses_ping_when_present(monkeypatch, _isolate_eln_registry) -> None:
    class _Pingable(_StatusFake):
        def ping(self) -> bool:
            return True

    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    register_connector("benchling", _Pingable(configured=True))
    result = probe_connector_connection("benchling")
    assert result.ok is True
    assert result.pinged is True
    assert "Ping OK" in result.message


def test_probe_connector_connection_not_enabled(monkeypatch, _isolate_eln_registry) -> None:
    monkeypatch.delenv(ELN_ENABLED_ENV, raising=False)
    register_connector("benchling", _StatusFake(configured=True))
    result = probe_connector_connection("benchling")
    assert result.ok is False
    assert ELN_ENABLED_ENV in result.message


def test_admin_tab_wires_eln_section() -> None:
    """Smoke: Admin tab defines the ELN section and gates on Feature + permission."""
    from pathlib import Path

    source = Path("src/docking_pro/ui/components/admin_tab.py").read_text(encoding="utf-8")
    assert "_render_eln_connectors_section" in source
    assert "Feature.ELN_CONNECTORS" in source
    assert "Permission.VIEW_AUDIT_TRAIL" in source
    assert "ELN / LIMS connectors" in source
    assert "probe_connector_connection" in source
    assert "_render_benchling_dry_run_wizard" in source
    assert "Benchling dry-run wizard" in source
    assert "Push dry-run sample (live)" in source
    assert "build_eln_dry_run_payload" in source
    assert "I understand this creates assay result rows" in source


def test_probe_uses_real_benchling_ping_when_configured(
    monkeypatch, _isolate_eln_registry
) -> None:
    """With real BenchlingConnector.ping, probe reports pinged=True (mocked HTTP)."""
    from unittest.mock import MagicMock, patch

    from docking_pro.integrations.eln.benchling import (
        BENCHLING_API_KEY_ENV,
        BENCHLING_BASE_URL_ENV,
        BENCHLING_SCHEMA_ID_ENV,
        BenchlingConnector,
    )

    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    monkeypatch.setenv(BENCHLING_BASE_URL_ENV, "https://example.benchling.com/api/v2")
    monkeypatch.setenv(BENCHLING_API_KEY_ENV, "bl_test_key")
    monkeypatch.setenv(BENCHLING_SCHEMA_ID_ENV, "assaysch_test123")
    register_connector("benchling", BenchlingConnector())

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"id": "assaysch_test123", "name": "Hits"}
    with patch(
        "docking_pro.integrations.eln.benchling.requests.get",
        return_value=mock_response,
    ):
        result = probe_connector_connection("benchling")
    assert result.ok is True
    assert result.pinged is True
    assert "Ping OK" in result.message
