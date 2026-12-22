"""CDD Vault ELN connector — protocol data batch push.

Pushes docking hit rows as a protocol-data batch JSON to the CDD Vault API::

    POST {base}/vaults/{vault_id}/protocols/{protocol_id}/data

Auth uses the ``X-CDD-Token`` header (CDD Vault API token). Base URL defaults
to ``https://app.collaborativedrug.com/api/v1`` when unset.

Each ligand becomes one row with an embedded ``molecule`` object (name + SMILES
when not redacted) and affinity ``readouts`` keyed by
``DOCKING_PRO_CDD_READOUT_DEFINITION`` (JSON map of field → readout definition
id, or a single id for ``best_affinity``).

**Limitation:** CDD's native create path for protocol readouts is typically the
Slurps (multipart file import) API, and registration vaults require
``POST .../batches`` with an embedded molecule (and project). This connector
does **not** perform full molecule registration or Slurp upload — it posts a
structured protocol-data batch JSON instead. Tenants that need registration-
vault molecule/batch create should use Slurps or extend this client.

No vendor SDK — ``requests`` only.
"""

from __future__ import annotations

import json
import os
from typing import Any
from urllib.parse import urljoin

from docking_pro.integrations.eln.base import ElnConnector, ElnPushResult
from docking_pro.integrations.eln.dispatch import register_connector
from docking_pro.integrations.eln.payload import HitExportPayload, HitLigand
from docking_pro.integrations.safe_http import safe_post
from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

CDD_BASE_URL_ENV = "DOCKING_PRO_CDD_BASE_URL"
CDD_API_KEY_ENV = "DOCKING_PRO_CDD_API_KEY"
CDD_VAULT_ID_ENV = "DOCKING_PRO_CDD_VAULT_ID"
CDD_PROTOCOL_ID_ENV = "DOCKING_PRO_CDD_PROTOCOL_ID"
CDD_READOUT_DEFINITION_ENV = "DOCKING_PRO_CDD_READOUT_DEFINITION"

_DEFAULT_BASE_URL = "https://app.collaborativedrug.com/api/v1"
_PLACEHOLDER_HOST = "YOUR.collaborativedrug.com"
_POST_TIMEOUT_S = 10


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _normalize_base_url(raw: str) -> str:
    from docking_pro.integrations.url_safety import normalize_and_validate_eln_base_url

    normalized = raw.rstrip("/") + "/"
    if _is_placeholder_base_url(normalized):
        return normalized
    return normalize_and_validate_eln_base_url(raw)


def _resolve_base_url() -> str:
    return _normalize_base_url(_env(CDD_BASE_URL_ENV) or _DEFAULT_BASE_URL)


def _is_placeholder_base_url(base_url: str) -> bool:
    return _PLACEHOLDER_HOST.lower() in base_url.lower()


def _try_json(raw: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _parse_readout_map(raw: str) -> dict[str, str]:
    """Map payload affinity fields → CDD readout definition ids.

    Accepts:
      - JSON object, e.g. ``{"best_affinity": "1", "best_cnn_affinity": "2"}``
      - bare id / name → applied to ``best_affinity`` only
    """
    if not raw:
        return {}
    parsed = _try_json(raw)
    if isinstance(parsed, dict):
        out: dict[str, str] = {}
        for key, value in parsed.items():
            if key is None or value is None:
                continue
            k = str(key).strip()
            v = str(value).strip()
            if k and v:
                out[k] = v
        return out
    if isinstance(parsed, (str, int, float)):
        return {"best_affinity": str(parsed).strip()}
    # Non-JSON bare token (e.g. numeric id without quotes).
    return {"best_affinity": raw}


def _resolve_protocol_id() -> str | None:
    """Protocol id for the write URL path.

    Prefer ``DOCKING_PRO_CDD_PROTOCOL_ID``. If unset, a bare (non-JSON-object)
    ``DOCKING_PRO_CDD_READOUT_DEFINITION`` may be used as the protocol path
    segment — matching the SCHEMA_ID / ASSAY_ID fallback pattern elsewhere.
    """
    protocol_id = _env(CDD_PROTOCOL_ID_ENV)
    if protocol_id:
        return protocol_id
    raw = _env(CDD_READOUT_DEFINITION_ENV)
    if not raw:
        return None
    parsed = _try_json(raw)
    if isinstance(parsed, dict):
        return None
    if isinstance(parsed, (str, int, float)):
        return str(parsed).strip() or None
    return raw


def _molecule_block(ligand: HitLigand) -> dict[str, Any]:
    molecule: dict[str, Any] = {"name": ligand.ligand_name}
    if ligand.smiles:
        molecule["smiles"] = ligand.smiles
    return molecule


def _readouts_for_ligand(
    ligand: HitLigand,
    readout_map: dict[str, str],
) -> dict[str, Any]:
    """Build CDD-style readouts dict (definition id → value)."""
    if not readout_map:
        readouts: dict[str, Any] = {}
        if ligand.best_affinity is not None:
            readouts["best_affinity"] = ligand.best_affinity
        if ligand.best_cnn_affinity is not None:
            readouts["best_cnn_affinity"] = ligand.best_cnn_affinity
        return readouts

    field_values: dict[str, Any] = {
        "best_affinity": ligand.best_affinity,
        "best_cnn_affinity": ligand.best_cnn_affinity,
    }
    readouts = {}
    for field_name, definition_id in readout_map.items():
        value = field_values.get(field_name)
        if value is not None:
            readouts[definition_id] = value
    return readouts


def _ligand_row(
    ligand: HitLigand,
    payload: HitExportPayload,
    readout_map: dict[str, str],
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "molecule": _molecule_block(ligand),
        "ligand_name": ligand.ligand_name,
        "run_id": payload.run_id,
        "station_id": payload.station_id,
        "source": payload.source,
    }
    readouts = _readouts_for_ligand(ligand, readout_map)
    if readouts:
        row["readouts"] = readouts
    if ligand.target is not None:
        row["target"] = ligand.target
    if ligand.interactions_summary is not None:
        row["interactions_summary"] = ligand.interactions_summary
    if payload.project_name:
        row["project_name"] = payload.project_name
    if payload.completed_at:
        row["completed_at"] = payload.completed_at
    return row


def _run_metadata_row(payload: HitExportPayload) -> dict[str, Any]:
    row: dict[str, Any] = {
        "molecule": {"name": f"arene_docking_{payload.run_id}"},
        "run_id": payload.run_id,
        "station_id": payload.station_id,
        "source": payload.source,
        "ligand_count": len(payload.ligands),
    }
    if payload.project_name:
        row["project_name"] = payload.project_name
    if payload.completed_at:
        row["completed_at"] = payload.completed_at
    return row


def _build_batch_body(
    payload: HitExportPayload,
    *,
    protocol_id: str,
    readout_map: dict[str, str],
) -> dict[str, Any]:
    if payload.ligands:
        objects = [_ligand_row(lig, payload, readout_map) for lig in payload.ligands]
    else:
        objects = [_run_metadata_row(payload)]

    body: dict[str, Any] = {
        "source": payload.source,
        "schema_version": payload.schema_version,
        "run_id": payload.run_id,
        "station_id": payload.station_id,
        "protocol_id": protocol_id,
        "objects": objects,
    }
    if payload.project_name:
        body["project_name"] = payload.project_name
    if payload.completed_at:
        body["completed_at"] = payload.completed_at
    return body


def _protocol_data_path(vault_id: str, protocol_id: str) -> str:
    return f"vaults/{vault_id}/protocols/{protocol_id}/data"


def _extract_external_id(response_json: Any) -> str | None:
    if not isinstance(response_json, dict):
        return None
    for key in ("id", "slurp_id", "run_id", "protocol_id"):
        value = str(response_json.get(key) or "").strip()
        if value:
            return value
    objects = response_json.get("objects")
    if isinstance(objects, list) and objects:
        ids: list[str] = []
        for item in objects:
            if isinstance(item, dict):
                oid = str(item.get("id") or "").strip()
                if oid:
                    ids.append(oid)
        if ids:
            return ids[0] if len(ids) == 1 else ",".join(ids)
    return None


class CddConnector(ElnConnector):
    """Push hit rows to CDD Vault as a protocol-data batch JSON."""

    name = "cdd"

    def is_configured(self) -> bool:
        api_key = _env(CDD_API_KEY_ENV)
        vault_id = _env(CDD_VAULT_ID_ENV)
        protocol_id = _resolve_protocol_id()
        if not api_key or not vault_id or not protocol_id:
            return False
        if _is_placeholder_base_url(_resolve_base_url()):
            return False
        return True

    def push_hits(self, payload: HitExportPayload) -> ElnPushResult:
        """POST protocol-data batch; never raises to callers."""
        try:
            if not self.is_configured():
                return ElnPushResult(ok=False, error="cdd connector not configured")

            base_url = _resolve_base_url()
            api_key = _env(CDD_API_KEY_ENV)
            vault_id = _env(CDD_VAULT_ID_ENV)
            protocol_id = _resolve_protocol_id()
            assert protocol_id  # guarded by is_configured()

            # When PROTOCOL_ID is set, READOUT_DEFINITION is a field→id map
            # (or bare affinity readout id). When PROTOCOL_ID is absent and
            # READOUT_DEFINITION is the protocol path fallback, do not also
            # treat that bare value as a readout map key.
            if _env(CDD_PROTOCOL_ID_ENV):
                readout_map = _parse_readout_map(_env(CDD_READOUT_DEFINITION_ENV))
            else:
                readout_map = {}

            body = _build_batch_body(
                payload,
                protocol_id=protocol_id,
                readout_map=readout_map,
            )
            url = urljoin(base_url, _protocol_data_path(vault_id, protocol_id))
            # safe_post re-checks every redirect hop, pins the connection to
            # the checked IP, and drops X-CDD-Token on any cross-host hop
            # (requests itself strips only Authorization) — 11#2.
            response = safe_post(
                url,
                json=body,
                headers={
                    "X-CDD-Token": api_key,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                timeout=_POST_TIMEOUT_S,
                allow_localhost_http=True,
                credential_headers=("X-CDD-Token",),
            )
            if response.status_code >= 400:
                detail = (response.text or "").strip()[:500]
                logger.warning(
                    "CDD protocol-data push failed for run %s: HTTP %s %s",
                    payload.run_id,
                    response.status_code,
                    detail,
                )
                return ElnPushResult(
                    ok=False,
                    error=f"HTTP {response.status_code}: {detail or response.reason}",
                )

            external_id: str | None = None
            try:
                external_id = _extract_external_id(response.json())
            except ValueError:
                external_id = None

            return ElnPushResult(ok=True, external_id=external_id)
        except Exception as exc:
            logger.warning(
                "CDD protocol-data push failed for run %s: %s",
                getattr(payload, "run_id", None),
                exc,
            )
            return ElnPushResult(ok=False, error=str(exc))


register_connector("cdd", CddConnector())
