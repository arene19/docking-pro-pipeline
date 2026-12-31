"""The poses.sdf cap note must appear when the export was held to the pose cap.

``GET /stations/<id>/exports/poses.sdf?top_n=0`` ("All (SDF only)" in the Export page)
limits the number of LIGANDS to ``max(1, cap // poses_per_ligand)`` so that the file stays
under ``DOCKING_PRO_SDF_MAX_POSES`` poses, and says so in ``X-Arene-Export-Note``.  The
condition that set the note compared the ligand count with the pose cap, which is only
the same number at one pose per ligand: from two poses per ligand up it could never be
true, and a cut export came back with no note at all.

Only the header is under test.  The results table, ``load_pose`` and ``pose_sdf_block``
are stubbed (so rdkit and meeko are not needed); ``_select_export_poses``, the pose-file
lookup on disk, ``_pose_records``, the cap arithmetic and the header writer are the real
route.  ``X-Arene-Export-Count`` is asserted next to the header so that each "cut" case
proves the export really was shorter than the ranked list.

Deliberately NOT pinned: a request whose ranked-ligand count equals the ligand limit
exactly.  The note fires there although nothing was cut, as it always has at one pose per
ligand with ``cap`` ligands; telling those apart would need one more ligand read.
"""

from __future__ import annotations

import types

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

HEADERS = {"X-API-Key": "test-workspace-key"}
NOTE = "X-Arene-Export-Note"
COUNT = "X-Arene-Export-Count"
MAX_LIGANDS = 30
# Models every stubbed pose file reports: at least the largest poses_per_ligand used below,
# so the exported pose count is decided by the cap and not by the stub.
POSE_MODELS = 50


def _make_export(monkeypatch, tmp_path):
    """Return ``export(cap=, ranked=, per=, top_n=0, stem=None)`` -> the route's response."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from docking_pro.api.workspace_routes import create_workspace_router
    from docking_pro.paths import clear_paths_cache
    from docking_pro.viz import pose_interactions as pose_tools
    import docking_pro.export.report_export as report_export

    clear_paths_cache()
    app = FastAPI()
    app.include_router(create_workspace_router())
    client = TestClient(app)
    created = client.post("/stations", json={"name": "Cap note", "description": "t"}, headers=HEADERS)
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]

    pose_dir = tmp_path / "workspaces" / station_id / "results" / "docked_poses" / "T1"
    pose_dir.mkdir(parents=True, exist_ok=True)
    for i in range(MAX_LIGANDS):
        (pose_dir / f"L{i:03d}_T1_docked.pdbqt").write_text("x", encoding="utf-8")

    # Route imports both inside the call, so patching the module attribute is enough.
    monkeypatch.setattr(
        pose_tools,
        "load_pose",
        lambda path, model_index=0, hint=None: types.SimpleNamespace(
            model_count=POSE_MODELS, scores={}, bond_source="stub"
        ),
    )
    monkeypatch.setattr(pose_tools, "pose_sdf_block", lambda pose, label, props: f"{label}\n$$$$\n")

    def export(*, cap: int, ranked: int, per: int, top_n: int = 0, stem: str | None = None):
        assert ranked <= MAX_LIGANDS
        monkeypatch.setenv("DOCKING_PRO_SDF_MAX_POSES", str(cap))
        frame = pd.DataFrame(
            {
                "Ligand_ID": [f"L{i:03d}" for i in range(ranked)],
                "Target": ["T1"] * ranked,
                "run_id": [""] * ranked,
            }
        )
        monkeypatch.setattr(report_export, "build_export_dataframe", lambda **kwargs: frame)
        params: dict[str, object] = {"top_n": top_n, "poses_per_ligand": per}
        if stem:
            params.update(target="T1", stem=stem)
        return client.get(f"/stations/{station_id}/exports/poses.sdf", params=params, headers=HEADERS)

    return export


@pytest.fixture()
def export(monkeypatch, tmp_path):
    return _make_export(monkeypatch, tmp_path)


# (cap, ranked ligands, poses per ligand): the ranked list is longer than cap // per.
CUT = [
    pytest.param(10, 3, 5, id="cap10-N3-per5"),  # the reported case: 2 ligands x 5 poses
    pytest.param(10, 30, 5, id="cap10-N30-per5"),
    pytest.param(10, 6, 2, id="cap10-N6-per2"),
    pytest.param(10, 30, 3, id="cap10-N30-per3"),  # 3 ligands x 3 poses = 9 of cap 10
    pytest.param(10, 30, 10, id="cap10-N30-per10"),  # one ligand
    pytest.param(10, 30, 1, id="cap10-N30-per1"),  # guard: this one already worked
]


@pytest.mark.parametrize(("cap", "ranked", "per"), CUT)
def test_truncated_export_carries_the_cap_note(export, cap: int, ranked: int, per: int) -> None:
    res = export(cap=cap, ranked=ranked, per=per)
    assert res.status_code == 200, res.text
    allowed = max(1, cap // per)
    assert ranked > allowed, "fixture error: this case is not a cut export"
    count = int(res.headers[COUNT])
    assert count == allowed * per, f"expected {allowed} ligands x {per} poses, got {count} poses"
    assert count < ranked * per, "the export was not shorter than the ranked list"
    note = res.headers.get(NOTE)
    assert note is not None, (
        f"{ranked} ranked ligands at {per} pose(s) each were cut to {count} poses "
        f"(cap {cap}) with no {NOTE} header"
    )
    assert f"Capped at {cap} poses" in note


# Nothing cut: the ranked list is shorter than cap // per.
UNCUT = [
    pytest.param(10, 1, 5, id="cap10-N1-per5"),
    pytest.param(10, 3, 2, id="cap10-N3-per2"),
    pytest.param(10, 5, 1, id="cap10-N5-per1"),
]


@pytest.mark.parametrize(("cap", "ranked", "per"), UNCUT)
def test_untruncated_export_has_no_cap_note(export, cap: int, ranked: int, per: int) -> None:
    res = export(cap=cap, ranked=ranked, per=per)
    assert res.status_code == 200, res.text
    assert ranked < max(1, cap // per), "fixture error: this case is not clear of the limit"
    assert int(res.headers[COUNT]) == ranked * per
    assert res.headers.get(NOTE) is None, res.headers.get(NOTE)


def test_explicit_top_n_has_no_cap_note(export) -> None:
    """top_n > 0 is the user's own choice of size, so there is nothing to explain."""
    res = export(cap=10, ranked=30, per=5, top_n=2)
    assert res.status_code == 200, res.text
    assert int(res.headers[COUNT]) == 10
    assert res.headers.get(NOTE) is None, res.headers.get(NOTE)


def test_single_pose_export_has_no_cap_note(export) -> None:
    """One explicit pose (stem) is not a ligand-capped export, whatever cap // per works out to.

    Here cap // per == 1, so a bare ``len(selection) >= requested_top_n`` would call
    the one selected pose file "capped".
    """
    res = export(cap=10, ranked=30, per=10, stem="L000_T1_docked")
    assert res.status_code == 200, res.text
    assert res.headers.get("X-Arene-Export-Empty") is None
    assert res.headers.get(NOTE) is None, res.headers.get(NOTE)
