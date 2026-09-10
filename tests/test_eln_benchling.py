"""Tests for the Benchling ELN Assay Results connector (Chat 1)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from docking_pro.integrations.eln.base import ElnPushResult
from docking_pro.integrations.eln.benchling import (
    BENCHLING_API_KEY_ENV,
    BENCHLING_ASSAY_ID_ENV,
    BENCHLING_BASE_URL_ENV,
    BENCHLING_PROJECT_ID_ENV,
    BENCHLING_SCHEMA_ID_ENV,
    BenchlingConnector,
)
from docking_pro.integrations.eln.dispatch import get_registered_connectors
from docking_pro.integrations.eln.payload import HitExportPayload, HitLigand


@pytest.fixture
def connector() -> BenchlingConnector:
    return BenchlingConnector()


@pytest.fixture
def sample_payload() -> HitExportPayload:
    return HitExportPayload(
        station_id="StationA",
        run_id="run_42",
        project_name="Screen X",
        completed_at="2026-07-10T12:00:00+00:00",
        ligands=[
            HitLigand(
                ligand_name="lig_a",
                smiles="CCO",
                best_affinity=-9.5,
                best_cnn_affinity=-8.1,
                target="VKORC1",
                interactions_summary="H-bond",
            ),
            HitLigand(
                ligand_name="lig_b",
                smiles="CCN",
                best_affinity=-7.0,
                target="VKORC1",
            ),
        ],
    )


def _configure(monkeypatch, *, schema_via: str = "schema") -> None:
    monkeypatch.setenv(BENCHLING_BASE_URL_ENV, "https://example.benchling.com/api/v2")
    monkeypatch.setenv(BENCHLING_API_KEY_ENV, "bl_test_key")
    monkeypatch.delenv(BENCHLING_SCHEMA_ID_ENV, raising=False)
    monkeypatch.delenv(BENCHLING_ASSAY_ID_ENV, raising=False)
    if schema_via == "schema":
        monkeypatch.setenv(BENCHLING_SCHEMA_ID_ENV, "assaysch_test123")
    else:
        monkeypatch.setenv(BENCHLING_ASSAY_ID_ENV, "assaysch_from_assay")
    monkeypatch.setenv(BENCHLING_PROJECT_ID_ENV, "src_project1")


def test_benchling_registers_under_benchling_key() -> None:
    connectors = get_registered_connectors()
    assert "benchling" in connectors
    assert isinstance(connectors["benchling"], BenchlingConnector)


def test_is_configured_false_when_missing_env(connector: BenchlingConnector, monkeypatch) -> None:
    monkeypatch.delenv(BENCHLING_BASE_URL_ENV, raising=False)
    monkeypatch.delenv(BENCHLING_API_KEY_ENV, raising=False)
    monkeypatch.delenv(BENCHLING_SCHEMA_ID_ENV, raising=False)
    monkeypatch.delenv(BENCHLING_ASSAY_ID_ENV, raising=False)
    assert connector.is_configured() is False


def test_is_configured_false_for_placeholder_base_url(
    connector: BenchlingConnector, monkeypatch
) -> None:
    monkeypatch.setenv(BENCHLING_BASE_URL_ENV, "https://YOUR.benchling.com/api/v2")
    monkeypatch.setenv(BENCHLING_API_KEY_ENV, "bl_test_key")
    monkeypatch.setenv(BENCHLING_SCHEMA_ID_ENV, "assaysch_test123")
    assert connector.is_configured() is False


def test_is_configured_true_with_schema_id(connector: BenchlingConnector, monkeypatch) -> None:
    _configure(monkeypatch, schema_via="schema")
    assert connector.is_configured() is True


def test_is_configured_true_with_assay_id_fallback(
    connector: BenchlingConnector, monkeypatch
) -> None:
    _configure(monkeypatch, schema_via="assay")
    assert connector.is_configured() is True


def test_push_hits_unconfigured_returns_ok_false(
    connector: BenchlingConnector, monkeypatch, sample_payload: HitExportPayload
) -> None:
    monkeypatch.delenv(BENCHLING_BASE_URL_ENV, raising=False)
    monkeypatch.delenv(BENCHLING_API_KEY_ENV, raising=False)
    monkeypatch.delenv(BENCHLING_SCHEMA_ID_ENV, raising=False)
    monkeypatch.delenv(BENCHLING_ASSAY_ID_ENV, raising=False)
    with patch("docking_pro.integrations.eln.benchling.requests.post") as post:
        result = connector.push_hits(sample_payload)
    assert result.ok is False
    assert "not configured" in (result.error or "")
    post.assert_not_called()


def test_push_hits_success(connector: BenchlingConnector, monkeypatch, sample_payload) -> None:
    _configure(monkeypatch)
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "assayResults": [{"id": "asr_abc"}, {"id": "asr_def"}],
    }
    with patch(
        "docking_pro.integrations.eln.benchling.requests.post",
        return_value=mock_response,
    ) as post:
        result = connector.push_hits(sample_payload)

    assert result == ElnPushResult(ok=True, external_id="asr_abc,asr_def")
    post.assert_called_once()
    args, kwargs = post.call_args
    assert args[0] == "https://example.benchling.com/api/v2/assay-results"
    assert kwargs["timeout"] == 10
    assert kwargs["auth"] == ("bl_test_key", "")
    body = kwargs["json"]
    assert "assayResults" in body
    assert len(body["assayResults"]) == 2
    first = body["assayResults"][0]
    assert first["schemaId"] == "assaysch_test123"
    assert first["projectId"] == "src_project1"
    assert first["fields"]["ligand_name"]["value"] == "lig_a"
    assert first["fields"]["best_affinity"]["value"] == pytest.approx(-9.5)
    assert first["fields"]["smiles"]["value"] == "CCO"
    assert first["fields"]["run_id"]["value"] == "run_42"


def test_push_hits_http_4xx_returns_ok_false(
    connector: BenchlingConnector, monkeypatch, sample_payload
) -> None:
    _configure(monkeypatch)
    mock_response = MagicMock()
    mock_response.status_code = 400
    mock_response.reason = "Bad Request"
    mock_response.text = '{"error": "invalid schema"}'
    with patch(
        "docking_pro.integrations.eln.benchling.requests.post",
        return_value=mock_response,
    ):
        result = connector.push_hits(sample_payload)
    assert result.ok is False
    assert result.external_id is None
    assert "HTTP 400" in (result.error or "")


def test_push_hits_network_error_does_not_raise(
    connector: BenchlingConnector, monkeypatch, sample_payload
) -> None:
    import requests as _requests

    _configure(monkeypatch)
    with patch(
        "docking_pro.integrations.eln.benchling.requests.post",
        side_effect=_requests.Timeout("timed out"),
    ):
        result = connector.push_hits(sample_payload)
    assert result.ok is False
    assert result.error


def test_push_hits_empty_ligands_still_posts_metadata(
    connector: BenchlingConnector, monkeypatch
) -> None:
    _configure(monkeypatch)
    payload = HitExportPayload(
        station_id="StationA",
        run_id="run_empty",
        ligands=[],
    )
    mock_response = MagicMock()
    mock_response.status_code = 201
    mock_response.json.return_value = {"assayResults": [{"id": "asr_meta"}]}
    with patch(
        "docking_pro.integrations.eln.benchling.requests.post",
        return_value=mock_response,
    ) as post:
        result = connector.push_hits(payload)
    assert result.ok is True
    assert result.external_id == "asr_meta"
    body = post.call_args.kwargs["json"]
    assert len(body["assayResults"]) == 1
    assert body["assayResults"][0]["fields"]["ligand_count"]["value"] == 0


def test_ping_success_gets_schema(connector: BenchlingConnector, monkeypatch) -> None:
    _configure(monkeypatch)
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"id": "assaysch_test123", "name": "Docking Hits"}
    with patch(
        "docking_pro.integrations.eln.benchling.requests.get",
        return_value=mock_response,
    ) as get:
        ok, message = connector.ping()
    assert ok is True
    assert "Ping OK" in message
    assert "Docking Hits" in message
    get.assert_called_once()
    args, kwargs = get.call_args
    assert args[0] == (
        "https://example.benchling.com/api/v2/assay-result-schemas/assaysch_test123"
    )
    assert kwargs["auth"] == ("bl_test_key", "")
    assert kwargs["timeout"] == 10


def test_ping_http_error(connector: BenchlingConnector, monkeypatch) -> None:
    _configure(monkeypatch)
    mock_response = MagicMock()
    mock_response.status_code = 404
    mock_response.reason = "Not Found"
    mock_response.text = '{"error": "schema missing"}'
    with patch(
        "docking_pro.integrations.eln.benchling.requests.get",
        return_value=mock_response,
    ):
        ok, message = connector.ping()
    assert ok is False
    assert "HTTP 404" in message


def test_ping_unconfigured(connector: BenchlingConnector, monkeypatch) -> None:
    monkeypatch.delenv(BENCHLING_BASE_URL_ENV, raising=False)
    monkeypatch.delenv(BENCHLING_API_KEY_ENV, raising=False)
    monkeypatch.delenv(BENCHLING_SCHEMA_ID_ENV, raising=False)
    monkeypatch.delenv(BENCHLING_ASSAY_ID_ENV, raising=False)
    with patch("docking_pro.integrations.eln.benchling.requests.get") as get:
        ok, message = connector.ping()
    assert ok is False
    assert "not configured" in message
    get.assert_not_called()


def test_build_eln_dry_run_payload_labels() -> None:
    from docking_pro.integrations.eln.payload import build_eln_dry_run_payload

    payload = build_eln_dry_run_payload(ligand_count=2)
    assert payload.source == "arene_docking_eln_dryrun"
    assert payload.run_id == "ELN_DRYRUN_SAMPLE"
    assert len(payload.ligands) == 2
    assert payload.ligands[0].ligand_name == "ELN_DRYRUN_01"
    assert payload.ligands[1].ligand_name == "ELN_DRYRUN_02"
    assert "dry-run" in (payload.project_name or "").lower()


def test_build_eln_dry_run_payload_clamps_count() -> None:
    from docking_pro.integrations.eln.payload import build_eln_dry_run_payload

    assert len(build_eln_dry_run_payload(ligand_count=99).ligands) == 3
    assert len(build_eln_dry_run_payload(ligand_count=0).ligands) == 1


def test_push_hits_accepts_dry_run_payload(
    connector: BenchlingConnector, monkeypatch
) -> None:
    from docking_pro.integrations.eln.payload import build_eln_dry_run_payload

    _configure(monkeypatch)
    payload = build_eln_dry_run_payload()
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"assayResults": [{"id": "asr_dryrun"}]}
    with patch(
        "docking_pro.integrations.eln.benchling.requests.post",
        return_value=mock_response,
    ) as post:
        result = connector.push_hits(payload)
    assert result.ok is True
    assert result.external_id == "asr_dryrun"
    body = post.call_args.kwargs["json"]
    first = body["assayResults"][0]
    assert first["fields"]["ligand_name"]["value"] == "ELN_DRYRUN_01"
    assert first["fields"]["source"]["value"] == "arene_docking_eln_dryrun"