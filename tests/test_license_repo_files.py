"""Licence tests that read files only a checkout has.

Split out of ``test_license_manager.py`` because ``scripts/smoke-test-image.sh``
runs that module inside the shipped image, which has no launchers, no
``.env.example`` and no Dockerfiles. While these three sat there, the release
gate refused every image and no customer pack could be built.
"""

from __future__ import annotations

import re
from pathlib import Path


def test_dev_launcher_lives_outside_the_shipped_tree() -> None:
    """The interactive dev path is reachable only from tests/, which no image copies."""
    root = Path(__file__).resolve().parents[1]
    assert (root / "tests" / "dev_licensed_run.py").is_file()
    dockerfiles = [p for p in root.glob("Dockerfile*") if p.is_file()]
    assert dockerfiles
    for dockerfile in dockerfiles:
        text = dockerfile.read_text(encoding="utf-8")
        assert "COPY tests" not in text and "COPY . " not in text, dockerfile.name
    ignored = (root / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert "tests/" in [line.strip() for line in ignored]


def test_switch_tier_dev_mode_no_longer_copies_the_hmac_secret_and_warns_without_a_key() -> None:
    script = (Path(__file__).resolve().parents[1] / "scripts" / "switch-tier.sh").read_text(encoding="utf-8")
    assert "LICENSE_SECRET" not in script
    assert "grants nothing on its own" in script
    assert "Enterprise features unlocked" not in script


def test_env_example_does_not_offer_the_deleted_hmac_secret() -> None:
    """``.env.example`` ships inside every customer pack, so a line it offers is a
    line a customer may paste into a live ``.env``.

    ``DOCKING_PRO_LICENSE_SECRET`` no longer selects a key format — the HMAC path
    is gone — and setting it in a customer deploy raises ``ProductionDeployError``
    from :func:`docking_pro.licensing.license_manager.enforce_production_deploy`.
    As #172 merged it, the file still offered a commented
    ``DOCKING_PRO_LICENSE_SECRET=change-me-to-a-long-random-string`` under a
    "Legacy HMAC (tests / older installs only)" heading, three lines after telling
    the reader not to set it in a customer ``.env``. Following the file's own
    suggestion stopped the install from booting.
    """
    root = Path(__file__).resolve().parents[1]
    text = (root / ".env.example").read_text(encoding="utf-8")
    # Control: this is the real file and the pattern can match an assignment in it.
    assert re.search(r"^#?\s*DOCKING_PRO_LICENSE_KEY\s*=", text, re.M), (
        ".env.example does not look like the shipped example file"
    )
    offered = [
        line
        for line in text.splitlines()
        if re.match(r"^#?\s*DOCKING_PRO_LICENSE_SECRET\s*=", line)
    ]
    assert not offered, f".env.example offers a variable that breaks boot: {offered}"
