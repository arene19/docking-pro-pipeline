"""Review cluster D2: GNINA CNN affinity is higher-is-better, Vina kcal/mol lower-is-better.

Every test here is built so the two directions disagree: the row with the best
CNN affinity has the *worse* Vina score. Code that sorts CNN affinity ascending
(the bug) picks the other row and fails.

CNN affinity values are positive pK numbers, as GNINA reports them.
"""

from __future__ import annotations

import importlib.util
import json

import pandas as pd
import pytest

from docking_pro.chemistry.enantiomer_tools import collapse_stereoisomer_screening_results
from docking_pro.chemistry.ensemble_tools import collapse_ensemble_screening_results
from docking_pro.chemistry.protonation import collapse_protonation_screening_results
from docking_pro.chemistry.tautomer_tools import collapse_tautomer_screening_results
from docking_pro.shared.score_direction import (
    CNN_SCORE_COLUMN,
    VINA_SCORE_COLUMN,
    best_score,
    higher_is_better,
    is_improvement,
    lower_is_better_key,
    primary_score_column,
    score_label,
    sort_best_first,
)


def _variants(names: list[str]) -> pd.DataFrame:
    """Two variants of one parent: the first wins on Vina, the second on CNN."""
    return pd.DataFrame(
        [
            {"ligand_name": names[0], "best_affinity": -9.5, "best_cnn_affinity": 5.1, "tag": "vina_best"},
            {"ligand_name": names[1], "best_affinity": -7.0, "best_cnn_affinity": 7.8, "tag": "cnn_best"},
        ]
    )


# --- the helper -----------------------------------------------------------------


def test_direction_per_column() -> None:
    assert higher_is_better(CNN_SCORE_COLUMN)
    assert higher_is_better("cnn_affinity")
    assert not higher_is_better(VINA_SCORE_COLUMN)
    assert not higher_is_better(None)
    assert best_score([5.1, 7.8, None, float("nan")], CNN_SCORE_COLUMN) == 7.8
    assert best_score([-9.5, -7.0], VINA_SCORE_COLUMN) == -9.5
    assert best_score([None, float("nan")], VINA_SCORE_COLUMN) is None
    assert is_improvement(0.4, CNN_SCORE_COLUMN) and not is_improvement(0.4, VINA_SCORE_COLUMN)
    assert list(lower_is_better_key([5.0, 7.0], CNN_SCORE_COLUMN)) == [-5.0, -7.0]
    assert "pK" in score_label(CNN_SCORE_COLUMN)
    assert "kcal/mol" in score_label(VINA_SCORE_COLUMN)


def test_primary_column_follows_engine_not_columns() -> None:
    both = _variants(["a", "b"])
    assert primary_score_column(both, "gnina") == CNN_SCORE_COLUMN
    assert primary_score_column(both, "GNINA ") == CNN_SCORE_COLUMN
    # A Vina run never ranks on a stray CNN column.
    assert primary_score_column(both, "vina") == VINA_SCORE_COLUMN
    assert primary_score_column(both, None) == VINA_SCORE_COLUMN
    # GNINA with cnn_scoring=none: no CNN values, rank on Vina affinity.
    no_cnn = both.assign(best_cnn_affinity=float("nan"))
    assert primary_score_column(no_cnn, "gnina") == VINA_SCORE_COLUMN
    # Only a CNN column: it is the only score there is.
    assert primary_score_column(both.drop(columns="best_affinity"), "vina") == CNN_SCORE_COLUMN
    assert primary_score_column(pd.DataFrame({"ligand_name": ["a"]}), "gnina") is None


def test_sort_best_first_both_directions() -> None:
    df = _variants(["a", "b"])
    assert list(sort_best_first(df, "gnina")["tag"]) == ["cnn_best", "vina_best"]
    assert list(sort_best_first(df, "vina")["tag"]) == ["vina_best", "cnn_best"]
    assert list(sort_best_first(df, "gnina", worst_first=True)["tag"]) == ["vina_best", "cnn_best"]


def test_sort_best_first_puts_missing_scores_last_and_parses_strings() -> None:
    df = pd.DataFrame(
        {"ligand_name": ["x", "y", "z"], "best_cnn_affinity": [None, "7.8", "5.1"], "best_affinity": [-1, -2, -3]}
    )
    assert list(sort_best_first(df, "gnina")["ligand_name"]) == ["y", "z", "x"]
    assert list(sort_best_first(df, "gnina", worst_first=True)["ligand_name"]) == ["z", "y", "x"]


# --- 08#1: variant collapses ------------------------------------------------------


def test_ensemble_collapse_keeps_highest_cnn_frame_with_gnina() -> None:
    # ``scoring`` is named here because the default is ``mean``; this test is
    # about which direction best/worst sort in, not about the default.
    df = _variants(["lig", "lig"])
    best = collapse_ensemble_screening_results(df, scoring="best", scoring_engine="gnina")
    assert best.iloc[0]["tag"] == "cnn_best"
    worst = collapse_ensemble_screening_results(df, scoring="worst", scoring_engine="gnina")
    assert worst.iloc[0]["tag"] == "vina_best"
    # The Vina path is unchanged.
    assert collapse_ensemble_screening_results(df, scoring="best").iloc[0]["tag"] == "vina_best"


def test_protonation_collapse_keeps_highest_cnn_protomer_with_gnina() -> None:
    df = _variants(["lig_prot_1", "lig_prot_2"])
    assert collapse_protonation_screening_results(df, scoring_engine="gnina").iloc[0]["tag"] == "cnn_best"
    assert collapse_protonation_screening_results(df, scoring_engine="vina").iloc[0]["tag"] == "vina_best"


def test_tautomer_collapse_keeps_highest_cnn_tautomer_with_gnina() -> None:
    df = _variants(["lig_taut_1", "lig_taut_2"])
    base_map = {"lig_taut_1": "lig", "lig_taut_2": "lig"}
    collapsed = collapse_tautomer_screening_results(df, base_map, scoring_engine="gnina")
    assert collapsed.iloc[0]["tag"] == "cnn_best"
    assert collapsed.iloc[0]["ligand_name"] == "lig"


def test_stereoisomer_collapse_keeps_highest_cnn_isomer_with_gnina() -> None:
    df = _variants(["drug_R", "drug_S"])
    base_map = {"drug_R": "drug", "drug_S": "drug"}
    collapsed = collapse_stereoisomer_screening_results(df, base_map, scoring_engine="gnina")
    assert collapsed.iloc[0]["tag"] == "cnn_best"


def test_orchestrator_passes_engine_to_every_collapse() -> None:
    """The four collapses only rank correctly if the run's engine reaches them."""
    from pathlib import Path

    import docking_pro.pipeline.orchestrator as orch

    source = Path(orch.__file__).read_text(encoding="utf-8")
    for name in (
        "collapse_ensemble_screening_results(",
        "collapse_tautomer_screening_results(",
        "collapse_protonation_screening_results(",
        "collapse_stereoisomer_screening_results(",
    ):
        call = source.split(name, 1)[1].split(")", 1)[0]
        assert "scoring_engine=" in call, name
        # It must be a variable. A literal "vina" here is the bug this catches.
        # The ensemble collapse runs once per engine, so its variable is ``engine``.
        passed = call.split("scoring_engine=", 1)[1].split(",", 1)[0].strip()
        assert passed in {"scoring_engine", "engine"}, (name, passed)


# --- 08#2: summary report and affinity plot --------------------------------------


def _screening() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"ligand_name": "weak_cnn", "best_affinity": -9.5, "best_cnn_affinity": 4.2, "success": True},
            {"ligand_name": "strong_cnn", "best_affinity": -6.0, "best_cnn_affinity": 8.1, "success": True},
            {"ligand_name": "mid_cnn", "best_affinity": -7.5, "best_cnn_affinity": 6.0, "success": True},
        ]
    )


def test_summary_report_names_highest_cnn_affinity_best_binder(tmp_path) -> None:
    from docking_pro.pipeline.analysis import generate_summary_report

    text = generate_summary_report(
        {"T1": _screening()},
        pd.DataFrame(),
        output_path=tmp_path / "summary.txt",
        scoring_engine="gnina",
    )
    assert "Best binder: strong_cnn" in text
    assert text.index("strong_cnn") < text.index("mid_cnn") < text.index("weak_cnn")
    assert "CNN affinity (pK)" in text
    assert "Ranking score (kcal/mol)" not in text


def test_summary_report_vina_unchanged(tmp_path) -> None:
    from docking_pro.pipeline.analysis import generate_summary_report

    text = generate_summary_report(
        {"T1": _screening()},
        pd.DataFrame(),
        output_path=tmp_path / "summary.txt",
        scoring_engine="vina",
    )
    assert "Best binder: weak_cnn" in text


@pytest.mark.skipif(importlib.util.find_spec("seaborn") is None, reason="seaborn required for plots")
def test_affinity_plot_orders_best_cnn_first(tmp_path, monkeypatch) -> None:
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib.axes import Axes

    from docking_pro.pipeline.analysis import plot_binding_affinities

    seen: dict[str, list[str]] = {}
    original = Axes.set_xticklabels

    def _record(self, labels, *args, **kwargs):
        seen["labels"] = [str(label) for label in labels]
        return original(self, labels, *args, **kwargs)

    monkeypatch.setattr(Axes, "set_xticklabels", _record)
    plot_binding_affinities(_screening(), "T1", output_path=tmp_path / "aff.png", scoring_engine="gnina")
    assert seen["labels"] == ["strong_cnn", "mid_cnn", "weak_cnn"]


# --- 03#6: run comparison -----------------------------------------------------------


def test_manifest_records_one_score_column_and_best_is_max_for_cnn(tmp_path) -> None:
    from docking_pro.workflow.run_manager import build_run_manifest, manifest_best_ligand_scores

    screening = {
        "T1": pd.DataFrame([{"ligand_name": "lig", "best_affinity": -9.0, "best_cnn_affinity": 5.0}]),
        "T2": pd.DataFrame([{"ligand_name": "lig", "best_affinity": -6.0, "best_cnn_affinity": 8.0}]),
    }
    manifest = build_run_manifest(
        tmp_path, {"docking_params": {"scoring_engine": "gnina"}}, screening
    )
    assert manifest["outputs"]["ligand_score_column"] == CNN_SCORE_COLUMN
    scores, column = manifest_best_ligand_scores(manifest)
    assert column == CNN_SCORE_COLUMN
    assert scores == {"lig": 8.0}  # best target by CNN, not min()


def test_manifest_does_not_mix_cnn_and_vina_values(tmp_path) -> None:
    from docking_pro.workflow.run_manager import build_run_manifest

    screening = {
        "T1": pd.DataFrame(
            [
                {"ligand_name": "a", "best_affinity": -9.0, "best_cnn_affinity": 5.0},
                {"ligand_name": "b", "best_affinity": -8.0, "best_cnn_affinity": float("nan")},
            ]
        )
    }
    manifest = build_run_manifest(tmp_path, {"docking_params": {"scoring_engine": "gnina"}}, screening)
    # b has no CNN value; its kcal/mol must not land in a CNN-scored map.
    assert manifest["outputs"]["ligand_scores"]["b"]["T1"] is None


def test_vina_manifest_ignores_cnn_column(tmp_path) -> None:
    from docking_pro.workflow.run_manager import build_run_manifest, manifest_best_ligand_scores

    screening = {
        "T1": pd.DataFrame([{"ligand_name": "lig", "best_affinity": -9.0, "best_cnn_affinity": 5.0}]),
        "T2": pd.DataFrame([{"ligand_name": "lig", "best_affinity": -6.0, "best_cnn_affinity": 8.0}]),
    }
    manifest = build_run_manifest(tmp_path, {"docking_params": {"scoring_engine": "vina"}}, screening)
    assert manifest_best_ligand_scores(manifest) == ({"lig": -9.0}, VINA_SCORE_COLUMN)


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"scoring_engine": "gnina"}, CNN_SCORE_COLUMN),
        ({"scoring_engine": "gnina", "cnn_scoring": "rescore"}, CNN_SCORE_COLUMN),
        ({"scoring_engine": "gnina", "cnn_scoring": "none"}, VINA_SCORE_COLUMN),
        ({"scoring_engine": "vina"}, VINA_SCORE_COLUMN),
        ({}, VINA_SCORE_COLUMN),
    ],
)
def test_legacy_manifest_score_column_inferred_from_engine(params, expected) -> None:
    from docking_pro.workflow.run_manager import manifest_score_column

    legacy = {"inputs": {"docking_params": params}, "outputs": {"ligand_scores": {}}}
    assert manifest_score_column(legacy) == expected


# --- export sort, matrix and Streamlit ranking (same root cause, not listed) ------


def test_export_sort_ranks_gnina_rows_by_highest_cnn() -> None:
    from docking_pro.export.report_export import sort_export_dataframe

    df = pd.DataFrame(
        [
            {"Ligand_ID": "weak", "Docking_Score_kcal_mol": 4.2, "CNN_Affinity_kcal_mol": 4.2, "Scoring_Engine": "gnina"},
            {"Ligand_ID": "strong", "Docking_Score_kcal_mol": 8.1, "CNN_Affinity_kcal_mol": 8.1, "Scoring_Engine": "gnina"},
        ]
    )
    assert list(sort_export_dataframe(df)["Ligand_ID"]) == ["strong", "weak"]
    vina = pd.DataFrame(
        [
            {"Ligand_ID": "weak", "Docking_Score_kcal_mol": -6.0, "CNN_Affinity_kcal_mol": None, "Scoring_Engine": "vina"},
            {"Ligand_ID": "strong", "Docking_Score_kcal_mol": -9.0, "CNN_Affinity_kcal_mol": None, "Scoring_Engine": "vina"},
        ]
    )
    assert list(sort_export_dataframe(vina)["Ligand_ID"]) == ["strong", "weak"]


def _write_screening_csv(root, target: str, df: pd.DataFrame) -> None:
    out = root / "results" / "docked_poses" / target
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / f"{target}_screening_results.csv", index=False)


@pytest.fixture()
def workspace(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    yield tmp_path
    clear_paths_cache()


def test_matrix_keeps_best_cnn_row_per_ligand_and_target(workspace) -> None:
    from docking_pro.shared.matrix_results import build_multi_target_long_table

    _write_screening_csv(
        workspace,
        "T1",
        pd.DataFrame(
            [
                {"ligand_name": "lig", "best_affinity": -9.0, "best_cnn_affinity": 4.0, "scoring_engine": "gnina", "run_id": "r1"},
                {"ligand_name": "lig", "best_affinity": -6.0, "best_cnn_affinity": 8.0, "scoring_engine": "gnina", "run_id": "r2"},
            ]
        ),
    )
    table = build_multi_target_long_table("all")
    assert len(table) == 1
    assert table.iloc[0]["Best_Affinity_kcal_mol"] == 8.0
    assert "_rank_key" not in table.columns


# --- API routes (03#6 compare, 03#8 overview). Need fcntl + rdkit: Docker/CI. -------

_API_SKIP = pytest.mark.skipif(
    importlib.util.find_spec("fcntl") is None or importlib.util.find_spec("rdkit") is None,
    reason="API routes need fcntl (Unix) and rdkit; run in the Docker image",
)
HEADERS = {"X-API-Key": "test-workspace-key"}


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from docking_pro.api.workspace_routes import create_workspace_router
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    app = FastAPI()
    app.include_router(create_workspace_router())
    return TestClient(app)


def _station(client) -> str:
    created = client.post("/stations", json={"name": "D2", "description": "t"}, headers=HEADERS)
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _write_manifest(station_id: str, run_id: str, manifest: dict) -> None:
    from docking_pro.paths import active_station_context, rel

    with active_station_context(station_id):
        path = rel("runs", run_id, "manifest.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(manifest), encoding="utf-8")


def _gnina_manifest(scores: dict[str, dict[str, float]]) -> dict:
    return {
        "inputs": {"docking_params": {"scoring_engine": "gnina", "cnn_scoring": "rescore"}},
        "outputs": {"ligand_scores": scores, "ligand_score_column": CNN_SCORE_COLUMN},
    }


@_API_SKIP
def test_run_compare_uses_max_cnn_and_lists_improvements_first(client) -> None:
    station_id = _station(client)
    _write_manifest(station_id, "run_a", _gnina_manifest({"up": {"T1": 5.0, "T2": 6.0}, "down": {"T1": 7.0}}))
    _write_manifest(station_id, "run_b", _gnina_manifest({"up": {"T1": 7.5, "T2": 5.5}, "down": {"T1": 6.0}}))
    res = client.get(
        f"/stations/{station_id}/runs/compare", headers=HEADERS, params={"run_a": "run_a", "run_b": "run_b"}
    )
    assert res.status_code == 200, res.text
    body = res.json()
    rows = {r["Ligand"]: r for r in body["rows"]}
    assert rows["up"]["Baseline_kcal_mol"] == 6.0  # max across targets, not min
    assert rows["up"]["Compare_kcal_mol"] == 7.5
    assert rows["up"]["Delta_kcal_mol"] == 1.5
    assert [r["Ligand"] for r in body["rows"]] == ["up", "down"]  # CNN rose = improvement
    assert body["higher_is_better"] is True
    assert body["score_column"] == CNN_SCORE_COLUMN


@_API_SKIP
def test_run_compare_withholds_deltas_across_score_scales(client) -> None:
    station_id = _station(client)
    _write_manifest(station_id, "run_a", _gnina_manifest({"lig": {"T1": 7.0}}))
    _write_manifest(
        station_id,
        "run_b",
        {"inputs": {"docking_params": {"scoring_engine": "vina"}}, "outputs": {"ligand_scores": {"lig": {"T1": -8.0}}}},
    )
    res = client.get(
        f"/stations/{station_id}/runs/compare", headers=HEADERS, params={"run_a": "run_a", "run_b": "run_b"}
    )
    body = res.json()
    assert body["rows"][0]["Delta_kcal_mol"] is None
    assert any("different scales" in w for w in body["warnings"])


@_API_SKIP
def test_overview_series_keeps_best_cnn_row_and_lists_best_first(client) -> None:
    from docking_pro.paths import active_station_context, rel

    station_id = _station(client)
    rows = pd.DataFrame(
        [
            {"ligand_name": "dup", "best_affinity": -9.0, "best_cnn_affinity": 3.0, "scoring_engine": "gnina", "run_id": "r1"},
            {"ligand_name": "weak", "best_affinity": -9.5, "best_cnn_affinity": 4.0, "scoring_engine": "gnina", "run_id": "r1"},
            {"ligand_name": "dup", "best_affinity": -6.0, "best_cnn_affinity": 8.0, "scoring_engine": "gnina", "run_id": "r1"},
        ]
    )
    with active_station_context(station_id):
        _write_screening_csv(rel(), "T1", rows)
    res = client.get(
        f"/stations/{station_id}/results/overview", headers=HEADERS, params={"view_scope": "selected", "selected_run_id": "r1"}
    )
    assert res.status_code == 200, res.text
    body = res.json()
    series = body["scoped_affinity_series"]["T1"]
    assert series == [{"ligand": "dup", "score": 8.0}, {"ligand": "weak", "score": 4.0}]
    assert body["scoped_affinity_series_meta"]["T1"]["higher_is_better"] is True
