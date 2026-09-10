"""Tests for GNINA routing in virtual_screening."""

from __future__ import annotations

from unittest.mock import patch

import pandas as pd


def test_virtual_screening_routes_to_gnina(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    from docking_pro.pipeline.docking_engine import virtual_screening

    expected = pd.DataFrame([{"ligand_name": "lig1", "best_affinity": -8.0, "scoring_engine": "gnina"}])
    with patch("docking_pro.pipeline.gnina_engine.virtual_screening_gnina", return_value=expected) as mock_gnina:
        df = virtual_screening(
            ligand_pdbqt_dir=tmp_path,
            receptor_pdbqt="/rec.pdbqt",
            target_name="target",
            box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
            scoring_engine="gnina",
            cnn_scoring="rescore",
        )
    mock_gnina.assert_called_once()
    assert df.iloc[0]["scoring_engine"] == "gnina"
