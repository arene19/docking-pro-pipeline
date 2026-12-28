"""A skip may not say CI covers the case it skips.

CI is off until 2027-01-01 and was off while most of this suite merged, so
"runs in CI" on a skip names no run at all and tells the next reader there is
nothing to find. Name where the case does run -- the container leg, the host --
or say that nothing runs it. Drop this file once CI has run green.

Covers each skip/skipif/xfail/importorskip call: every line it spans, trailing
comments included, and the comment block directly above it. It does not read
module docstrings or comments elsewhere.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
_SKIPS = {"skip", "skipif", "xfail", "importorskip"}
_CI = re.compile(r"\bCI\b")


def _skips_naming_ci(source: str) -> list[int]:
    """Line numbers of the skip calls whose text or adjoining comment says CI."""
    lines = source.splitlines()
    found = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _SKIPS):
            continue
        first = node.lineno - 1
        while first and lines[first - 1].lstrip().startswith("#"):
            first -= 1
        if _CI.search("\n".join(lines[first : node.end_lineno])):
            found.append(node.lineno)
    return sorted(found)


def test_no_skip_says_ci_covers_it() -> None:
    found = {
        path.name: hits
        for path in sorted(TESTS.glob("*.py"))
        if path.name != Path(__file__).name and (hits := _skips_naming_ci(path.read_text(encoding="utf-8")))
    }
    assert found == {}, f"these skips credit CI, which does not run: {found}"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        # The first three shapes were on main when this was written.
        ('pytest.importorskip("fcntl")  # api.server needs it; runs in CI (Linux)\n', [1]),
        ('m = pytest.mark.skipif(\n    True,\n    reason="needs fcntl; runs in CI",\n)\n', [1]),
        ('if x:\n    # gitignored: absent on a clean checkout (CI).\n    pytest.skip("absent")\n', [3]),
        ('m = pytest.mark.skipif(True, reason=(\n    "needs fcntl; "\n    "runs in CI"\n))\n', [1]),
        # Honest reasons, a CI mention that is not beside a skip, a word containing "CI".
        ('m = pytest.mark.skipif(True, reason="runs in the container leg")\n', []),
        ('# CI is off.\n\npytest.skip("no node on PATH")\n', []),
        ('pytest.skip("SCIM needs fcntl")\n', []),
    ],
)
def test_the_sweep_sees_what_it_should_and_nothing_else(source: str, expected: list[int]) -> None:
    assert _skips_naming_ci(source) == expected
