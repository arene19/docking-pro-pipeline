"""The web client's `LicenseStatus` union must hold exactly the states the server emits.

PR #158 added ``"unlicensed"`` to that union in ``web/src/api.ts`` because
``license_status()`` emitted it at the time. The licence hardening later changed
the set -- a paid tier now needs a verified signature, so ``"unlicensed"`` cannot
occur; ``"not_required"`` went; and ``"expired"`` became
``"maintenance_expired"`` -- and the union was edited by hand to follow. Nothing
checked that it had.

**A missing union member is not a type error.** ``state: "valid" | "missing"``
accepts a server that sends ``"downgraded"`` as far as ``tsc`` is concerned at
the fetch boundary, and a member the server no longer sends is dead code that
reads as supported. So neither ``tsc`` nor ``vitest`` can catch this drift, and
the verification pass of 2027-01-02 found nothing that did: ``git grep -rn
'LicenseStatus' -- tests/`` was empty.

This compares the two sets directly. It reads the server with ``ast`` rather than
by running it, because reaching every branch of ``license_status()`` needs a
signing key, a customer build and a clock.

**The extractor refuses to guess.** Every value assigned to ``state`` or
``severity`` must be a string literal or a conditional between string literals;
anything else fails the test by name rather than being skipped, so a new branch
written as ``state = _pick(...)`` cannot slip past as silence.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SERVER = REPO / "src" / "docking_pro" / "licensing" / "license_manager.py"
CLIENT = REPO / "web" / "src" / "api.ts"


class Unreadable(Exception):
    """A value assigned to state or severity that this file cannot read as a literal."""


def _literals(node: ast.AST) -> set[str]:
    """The string values `node` can evaluate to, or Unreadable if that is not decidable."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, ast.IfExp):  # severity = "error" if production else "warning"
        return _literals(node.body) | _literals(node.orelse)
    raise Unreadable(ast.dump(node)[:120])


def server_values(source: str, name: str, function: str = "license_status") -> set[str]:
    """Every string `function` can assign to the local called `name`."""
    tree = ast.parse(source)
    wanted = [n for n in ast.walk(tree)
              if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == function]
    if not wanted:
        return set()
    fn = wanted[0]
    nested = [n.name for n in ast.walk(fn)
              if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n is not fn]
    assert not nested, (
        f"{function} has nested functions {nested}; ast.walk descends into them, so this "
        "extractor would report their assignments as the outer function's")

    found: set[str] = set()
    for node in ast.walk(fn):
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name):
                pairs = [(target, node.value)]
            elif isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple):
                pairs = list(zip(target.elts, node.value.elts))
            else:
                continue
            for slot, value in pairs:
                if isinstance(slot, ast.Name) and slot.id == name:
                    found |= _literals(value)
    return found


def client_union(source: str, field: str, block: str = "LicenseStatus") -> set[str]:
    """The quoted members of `field`'s union inside `export type <block> = { ... }`."""
    start = source.find(f"export type {block} = {{")
    if start < 0:
        return set()
    end = source.find("\n};", start)
    body = source[start:end if end > 0 else len(source)]
    line = re.search(rf"^\s*{re.escape(field)}\??:\s*(.+?);", body, re.M | re.S)
    if not line:
        return set()
    return set(re.findall(r'"([^"]+)"', line.group(1)))


@pytest.mark.parametrize("field", ["state", "severity"])
def test_the_client_union_is_exactly_what_the_server_can_send(field: str) -> None:
    server = server_values(SERVER.read_text(encoding="utf-8"), field)
    client = client_union(CLIENT.read_text(encoding="utf-8"), field)

    assert len(server) >= 2, (
        f"read {server} from license_status(); the extractor is broken, not the code")
    assert len(client) >= 2, (
        f"read {client} from {CLIENT.name}; the extractor is broken, not the code")
    assert server == client, (
        f"{field}: the server can send {sorted(server - client)} that web/src/api.ts does not "
        f"list, and api.ts lists {sorted(client - server)} that the server cannot send")


def test_the_extractors_come_back_empty_when_there_is_nothing_to_find() -> None:
    """Both halves must be able to return nothing, or an empty result proves nothing."""
    assert server_values("def license_status():\n    return {}\n", "state") == set()
    assert server_values("x = 1\n", "state", function="license_status") == set()
    assert client_union('export type Other = {\n  state: "a";\n};\n', "state") == set()
    assert client_union('export type LicenseStatus = {\n  other: "a";\n};\n', "state") == set()

    # ... and able to find something, on text shaped like the real thing.
    assert server_values('def license_status():\n    state = "valid"\n', "state") == {"valid"}
    assert client_union('export type LicenseStatus = {\n  state: "a" | "b";\n};\n',
                        "state") == {"a", "b"}


def test_a_branch_this_file_cannot_read_is_a_failure_not_a_silence() -> None:
    """The guard that stops the probe returning a plausible nothing."""
    with pytest.raises(Unreadable):
        server_values('def license_status():\n    state = _pick(code)\n', "state")
    # A conditional between two literals is readable, and both arms count.
    assert server_values('def license_status():\n    s = "e" if p else "w"\n', "s") == {"e", "w"}
