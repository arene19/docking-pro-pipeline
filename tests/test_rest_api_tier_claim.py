"""What the tier table promises about the REST API against what the gate does.

Tier test 6.03: ``docs/TIER_COMPARISON.md`` and the in-app table said the REST
API is Pro+, with ``—`` for Academic, while an Academic install answered every
job route — a docking job was submitted and completed through ``POST /jobs`` on
the shipped pack. The reason is deliberate: the React UI at ``/app`` is itself a
REST client, so ``_require_jobs_api()`` lets any tier through in React UI mode,
which is the default and what the customer pack ships. The copy now says so.

Both halves are needed. The behaviour test alone would stay green while the
table went back to claiming Pro-only; the claim test alone would stay green if
the gate started refusing Academic. Neither has a tier-level assertion about
``Feature.REST_API`` itself: a Streamlit-only install still gates on it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from docking_pro.licensing.tier_manager import Feature, ProductTier, get_tier_manager
from docking_pro.shared.upgrade import TIER_COMPARISON_ROWS
from docking_pro.ui_mode import resolve_ui_mode

ROOT = Path(__file__).resolve().parents[1]


def _rest_row() -> tuple[str, str, str, str, Feature | None]:
    return next(r for r in TIER_COMPARISON_ROWS if r[4] is Feature.REST_API)


def test_the_shipped_default_ui_mode_is_react(monkeypatch) -> None:
    """The claim below rests on this: unset means React, so it is what a lab gets."""
    monkeypatch.delenv("DOCKING_PRO_UI", raising=False)
    assert resolve_ui_mode() == "react"
    monkeypatch.setenv("DOCKING_PRO_UI", "streamlit")
    assert resolve_ui_mode() == "streamlit"


def test_the_table_does_not_tell_academic_the_rest_api_is_closed() -> None:
    """A ``—`` here is the 6.03 defect: it promises a refusal that never comes."""
    label, academic, pro, enterprise, _feature = _rest_row()
    assert academic.startswith("\u2713"), (
        f"the in-app table's Academic cell for {label!r} is {academic!r}; the shipped "
        "React install answers the job routes on every tier (tier test 6.03)"
    )
    assert (pro, enterprise) == ("\u2713", "\u2713")

    doc = (ROOT / "docs" / "TIER_COMPARISON.md").read_text(encoding="utf-8")
    row = next(
        line for line in doc.splitlines() if line.startswith("| REST API (port 8000)")
    )
    cells = [cell.strip() for cell in row.strip("|").split("|")]
    assert cells[1].startswith("\u2713"), f"docs/TIER_COMPARISON.md says {cells[1]!r}"
    # And the doc says why, so a reader is not left to guess from a bare tick.
    assert "DOCKING_PRO_UI=streamlit" in doc and "the app's own screens are REST clients" in doc


def test_the_quickstart_does_not_call_the_api_pro_tier() -> None:
    quickstart = (ROOT / "docs" / "API_QUICKSTART.md").read_text(encoding="utf-8")
    assert not re.search(r"Pro[- ]tier REST API", quickstart), (
        "docs/API_QUICKSTART.md calls the REST API Pro-tier again"
    )


def test_the_gate_lets_academic_through_in_react_mode_and_refuses_streamlit(monkeypatch) -> None:
    """The behaviour the copy now describes, exercised rather than read.

    Needs ``fcntl`` because it imports the API server, so it runs on Linux: in
    the container leg of ``scripts/merge-check.sh``, not on a Windows host.
    """
    pytest.importorskip("fcntl", reason="the API server imports fcntl (Linux/macOS)")
    from docking_pro.api import server
    from docking_pro.errors import AreneError

    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    assert get_tier_manager().tier == ProductTier.ACADEMIC
    assert not get_tier_manager().is_feature_enabled(Feature.REST_API)

    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    server._require_jobs_api()  # the app's own screens: no refusal on any tier

    monkeypatch.setenv("DOCKING_PRO_UI", "streamlit")
    with pytest.raises(AreneError) as refused:
        server._require_jobs_api()
    assert "Pro tier" in str(refused.value.detail)
