"""Push a registry shortlist to an ELN/LIMS.

The serialiser is the one the per-run hit export already uses
(:class:`docking_pro.integrations.eln.payload.HitExportPayload`), so a shortlist
lands in Benchling/CDD/Dotmatics in the shape those connectors already map — no
second payload format to keep in step.

One honest difference from a run push: a shortlist is cross-run by nature, so
``run_id`` is the shortlist marker ``compound_registry_shortlist`` and each
ligand carries the run its best pose came from in ``interactions_summary``.
A record in an ELN must not claim a provenance it does not have.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable

from docking_pro.integrations.eln.payload import HitExportPayload, HitLigand
from docking_pro.registry.identity import REGISTRY_IDENTITY_CAVEAT
from docking_pro.registry.store import registry_rows

SHORTLIST_RUN_ID = "compound_registry_shortlist"


def build_shortlist_payload(
    station_id: str,
    *,
    inchikeys: Iterable[str] | None = None,
    states: Iterable[str] = ("shortlisted",),
    user_id: str | None = None,
    project_name: str | None = None,
    max_ligands: int | None = None,
) -> HitExportPayload:
    """Build an ELN payload from the registry's shortlist.

    With ``inchikeys`` the selection is explicit; without it, every compound
    whose *current* decision is one of ``states`` is included.
    """
    wanted_states = {str(state).strip().lower() for state in states if str(state).strip()}
    rows = registry_rows(station_id, inchikeys)
    if inchikeys is None and wanted_states:
        rows = [
            row
            for row in rows
            if str((row.get("current_decision") or {}).get("state") or "untriaged").lower()
            in wanted_states
        ]

    ligands: list[HitLigand] = []
    for row in rows:
        best = (row.get("best_per_target") or [{}])[0]
        decision = row.get("current_decision") or {}
        note_parts = [
            f"InChIKey {row.get('inchikey')}",
            f"decision {decision.get('state') or 'untriaged'}",
        ]
        if decision.get("reason"):
            note_parts.append(f"reason: {decision['reason']}")
        if best.get("run_id"):
            note_parts.append(f"best pose from run {best['run_id']}")
        note_parts.append(REGISTRY_IDENTITY_CAVEAT)
        names = row.get("ligand_names") or []
        ligands.append(
            HitLigand(
                ligand_name=str(names[0]) if names else str(row.get("inchikey") or ""),
                smiles=row.get("canonical_smiles"),
                best_affinity=row.get("best_score"),
                best_cnn_affinity=best.get("cnn_affinity"),
                target=best.get("target") or None,
                interactions_summary=" · ".join(note_parts),
            )
        )

    if max_ligands is not None:
        ligands = ligands[: max(0, int(max_ligands))]

    return HitExportPayload(
        station_id=station_id or "unknown",
        run_id=SHORTLIST_RUN_ID,
        project_name=project_name,
        user_id=user_id,
        completed_at=datetime.now(timezone.utc).isoformat(),
        ligands=ligands,
    )


def shortlist_payload_dict(station_id: str, **kwargs: Any) -> dict[str, Any]:
    return build_shortlist_payload(station_id, **kwargs).to_dict()
