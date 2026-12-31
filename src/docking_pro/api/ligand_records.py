"""Ligand fields a job request does not carry but the run needs (tier test 2.09, 8.09).

``POST /jobs`` and ``POST /jobs/validate`` take ``ligands`` as ``{name: SMILES}``, and the Run
screen posts exactly that. The warhead a lab chose for a ligand on the Ligands screen lives in
the station's ``config_master.yaml`` (``ligands.<name>.warhead``, plus ``tether_smarts`` and
``tether_smarts_indices`` for a custom one) and used to stop there: the run's config had
``{active, smiles}`` only, so the covalent dry run said "warhead is (none)" next to a Ligands
screen that said ``acrylamide``, and a job that skipped the dry run failed with "requires
prepared conjugate PDBQT paths". The fields are carried over here, from the station's own
record, so the Run screen needs no change and an API client gets the same behaviour.

This module imports nothing from ``server`` so it can be tested without the API stack.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

# The ligand record fields the covalent dry run and the pipeline read beyond ``smiles``.
CARRIED_LIGAND_FIELDS: tuple[str, ...] = ("warhead", "tether_smarts", "tether_smarts_indices")


def stored_ligand_fields(
    station_id: str | None,
    submitted: Mapping[str, str] | None,
    *,
    master: Mapping[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """``{ligand name: {warhead/tether fields}}`` from the station's saved ligand records.

    Only a ligand whose saved structure is the one being submitted inherits anything: a
    different molecule sent under a name the station already uses is not that record, and
    giving it the old warhead would dock it with the wrong chemistry. A saved record with no
    structure of its own (nothing to disagree with) does pass its fields on.

    Never raises: if the station's config cannot be read the request proceeds as before
    (warhead unset) and the dry run says so, which is the old, visible, behaviour.
    """
    if not submitted:
        return {}
    if master is None:
        if not station_id:
            return {}
        try:
            from docking_pro.pipeline.config_utils import load_master_config

            master = load_master_config(station_id)
        except Exception:  # noqa: BLE001 - an unreadable config must not fail the request itself
            logger.warning(
                "Could not read the saved ligand records of station %s; "
                "covalent settings are not carried into this job",
                station_id,
                exc_info=True,
            )
            return {}
    records = master.get("ligands") if isinstance(master, Mapping) else None
    if not isinstance(records, Mapping):
        return {}

    carried: dict[str, dict[str, Any]] = {}
    for name, smiles in submitted.items():
        record = records.get(name)
        if not isinstance(record, Mapping):
            continue
        saved_smiles = str(record.get("smiles") or "").strip()
        if saved_smiles and saved_smiles != str(smiles or "").strip():
            continue
        fields = {key: record[key] for key in CARRIED_LIGAND_FIELDS if record.get(key) is not None}
        if fields:
            carried[name] = fields
    return carried


def build_ligand_entries(
    station_id: str | None,
    submitted: Mapping[str, str] | None,
    *,
    master: Mapping[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """The run config's ``ligands`` block for a job request: active, SMILES, saved warhead."""
    saved = stored_ligand_fields(station_id, submitted, master=master)
    return {
        name: {**saved.get(name, {}), "active": True, "smiles": smiles}
        for name, smiles in (submitted or {}).items()
    }
