"""Read/write layer for the per-station compound registry.

Every function takes a ``station_id`` and opens that station's
``compound_registry.db`` (see ``docking_pro.db.workspace_db``). Nothing here
touches run artefacts: the registry is an index over results that already
exist, so a registry that is wrong or missing can always be rebuilt by the
backfill without any run being re-docked.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Iterable, Sequence

from docking_pro.db.workspace_db import (
    station_registry_connection,
    station_registry_db_path,
)
from docking_pro.logging_config import get_logger
from docking_pro.registry.identity import (
    CompoundIdentity,
    CompoundIdentityError,
    compound_identity,
    looks_like_inchikey,
    skeleton_of,
)

logger = get_logger(__name__)

#: The triage states, in workflow order. ``untriaged`` is both the implicit
#: state of a compound with no decision yet and an explicit state a chemist can
#: append to undo an earlier call without erasing it.
DECISION_STATES: tuple[str, ...] = ("untriaged", "shortlisted", "ordered", "rejected")

_MAX_REASON_CHARS = 2000
_DEFAULT_SEARCH_LIMIT = 100
_MAX_SEARCH_LIMIT = 1000


class RegistryError(ValueError):
    """A registry call was given something it cannot act on."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def registry_exists(station_id: str) -> bool:
    """True when this station already has a registry file on disk."""
    return station_registry_db_path(station_id).is_file()


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


def _upsert_compound(conn: sqlite3.Connection, identity: CompoundIdentity) -> bool:
    """Insert or refresh one compound row. Returns True when it was new.

    ``canonical_smiles`` / ``normalisation`` are refreshed but ``first_seen_at``
    and ``input_smiles`` are not: the first sighting is a fact about the
    station's history and later sightings must not rewrite it.
    """
    now = _now()
    cursor = conn.execute(
        """
        INSERT INTO compounds (
            inchikey, skeleton, canonical_smiles, input_smiles, normalisation,
            first_seen_at, last_seen_at, properties_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(inchikey) DO UPDATE SET
            skeleton=excluded.skeleton,
            canonical_smiles=excluded.canonical_smiles,
            normalisation=excluded.normalisation,
            last_seen_at=excluded.last_seen_at,
            properties_json=CASE
                WHEN excluded.properties_json != '{}' THEN excluded.properties_json
                ELSE compounds.properties_json
            END
        """,
        (
            identity.inchikey,
            identity.skeleton,
            identity.canonical_smiles,
            identity.input_smiles,
            identity.normalisation,
            now,
            now,
            identity.properties_json,
        ),
    )
    # rowcount is 1 for an insert and 1 for the DO UPDATE too, so ask the row.
    row = conn.execute(
        "SELECT first_seen_at FROM compounds WHERE inchikey = ?", (identity.inchikey,)
    ).fetchone()
    return bool(row) and str(row["first_seen_at"]) == now


def _mirror_to_team_index(station_id: str, identity: CompoundIdentity) -> None:
    """Best-effort Enterprise cross-station edge. Never blocks registration."""
    try:
        from docking_pro.licensing.tier_manager import Feature, get_tier_manager

        if not get_tier_manager().is_feature_enabled(Feature.TEAM_WORKSPACE):
            return
        from docking_pro.db.workspace_db import upsert_team_compound_index

        upsert_team_compound_index(
            station_id=station_id,
            inchikey=identity.inchikey,
            skeleton=identity.skeleton,
            first_seen_at=_now(),
        )
    except Exception:
        logger.debug("Team compound index not updated for %s", identity.inchikey, exc_info=True)


def register_compound(
    station_id: str,
    smiles: str,
    *,
    identity: CompoundIdentity | None = None,
) -> CompoundIdentity:
    """Register (or refresh) one compound from its SMILES."""
    resolved = identity or compound_identity(smiles)
    with station_registry_connection(station_id) as conn:
        _upsert_compound(conn, resolved)
    _mirror_to_team_index(station_id, resolved)
    return resolved


def record_observation(
    station_id: str,
    *,
    smiles: str | None = None,
    identity: CompoundIdentity | None = None,
    run_id: str,
    target: str = "",
    ligand_name: str = "",
    score: float | None = None,
    cnn_affinity: float | None = None,
    pose_path: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> CompoundIdentity:
    """Record that a compound appeared in a run against a target.

    One row per ``(compound, run, target, ligand name)``. Re-recording the same
    observation overwrites that row rather than adding a second, which is what
    makes the backfill idempotent.
    """
    resolved = identity or compound_identity(smiles or "")
    if not str(run_id or "").strip():
        raise RegistryError("run_id is required to record an observation")

    def _write(connection: sqlite3.Connection) -> None:
        _upsert_compound(connection, resolved)
        connection.execute(
            """
            INSERT INTO compound_runs (
                inchikey, run_id, target, ligand_name, score, cnn_affinity,
                pose_path, recorded_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(inchikey, run_id, target, ligand_name) DO UPDATE SET
                score=excluded.score,
                cnn_affinity=excluded.cnn_affinity,
                pose_path=excluded.pose_path,
                recorded_at=excluded.recorded_at
            """,
            (
                resolved.inchikey,
                str(run_id).strip(),
                str(target or "").strip(),
                str(ligand_name or "").strip(),
                score,
                cnn_affinity,
                pose_path,
                _now(),
            ),
        )

    if conn is not None:
        _write(conn)
    else:
        with station_registry_connection(station_id) as connection:
            _write(connection)
        _mirror_to_team_index(station_id, resolved)
    return resolved


def add_decision(
    station_id: str,
    inchikey: str,
    *,
    state: str,
    reason: str | None = None,
    decided_by: str,
    run_id: str | None = None,
    source: str = "api",
) -> dict[str, Any]:
    """Append one triage decision. Nothing is ever overwritten."""
    results = add_decisions(
        station_id,
        [inchikey],
        state=state,
        reason=reason,
        decided_by=decided_by,
        run_id=run_id,
        source=source,
    )
    return results[0]


def add_decisions(
    station_id: str,
    inchikeys: Sequence[str],
    *,
    state: str,
    reason: str | None = None,
    decided_by: str,
    run_id: str | None = None,
    source: str = "api",
) -> list[dict[str, Any]]:
    """Append the same decision to many compounds ("shortlist these 20").

    Unknown InChIKeys are rejected before anything is written, so a bulk action
    on a selection either lands whole or not at all.
    """
    normalised_state = str(state or "").strip().lower()
    if normalised_state not in DECISION_STATES:
        raise RegistryError(
            f"Unknown decision state {state!r}; expected one of {', '.join(DECISION_STATES)}"
        )
    who = str(decided_by or "").strip()
    if not who:
        raise RegistryError("decided_by is required: a decision has to have an author")
    keys = [str(key or "").strip().upper() for key in inchikeys]
    keys = [key for key in keys if key]
    if not keys:
        raise RegistryError("No compounds given")
    text = (reason or "").strip() or None
    if text and len(text) > _MAX_REASON_CHARS:
        text = text[:_MAX_REASON_CHARS]

    written: list[dict[str, Any]] = []
    with station_registry_connection(station_id) as conn:
        known = {
            str(row["inchikey"])
            for row in conn.execute(
                f"SELECT inchikey FROM compounds WHERE inchikey IN ({','.join('?' * len(keys))})",
                keys,
            ).fetchall()
        }
        missing = [key for key in keys if key not in known]
        if missing:
            raise RegistryError(
                "Not in this project's registry: " + ", ".join(sorted(missing)[:10])
            )
        at = _now()
        for key in keys:
            cursor = conn.execute(
                """
                INSERT INTO decisions (
                    inchikey, state, reason, decided_by, decided_at, run_id, source
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (key, normalised_state, text, who, at, run_id, source),
            )
            written.append(
                {
                    "id": int(cursor.lastrowid or 0),
                    "inchikey": key,
                    "state": normalised_state,
                    "reason": text,
                    "decided_by": who,
                    "decided_at": at,
                    "run_id": run_id,
                    "source": source,
                }
            )
    return written


def set_meta(station_id: str, key: str, value: str) -> None:
    with station_registry_connection(station_id) as conn:
        conn.execute(
            """
            INSERT INTO registry_meta (key, value, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
            """,
            (key, value, _now()),
        )


def get_meta(station_id: str, key: str) -> str | None:
    with station_registry_connection(station_id) as conn:
        row = conn.execute("SELECT value FROM registry_meta WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row else None


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def _latest_decision(conn: sqlite3.Connection, inchikey: str) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT id, inchikey, state, reason, decided_by, decided_at, run_id, source
        FROM decisions WHERE inchikey = ?
        ORDER BY decided_at DESC, id DESC LIMIT 1
        """,
        (inchikey,),
    ).fetchone()
    return dict(row) if row else None


def decision_history(station_id: str, inchikey: str) -> list[dict[str, Any]]:
    """Every decision ever appended for a compound, oldest first."""
    key = str(inchikey or "").strip().upper()
    with station_registry_connection(station_id) as conn:
        rows = conn.execute(
            """
            SELECT id, inchikey, state, reason, decided_by, decided_at, run_id, source
            FROM decisions WHERE inchikey = ?
            ORDER BY decided_at ASC, id ASC
            """,
            (key,),
        ).fetchall()
    return [dict(row) for row in rows]


def _best_per_target(conn: sqlite3.Connection, inchikey: str) -> list[dict[str, Any]]:
    """Best (most negative) docking score per target, with the run it came from."""
    rows = conn.execute(
        """
        SELECT target, score, run_id, ligand_name, cnn_affinity, pose_path
        FROM compound_runs
        WHERE inchikey = ? AND score IS NOT NULL
        ORDER BY target ASC, score ASC, run_id ASC
        """,
        (inchikey,),
    ).fetchall()
    best: dict[str, dict[str, Any]] = {}
    for row in rows:
        target = str(row["target"] or "")
        if target not in best:
            best[target] = {
                "target": target,
                "best_score": float(row["score"]),
                "run_id": row["run_id"],
                "ligand_name": row["ligand_name"],
                "cnn_affinity": row["cnn_affinity"],
                "pose_path": row["pose_path"],
            }
    return [best[key] for key in sorted(best)]


def _compound_row(conn: sqlite3.Connection, inchikey: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM compounds WHERE inchikey = ?", (inchikey,)).fetchone()
    if row is None:
        return None
    data = dict(row)
    try:
        data["properties"] = json.loads(data.pop("properties_json", "{}") or "{}")
    except (TypeError, ValueError):
        data["properties"] = {}
    return data


def compound_detail(station_id: str, inchikey: str) -> dict[str, Any] | None:
    """Full compound view: every run it appeared in, best per target, decisions."""
    key = str(inchikey or "").strip().upper()
    with station_registry_connection(station_id) as conn:
        compound = _compound_row(conn, key)
        if compound is None:
            return None
        runs = [
            dict(row)
            for row in conn.execute(
                """
                SELECT run_id, target, ligand_name, score, cnn_affinity, pose_path, recorded_at
                FROM compound_runs WHERE inchikey = ?
                ORDER BY recorded_at DESC, run_id DESC
                """,
                (key,),
            ).fetchall()
        ]
        best = _best_per_target(conn, key)
        current = _latest_decision(conn, key)
        history = [
            dict(row)
            for row in conn.execute(
                """
                SELECT id, state, reason, decided_by, decided_at, run_id, source
                FROM decisions WHERE inchikey = ?
                ORDER BY decided_at ASC, id ASC
                """,
                (key,),
            ).fetchall()
        ]
        related = [
            dict(row)
            for row in conn.execute(
                """
                SELECT inchikey, canonical_smiles FROM compounds
                WHERE skeleton = ? AND inchikey != ?
                ORDER BY inchikey ASC
                """,
                (compound["skeleton"], key),
            ).fetchall()
        ]
    compound.update(
        {
            "runs": runs,
            "run_count": len({row["run_id"] for row in runs}),
            "best_per_target": best,
            "current_decision": current or {"state": "untriaged"},
            "decision_history": history,
            "related_by_skeleton": related,
        }
    )
    return compound


def _resolve_query(query: str) -> tuple[str, str]:
    """Return ``(kind, value)`` for a search box entry.

    ``inchikey`` for a full key, ``skeleton`` for a bare first block, ``smiles``
    when RDKit can key the text, and ``text`` otherwise (matched against ids
    and stored SMILES as a substring).

    ``smiles`` is kept distinct from ``inchikey`` because RDKit will happily
    read a short ligand id such as ``C1`` or ``N`` as a molecule. When a
    SMILES-shaped query matches nothing, :func:`search_compounds` retries it as
    free text rather than telling a chemist their own ligand id does not exist.
    """
    text = (query or "").strip()
    if not text:
        return ("all", "")
    upper = text.upper()
    if looks_like_inchikey(upper):
        return ("skeleton", upper) if "-" not in upper else ("inchikey", upper)
    try:
        identity = compound_identity(text, with_properties=False)
    except CompoundIdentityError:
        return ("text", text)
    return ("smiles", identity.inchikey)


def search_compounds(
    station_id: str,
    query: str = "",
    *,
    limit: int = _DEFAULT_SEARCH_LIMIT,
    offset: int = 0,
    _kind: str | None = None,
) -> dict[str, Any]:
    """One row per compound: run count, targets, best score, current decision."""
    if _kind is None:
        kind, value = _resolve_query(query)
    else:
        kind, value = _kind, query.strip()
    capped = max(1, min(int(limit or _DEFAULT_SEARCH_LIMIT), _MAX_SEARCH_LIMIT))
    start = max(0, int(offset or 0))

    where = ""
    params: list[Any] = []
    if kind == "inchikey":
        where = "WHERE c.inchikey = ?"
        params = [value]
    elif kind == "skeleton":
        where = "WHERE c.skeleton = ?"
        params = [value]
    elif kind == "smiles":
        where = "WHERE c.inchikey = ?"
        params = [value]
    elif kind == "text":
        where = """
            WHERE c.canonical_smiles LIKE ? OR c.input_smiles LIKE ? OR c.inchikey LIKE ?
               OR EXISTS (
                    SELECT 1 FROM compound_runs r
                    WHERE r.inchikey = c.inchikey AND r.ligand_name LIKE ?
               )
        """
        like = f"%{value}%"
        params = [like, like, like, like]

    with station_registry_connection(station_id) as conn:
        total = int(
            conn.execute(f"SELECT COUNT(*) FROM compounds c {where}", params).fetchone()[0]
        )
        rows = conn.execute(
            f"""
            SELECT c.inchikey, c.skeleton, c.canonical_smiles, c.first_seen_at,
                   c.last_seen_at, c.normalisation, c.properties_json
            FROM compounds c
            {where}
            ORDER BY c.last_seen_at DESC, c.inchikey ASC
            LIMIT ? OFFSET ?
            """,
            [*params, capped, start],
        ).fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            key = str(row["inchikey"])
            stats = conn.execute(
                """
                SELECT COUNT(DISTINCT run_id) AS runs,
                       COUNT(DISTINCT target) AS targets,
                       MIN(score) AS best_score
                FROM compound_runs WHERE inchikey = ?
                """,
                (key,),
            ).fetchone()
            names = [
                str(item["ligand_name"])
                for item in conn.execute(
                    """
                    SELECT DISTINCT ligand_name FROM compound_runs
                    WHERE inchikey = ? AND ligand_name != '' ORDER BY ligand_name
                    """,
                    (key,),
                ).fetchall()
            ]
            try:
                properties = json.loads(row["properties_json"] or "{}")
            except (TypeError, ValueError):
                properties = {}
            current = _latest_decision(conn, key)
            results.append(
                {
                    "inchikey": key,
                    "skeleton": row["skeleton"],
                    "canonical_smiles": row["canonical_smiles"],
                    "normalisation": row["normalisation"],
                    "first_seen_at": row["first_seen_at"],
                    "last_seen_at": row["last_seen_at"],
                    "properties": properties,
                    "run_count": int(stats["runs"] or 0),
                    "target_count": int(stats["targets"] or 0),
                    "best_score": (
                        float(stats["best_score"]) if stats["best_score"] is not None else None
                    ),
                    "ligand_names": names,
                    "best_per_target": _best_per_target(conn, key),
                    "current_decision": current or {"state": "untriaged"},
                }
            )
    if not results and kind == "smiles" and start == 0:
        # RDKit read the query as a molecule, but nothing in this project has
        # that structure, so it is far more likely to be a ligand id.
        return search_compounds(station_id, query, limit=limit, offset=offset, _kind="text")
    return {
        "station_id": station_id,
        "query": query,
        "matched_as": kind,
        "total": total,
        "limit": capped,
        "offset": start,
        "compounds": results,
    }


def seen_before(station_id: str, smiles: str) -> dict[str, Any]:
    """The "have we docked this before?" answer for one pasted/uploaded ligand.

    Deliberately cheap and total: an unparseable SMILES is reported as
    ``known: false`` with a reason rather than raised, because this runs over a
    whole paste box while the user is still typing and must never be the thing
    that stops them submitting a run.
    """
    answer: dict[str, Any] = {
        "input_smiles": (smiles or "").strip(),
        "known": False,
        "inchikey": None,
        "skeleton": None,
        "reason": None,
    }
    try:
        identity = compound_identity(smiles, with_properties=False)
    except CompoundIdentityError as exc:
        answer["reason"] = str(exc)
        return answer
    answer.update(
        {
            "inchikey": identity.inchikey,
            "skeleton": identity.skeleton,
            "canonical_smiles": identity.canonical_smiles,
            "desalted": identity.desalted,
        }
    )
    if not registry_exists(station_id):
        return answer

    with station_registry_connection(station_id) as conn:
        compound = _compound_row(conn, identity.inchikey)
        if compound is None:
            # Not this exact structure — but a stereoisomer or protomer of it
            # may well have been docked, and that is worth saying too.
            related = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT inchikey, canonical_smiles FROM compounds
                    WHERE skeleton = ? ORDER BY inchikey ASC LIMIT 5
                    """,
                    (identity.skeleton,),
                ).fetchall()
            ]
            answer["related_by_skeleton"] = related
            return answer
        best = _best_per_target(conn, identity.inchikey)
        stats = conn.execute(
            """
            SELECT COUNT(DISTINCT run_id) AS runs, MIN(score) AS best_score
            FROM compound_runs WHERE inchikey = ?
            """,
            (identity.inchikey,),
        ).fetchone()
        current = _latest_decision(conn, identity.inchikey)
        answer.update(
            {
                "known": True,
                "first_seen_at": compound["first_seen_at"],
                "last_seen_at": compound["last_seen_at"],
                "run_count": int(stats["runs"] or 0),
                "previous_best_score": (
                    float(stats["best_score"]) if stats["best_score"] is not None else None
                ),
                "best_per_target": best,
                "previous_decision": current or {"state": "untriaged"},
                "related_by_skeleton": [],
            }
        )
    return answer


def seen_before_batch(station_id: str, smiles_by_name: dict[str, str]) -> dict[str, Any]:
    """`seen_before` for a whole paste box. Order of the input is preserved."""
    checked: list[dict[str, Any]] = []
    for name, smiles in smiles_by_name.items():
        entry = seen_before(station_id, smiles)
        entry["ligand_name"] = name
        checked.append(entry)
    return {
        "station_id": station_id,
        "checked": checked,
        "known_count": sum(1 for entry in checked if entry.get("known")),
    }


def registry_rows(station_id: str, inchikeys: Iterable[str] | None = None) -> list[dict[str, Any]]:
    """Flat one-row-per-compound view, for CSV/Excel export and ELN push."""
    keys = {str(key).strip().upper() for key in (inchikeys or []) if str(key).strip()}
    compounds: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = search_compounds(station_id, "", limit=_MAX_SEARCH_LIMIT, offset=offset)
        rows = page["compounds"]
        if not rows:
            break
        compounds.extend(rows)
        offset += len(rows)
        if offset >= int(page["total"]):
            break
    if keys:
        compounds = [row for row in compounds if row["inchikey"] in keys]
    return compounds
