"""Tests for the Dotmatics ELN configurable REST connector (Chat 2)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from docking_pro.integrations.eln.base import ElnPushResult
from docking_pro.integrations.eln.dispatch import get_registered_connectors
from docking_pro.integrations.eln.dotmatics import (
    DOTMATICS_API_TOKEN_ENV,
    DOTMATICS_BASE_URL_ENV,
    DOTMATICS_ENDPOINT_PATH_ENV,
    DOTMATICS_FIELD_MAP_ENV,
    DOTMATICS_PASSWORD_ENV,
    DOTMATICS_PROJECT_ID_ENV,
    DOTMATICS_STUDY_ID_ENV,
    DOTMATICS_USER_ENV,
    DotmaticsConnector,
    _DEFAULT_ENDPOINT_PATH,
)
from docking_pro.integrations.eln.payload import HitExportPayload, HitLigand


@pytest.fixture
def connector() -> DotmaticsConnector:
    return DotmaticsConnector()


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


def _configure(monkeypatch, *, id_via: str = "study", auth_via: str = "token") -> None:
    monkeypatch.setenv(DOTMATICS_BASE_URL_ENV, "https://example.dotmatics.com")
    monkeypatch.delenv(DOTMATICS_STUDY_ID_ENV, raising=False)
    monkeypatch.delenv(DOTMATICS_PROJECT_ID_ENV, raising=False)
    monkeypatch.delenv(DOTMATICS_API_TOKEN_ENV, raising=False)
    monkeypatch.delenv(DOTMATICS_USER_ENV, raising=False)
    monkeypatch.delenv(DOTMATICS_PASSWORD_ENV, raising=False)
    monkeypatch.delenv(DOTMATICS_ENDPOINT_PATH_ENV, raising=False)
    monkeypatch.delenv(DOTMATICS_FIELD_MAP_ENV, raising=False)

    if id_via == "study":
        monkeypatch.setenv(DOTMATICS_STUDY_ID_ENV, "study_test123")
    else:
        monkeypatch.setenv(DOTMATICS_PROJECT_ID_ENV, "proj_from_project")

    if auth_via == "token":
        monkeypatch.setenv(DOTMATICS_API_TOKEN_ENV, "dm_test_token")
    else:
        monkeypatch.setenv(DOTMATICS_USER_ENV, "dm_user")
        monkeypatch.setenv(DOTMATICS_PASSWORD_ENV, "dm_pass")


def test_dotmatics_registers_under_dotmatics_key() -> None:
    connectors = get_registered_connectors()
    assert "dotmatics" in connectors
    assert isinstance(connectors["dotmatics"], DotmaticsConnector)


def test_is_configured_false_when_missing_env(connector: DotmaticsConnector, monkeypatch) -> None:
    monkeypatch.delenv(DOTMATICS_BASE_URL_ENV, raising=False)
    monkeypatch.delenv(DOTMATICS_API_TOKEN_ENV, raising=False)
    monkeypatch.delenv(DOTMATICS_USER_ENV, raising=False)
    monkeypatch.delenv(DOTMATICS_PASSWORD_ENV, raising=False)
    monkeypatch.delenv(DOTMATICS_STUDY_ID_ENV, raising=False)
    monkeypatch.delenv(DOTMATICS_PROJECT_ID_ENV, raising=False)
    assert connector.is_configured() is False


def test_is_configured_false_for_placeholder_base_url(
    connector: DotmaticsConnector, monkeypatch
) -> None:
    monkeypatch.setenv(DOTMATICS_BASE_URL_ENV, "https://YOUR.dotmatics.com")
    monkeypatch.setenv(DOTMATICS_API_TOKEN_ENV, "dm_test_token")
    monkeypatch.setenv(DOTMATICS_STUDY_ID_ENV, "study_test123")
    assert connector.is_configured() is False


def test_is_configured_true_with_study_id(connector: DotmaticsConnector, monkeypatch) -> None:
    _configure(monkeypatch, id_via="study")
    assert connector.is_configured() is True


def test_is_configured_true_with_project_id_fallback(
    connector: DotmaticsConnector, monkeypatch
) -> None:
    _configure(monkeypatch, id_via="project")
    assert connector.is_configured() is True


def test_is_configured_true_with_user_password_auth(
    connector: DotmaticsConnector, monkeypatch
) -> None:
    _configure(monkeypatch, auth_via="basic")
    assert connector.is_configured() is True


def test_push_hits_unconfigured_returns_ok_false(
    connector: DotmaticsConnector, monkeypatch, sample_payload: HitExportPayload
) -> None:
    monkeypatch.delenv(DOTMATICS_BASE_URL_ENV, raising=False)
    monkeypatch.delenv(DOTMATICS_API_TOKEN_ENV, raising=False)
    monkeypatch.delenv(DOTMATICS_STUDY_ID_ENV, raising=False)
    monkeypatch.delenv(DOTMATICS_PROJECT_ID_ENV, raising=False)
    with patch("docking_pro.integrations.eln.dotmatics.requests.post") as post:
        result = connector.push_hits(sample_payload)
    assert result.ok is False
    assert "not configured" in (result.error or "")
    post.assert_not_called()


def test_push_hits_success(connector: DotmaticsConnector, monkeypatch, sample_payload) -> None:
    _configure(monkeypatch)
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"id": "dm_res_abc"}
    with patch(
        "docking_pro.integrations.eln.dotmatics.requests.post",
        return_value=mock_response,
    ) as post:
        result = connector.push_hits(sample_payload)

    assert result == ElnPushResult(ok=True, external_id="dm_res_abc")
    post.assert_called_once()
    args, kwargs = post.call_args
    assert args[0] == f"https://example.dotmatics.com{_DEFAULT_ENDPOINT_PATH}"
    assert kwargs["timeout"] == 10
    assert kwargs["auth"] is None
    assert kwargs["headers"]["Authorization"] == "Bearer dm_test_token"
    body = kwargs["json"]
    assert body["run_id"] == "run_42"
    assert body["station_id"] == "StationA"
    assert body["study_id"] == "study_test123"
    assert len(body["ligands"]) == 2
    assert body["ligands"][0]["ligand_name"] == "lig_a"
    assert body["ligands"][0]["best_affinity"] == pytest.approx(-9.5)
    assert body["ligands"][0]["smiles"] == "CCO"


def test_push_hits_custom_endpoint_and_basic_auth(
    connector: DotmaticsConnector, monkeypatch, sample_payload
) -> None:
    _configure(monkeypatch, auth_via="basic")
    monkeypatch.setenv(DOTMATICS_ENDPOINT_PATH_ENV, "/tenant/custom/import")
    mock_response = MagicMock()
    mock_response.status_code = 201
    mock_response.json.return_value = {"resultId": "dm_custom_1"}
    with patch(
        "docking_pro.integrations.eln.dotmatics.requests.post",
        return_value=mock_response,
    ) as post:
        result = connector.push_hits(sample_payload)

    assert result.ok is True
    assert result.external_id == "dm_custom_1"
    args, kwargs = post.call_args
    assert args[0] == "https://example.dotmatics.com/tenant/custom/import"
    assert kwargs["auth"] == ("dm_user", "dm_pass")
    assert "Authorization" not in kwargs["headers"]


def test_push_hits_applies_optional_field_map(
    connector: DotmaticsConnector, monkeypatch, sample_payload
) -> None:
    _configure(monkeypatch)
    monkeypatch.setenv(
        DOTMATICS_FIELD_MAP_ENV,
        '{"run_id": "RunId", "ligands": "Hits", "study_id": "StudyId"}',
    )
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"id": "dm_mapped"}
    with patch(
        "docking_pro.integrations.eln.dotmatics.requests.post",
        return_value=mock_response,
    ) as post:
        result = connector.push_hits(sample_payload)

    assert result.ok is True
    body = post.call_args.kwargs["json"]
    assert "RunId" in body
    assert body["RunId"] == "run_42"
    assert "Hits" in body
    assert "StudyId" in body
    assert "run_id" not in body
    assert "ligands" not in body


def test_push_hits_http_4xx_returns_ok_false(
    connector: DotmaticsConnector, monkeypatch, sample_payload
) -> None:
    _configure(monkeypatch)
    mock_response = MagicMock()
    mock_response.status_code = 400
    mock_response.reason = "Bad Request"
    mock_response.text = '{"error": "invalid study"}'
    with patch(
        "docking_pro.integrations.eln.dotmatics.requests.post",
        return_value=mock_response,
    ):
        result = connector.push_hits(sample_payload)
    assert result.ok is False
    assert result.external_id is None
    assert "HTTP 400" in (result.error or "")


def test_push_hits_network_error_does_not_raise(
    connector: DotmaticsConnector, monkeypatch, sample_payload
) -> None:
    import requests as _requests

    _configure(monkeypatch)
    with patch(
        "docking_pro.integrations.eln.dotmatics.requests.post",
        side_effect=_requests.Timeout("timed out"),
    ):
        result = connector.push_hits(sample_payload)
    assert result.ok is False
    assert result.error


def test_push_hits_empty_ligands_still_posts_metadata(
    connector: DotmaticsConnector, monkeypatch
) -> None:
    _configure(monkeypatch)
    payload = HitExportPayload(
        station_id="StationA",
        run_id="run_empty",
        ligands=[],
    )
    mock_response = MagicMock()
    mock_response.status_code = 201
    mock_response.json.return_value = {"id": "dm_meta"}
    with patch(
        "docking_pro.integrations.eln.dotmatics.requests.post",
        return_value=mock_response,
    ) as post:
        result = connector.push_hits(payload)
    assert result.ok is True
    assert result.external_id == "dm_meta"
    body = post.call_args.kwargs["json"]
    assert body["run_id"] == "run_empty"
    assert body["ligands"] == []
    assert body["study_id"] == "study_test123"
