"""Review summary PR 13 (web run-config mismatch): 14#3, 14#4, 14#5, 14#10.

Server behaviour (14#5 grid patch, 14#10 SMILES edit) is tested through the
workspace router. The client-side halves are checked in the React source, as
the repo has no browser test runner.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

WEB_SRC = Path(__file__).resolve().parents[1] / "web" / "src"
HEADERS = {"X-API-Key": "test-workspace-key"}
needs_rdkit = pytest.mark.skipif(
    importlib.util.find_spec("rdkit") is None, reason="rdkit required for master config I/O"
)


def _read(rel: str) -> str:
    return (WEB_SRC / rel).read_text(encoding="utf-8")


def _function(src: str, header: str) -> str:
    start = src.index(header)
    return src[start : src.index("\n  }\n", start)]


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    yield TestClient(app)
    clear_paths_cache()


def _station(client, receptors=None, ligands=None) -> str:
    created = client.post("/stations", json={"name": "PR13", "description": "t"}, headers=HEADERS)
    assert created.status_code == 201, created.text
    sid = created.json()["id"]
    body = {}
    if receptors is not None:
        body["receptors"] = receptors
    if ligands is not None:
        body["ligands"] = ligands
    if body:
        put = client.put(f"/stations/{sid}/config", headers=HEADERS, json=body)
        assert put.status_code == 200, put.text
    return sid


POCKETS = [
    {"pocket_id": 1, "score": 0.9, "center": [10.0, 10.0, 10.0], "size": [20.0, 20.0, 20.0], "method": "fpocket"},
    {"pocket_id": 2, "score": 0.5, "center": [-5.0, 0.0, 5.0], "size": [16.0, 16.0, 16.0], "method": "fpocket"},
]


def _grid(client, sid, body):
    res = client.patch(f"/stations/{sid}/receptors/TARGET_A/grid", headers=HEADERS, json=body)
    assert res.status_code == 200, res.text
    return res.json()["receptor"]


# ── 14#5: a selected pocket must not hijack manual grid edits ────────────────


@needs_rdkit
def test_typed_box_wins_over_a_selected_pocket(client) -> None:
    sid = _station(client, receptors={"TARGET_A": {"pdb_id": "1OYT", "active": True}})
    applied = _grid(client, sid, {"selected_pocket": 1, "pocket_method": "fpocket", "detected_pockets": POCKETS})
    assert applied["force_center"] == [10.0, 10.0, 10.0]

    # The old client still sent the pocket along with the typed box.
    edited = _grid(
        client,
        sid,
        {
            "force_center": [1.0, 2.0, 3.0],
            "force_size": [18.0, 18.0, 18.0],
            "use_forced_grid": True,
            "selected_pocket": 1,
            "detected_pockets": POCKETS,
        },
    )
    assert edited["force_center"] == [1.0, 2.0, 3.0]
    assert edited["force_size"] == [18.0, 18.0, 18.0]


@needs_rdkit
def test_typed_box_without_pocket_fields_drops_the_applied_pocket_label(client) -> None:
    sid = _station(client, receptors={"TARGET_A": {"pdb_id": "1OYT", "active": True}})
    _grid(client, sid, {"selected_pocket": 2, "detected_pockets": POCKETS})
    edited = _grid(
        client,
        sid,
        {"force_center": [1.0, 2.0, 3.0], "force_size": [18.0, 18.0, 18.0], "use_forced_grid": True},
    )
    assert edited["force_center"] == [1.0, 2.0, 3.0]
    assert "selected_pocket" not in edited
    assert edited.get("detected_pockets") == POCKETS  # detections stay for the picker


@needs_rdkit
def test_unchecking_forced_grid_clears_it_even_with_a_pocket_selected(client) -> None:
    sid = _station(client, receptors={"TARGET_A": {"pdb_id": "1OYT", "active": True}})
    _grid(client, sid, {"selected_pocket": 1, "detected_pockets": POCKETS})
    off = _grid(client, sid, {"use_forced_grid": False, "selected_pocket": 1, "detected_pockets": POCKETS})
    assert "force_center" not in off and "force_size" not in off
    assert off.get("use_forced_grid") is False


@needs_rdkit
def test_apply_selected_pocket_still_applies_the_pocket(client) -> None:
    sid = _station(client, receptors={"TARGET_A": {"pdb_id": "1OYT", "active": True}})
    applied = _grid(client, sid, {"selected_pocket": 2, "pocket_method": "fpocket", "detected_pockets": POCKETS})
    assert applied["force_center"] == [-5.0, 0.0, 5.0]
    assert applied["selected_pocket"] == 2


def test_setup_manual_apply_does_not_send_the_selected_pocket() -> None:
    src = _read("pages/SetupPage.tsx")
    manual = src[src.index("force_center: [Number(cx)") :]
    manual = manual[: manual.index("});")]
    assert "selected_pocket" not in manual and "detected_pockets" not in manual


# ── 14#10: inline SMILES edits are validated and keep provenance ─────────────


@needs_rdkit
def test_smiles_edit_is_validated_and_canonicalised(client) -> None:
    sid = _station(
        client,
        ligands={
            "aspirin": {"smiles": "CC(=O)Oc1ccccc1C(=O)O", "active": True, "source": "pubchem", "pubchem_cid": 2244, "warhead": ""},
            "ethanol": {"smiles": "CCO", "active": False},
        },
    )
    bad = client.put(f"/stations/{sid}/ligands/aspirin/smiles", headers=HEADERS, json={"smiles": "C1CC(("})
    assert bad.status_code == 400, bad.text
    dup = client.put(f"/stations/{sid}/ligands/aspirin/smiles", headers=HEADERS, json={"smiles": "OCC"})
    assert dup.status_code == 409, dup.text
    cfg = client.get(f"/stations/{sid}/config", headers=HEADERS).json()["master"]["ligands"]
    assert cfg["aspirin"]["smiles"] == "CC(=O)Oc1ccccc1C(=O)O"  # nothing saved on refusal

    same = client.put(
        f"/stations/{sid}/ligands/aspirin/smiles", headers=HEADERS, json={"smiles": "OC(=O)c1ccccc1OC(C)=O"}
    )
    assert same.status_code == 200, same.text
    lig = same.json()["ligand"]
    assert lig["pubchem_cid"] == 2244 and lig["source"] == "pubchem"  # same molecule: provenance kept

    changed = client.put(f"/stations/{sid}/ligands/ethanol/smiles", headers=HEADERS, json={"smiles": "CCCO"})
    assert changed.status_code == 200, changed.text
    assert changed.json()["ligand"]["active"] is False  # other fields kept

    moved = client.put(f"/stations/{sid}/ligands/aspirin/smiles", headers=HEADERS, json={"smiles": "c1ccccc1O"})
    lig = moved.json()["ligand"]
    assert "pubchem_cid" not in lig and lig["source"] == "edited"


@needs_rdkit
def test_smiles_edit_unknown_ligand_is_404(client) -> None:
    sid = _station(client, ligands={"a": {"smiles": "CCO", "active": True}})
    res = client.put(f"/stations/{sid}/ligands/zzz/smiles", headers=HEADERS, json={"smiles": "CCN"})
    assert res.status_code == 404


def test_ligands_page_keeps_raw_entry_and_routes_smiles_edits_through_the_server() -> None:
    src = _read("pages/LigandsPage.tsx")
    set_active = _function(src, "async function setActive(")
    assert "{ ...(raw as Record<string, unknown>) }" in set_active
    edit = _function(src, "async function updateLigandSmiles(")
    assert "api.editLigandSmiles(stationId, id, smiles)" in edit
    assert "putConfig" not in edit


# ── 14#3: batch runs what is on screen ───────────────────────────────────────


def test_batch_start_saves_the_run_settings_first() -> None:
    panel = _read("components/BatchPanel.tsx")
    start = _function(panel, "async function start(")
    assert start.index("await saveRunSettings();") < start.index("api.startBatch(")
    run = _read("pages/RunPage.tsx")
    m = re.search(r"saveRunSettings=\{async \(\) => \{(.*?)\}\}", run, re.S)
    assert m and "await saveSettingsSilent();" in m.group(1)


# ── 14#4: no tier answer, no tier rewrite, no save ───────────────────────────


def test_run_page_does_not_tier_gate_or_save_before_the_tier_is_known() -> None:
    run = _read("pages/RunPage.tsx")
    assert "const runForms = tierKnown ? formsForRun(docking, workflow, isProPlus) : { docking, workflow };" in run
    load = _function(run, "async function load()")
    assert "tierKnown\n        ? formsForRun(" in load
    for fn in ("async function saveSettingsSilent()", "function buildPayload()"):
        body = _function(run, fn)
        assert "if (!tierKnown) throw new Error(TIER_UNKNOWN_MESSAGE);" in body, fn
    assert "if (!tierKnown) throw new Error(TIER_UNKNOWN_MESSAGE);" in _function(run, "async function saveSettings()")
    retry = run[run.index("// 14#4: the app asks for the tier once") :]
    retry = retry[: retry.index("}, [tierKnown, noteServerTier]);")]
    assert "if (tierKnown) return;" in retry and "noteServerTier(cfg.tier" in retry
    assert "{!tierKnown && <span className=\"muted\">{TIER_UNKNOWN_MESSAGE}</span>}" in run
    for label in ("Save run settings", "Dry-run validation", "Start docking"):
        button = run[: run.index(f">\n            {label}\n")]  # the button text, not a comment
        button = button[button.rindex("<button") :]
        assert "!tierKnown" in button, label
