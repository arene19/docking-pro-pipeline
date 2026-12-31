"""The medchem pack's cover must name the engine its own methods page names.

The cover's ``Engine:`` line read the *request* (``docking_params.scoring_engine``)
while the methods page, in the same PDF, words the engine from what the run
*recorded* (``_engine_clause`` over ``scoring_engines_used``, the engine(s) the
result rows say produced them). So the two pages of one deck could name different
engines: a run that asked for GNINA and recorded Vina read "GNINA" on the cover
and "AutoDock Vina" on the methods page.

Reachable divergences: a GNINA request that ran as Vina (an Academic run is
downgraded, and the pack is then built after an upgrade), and a covalent run,
whose request is ``vina`` but whose rows are ``vina_covalent``.

Expected values below are literals, not derived from the production helpers, and
the cover is read from page 1 only (the methods page, page 2, says "GNINA" and
"AutoDock Vina" itself, so a substring search over the whole PDF could pass for
the wrong reason).
"""

from __future__ import annotations

import base64
import io
import re
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
from pypdf import PdfReader

from docking_pro.export.medchem_pack import build_medchem_pack_pdf

_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)

#: Distinguishes "the context has no scoring_engines_used key at all" (what the
#: older mocked contexts look like) from a key that is present and None.
_ABSENT = object()


def _build_pages(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    request: str | None,
    recorded: object,
    mode: str | None = None,
    has_run: bool = True,
) -> list[str]:
    """Build the real PDF around a patched run context; return its page texts."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "MedchemCoverEngine")
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    root = tmp_path / "workspaces" / "MedchemCoverEngine"
    (root / "results" / "plots").mkdir(parents=True, exist_ok=True)
    (root / "figures").mkdir(parents=True, exist_ok=True)
    (root / "figures" / "VKORC1_affinities.png").write_bytes(_TINY_PNG)

    docking_params: dict[str, object] = {"exhaustiveness": 8}
    if request is not None:
        docking_params["scoring_engine"] = request
    if mode:
        docking_params["docking_mode"] = mode
    context: dict[str, object] = {
        "has_run": has_run,
        "docking_params": docking_params,
        "receptors": {"VKORC1": {"active": True}},
        "receptor_names": ["VKORC1"],
        "ligand_count": 2,
        "workflow": {},
        "environment": {},
        "run_id": "run_test",
        "warning_count": 0,
    }
    if recorded is not _ABSENT:
        context["scoring_engines_used"] = recorded
    frame = pd.DataFrame(
        [
            {
                "Ligand_ID": "lig_1",
                "Target": "VKORC1",
                "Docking_Score_kcal_mol": -9.0,
                "SMILES": "CC(=O)Oc1ccccc1C(=O)O",
                "Scoring_Engine": "vina",
            }
        ]
    )
    metadata = {
        "app_version": "1.0.1",
        "tier": "pro",
        "run_id": "run_test",
        "generated_at": "2026-12-31 12:00:00 UTC",
    }
    with patch("docking_pro.export.medchem_pack.rel") as mock_rel, patch(
        "docking_pro.export.medchem_pack.build_export_dataframe"
    ) as mock_df, patch(
        "docking_pro.export.medchem_pack._resolve_context"
    ) as mock_ctx, patch(
        "docking_pro.export.medchem_pack.build_export_metadata"
    ) as mock_meta:
        mock_rel.side_effect = lambda *parts: root / Path(*parts)
        mock_df.return_value = frame
        mock_ctx.return_value = context
        mock_meta.return_value = metadata
        pdf = build_medchem_pack_pdf("MedchemCoverEngine", view_scope="all", top_n=5)
    return [page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf)).pages]


def _cover_engine(pages: list[str]) -> str:
    match = re.search(r"^Engine: (.*)$", pages[0], re.MULTILINE)
    assert match, f"no 'Engine:' line on the cover page: {pages[0]!r}"
    return match.group(1).strip()


def _methods_text(pages: list[str]) -> str:
    """Everything after the cover, whitespace-flattened so a wrapped sentence matches."""
    return " ".join(" ".join(pages[1:]).split())


# (request, docking_mode, recorded) -> (expected cover engine, expected methods fragment)
_RECORDED_ENGINE_ROWS = [
    # --- the cover used to print the request, so these fail on main ---
    pytest.param(
        "gnina", None, ["vina"], "AutoDock Vina", "performed with AutoDock Vina",
        id="asked_gnina_ran_vina",
    ),
    pytest.param(
        "vina", None, ["gnina"], "GNINA", "Molecular docking used GNINA",
        id="asked_vina_ran_gnina_mirror",
    ),
    pytest.param(
        "vina", "covalent", ["vina_covalent"], "AutoDock Vina (covalent)",
        "performed with scoring engine 'vina_covalent'",
        id="covalent_run",
    ),
    # --- the request and the record already agree: unchanged before and after ---
    pytest.param(
        "vina", None, ["vina"], "AutoDock Vina", "performed with AutoDock Vina",
        id="vina_vina",
    ),
    pytest.param(
        "gnina", None, ["gnina"], "GNINA", "Molecular docking used GNINA",
        id="gnina_gnina",
    ),
    pytest.param(
        "vinardo", None, ["vinardo"], "VINARDO",
        "performed with scoring engine 'vinardo'",
        id="vinardo_vinardo",
    ),
]


@pytest.mark.parametrize(
    ("request_engine", "mode", "recorded", "cover", "methods_fragment"),
    _RECORDED_ENGINE_ROWS,
)
def test_cover_names_the_engine_the_run_recorded(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request_engine: str,
    mode: str | None,
    recorded: list[str],
    cover: str,
    methods_fragment: str,
) -> None:
    pages = _build_pages(
        tmp_path, monkeypatch, request=request_engine, recorded=recorded, mode=mode
    )
    assert _cover_engine(pages) == cover, pages[0]
    # The same PDF's methods page says the same thing, in its own words.
    assert methods_fragment in _methods_text(pages), pages[1:]


@pytest.mark.parametrize(
    ("request_engine", "recorded", "cover", "methods_fragment"),
    [
        pytest.param(
            "gnina", ["gnina", "vina"],
            "Multiple scoring functions (gnina, vina)",
            "more than one scoring function (gnina, vina)",
            id="gnina_and_vina",
        ),
        pytest.param(
            "vina", ["vina", "vinardo"],
            "Multiple scoring functions (vina, vinardo)",
            "more than one scoring function (vina, vinardo)",
            id="vina_and_vinardo",
        ),
    ],
)
def test_cover_does_not_pick_one_engine_of_several(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request_engine: str,
    recorded: list[str],
    cover: str,
    methods_fragment: str,
) -> None:
    """SYNTHETIC: two recorded engines mirror ``_engine_clause``'s multi-engine branch.

    Not shown reachable from the orchestrator today (it stores the primary
    engine's frame only); guards the cover from silently picking one engine of
    several, which would be a worse lie than the request it replaced.
    """
    pages = _build_pages(tmp_path, monkeypatch, request=request_engine, recorded=recorded)
    assert _cover_engine(pages) == cover, pages[0]
    assert methods_fragment in _methods_text(pages), pages[1:]


@pytest.mark.parametrize("has_run", [True, False], ids=["run", "no_run"])
@pytest.mark.parametrize("recorded", [_ABSENT, None, []], ids=["absent", "none", "empty"])
@pytest.mark.parametrize(
    ("request_engine", "cover"),
    [("gnina", "GNINA"), ("vina", "AutoDock Vina"), (None, "AutoDock Vina")],
    ids=["gnina", "vina", "no_request"],
)
def test_cover_engine_when_the_run_recorded_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request_engine: str | None,
    cover: str,
    recorded: object,
    has_run: bool,
) -> None:
    """No manifest, or one older than ``scoring_engines_used``: the configured engine, as before.

    Unchanged by the fix; the methods page hedges these ("configured ... did not
    record"), the cover names the same engine unhedged.
    """
    pages = _build_pages(
        tmp_path, monkeypatch, request=request_engine, recorded=recorded, has_run=has_run
    )
    assert _cover_engine(pages) == cover, pages[0]
