"""Customer docs must not pin the image tag: the launchers set it from VERSION.

docs/API_QUICKSTART.md told installs to put DOCKING_PRO_IMAGE=docking-pro:1.0.0
in .env for four releases after 1.0.0. A literal tag in a how-to goes stale at
every release, while scripts/set-env-image.sh already keeps the line in step
with the install's VERSION file. These pages say <VERSION> instead.

Release history (docs/UPDATES.md) and pages that are explicitly about one
version (docs/BETA_PRO_SMOKE.md is the v1.0.2 checklist) are not listed
here: a past tag there is true, not stale.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOW_TO_PAGES = ["docs/API_QUICKSTART.md", "docs/TIER_COMPARISON.md"]
PINNED = re.compile(r"docking-pro(?:-gpu)?:\d+\.\d+\.\d+")


@pytest.mark.parametrize("page", HOW_TO_PAGES)
def test_a_how_to_page_names_no_fixed_image_tag(page: str) -> None:
    text = (ROOT / page).read_text(encoding="utf-8")
    assert not PINNED.findall(text), f"{page} pins {PINNED.findall(text)}; write docking-pro:<VERSION>"


def test_the_quickstart_says_who_sets_the_tag() -> None:
    text = (ROOT / "docs/API_QUICKSTART.md").read_text(encoding="utf-8")
    assert "DOCKING_PRO_IMAGE=docking-pro:<VERSION>" in text
    assert "set-env-image" in text
