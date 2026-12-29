"""Review summary PR 12 (web station-switch staleness): 13#1, 13#3, 13#4, 13#8,
14#1, 14#2, 14#9.

The repo has no browser or JS test runner, so these check the React source for
the guards that keep one station's data from showing, or being submitted,
under another station (the same approach as ``test_arene_audit_fixes.py``).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WEB_SRC = Path(__file__).resolve().parents[1] / "web" / "src"


def _read(rel: str) -> str:
    return (WEB_SRC / rel).read_text(encoding="utf-8")


def _route_element(main: str, path: str | None) -> str:
    if path is None:
        m = re.search(r"<Route index element=\{(.+?)\} />", main)
    else:
        m = re.search(rf'<Route path="{re.escape(path)}" element=\{{(.+?)\}} />', main)
    assert m, f"route {path!r} not found in main.tsx"
    return m.group(1)


# ── 14#1, 14#2, 14#9, 13#8: station-scoped pages remount on a station switch ──


@pytest.mark.parametrize(
    ("path", "page"),
    [
        ("setup", "SetupPage"),
        ("ligands", "LigandsPage"),
        ("run", "RunPage"),
        ("results", "ResultsPage"),
        ("admin", "AdminPage"),
    ],
)
def test_station_scoped_pages_are_keyed_on_the_station(path: str, page: str) -> None:
    main = _read("main.tsx")
    assert _route_element(main, path) == f"<StationScoped><{page} /></StationScoped>"


def test_station_scoped_wrapper_keys_its_subtree_on_station_id() -> None:
    main = _read("main.tsx")
    body = main[main.index("function StationScoped(") :]
    body = body[: body.index("\n}\n")]
    assert "useAppState()" in body
    assert re.search(r"key=\{stationId \?\? ", body), body


@pytest.mark.parametrize(("path", "page"), [(None, "FirstRunPage"), ("first-run", "FirstRunPage"), ("stations", "StationsPage"), ("export", "ExportPage")])
def test_pages_that_switch_station_themselves_are_not_remounted(path, page) -> None:
    """These call setStationId mid-flow (create, select, import); remounting
    them would throw away the wizard step or the success message."""
    main = _read("main.tsx")
    assert _route_element(main, path) == f"<{page} />"
    assert "setStationId(" in _read(f"pages/{page}.tsx")


# ── 13#1, 13#3, 13#8: first-run wizard ──────────────────────────────────────


def test_wizard_pockets_are_owned_by_station_and_target() -> None:
    src = _read("pages/FirstRunPage.tsx")
    assert "useState<DetectedPocket[]>" not in src, "a bare pockets list outlives the target"
    assert "const pocketsKey = pocketOwnerKey(stationId, primaryTarget);" in src
    assert "const pockets = detected.key === pocketsKey ? detected.pockets : [];" in src
    # Detection records the key it was started for, not the one current at reply time.
    find = src[src.index("async function findBindingSite") :]
    find = find[: find.index("\n  }\n")]
    assert "const key = pocketsKey;" in find
    assert "setDetected({ key, pockets: list });" in find


def test_wizard_config_and_status_are_owned_by_a_station() -> None:
    src = _read("pages/FirstRunPage.tsx")
    assert "const master = masterState.sid === stationId ? masterState.value : null;" in src
    assert "const status = statusState.sid === stationId ? statusState.value : null;" in src
    assert "useState<MasterConfig | null>" not in src
    refresh = src[src.index("async function refresh()") :]
    refresh = refresh[: refresh.index("\n  }\n")]
    # #277 gave refresh() a return type (Promise<FirstRunStatus | null>), so its bare
    # `return;` statements became `return null;` and #280 chased the literal. Match
    # the guard's own CONDITION and loosen only its return, so a future refactor of
    # the return does not read here as a missing guard while a deleted guard still
    # does. Survives `return;`, `return null;`, `return undefined;` and a braced body.
    #
    # DO NOT loosen this to a bare `return(\s+null)?;` -- that regex CANNOT FAIL.
    # Derived by local_75a2d1cc and reproduced here independently, by deleting the
    # real guard line from FirstRunPage.tsx and running three forms over the mutant:
    #
    #   form             real main   guard deleted
    #   bare literal     PASS        ERROR (substring not found)
    #   `return(\s+null)?;`  PASS    PASS        <- false green
    #   the regex below  PASS        FAIL
    #
    # The bare return pattern matches the function's OWN first line,
    # `if (!stationId) return null;`, which also precedes setStatus, so the ordering
    # assertion below is satisfied by a line that has nothing to do with staleness
    # and the real guard can be deleted with the test still green.
    m = re.search(r"if \(stationRef\.current !== sid\)\s*\{?\s*return[^;]*;", refresh)
    assert m, "the station-changed guard is gone from refresh()"
    guard = m.start()
    assert guard < refresh.index("setStatus(st)") and guard < refresh.index("setMaster(cfg.master)")


def test_wizard_clears_previous_station_results_on_switch() -> None:
    src = _read("pages/FirstRunPage.tsx")
    m = re.search(r"useEffect\(\(\) => \{\n(.*?)\n  \}, \[stationId\]\);", src, re.S)
    assert m, "no reset effect on stationId"
    body = m.group(1)
    for setter in (
        'setDetected({ key: "", pockets: [] })',
        "setHitRows([])",
        "setPubFiles([])",
        "setFigurePlan([])",
        "setSavedRuns([])",
    ):
        assert setter in body, setter


def test_wizard_finished_job_effect_drops_late_results() -> None:
    src = _read("pages/FirstRunPage.tsx")
    effect = src[src.index("SUCCESS_STATUSES.has(jobRun.status)") :]
    effect = effect[: effect.index("}, [jobRun?.status")]
    assert "const stillHere = () => stationRef.current === sid;" in effect
    assert effect.index("if (!stillHere()) return;") < effect.index("setHitRows(")
    assert effect.count("if (!stillHere()) return;") >= 3


# ── 13#4: Stations page active-station card ────────────────────────────────


def test_stations_page_active_meta_ignores_superseded_loads() -> None:
    src = _read("pages/StationsPage.tsx")
    fn = src[src.index("async function loadActiveMeta") :]
    fn = fn[: fn.index("\n  }\n")]
    assert "const seq = ++metaSeq.current;" in fn
    for setter in ("setActiveMeta(detail.meta", "setFirstRun(fr)"):
        before = fn[: fn.index(setter)]
        assert before.rstrip().endswith("if (!latest()) return;"), setter
