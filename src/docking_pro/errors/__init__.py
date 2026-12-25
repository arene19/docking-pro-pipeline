"""Error codes, references and the one catalogue they all come from.

Every failure a user can see gets a code (``E2104``) and a reference
(``ref 7KQ-4F2``). The code says what went wrong and is stable forever; the
reference is unique to this one occurrence and is written into the log line that
recorded it, so a report saying ``E2104, ref 7KQ-4F2`` points straight at the
lines around the failure.

Raising one::

    from docking_pro.errors import AreneError

    raise AreneError("E2021", detail=f"RDKit returned no conformer for {name}")

The detail is for us, in the log and in the report. The user sees the
catalogue's title and hint, which are written to be useful on their own: the
start-up codes fire exactly when there is no help page and no network.

The catalogue is ``catalogue.json`` next to this file, because the desktop shell
(Rust) and the generated help page read the same file. See that file's
``_comment`` for the rules, and ``tests/test_error_catalogue.py`` for the tests
that hold the three consumers in step.
"""

from __future__ import annotations

import json
import logging
import secrets
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

__all__ = [
    "AreneError",
    "CATALOGUE_PATH",
    "UNEXPECTED_CODE",
    "all_codes",
    "catalogue",
    "help_url",
    "log_error",
    "lookup",
    "new_ref",
]

CATALOGUE_PATH = Path(__file__).with_name("catalogue.json")

#: The code every unhandled exception becomes, so nothing reaches a user as a
#: bare traceback.
UNEXPECTED_CODE = "E9000"

#: Reference alphabet without the characters people mistype when reading a code
#: off a screen and into an email: 0/O, 1/I/L.
_REF_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
_REF_GROUP = 3

_DEFAULT_STATUS = 500


@lru_cache(maxsize=1)
def _load() -> Mapping[str, Any]:
    with CATALOGUE_PATH.open(encoding="utf-8") as handle:
        raw = json.load(handle)
    codes = {
        code: MappingProxyType(dict(entry))
        for code, entry in raw.get("codes", {}).items()
        if not entry.get("retired")
    }
    return MappingProxyType(
        {
            "schema_version": raw.get("schema_version"),
            "help_base_url": raw.get("help_base_url"),
            "codes": MappingProxyType(codes),
            # Retired codes are kept out of ``codes`` so they cannot be raised,
            # but stay visible here so a reuse is easy to spot.
            "retired": tuple(
                code for code, entry in raw.get("codes", {}).items() if entry.get("retired")
            ),
        }
    )


def catalogue() -> Mapping[str, Any]:
    """The parsed catalogue: ``schema_version``, ``help_base_url``, ``codes``."""
    return _load()


def all_codes() -> Mapping[str, Mapping[str, Any]]:
    """Every live code, in catalogue order."""
    return _load()["codes"]


def lookup(code: str) -> Mapping[str, Any]:
    """The entry for ``code``, or the ``E9000`` entry when it is not a live code.

    Never raises: an error path is the worst place to add a second failure.
    """
    codes = all_codes()
    entry = codes.get(code)
    if entry is None:
        return codes[UNEXPECTED_CODE]
    return entry


def new_ref() -> str:
    """A fresh reference, e.g. ``7KQ-4F2``.

    Random, not sequential: it has to be unique across every install without any
    of them talking to each other, and it must carry no information about the
    lab beyond the report it appears in.
    """
    pick = lambda: "".join(secrets.choice(_REF_ALPHABET) for _ in range(_REF_GROUP))  # noqa: E731
    return f"{pick()}-{pick()}"


def help_url(code: str) -> str | None:
    """The help page for ``code``, or ``None`` while no documentation host is set."""
    base = _load()["help_base_url"]
    if not base:
        return None
    return f"{str(base).rstrip('/')}/{code}"


class AreneError(Exception):
    """A failure with a code from the catalogue and a reference of its own.

    ``detail`` is for us: it goes in the log and in a bug report, never on its
    own into the UI. ``context`` is extra structured facts for the log line
    (a job id, a file name) — keep structures, SMILES and compound names out of
    it, because the report builder reads the log.

    ``fields`` is the opposite: the few facts the *UI* needs beyond the message,
    and the only part of an error besides the catalogue text that reaches the
    browser. A cancel that arrives after the job stopped answers with the status
    it stopped in, because the Run page restores its badge from it. Keep it to
    small scalars the UI acts on — it is not a second ``detail``, and the same
    privacy rule applies: no paths, no SMILES, no compound names.
    """

    def __init__(
        self,
        code: str,
        detail: str | None = None,
        *,
        ref: str | None = None,
        fields: Mapping[str, Any] | None = None,
        **context: Any,
    ) -> None:
        entry = lookup(code)
        # An unknown code must not silently become E9000 while still claiming to
        # be the code that was raised: record what was asked for.
        self.code = code if code in all_codes() else UNEXPECTED_CODE
        self.requested_code = code
        self.ref = ref or new_ref()
        self.detail = detail
        self.context = dict(context)
        self.fields = dict(fields or {})
        self.title = str(entry.get("title", "Something went wrong"))
        self.hint = str(entry.get("hint", ""))
        self.area = str(entry.get("area", "unexpected"))
        self.status_code = int(entry.get("status", _DEFAULT_STATUS))
        self.help_url = help_url(self.code)
        super().__init__(f"{self.code} ref {self.ref}: {detail or self.title}")

    # -- for the API and the UI -------------------------------------------
    def to_payload(self, *, include_detail: bool = False) -> dict[str, Any]:
        """The body the API returns and the React error view renders.

        ``detail`` is left out by default. It is written for us, it can name a
        path on disk, and the UI has nowhere good to put it; the ref is how the
        user hands us the detail instead.
        """
        payload: dict[str, Any] = {
            "code": self.code,
            "title": self.title,
            "hint": self.hint,
            "ref": self.ref,
        }
        if self.help_url:
            payload["help_url"] = self.help_url
        if self.fields:
            payload["fields"] = dict(self.fields)
        if include_detail and self.detail:
            payload["detail"] = self.detail
        return payload

    # -- for the log -------------------------------------------------------
    def log_message(self) -> str:
        parts = [f"{self.code} ref {self.ref}: {self.title}"]
        if self.detail:
            parts.append(self.detail)
        # The fields went to the user's screen, so the ref has to find them too.
        if self.fields:
            parts.append(" ".join(f"{k}={v}" for k, v in sorted(self.fields.items())))
        if self.context:
            parts.append(" ".join(f"{k}={v}" for k, v in sorted(self.context.items())))
        return " | ".join(parts)


def log_error(
    logger: logging.Logger,
    exc: BaseException,
    *,
    ref: str | None = None,
    code: str | None = None,
) -> AreneError:
    """Write the one log line a report's ``ref`` is meant to find, and return the error.

    Pass any exception. One that is not an :class:`AreneError` becomes
    ``E9000`` with its traceback, so an unexpected crash is still findable by
    ref rather than being a bare traceback with nothing to quote.
    """
    if isinstance(exc, AreneError):
        logger.error(exc.log_message(), exc_info=exc.__cause__ is not None)
        return exc

    wrapped = AreneError(
        code or UNEXPECTED_CODE,
        detail=f"{type(exc).__name__}: {exc}",
        ref=ref,
    )
    logger.error(wrapped.log_message(), exc_info=exc)
    return wrapped
