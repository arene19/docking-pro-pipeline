"""start.sh's .env reader must read a line the way `source .env` and compose do.

``read_env_key`` in ``start.sh`` used to keep an inline ``# comment`` in an
unquoted value, so ``DOCKING_PRO_USE_PREBUILT=true   # customer installs`` came
back as ``true   # customer installs`` and was exported to compose as that
string. The lines are copied from the docs (``docs/API_QUICKSTART.md``,
``docs/SCIM_SETUP.md``), so a lab that pastes them gets the garbage.

Each case runs the function body taken out of ``start.sh`` under real bash.
``oracle`` marks the rows where ``source`` is well defined, and those are also
run through ``source`` itself so the expected column cannot drift from the
claim it encodes. A row with ``oracle=False`` says why next to it.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest
from _bash import require_posix_bash

ROOT = Path(__file__).resolve().parents[1]
START_SH = ROOT / "start.sh"
# Doc files whose fenced `.env` lines people paste into their own .env.
DOC_FILES = [*sorted((ROOT / "docs").glob("*.md")), ROOT / "CUSTOMER_INSTALL.md"]


class Row(NamedTuple):
    name: str
    env: str  # exact .env text handed to the reader
    key: str
    want: str | None  # the reader's value; None = key absent
    oracle: bool = True  # `source` gives `want` too (see the row's comment if not)
    oracle_env: str | None = None  # text for `source` when `env` cannot be sourced
    oracle_want: str | None = None


# The three lines the docs tell a lab to put in .env, verbatim.
DOC_TIER = "DOCKING_PRO_TIER=enterprise          # or a valid Enterprise license\n"
DOC_PREBUILT = "DOCKING_PRO_USE_PREBUILT=true   # customer installs\n"
DOC_IMAGE = (
    "DOCKING_PRO_IMAGE=docking-pro:<VERSION>   "
    "# the pack's VERSION file; the launchers set this\n"
)

# Comment forms: the reader must drop the comment and nothing else.
COMMENT_ROWS = [
    Row("doc-tier-line", DOC_TIER, "DOCKING_PRO_TIER", "enterprise"),
    Row("doc-prebuilt-line", DOC_PREBUILT, "DOCKING_PRO_USE_PREBUILT", "true"),
    # `<VERSION>` is a redirect to `source`, so the oracle gets a real version.
    Row(
        "doc-image-line",
        DOC_IMAGE,
        "DOCKING_PRO_IMAGE",
        "docking-pro:<VERSION>",
        oracle_env=DOC_IMAGE.replace("<VERSION>", "1.0.4"),
        oracle_want="docking-pro:1.0.4",
    ),
    Row("tab-before-hash", "DOCKING_PRO_TIER=pro\t# c\n", "DOCKING_PRO_TIER", "pro"),
    Row("export-prefix", "export DOCKING_PRO_TIER=pro   # c\n", "DOCKING_PRO_TIER", "pro"),
    # `source` keeps the CR, which is why the reader strips it: no oracle.
    Row("crlf", "DOCKING_PRO_TIER=pro   # c\r\n", "DOCKING_PRO_TIER", "pro", oracle=False),
    Row("two-hashes", "K=a ## c\n", "K", "a"),
    Row("empty-comment", "K=a #\n", "K", "a"),
    Row("empty-value-then-comment", "DOCKING_PRO_API_KEY=   # set a long random string\n",
        "DOCKING_PRO_API_KEY", ""),
    Row("empty-value-then-bare-hash", "K= #\n", "K", ""),
    # `source` runs `b@y.org` as a command here and leaves the variable empty.
    Row("list-then-comment", "DOCKING_PRO_SSO_BOOTSTRAP_ADMINS=a@x.org b@y.org   # admins\n",
        "DOCKING_PRO_SSO_BOOTSTRAP_ADMINS", "a@x.org b@y.org", oracle=False),
    # `source` runs `K` as a command when there is a space before the `=`.
    Row("space-around-equals", "K = a # c\n", "K", "a", oracle=False),
    Row("last-assignment-wins", "K=a\nK=b # c\n", "K", "b"),
    Row("commented-out-line-then-real-line",
        "# DOCKING_PRO_TIER=pro\nDOCKING_PRO_TIER=academic   # x\n",
        "DOCKING_PRO_TIER", "academic"),
]

# Quotes: a closed quote keeps its contents, a comment after it goes.
QUOTE_ROWS = [
    Row("double-quoted-then-comment",
        'DOCKING_PRO_IMAGE="docking-pro:1.0.3"   # pinned\n',
        "DOCKING_PRO_IMAGE", "docking-pro:1.0.3"),
    Row("single-quoted-then-comment",
        "DOCKING_PRO_IMAGE='docking-pro:1.0.3' # pinned\n",
        "DOCKING_PRO_IMAGE", "docking-pro:1.0.3"),
    Row("quoted-hash-then-comment", 'K="a # b"   # c\n', "K", "a # b"),
    Row("single-quoted-hash-then-comment", "K='a # b' # c\n", "K", "a # b"),
    Row("quoted-then-trailing-spaces", 'K="abc"   \n', "K", "abc"),
    Row("quoted-crlf", 'K="a"\r\n', "K", "a", oracle=False),
    Row("quoted-then-comment-crlf", 'K="a" # c\r\n', "K", "a", oracle=False),
    Row("quoted-no-comment", 'DOCKING_PRO_IMAGE="docking-pro:1.0.3"\n',
        "DOCKING_PRO_IMAGE", "docking-pro:1.0.3"),
    Row("quoted-hash", 'K="a # b"\n', "K", "a # b"),
    Row("single-quoted-hash", "K='a # b'\n", "K", "a # b"),
]

# A `#` with no whitespace before it is part of the value, and a bare value is untouched.
KEEP_ROWS = [
    Row("url-fragment", "K=http://x/y#frag\n", "K", "http://x/y#frag"),
    Row("hash-inside-token", "K=abc#def\n", "K", "abc#def"),
    Row("hash-first", "K=#nospace\n", "K", "#nospace"),
    # `source` runs `c` as a command here and leaves the variable empty.
    Row("hash-then-spaced-word", "K=pro#  c\n", "K", "pro#  c", oracle=False),
    Row("bare-value", "DOCKING_PRO_USE_PREBUILT=true\n", "DOCKING_PRO_USE_PREBUILT", "true"),
    Row("empty-value", "K=\n", "K", ""),
    # What `scripts/update-customer.sh` writes for an Academic pack: nothing to strip.
    Row("academic-pack-env",
        "DOCKING_PRO_USE_PREBUILT=true\nDOCKING_PRO_IMAGE=docking-pro:1.0.4\n"
        "DOCKING_PRO_TIER=academic\n",
        "DOCKING_PRO_IMAGE", "docking-pro:1.0.4"),
    # `source` leaves the variable unset, which is not the reader's ABSENT.
    Row("missing-key", "OTHER=1\n", "DOCKING_PRO_API_KEY", None, oracle=False),
    Row("whole-line-comment", "# DOCKING_PRO_TIER=pro\n", "DOCKING_PRO_TIER", None, oracle=False),
]

ROWS = COMMENT_ROWS + QUOTE_ROWS + KEEP_ROWS
ORACLE_ROWS = [r for r in ROWS if r.oracle]


def _function_source() -> str:
    text = START_SH.read_text(encoding="utf-8")
    match = re.search(r"^read_env_key\(\) \{.*?^\}", text, re.S | re.M)
    if not match:
        pytest.fail("start.sh has no read_env_key()")
    return match.group(0)


def _run(tmp_path: Path, env_text: str, script_body: str) -> str:
    """Write `.env` and a probe script as bytes (no newline translation), run it."""
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    (work / ".env").write_bytes(env_text.encode("utf-8"))
    script = work / "probe.sh"
    script.write_bytes(("set -euo pipefail\n" + script_body).encode("utf-8"))
    proc = subprocess.run(
        [require_posix_bash(), str(script)],
        cwd=work, capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc.stdout


def _value(out: str) -> str | None:
    if out.strip() == "ABSENT":
        return None
    match = re.fullmatch(r"VALUE=\[(.*)\]\n?", out, re.S)
    assert match, out
    return match.group(1)


def _read(tmp_path: Path, env_text: str, key: str) -> str | None:
    """What start.sh's reader returns for `key`; None when it reports the key absent."""
    body = (
        _function_source()
        + f'\nif v="$(read_env_key "{key}")"; then printf "VALUE=[%s]\\n" "$v";'
        ' else printf "ABSENT\\n"; fi\n'
    )
    return _value(_run(tmp_path, env_text, body))


def _source(tmp_path: Path, env_text: str, key: str) -> str | None:
    """What `source .env` leaves in `key`."""
    body = f'unset {key}\nset +u\n. ./.env\nprintf "VALUE=[%s]\\n" "${{{key}-}}"\n'
    return _value(_run(tmp_path, env_text, body))


def _ids(rows: list[Row]) -> list[str]:
    return [r.name for r in rows]


@pytest.mark.parametrize("row", ROWS, ids=_ids(ROWS))
def test_reader_returns_the_value_without_the_comment(tmp_path: Path, row: Row) -> None:
    got = _read(tmp_path, row.env, row.key)
    assert got == row.want, f"{row.env!r}: reader gave {got!r}, wanted {row.want!r}"


@pytest.mark.parametrize("row", ORACLE_ROWS, ids=_ids(ORACLE_ROWS))
def test_expected_value_is_what_source_gives(tmp_path: Path, row: Row) -> None:
    """The table's expected column is true: `source .env` agrees on every well-defined row."""
    env = row.oracle_env if row.oracle_env is not None else row.env
    want = row.oracle_want if row.oracle_want is not None else row.want
    got = _source(tmp_path, env, row.key)
    assert got == want, f"{env!r}: source gave {got!r}, the table says {want!r}"


def _doc_env_lines() -> list[tuple[str, str, str, str]]:
    """(file, line, key, value token) for .env-shaped doc lines carrying a comment."""
    shape = re.compile(
        r"^[ \t]*(?:export[ \t]+)?(DOCKING_PRO_[A-Z0-9_]+)=([^ \t#]+)[ \t]+#"
    )
    found = []
    for path in DOC_FILES:
        for line in path.read_text(encoding="utf-8").splitlines():
            match = shape.match(line)
            if match:
                found.append((path.name, line, match.group(1), match.group(2)))
    return found


def test_every_env_line_the_docs_show_reads_back_without_its_comment(tmp_path: Path) -> None:
    """Tie the guard to the harm: lines pasted from docs/*.md and CUSTOMER_INSTALL.md."""
    lines = _doc_env_lines()
    if not lines:
        pytest.skip("no .env line with an inline comment is left in the docs")
    bad = []
    for name, line, key, token in lines:
        got = _read(tmp_path, line + "\n", key)
        if got != token:
            bad.append(f"{name}: {line.strip()!r} -> {got!r}, wanted {token!r}")
    assert not bad, "\n".join(bad)
