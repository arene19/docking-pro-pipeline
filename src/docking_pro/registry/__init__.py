"""Cross-run compound registry: compounds, their runs, and triage decisions.

The registry answers the question the run-shaped parts of the app cannot:
"have we docked this compound before, against which targets, what did it score,
and what did we decide about it?"

It is an **index over results that already exist**. Nothing here produces or
changes a docking result, and the whole index can be rebuilt from run artefacts
with :func:`docking_pro.registry.backfill.backfill_station`.
"""

from docking_pro.registry.identity import (
    REGISTRY_IDENTITY_CAVEAT,
    CompoundIdentity,
    CompoundIdentityError,
    compound_identity,
    skeleton_of,
)
from docking_pro.registry.store import (
    DECISION_STATES,
    RegistryError,
    add_decision,
    add_decisions,
    compound_detail,
    decision_history,
    record_observation,
    register_compound,
    registry_exists,
    search_compounds,
    seen_before,
    seen_before_batch,
)

__all__ = [
    "REGISTRY_IDENTITY_CAVEAT",
    "CompoundIdentity",
    "CompoundIdentityError",
    "DECISION_STATES",
    "RegistryError",
    "add_decision",
    "add_decisions",
    "compound_detail",
    "compound_identity",
    "decision_history",
    "record_observation",
    "register_compound",
    "registry_exists",
    "search_compounds",
    "seen_before",
    "seen_before_batch",
    "skeleton_of",
]
