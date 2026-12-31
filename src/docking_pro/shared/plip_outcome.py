"""Did a PLIP call actually profile anything? (stdlib only, Streamlit-free)

``run_plip_analysis`` never raises for a profiling error: it returns a *failure
dict* (``PLIP_Status == "failed"``, the message in ``PLIP_Error``), and it returns
``None`` when PLIP is not installed, the worker timed out or exited non-zero. A
caller that only asks "did I get something back?" reports a failed profile as a
success. This is the one place that answers the question the strict way
``pipeline/plip_backfill.py`` already does: only ``PLIP_Status == "ok"`` counts.
"""

from __future__ import annotations

from typing import Any

PLIP_STATUS_OK = "ok"

_NOT_RUN = "PLIP did not run (not installed, timed out, or its worker exited with an error; see the log)"


def plip_outcome(result: Any) -> tuple[bool, str]:
    """Return ``(profiled, reason)`` for whatever ``run_plip_analysis`` returned.

    ``profiled`` is True only for a dict whose ``PLIP_Status`` is ``"ok"``; the
    reason is then ``""``. Anything else (the failure dict, ``None``, a non-dict
    from a child process's last stdout line, a dict with no status) is False with
    a human-readable reason that is never empty.
    """
    if result is None:
        return False, _NOT_RUN
    if not isinstance(result, dict):
        return False, f"PLIP returned an unexpected {type(result).__name__} instead of a profile"
    if result.get("PLIP_Status") == PLIP_STATUS_OK:
        return True, ""
    error = str(result.get("PLIP_Error") or "").strip()
    if error:
        return False, error
    if result.get("PLIP_Status"):
        return False, f"PLIP status is {result.get('PLIP_Status')!r}, not 'ok'"
    return False, "PLIP returned a result with no status"
