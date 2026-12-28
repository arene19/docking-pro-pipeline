"""A pack the gate cannot place by name must not pass.

``scripts/assert-customer-pack.sh`` derives the tier from the pack DIRECTORY
NAME, and every tier-specific check is guarded by it:

* Academic -- must ship no ``docking-pro-gpu-image.tar``, no
  ``docker-compose.customer.gpu.yml`` and no GPU rootfs;
* Enterprise -- ``.env`` must carry ``DOCKING_PRO_AUDIT_HMAC_KEY``,
  ``DOCKING_PRO_AUDIT_STRICT=1`` and ``DOCKING_PRO_API_REDACT_JOBS=1``;
* Pro and Enterprise -- ``.env`` must carry ``DOCKING_PRO_LICENSE_KEY``.

``tier="unknown"`` was the default for "the name matched nothing" and also the
value for which none of those apply, so a renamed or copied pack skipped all of
them and the gate printed ``PASS``. Measured on ``origin/main`` ``e9d7dbe``,
one fixture Enterprise pack with no ``DOCKING_PRO_AUDIT_STRICT=1``:

    named 'docking-pro-enterprise-v9.9.9'  -> exit 1, "must include DOCKING_PRO_AUDIT_STRICT=1"
    SAME BYTES as 'arene-docking-v9.9.9'   -> PASS, 0 tier checks run

``release.sh`` assembles packs through ``update-customer.sh``, which always
names them ``release/docking-pro-<tier>-v<version>``, so the automated path was
never affected. Neither are the documented commands: ``docs/BETA_PRO_SMOKE.md:6``
and ``docs/BETA_PRO_INVITE.md:97`` both name ``release/docking-pro-pro-v1.0.2``,
which MATCHES ``docking-pro-pro-*``, so the command as printed places the pack and
runs every Pro check. What is exposed is the hand-run at the step after that, on a
directory that is not the one the docs name -- copied, unzipped or renamed for a
customer. And ``release.sh:200`` globs ``docking-pro-*-v${VERSION}``, wider than
the three names the ``case`` places, so a fourth pack kind would have skipped the
tier half silently too; that half is automated, which makes it the more serious
one.

The script's own rule, from its no-arguments branch: *"a gate that checks
nothing must not pass."*
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
GATE = REPO_ROOT / "scripts" / "assert-customer-pack.sh"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_customer_pack_asserts import _make_pack  # the project's own fixture

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None, reason="needs a POSIX bash to run the gate"
)


def _run(pack: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [shutil.which("bash"), str(GATE), str(pack), *extra],
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )


@pytest.fixture()
def enterprise_pack_missing_audit_strict(tmp_path: Path) -> Path:
    """A pack that is wrong in exactly one tier-specific way, and nothing else."""
    return _make_pack(
        tmp_path,
        tier="enterprise",
        env_extra="DOCKING_PRO_LICENSE_KEY=testkey\nDOCKING_PRO_AUDIT_HMAC_KEY=deadbeef\n",
    )


def test_the_tier_check_fires_when_the_name_places_the_pack(
    enterprise_pack_missing_audit_strict: Path,
) -> None:
    """The positive control. Without this, the test below proves nothing."""
    result = _run(enterprise_pack_missing_audit_strict)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "DOCKING_PRO_AUDIT_STRICT=1" in result.stderr


def test_renaming_the_pack_does_not_turn_the_gate_off(
    enterprise_pack_missing_audit_strict: Path,
) -> None:
    """The defect: same bytes, different verdict, because of a directory name."""
    renamed = enterprise_pack_missing_audit_strict.parent / "arene-docking-v9.9.9"
    enterprise_pack_missing_audit_strict.rename(renamed)

    result = _run(renamed)

    assert result.returncode != 0, (
        "a pack the gate cannot place by name passed every tier-specific check "
        "by skipping all of them:\n" + result.stdout + result.stderr
    )
    assert "cannot tell which tier" in result.stderr, result.stderr


def test_the_refusal_names_what_would_have_been_skipped(
    enterprise_pack_missing_audit_strict: Path,
) -> None:
    """A refusal a release engineer cannot act on gets worked around."""
    renamed = enterprise_pack_missing_audit_strict.parent / "pack"
    enterprise_pack_missing_audit_strict.rename(renamed)

    stderr = _run(renamed).stderr

    assert "AUDIT_HMAC_KEY" in stderr
    assert "LICENSE_KEY" in stderr
    assert "--tier" in stderr, "the refusal must say how to check it deliberately"
    assert "docking-pro-" in stderr, "and how to name it properly"


def test_tier_override_checks_a_deliberately_renamed_pack(
    enterprise_pack_missing_audit_strict: Path,
) -> None:
    """--tier is the escape hatch, and it must run the real checks, not skip them."""
    renamed = enterprise_pack_missing_audit_strict.parent / "smith-lab-pack"
    enterprise_pack_missing_audit_strict.rename(renamed)

    result = _run(renamed, "--tier", "enterprise")

    assert result.returncode == 1, result.stdout + result.stderr
    assert "DOCKING_PRO_AUDIT_STRICT=1" in result.stderr


def test_tier_override_rejects_a_tier_it_does_not_know(
    enterprise_pack_missing_audit_strict: Path,
) -> None:
    """Otherwise --tier typo would be the same silent skip wearing a flag."""
    result = _run(enterprise_pack_missing_audit_strict, "--tier", "enterprize")
    assert result.returncode == 2
    assert "academic, pro or enterprise" in result.stderr


@pytest.mark.parametrize(
    "name",
    ["docking-pro-academic-v9.9.9", "docking-pro-pro-v9.9.9", "docking-pro-enterprise-v9.9.9"],
)
def test_every_shipped_pack_name_is_still_placed(tmp_path: Path, name: str) -> None:
    """The names update-customer.sh produces must keep working untouched.

    This is the test that would catch a refusal so strict it refuses the real
    release flow -- the failure mode that, per CLAUDE.md, already cost this
    project a release gate refusing every honest Windows pack.
    """
    tier = name.split("-")[2]
    pack = _make_pack(tmp_path, tier=tier)
    pack = pack.rename(pack.parent / name)

    stderr = _run(pack).stderr

    assert "cannot tell which tier" not in stderr, stderr
