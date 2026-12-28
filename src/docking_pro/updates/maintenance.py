"""The maintenance gate: which releases a licence entitles this install to.

Arene Docking is sold as a **perpetual licence with paid annual updates**. A
vendor-signed key grants its tier for ever (``docking_pro.licensing``); the date
inside the key is the end of the *maintenance window*, and the only thing that
date governs is whether a **new version** may be installed. This module is the
one place that reads it for that purpose.

The gate
--------
A release is refused when the date it was built on is after the licence's
maintenance window. Both dates are signed by us:

* ``released`` is a field every ``arene-update/1`` manifest has carried inside
  its signed body since the format existed (``scripts/build_update_manifest.py``
  writes it). Nothing read it before this module; the client looked only at
  ``minimum_version``. So this is **new logic over an existing field**, not a
  format change, and it bites releases that are already published.
* the window end is in the licence key, under the vendor's Ed25519 signature.

Comparing two signed dates means the gate's *decision* never consults the clock.
Turning the clock back gains nothing here.

Exempt: security and data-loss fixes
------------------------------------
A release may still reach an install outside its window when **all** of these
hold, and each delivery is recorded:

* its signed body carries ``maintenance_exempt: {"reason", "fixes"}`` with a
  reason in :data:`EXEMPT_REASONS` and a non-empty ``fixes`` that is a subset of
  the manifest's own ``fixes``. The field is inside the signed bytes and must
  never be added to ``docking_pro.updates.signing.SIGNATURE_FIELDS``;
* it is **fixes-only**, which this client checks structurally: a patch release
  (same major.minor, higher patch) over the version installed here. A new minor
  version is never exempt, whatever it claims;
* the reason is meant to be *derived from the error catalogue*, not typed by a
  release engineer: the builder writes it from the ``severity`` of each fixed
  code in the catalogue of the release that fixes it (``release.sh
  --maintenance-exempt``, #167). **No code carries a severity yet**, so the
  builder refuses until a release tags the codes it fixes, in its own commits.
  Until one does, no release carries the field, and every release outside an
  install's window is refused E5004, fixes included.

A clock behind the record (E5005) does not stop an exempt release: a security
or data-loss fix is never held back by a clock problem. The delivery is still
recorded, with the clock reading, and ``clock_record`` says ``"behind"``.

**Not guaranteed: that the claim is true.** On this side the exemption is a
vendor assertion, signed, with a per-install record — and **nothing here refuses
a well-formed one.** The client cannot re-derive the reason: a code is tagged in
its fixing release, so the catalogue this install shipped with cannot know the
tag yet (refusing on omission would refuse every exempt fix to every install
older than the tag, which is the case the exemption exists for); and the
catalogue has no "ordinary" value to contradict a claim with, since absence is
all "ordinary" means. A partial check would read as verification and is not one.
What there is instead: every named code the local catalogue does not confirm is
recorded by code with the reason, the claim is in the signed bytes, and the tag
it rests on is published in the release's own catalogue and ERROR_CODES.md for
every customer to read.

What the exemption costs, said plainly: a lapsed customer receives code they
did not pay for, and the vendor now has an incentive to label ordinary fixes
"security". The catalogue makes that label public and permanent (every
customer's catalogue says which codes carry a severity, and a code's meaning
never changes once released), which is the check on the second; the patch-only
rule bounds the first.

The high-water mark, and what it does not close
-----------------------------------------------
The parts of this that do read the clock — the "updates ended" status and the
timestamps on the delivery record — are protected by a monotonic high-water
mark of the latest date this install has seen, from its clock and from every
signed ``released`` date. A clock materially earlier than the mark, **or
earlier than the signed date of the release being installed**, refuses the
update (``E5005``) rather than crashing or guessing. The refusal says which of
the two dates it is, because only one of them is recoverable: see
:func:`reanchor_clock`.

The mark lives in the workspace database (``workspaces/_team.db``), next to the
install's users, stations and grants, rather than in a file of its own. Be
exact about what that buys, because it is **not** unreachability from
configuration: ``team_db_path()`` is ``get_project_root() / "workspaces" /
"_team.db"``, and ``get_project_root()`` honours ``DOCKING_PRO_ROOT``, which the
customer's compose file sets — so pointing the root elsewhere does yield an
install with no mark, exactly as a standalone file would
(``tests/test_maintenance_gate.py`` relies on that to give each test its own
record). What the placement buys is **co-location**: the same database holds the
install's users, stations and grants, so discarding this mark means discarding
the workspace with it, and there is no file a lab can delete that costs it
nothing. Absence still cannot be fatal — a first run has no record — so **this
is detectable, not preventable**: anyone with a shell in the container can edit
one SQLite row. It raises the cost of lying to the gate; it does not close it.

An install with no verified key is Academic and **takes every update**, a
lapsed customer's included: a grant ending and the lab dropping to Academic is
the ordinary path, and an ex-customer must never be worse off than someone who
never paid. Removing the key drops the tier to Academic (the tier gate's job,
pinned in ``tests/test_maintenance_gate.py``). What this leaves open, stated
plainly: take the key out, update as Academic, put the key back, and the newer
version runs at the paid tier. Closing that belongs to the tier gate — binding
the *running* version's signed build date to the key's window — and is not done
here.

A genuine clock reset is recovered by :func:`reanchor_clock`: an explicit,
logged, one-time action that moves the mark to the current clock. No key-format
change and no call to the vendor.

What the gate does not reach
----------------------------
A Docker-pack install updates with ``update-from-pack``, which loads a new image
without running any of this. That is every install shipped today, so today the
gate is applied on no shipped update path: for those installs it is only what
``check_for_update`` reports (``entitled`` / ``maintenance``). Applying it there
needs a signed build date in the image, checked at startup; that is the same
follow-up as the take-the-key-out gap above.
"""

from __future__ import annotations

import argparse
import json
import os
import logging
import sqlite3
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterator, Mapping, Sequence

logger = logging.getLogger(__name__)

EXEMPT_FIELD = "maintenance_exempt"
EXEMPT_REASONS = ("security", "data-loss")
# How far behind the mark the clock may read before it is called wrong. Wide
# enough for time zones and a laptop that slept across midnight.
CLOCK_TOLERANCE = timedelta(days=2)

_HIGH_WATER = "clock_high_water"


# ------------------------------------------------------------------ dates


def _parse_day(value: Any) -> date | None:
    text = str(value or "").strip()[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _today(now: datetime | None) -> date:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()


def _version(text: str) -> tuple[int, ...]:
    from docking_pro.updates.client import version_tuple

    return version_tuple(text)


# ------------------------------------------------------------------ state


def _db_path():
    from docking_pro.db.workspace_db import team_db_path

    return team_db_path()


@contextmanager
def _state(*, create: bool) -> Iterator[sqlite3.Connection | None]:
    """The licence-state tables in the workspace database.

    ``create=False`` never makes the file: an install with no licence and no
    record has nothing to protect, and a read must not leave a database behind.
    """
    path = _db_path()
    if not create and not path.is_file():
        yield None
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA busy_timeout=5000")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS licence_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS licence_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                detail TEXT NOT NULL,
                recorded_at TEXT NOT NULL
            );
            """
        )
        yield conn
        conn.commit()
    finally:
        conn.close()


def _get(conn: sqlite3.Connection | None, key: str) -> str | None:
    if conn is None:
        return None
    row = conn.execute("SELECT value FROM licence_state WHERE key = ?", (key,)).fetchone()
    return str(row[0]) if row else None


def _put(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO licence_state (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, value, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")),
    )


def _raise_mark(conn: sqlite3.Connection, day: date) -> None:
    """Advance the high-water mark to ``day``; never move it back.

    Monotonic in the statement itself, so two processes checking at once can
    only leave the later of their two dates (ISO dates order as text).
    """
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        "INSERT INTO licence_state (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = MAX(value, excluded.value), updated_at = excluded.updated_at",
        (_HIGH_WATER, day.isoformat(), stamp),
    )


def _event(conn: sqlite3.Connection, kind: str, detail: Mapping[str, Any]) -> None:
    conn.execute(
        "INSERT INTO licence_events (kind, detail, recorded_at) VALUES (?, ?, ?)",
        (kind, json.dumps(dict(detail), sort_keys=True), datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")),
    )


def licence_events(kind: str | None = None) -> list[dict[str, Any]]:
    """Every recorded exempt delivery and clock re-anchor, oldest first."""
    with _state(create=False) as conn:
        if conn is None:
            return []
        rows = conn.execute(
            "SELECT kind, detail, recorded_at FROM licence_events "
            + ("WHERE kind = ? " if kind else "")
            + "ORDER BY id",
            (kind,) if kind else (),
        ).fetchall()
    return [{"kind": r[0], "detail": json.loads(r[1]), "recorded_at": r[2]} for r in rows]


def high_water_mark() -> date | None:
    with _state(create=False) as conn:
        return _parse_day(_get(conn, _HIGH_WATER))


# ------------------------------------------------------------------ licence


def _licence_window() -> tuple[str | None, str]:
    """``(window_end, provenance)`` of the licence in force, or ``(None, "none")``."""
    from docking_pro.licensing import license_manager as lm

    from docking_pro.licensing.tier_manager import TierManager

    provenance = lm.licence_provenance()
    if provenance == "none":
        return None, "none"
    if os.environ.get(TierManager.FORCE_DOWNGRADE_ENV_VAR, "").strip().lower() in {"1", "true", "yes"}:
        # Support has pinned this install to Academic: it is gated like Academic,
        # which takes every update. The key's window applies only while the key
        # is what sets the tier (the same as taking the key out, gap included).
        return None, "none"
    return lm.license_maintenance_expiry(), provenance


# ------------------------------------------------------------------ exemption


def catalogue_severity(code: str) -> tuple[bool, str | None]:
    """``(known, severity)`` for ``code`` in the catalogue this install shipped with."""
    from docking_pro.errors import all_codes

    entry = all_codes().get(str(code))
    if entry is None:
        return False, None
    severity = entry.get("severity")
    return True, (str(severity) if severity in EXEMPT_REASONS else None)


def exemption(manifest: Mapping[str, Any], *, current_version: str) -> tuple[dict[str, Any] | None, str]:
    """The exemption this signed manifest validly claims for this install, or why not.

    Returns ``(claim, "")`` with ``claim = {"reason", "fixes", "unverifiable"}``,
    or ``(None, why)``. A manifest that claims nothing gets ``(None, "")``.
    """
    raw = manifest.get(EXEMPT_FIELD)
    if raw is None:
        return None, ""
    if not isinstance(raw, Mapping):
        return None, "its exemption is not in the expected form"
    reason = raw.get("reason")
    if reason not in EXEMPT_REASONS:
        return None, f"its exemption names {reason!r}, which is not a security or data-loss fix"
    named = raw.get("fixes")
    if not isinstance(named, list) or not named or not all(isinstance(c, str) for c in named):
        return None, "its exemption names no fixed error code"
    release_fixes = manifest.get("fixes") if isinstance(manifest.get("fixes"), list) else []
    if not set(named) <= {str(c) for c in release_fixes}:
        return None, "its exemption names a fix the release itself does not list"
    latest = str(manifest.get("latest_version") or "")
    have, want = _version(current_version), _version(latest)
    if not (have[:2] == want[:2] and want > have):
        return None, (
            f"{latest} is not a patch release of {current_version}, and only a fixes-only "
            "patch release of the version you have can be exempt"
        )
    # Nothing here refuses a well-formed claim. A code is tagged with its
    # severity in the release that fixes it, so the catalogue this install
    # shipped with cannot know the tag yet (omission proves nothing), and the
    # catalogue has no "ordinary" value to contradict a claim with — absence is
    # all "ordinary" ever was. The same code can also surface both an ordinary
    # bug and a vulnerability (E2001 on a malicious structure file), so a code
    # is not a defect class. What the local catalogue does not confirm is
    # recorded, by code and with the reason, instead.
    unverifiable: list[dict[str, str]] = []
    for code in named:
        known, severity = catalogue_severity(code)
        if severity == reason:
            continue
        if not known:
            why = "this install's error catalogue does not have this code (it is newer than this version)"
        elif severity is None:
            why = "this install's error catalogue lists this code with no severity"
        else:
            why = f"this install's error catalogue lists this code as {severity}, not {reason}"
        unverifiable.append({"code": code, "why": why})
    return {"reason": reason, "fixes": list(named), "unverifiable": unverifiable}, ""


# ------------------------------------------------------------------ verdict


@dataclass(frozen=True)
class MaintenanceVerdict:
    """Whether this install may take a release, and the words for why."""

    allowed: bool
    code: str = ""  # "" | "E5004" | "E5005"
    reason: str = ""
    released: str | None = None
    window_end: str | None = None
    window_source: str = "none"  # "licence" | "none"
    exempt: dict[str, Any] | None = None
    # "ok": the rollback check ran (or had no record yet to compare against).
    # "unavailable": the record could not be read or written, so it was skipped.
    # "behind": the clock was behind the record, and an exempt release went through.
    clock_record: str = "ok"
    extra: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "code": self.code or None,
            "reason": self.reason,
            "released": self.released,
            "window_end": self.window_end,
            "window_source": self.window_source,
            "exempt": self.exempt,
            "clock_record": self.clock_record,
        }


def evaluate(
    manifest: Any,
    *,
    current_version: str,
    now: datetime | None = None,
    observe: bool = True,
) -> MaintenanceVerdict:
    """Decide whether ``manifest``'s release is inside this install's entitlement.

    Call only with a manifest whose signature has verified. ``observe`` advances
    the high-water mark and remembers the licence window; it is False only for
    callers that must not write (tests asking a hypothetical).
    """
    if not isinstance(manifest, Mapping):
        return MaintenanceVerdict(allowed=False, reason="the manifest is not a JSON object")
    released_raw = manifest.get("released")
    released = _parse_day(released_raw)
    window_raw, provenance = _licence_window()
    window = _parse_day(window_raw)
    today = _today(now)

    source = "licence" if window else "none"
    if window is None:
        # No verified key: Academic, which has no update period to end. That
        # includes an install whose licence lapsed and whose key was removed: it
        # takes Academic updates like anyone else. Nothing is read or written.
        return MaintenanceVerdict(allowed=True, released=released_raw and str(released_raw), window_source="none")

    # The record is only ever an input to rollback *detection*. The decision
    # itself compares two signed dates and never needs it, so a record that
    # cannot be read (read-only volume, permissions, a corrupt file, a lock held
    # past the busy timeout) skips the detection, says so, and decides anyway.
    # A traceback on an update check is the one outcome that helps nobody, and
    # deleting the record has always defeated the detection, so an unreadable
    # one gives away nothing that was not already given away.
    clock_record = "ok"
    try:
        mark = high_water_mark()
    except (OSError, sqlite3.Error) as exc:
        logger.warning("Licence clock record unreadable, rollback check skipped: %s", exc)
        mark, clock_record = None, "unavailable"
    floor = max(d for d in (mark, released) if d is not None) if (mark or released) else None
    # WHICH date refuses matters, because only one of the two is recoverable.
    # ``reanchor_clock()`` moves the mark and nothing else, so when the floor is
    # the release's own signed date (no record yet, or a record older than the
    # release) a re-anchor is a no-op and must not be offered. Saying "this
    # install has already seen <date>" of a release date is also simply untrue:
    # a fresh install has seen nothing.
    floor_is_mark = mark is not None and (released is None or mark >= released)

    if floor is not None and today < floor - CLOCK_TOLERANCE:
        if exemption(manifest, current_version=current_version)[0] is not None:
            # A security or data-loss fix is never held back by a clock problem.
            # Decide on the signed dates as usual, leave the mark alone, and
            # say the clock was behind so the delivery record carries it.
            logger.warning(
                "Clock reads %s, behind %s %s; letting an exempt release through",
                today.isoformat(),
                "this install's record" if floor_is_mark else "the signed release date",
                floor.isoformat(),
            )
            clock_record = "behind"
    if clock_record != "behind" and floor is not None and today < floor - CLOCK_TOLERANCE:
        if floor_is_mark:
            why = (
                f"this computer's clock reads {today.isoformat()}, but this install has already "
                f"seen {floor.isoformat()}. The update was not installed. Set the clock correctly; "
                "if it really was reset and is now right, re-anchor it once with "
                "`python -m docking_pro.updates.maintenance reanchor --reason \"...\"`"
            )
        else:
            # No record of that date here: the signed release date is what proves
            # the clock wrong, and only fixing the clock clears it.
            why = (
                f"this computer's clock reads {today.isoformat()}, but this release was built on "
                f"{floor.isoformat()}, which is later — so the clock on this computer is wrong. "
                "The update was not installed. Set the computer's date and time correctly, then "
                "try the update again"
            )
        return MaintenanceVerdict(
            allowed=False,
            code="E5005",
            reason=why,
            released=str(released_raw or "") or None,
            window_end=window.isoformat(),
            window_source=source,
            clock_record=clock_record,
        )
    if observe and provenance == "vendor" and clock_record == "ok":
        newest = max(d for d in (mark, released, today) if d is not None)
        try:
            with _state(create=True) as conn:
                assert conn is not None
                _raise_mark(conn, newest)
        except (OSError, sqlite3.Error) as exc:
            logger.warning("Licence clock record not writable, mark not advanced: %s", exc)
            clock_record = "unavailable"

    if released is None:
        return MaintenanceVerdict(
            allowed=False,
            code="E5004",
            reason="the release does not say when it was built, so it cannot be checked against your update period",
            window_end=window.isoformat(),
            window_source=source,
            clock_record=clock_record,
        )
    if released <= window:
        return MaintenanceVerdict(
            allowed=True,
            released=released.isoformat(),
            window_end=window.isoformat(),
            window_source=source,
            clock_record=clock_record,
        )

    claim, why_not = exemption(manifest, current_version=current_version)
    if claim is not None:
        return MaintenanceVerdict(
            allowed=True,
            released=released.isoformat(),
            window_end=window.isoformat(),
            window_source=source,
            clock_record=clock_record,
            exempt=claim,
        )
    latest = str(manifest.get("latest_version") or "this release")
    reason = (
        f"{latest} was built on {released.isoformat()}, after this install's update period ended on "
        f"{window.isoformat()}. Your edition's features keep working on the version you have; "
        "a maintenance renewal is needed to install it"
    )
    if why_not:
        reason += f" (it is not exempt: {why_not})"
    return MaintenanceVerdict(
        allowed=False,
        code="E5004",
        reason=reason,
        released=released.isoformat(),
        window_end=window.isoformat(),
        window_source=source,
        clock_record=clock_record,
    )


def record_exempt_delivery(verdict: MaintenanceVerdict, *, version: str, kind: str) -> None:
    """Write one exempt delivery, or one waived clock check, to the record.

    Called after the payload applied. Two things earn a row:

    * an **exempt delivery** (``exempt_delivery``) — a release the update period
      did not cover, taken on the vendor's signed security or data-loss claim;
    * a **waived rollback** (``clock_waived``) — ``clock_record == "behind"``,
      meaning the clock was behind this install's floor and an exemption on the
      manifest waived the E5005 refusal. When that release turns out to be
      *inside* the update period, :func:`evaluate` returns on the in-window
      branch and never sets ``exempt``, so without this second case the waiver
      is recorded nowhere and the event log claims a completeness it does not
      have.
    """
    waived = verdict.clock_record == "behind"
    if not verdict.exempt and not waived:
        return
    detail = {
        "version": version,
        "kind": kind,
        "released": verdict.released,
        "window_end": verdict.window_end,
        "window_source": verdict.window_source,
        "clock_record": verdict.clock_record,
        **(verdict.exempt or {}),
    }
    if verdict.exempt:
        event_kind = "exempt_delivery"
        logger.warning(
            "Installed %s outside this install's update period (ended %s) under a %s exemption for %s. "
            "The exemption is the vendor's signed claim; this install cannot verify that it is true.",
            version,
            verdict.window_end,
            verdict.exempt.get("reason"),
            ", ".join(verdict.exempt.get("fixes") or []),
        )
    else:
        event_kind = "clock_waived"
        logger.warning(
            "Installed %s with the clock-rollback check waived: this computer's clock was behind "
            "a date this install trusts (its own record, or the release's signed build date) and "
            "the release carried a security or data-loss claim. The release itself was inside "
            "this install's update period, so no exemption was needed for the period.",
            version,
        )
    try:
        with _state(create=True) as conn:
            assert conn is not None
            _event(conn, event_kind, detail)
    except (OSError, sqlite3.Error) as exc:  # pragma: no cover - the log line above still stands
        logger.error("Could not record the %s of %s: %s", event_kind, version, exc)


# ------------------------------------------------------------------ recovery


def reanchor_clock(reason: str, *, now: datetime | None = None, actor: str = "") -> dict[str, Any]:
    """Move the high-water mark back to the current clock, once, on the record.

    For a genuine clock reset (a dead CMOS battery, a restored VM snapshot) that
    left the mark ahead of the real date. Refuses without a reason, and does
    nothing when the clock is not behind the mark: a re-anchor is consumed by
    the rollback it answers, so it cannot be issued ahead of time to cover the
    next one.
    """
    text = str(reason or "").strip()
    if not text:
        raise ValueError("a re-anchor needs a reason, which is recorded")
    today = _today(now)
    with _state(create=False) as conn:
        mark = _parse_day(_get(conn, _HIGH_WATER))
    if mark is None or today >= mark - CLOCK_TOLERANCE:
        return {"reanchored": False, "message": "the clock is not behind the record; nothing to re-anchor"}
    with _state(create=True) as conn:
        assert conn is not None
        _put(conn, _HIGH_WATER, today.isoformat())
        _event(conn, "clock_reanchor", {"from": mark.isoformat(), "to": today.isoformat(), "reason": text, "actor": actor})
    logger.warning("Licence clock re-anchored from %s to %s: %s", mark.isoformat(), today.isoformat(), text)
    return {"reanchored": True, "from": mark.isoformat(), "to": today.isoformat()}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m docking_pro.updates.maintenance")
    sub = parser.add_subparsers(dest="command", required=True)
    re_ = sub.add_parser("reanchor", help="Re-anchor the licence clock after a genuine clock reset.")
    re_.add_argument("--reason", required=True)
    re_.add_argument("--actor", default="")
    sub.add_parser("events", help="Print exempt deliveries and re-anchors.")
    args = parser.parse_args(argv)
    if args.command == "reanchor":
        result = reanchor_clock(args.reason, actor=args.actor)
        print(json.dumps(result, indent=2))
        return 0 if result["reanchored"] else 1
    print(json.dumps(licence_events(), indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
