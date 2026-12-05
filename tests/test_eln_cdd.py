"""Tests for the CDD Vault ELN protocol-data connector (Chat 3)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from docking_pro.integrations.eln.base import ElnPushResult
from docking_pro.integrations.eln.cdd import (
    CDD_API_KEY_ENV,
    CDD_BASE_URL_ENV,
    CDD_PROTOCOL_ID_ENV,
    CDD_READOUT_DEFINITION_ENV,
    CDD_VAULT_ID_ENV,
    CddConnector,
    _DEFAULT_BASE_URL,
)
from docking_pro.integrations.eln.dispatch import get_registered_connectors
from docking_pro.integrations.eln.payload import HitExportPayload, HitLigand


@pytest.fixture
def connector() -> CddConnector:
    return CddConnector()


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


def _configure(monkeypatch, *, via: str = "protocol") -> None:
    monkeypatch.setenv(CDD_BASE_URL_ENV, "https://example.collaborativedrug.com/api/v1")
    monkeypatch.setenv(CDD_API_KEY_ENV, "cdd_test_token")
    monkeypatch.setenv(CDD_VAULT_ID_ENV, "vault_123")
    monkeypatch.delenv(CDD_PROTOCOL_ID_ENV, raising=False)
    monkeypatch.delenv(CDD_READOUT_DEFINITION_ENV, raising=False)
    if via == "protocol":
        monkeypatch.setenv(CDD_PROTOCOL_ID_ENV, "proto_456")
        monkeypatch.setenv(
            CDD_READOUT_DEFINITION_ENV,
            '{"best_affinity": "1", "best_cnn_affinity": "2"}',
        )
    elif via == "readout_fallback":
        monkeypatch.setenv(CDD_READOUT_DEFINITION_ENV, "proto_from_readout")
    else:
        monkeypatch.setenv(CDD_PROTOCOL_ID_ENV, "proto_456")


def test_cdd_registers_under_cdd_key() -> None:
    connectors = get_registered_connectors()
    assert "cdd" in connectors
    assert isinstance(connectors["cdd"], CddConnector)


def test_is_configured_false_when_missing_env(connector: CddConnector, monkeypatch) -> None:
    monkeypatch.delenv(CDD_BASE_URL_ENV, raising=False)
    monkeypatch.delenv(CDD_API_KEY_ENV, raising=False)
    monkeypatch.delenv(CDD_VAULT_ID_ENV, raising=False)
    monkeypatch.delenv(CDD_PROTOCOL_ID_ENV, raising=False)
    monkeypatch.delenv(CDD_READOUT_DEFINITION_ENV, raising=False)
    assert connector.is_configured() is False


def test_is_configured_false_for_placeholder_base_url(
    connector: CddConnector, monkeypatch
) -> None:
    monkeypatch.setenv(CDD_BASE_URL_ENV, "https://YOUR.collaborativedrug.com/api/v1")
    monkeypatch.setenv(CDD_API_KEY_ENV, "cdd_test_token")
    monkeypatch.setenv(CDD_VAULT_ID_ENV, "vault_123")
    monkeypatch.setenv(CDD_PROTOCOL_ID_ENV, "proto_456")
    assert connector.is_configured() is False


def test_is_configured_true_with_protocol_id(connector: CddConnector, monkeypatch) -> None:
    _configure(monkeypatch, via="protocol")
    assert connector.is_configured() is True


def test_is_configured_true_with_readout_definition_fallback(
    connector: CddConnector, monkeypatch
) -> None:
    _configure(monkeypatch, via="readout_fallback")
    assert connector.is_configured() is True


def test_is_configured_false_when_readout_is_json_map_without_protocol(
    connector: CddConnector, monkeypatch
) -> None:
    monkeypatch.setenv(CDD_API_KEY_ENV, "cdd_test_token")
    monkeypatch.setenv(CDD_VAULT_ID_ENV, "vault_123")
    monkeypatch.delenv(CDD_PROTOCOL_ID_ENV, raising=False)
    monkeypatch.setenv(CDD_READOUT_DEFINITION_ENV, '{"best_affinity": "1"}')
    assert connector.is_configured() is False


def test_is_configured_uses_default_base_url(connector: CddConnector, monkeypatch) -> None:
    monkeypatch.delenv(CDD_BASE_URL_ENV, raising=False)
    monkeypatch.setenv(CDD_API_KEY_ENV, "cdd_test_token")
    monkeypatch.setenv(CDD_VAULT_ID_ENV, "vault_123")
    monkeypatch.setenv(CDD_PROTOCOL_ID_ENV, "proto_456")
    assert connector.is_configured() is True


def test_push_hits_unconfigured_returns_ok_false(
    connector: CddConnector, monkeypatch, sample_payload: HitExportPayload
) -> None:
    monkeypatch.delenv(CDD_API_KEY_ENV, raising=False)
    monkeypatch.delenv(CDD_VAULT_ID_ENV, raising=False)
    monkeypatch.delenv(CDD_PROTOCOL_ID_ENV, raising=False)
    monkeypatch.delenv(CDD_READOUT_DEFINITION_ENV, raising=False)
    with patch("docking_pro.integrations.eln.cdd.requests.post") as post:
        result = connector.push_hits(sample_payload)
    assert result.ok is False
    assert "not configured" in (result.error or "")
    post.assert_not_called()


def test_push_hits_success(connector: CddConnector, monkeypatch, sample_payload) -> None:
    _configure(monkeypatch, via="protocol")
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "id": "run_ext_1",
        "objects": [{"id": "row_a"}, {"id": "row_b"}],
    }
    with patch(
        "docking_pro.integrations.eln.cdd.requests.post",
        return_value=mock_response,
    ) as post:
        result = connector.push_hits(sample_payload)

    assert result == ElnPushResult(ok=True, external_id="run_ext_1")
    post.assert_called_once()
    args, kwargs = post.call_args
    assert (
        args[0]
        == "https://example.collaborativedrug.com/api/v1/vaults/vault_123/protocols/proto_456/data"
    )
    assert kwargs["timeout"] == 10
    assert kwargs["headers"]["X-CDD-Token"] == "cdd_test_token"
    body = kwargs["json"]
    assert body["protocol_id"] == "proto_456"
    assert body["run_id"] == "run_42"
    assert len(body["objects"]) == 2
    first = body["objects"][0]
    assert first["molecule"]["name"] == "lig_a"
    assert first["molecule"]["smiles"] == "CCO"
    assert first["readouts"] == {"1": pytest.approx(-9.5), "2": pytest.approx(-8.1)}
    assert first["ligand_name"] == "lig_a"


def test_push_hits_default_base_url(connector: CddConnector, monkeypatch, sample_payload) -> None:
    monkeypatch.delenv(CDD_BASE_URL_ENV, raising=False)
    monkeypatch.setenv(CDD_API_KEY_ENV, "cdd_test_token")
    monkeypatch.setenv(CDD_VAULT_ID_ENV, "vault_123")
    monkeypatch.setenv(CDD_PROTOCOL_ID_ENV, "proto_456")
    mock_response = MagicMock()
    mock_response.status_code = 201
    mock_response.json.return_value = {"id": "ok_1"}
    with patch(
        "docking_pro.integrations.eln.cdd.requests.post",
        return_value=mock_response,
    ) as post:
        result = connector.push_hits(sample_payload)
    assert result.ok is True
    assert post.call_args.args[0].startswith(_DEFAULT_BASE_URL)


def test_push_hits_http_4xx_returns_ok_false(
    connector: CddConnector, monkeypatch, sample_payload
) -> None:
    _configure(monkeypatch)
    mock_response = MagicMock()
    mock_response.status_code = 400
    mock_response.reason = "Bad Request"
    mock_response.text = '{"error": "invalid protocol"}'
    with patch(
        "docking_pro.integrations.eln.cdd.requests.post",
        return_value=mock_response,
    ):
        result = connector.push_hits(sample_payload)
    assert result.ok is False
    assert result.external_id is None
    assert "HTTP 400" in (result.error or "")


def test_push_hits_network_error_does_not_raise(
    connector: CddConnector, monkeypatch, sample_payload
) -> None:
    import requests as _requests

    _configure(monkeypatch)
    with patch(
        "docking_pro.integrations.eln.cdd.requests.post",
        side_effect=_requests.Timeout("timed out"),
    ):
        result = connector.push_hits(sample_payload)
    assert result.ok is False
    assert result.error


def test_push_hits_empty_ligands_still_posts_metadata(
    connector: CddConnector, monkeypatch
) -> None:
    _configure(monkeypatch)
    payload = HitExportPayload(
        station_id="StationA",
        run_id="run_empty",
        ligands=[],
    )
    mock_response = MagicMock()
    mock_response.status_code = 201
    mock_response.json.return_value = {"id": "meta_1"}
    with patch(
        "docking_pro.integrations.eln.cdd.requests.post",
        return_value=mock_response,
    ) as post:
        result = connector.push_hits(payload)
    assert result.ok is True
    assert result.external_id == "meta_1"
    body = post.call_args.kwargs["json"]
    assert len(body["objects"]) == 1
    assert body["objects"][0]["ligand_count"] == 0
    assert body["objects"][0]["molecule"]["name"] == "arene_docking_run_empty"
