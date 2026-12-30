"""``start.sh`` may only reclaim containers this install owns.

A5-2026-12-29 F12: ``reclaim_arene_ports`` removed *every* container publishing
8000 or 8501 and then force-removed five fixed container names unconditionally,
so running ``./start.sh`` in one install deleted another install's containers --
including a ``docking-pro-api`` the launcher had never created.

The function is extracted from ``start.sh`` and run against a stub ``docker`` on
PATH, so this is the shipped text of the function and not a copy of it. The
stub records every ``docker rm`` it is asked to perform.

Shown able to fail: run the same driver against the function as it stood at
``origin/main`` 2a01b2f and ``test_foreign_container_is_left_alone`` fails with
the foreign id in the removal log, while
``test_own_container_is_still_reclaimed`` passes -- the point being that a test
of only the second kind is green on the defect.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

from tests._bash import require_posix_bash

REPO_ROOT = Path(__file__).resolve().parents[1]
START_SH = REPO_ROOT / "start.sh"

OWN_FULL_ID = "a1b2c3d4e5f6" + "0" * 52
OWN_SHORT_ID = OWN_FULL_ID[:12]
FOREIGN_SHORT_ID = "ffeeddccbbaa"

DOCKER_STUB = """#!/usr/bin/env bash
# Stub docker. Writes what it was asked to do to $STUB_LOG.
echo "$*" >> "$STUB_LOG"
case "$1 $2" in
  "compose -f")
    # compose ps -aq: the ids of THIS install's project, full length.
    printf '%s\\n' "$OWN_FULL_ID"
    ;;
esac
case "$1" in
  ps)
    # Every container publishing the filtered port, short ids, as docker prints
    # them. Only :8000 is held here, so a second port does not double the log.
    case "$*" in
      *publish=8000*) printf '%s\\n%s\\n' "$OWN_SHORT_ID" "$FOREIGN_SHORT_ID" ;;
    esac
    ;;
  inspect)
    printf '/%s\\n' "someone-elses-docking-pro-api"
    ;;
  rm)
    shift 2
    for id in "$@"; do echo "REMOVED $id" >> "$STUB_LOG"; done
    ;;
esac
exit 0
"""

DRIVER = """#!/usr/bin/env bash
set -uo pipefail
info() {{ echo "[info] $*"; }}
warn() {{ echo "[warn] $*"; }}
COMPOSE_FILE="docker-compose.customer.yml"
{function_text}
reclaim_arene_ports
"""


def _function_text() -> str:
    """The shipped reclaim_arene_ports, lifted out of start.sh."""
    text = START_SH.read_text(encoding="utf-8")
    match = re.search(
        r"^reclaim_arene_ports\(\) \{$.*?^\}$", text, re.MULTILINE | re.DOTALL
    )
    assert match is not None, "reclaim_arene_ports() not found in start.sh"
    return match.group(0)


@pytest.fixture()
def reclaim_run(tmp_path: Path):
    """Run the extracted function with a stub docker; return (stdout, removals)."""
    bash = require_posix_bash()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "docker"
    stub.write_text(DOCKER_STUB, encoding="utf-8", newline="\n")
    stub.chmod(0o755)

    driver = tmp_path / "driver.sh"
    driver.write_text(
        DRIVER.format(function_text=_function_text()), encoding="utf-8", newline="\n"
    )

    log = tmp_path / "stub.log"
    env = dict(os.environ)
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    env["STUB_LOG"] = str(log)
    env["OWN_FULL_ID"] = OWN_FULL_ID
    env["OWN_SHORT_ID"] = OWN_SHORT_ID
    env["FOREIGN_SHORT_ID"] = FOREIGN_SHORT_ID

    proc = subprocess.run(
        [bash, str(driver)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    removals = [ln.split(" ", 1)[1] for ln in lines if ln.startswith("REMOVED ")]
    return proc.stdout, removals


def test_own_container_is_still_reclaimed(reclaim_run) -> None:
    """The point of the function survives: a crashed own container is removed."""
    stdout, removals = reclaim_run
    assert OWN_SHORT_ID in removals, stdout


def test_foreign_container_is_left_alone(reclaim_run) -> None:
    """F12: a container this install does not own must not be removed."""
    stdout, removals = reclaim_run
    assert FOREIGN_SHORT_ID not in removals, stdout
    assert "someone-elses-docking-pro-api" in stdout


def test_no_container_is_removed_by_name(reclaim_run) -> None:
    """The unconditional five-name force-remove is gone.

    Ids only, and only the owned one: a name in the removal list means the
    blanket ``docker rm -f docking-pro-api docking-pro ...`` is back.
    """
    _stdout, removals = reclaim_run
    assert removals == [OWN_SHORT_ID], removals
