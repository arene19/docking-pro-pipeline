"""`CLAUDE.md` loads into every chat, so its size is a running cost.

It has now been halved twice in two days and grown back once:

    2026-12-29 01:15   34,182 bytes
    2026-12-29 02:09   43,150
    2026-12-29 04:02   64,326
    2026-12-29 14:14   98,544     <- 13 hours after the first cut
    2026-12-29 14:42   44,330     <- the second cut (#253)
    2026-12-31 (before)  47,279
    2026-12-31 (after)   19,136     <- the third cut: 47,179 -> 19,126 characters

The file's own opening rule says a guard that is not a command, a script or a
check that fails loudly has not earned a line. That rule had nothing enforcing
it, which is why the first cut lasted 13 hours. This is the check.

A ceiling alone would pass on an empty or deleted file, so there is a floor too
-- the same hole as a syntax check that cannot tell a valid module from no
module.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULEBOOK = ROOT / "CLAUDE.md"

# Measured newline-normalised, never as on-disk bytes: core.autocrlf is true on
# the Windows box, so the working copy carries CR bytes the committed blob does
# not, and a byte limit would read ~700 higher there for the same content.
# Ratcheted 55_000 -> 20_000 on 2026-12-31, when the file measured 19,126 (+4.6 %). A ratchet
# moves down only: raising it is the failure this test exists to stop.
MAX_CHARS = 20_000
MIN_CHARS = 10_000


def _text() -> str:
    return RULEBOOK.read_text(encoding="utf-8")  # universal newlines: CRLF -> LF


def test_rulebook_has_not_grown_back() -> None:
    n = len(_text())
    assert n <= MAX_CHARS, (
        f"CLAUDE.md is {n:,} characters, over the {MAX_CHARS:,} ceiling.\n"
        "Do not raise the limit to make this pass. Either cut something, or move\n"
        "the detail to docs/reviews/ and leave the rule plus its command behind.\n"
        "History is in this file's docstring: it reached 98,544 once."
    )


def test_rulebook_is_still_there() -> None:
    """Without this, the ceiling above passes on a deleted or emptied file."""
    n = len(_text())
    assert n >= MIN_CHARS, (
        f"CLAUDE.md is {n:,} characters, under the {MIN_CHARS:,} floor -- it has "
        "been emptied or truncated, not shortened."
    )
