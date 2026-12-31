"""A tier without GNINA must not read GNINA/CNN columns out of a station's CSVs.

#140 stopped ``sanitize_tier_artifacts`` rewriting ``*_screening_results.csv``
with the CNN columns dropped, on the stated ground that "access was already
gated at the export layer, the REST routes and the UI panels". That held for
``/jobs/{id}/results/screening`` (``_redact_screening_rows``) but not for the two
station routes the web UI actually calls:

* ``GET /stations/{id}/results/screening``
* ``GET /stations/{id}/exports/screening.csv``

Both read the raw CSV, so after a lapse or a downgrade to a tier without
``Feature.GNINA`` they served ``best_cnn_*`` and ``all_cnn_*`` for as long as the
file stayed on disk. The files must stay whole (that is #140's point), so the
withholding happens on the way out.

``lapsed`` is a licence key that no longer verifies, which drops the tier to
Academic; ``enterprise``, ``pro`` and ``keyless-pro`` have GNINA and must keep
returning the columns.
"""

from __future__ import annotations

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from test_api_identity_survives_license_lapse import (
    REFUSED,
    SHARED_KEY,
    VALID,
    _enterprise_pack,
)

STATION = "station-a"
WITHHELD = ["lapsed", "keyless-academic"]
SHOWN = ["enterprise", "keyless-pro"]
# The last two are the spellings the export layer uses (``CNN_Affinity_pK``) and
# the pose-level column (``Pose_CNN_Score``): upper case, so the filter has to
# match "cnn" case-insensitively, as ``_redact_screening_rows`` does.
CNN_COLUMNS = [
    "best_cnn_score",
    "best_cnn_affinity",
    "all_cnn_scores",
    "all_cnn_affinities",
    "CNN_Affinity_pK",
    "Pose_CNN_Score",
]
# Values distinctive enough that "the column is gone" and "the number is gone"
# can be asserted separately on the CSV text.
CNN_VALUES = ["0.8234", "-9.1234", "0.7711", "-8.9876", "7.4321", "0.6543", "7.1234", "0.5432"]


@pytest.fixture(autouse=True)
def _no_baked_build_marker(monkeypatch):
    from docking_pro.licensing import license_manager

    monkeypatch.setattr(license_manager, "_build_mode_marker_paths", lambda: ())


def _write_screening_csv():
    from docking_pro.paths import active_station_context, clear_paths_cache, rel

    with active_station_context(STATION):
        clear_paths_cache()
        path = rel("results", "docked_poses", "EGFR", "EGFR_screening_results.csv")
        path.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(
            [
                {
                    "run_id": "run_1",
                    "ligand_name": "gefitinib",
                    "best_affinity": -8.5,
                    "best_cnn_score": 0.8234,
                    "best_cnn_affinity": -9.1234,
                    "all_cnn_scores": "[0.8234]",
                    "all_cnn_affinities": "[-9.1234]",
                    "CNN_Affinity_pK": 7.4321,
                    "Pose_CNN_Score": 0.6543,
                },
                {
                    "run_id": "run_1",
                    "ligand_name": "erlotinib",
                    "best_affinity": -8.1,
                    "best_cnn_score": 0.7711,
                    "best_cnn_affinity": -8.9876,
                    "all_cnn_scores": "[0.7711]",
                    "all_cnn_affinities": "[-8.9876]",
                    "CNN_Affinity_pK": 7.1234,
                    "Pose_CNN_Score": 0.5432,
                },
            ]
        ).to_csv(path, index=False)
    return path


def _install(monkeypatch, tmp_path, state: str) -> tuple[TestClient, dict[str, str]]:
    """A station holding Pro-era screening results, read on ``state``."""
    from docking_pro.workspace.manager import create_station

    if state in {"enterprise", "lapsed"}:
        key = _enterprise_pack(monkeypatch, tmp_path, expiry=REFUSED if state == "lapsed" else VALID)
        assert create_station(STATION) == STATION  # the chemist was granted this id
    else:
        monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
        monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
        monkeypatch.setenv("DOCKING_PRO_TIER", state.removeprefix("keyless-"))
        monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
        monkeypatch.delenv("DOCKING_PRO_SSO_ENABLED", raising=False)
        monkeypatch.setenv("DOCKING_PRO_UI", "react")
        monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
        monkeypatch.setenv("DOCKING_PRO_API_KEY", SHARED_KEY)
        from docking_pro.paths import clear_paths_cache

        clear_paths_cache()
        assert create_station(STATION) == STATION
        key = SHARED_KEY
    _write_screening_csv()

    from docking_pro.api.workspace_routes import create_workspace_router
    from docking_pro.licensing.tier_manager import Feature, get_tier_manager

    has_gnina = get_tier_manager().is_feature_enabled(Feature.GNINA)
    assert has_gnina is (state in SHOWN), "premise: the state has the GNINA feature it claims"

    app = FastAPI()
    app.include_router(create_workspace_router())
    return TestClient(app), {"X-API-Key": key}


@pytest.mark.parametrize("state", WITHHELD)
def test_station_screening_rows_carry_no_cnn_column_without_gnina(monkeypatch, tmp_path, state):
    client, headers = _install(monkeypatch, tmp_path, state)

    response = client.get(f"/stations/{STATION}/results/screening", headers=headers)

    assert response.status_code == 200, response.text
    rows = response.json()["rows"]
    assert {row["ligand_name"] for row in rows} == {"gefitinib", "erlotinib"}
    for row in rows:
        assert not [key for key in row if "cnn" in key.lower()], row
        assert row["best_affinity"] in {"-8.5", "-8.1"}, "the Vina score is not paid-tier"
        assert row["target"] == "EGFR"


@pytest.mark.parametrize("state", SHOWN)
def test_station_screening_rows_keep_the_cnn_columns_with_gnina(monkeypatch, tmp_path, state):
    client, headers = _install(monkeypatch, tmp_path, state)

    response = client.get(f"/stations/{STATION}/results/screening", headers=headers)

    assert response.status_code == 200, response.text
    rows = response.json()["rows"]
    assert len(rows) == 2
    for row in rows:
        assert all(column in row for column in CNN_COLUMNS), row


@pytest.mark.parametrize("state", WITHHELD)
def test_station_csv_export_carries_no_cnn_column_or_value_without_gnina(
    monkeypatch, tmp_path, state
):
    client, headers = _install(monkeypatch, tmp_path, state)

    response = client.get(f"/stations/{STATION}/exports/screening.csv", headers=headers)

    assert response.status_code == 200, response.text
    text = response.text
    header = text.splitlines()[0]
    assert "cnn" not in header.lower(), header
    assert "best_affinity" in header and "ligand_name" in header
    for value in CNN_VALUES:
        assert value not in text, f"{value} reached an export on a tier without GNINA"
    assert "gefitinib" in text and "erlotinib" in text


@pytest.mark.parametrize("state", SHOWN)
def test_station_csv_export_keeps_the_cnn_columns_with_gnina(monkeypatch, tmp_path, state):
    client, headers = _install(monkeypatch, tmp_path, state)

    response = client.get(f"/stations/{STATION}/exports/screening.csv", headers=headers)

    assert response.status_code == 200, response.text
    header = response.text.splitlines()[0].split(",")
    assert all(column in header for column in CNN_COLUMNS), header
    for value in CNN_VALUES:
        assert value in response.text


def test_withholding_never_rewrites_the_file_on_disk(monkeypatch, tmp_path):
    """#140's promise survives: the lab's CSV is byte-identical after both reads."""
    client, headers = _install(monkeypatch, tmp_path, "lapsed")
    path = _write_screening_csv()
    before = path.read_bytes()

    assert client.get(f"/stations/{STATION}/results/screening", headers=headers).status_code == 200
    assert client.get(f"/stations/{STATION}/exports/screening.csv", headers=headers).status_code == 200

    assert path.read_bytes() == before
    assert b"best_cnn_affinity" in before, "premise: the columns are still in the file"
