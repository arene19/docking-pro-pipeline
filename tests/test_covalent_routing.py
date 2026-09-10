"""Tests for covalent routing in virtual_screening."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pandas as pd


def test_virtual_screening_routes_to_covalent(tmp_path) -> None:
    from docking_pro.pipeline.docking_engine import virtual_screening

    expected = pd.DataFrame([{"ligand_name": "lig1", "best_affinity": -8.0, "docking_mode": "covalent"}])
    conjugates = {"lig1": tmp_path / "lig1_covalent.pdbqt"}
    conjugates["lig1"].write_text("REMARK\n", encoding="utf-8")

    with patch(
        "docking_pro.pipeline.covalent_engine.virtual_screening_covalent",
        return_value=expected,
    ) as mock_covalent:
        df = virtual_screening(
            ligand_pdbqt_dir=tmp_path,
            receptor_pdbqt="/rec.pdbqt",
            target_name="TargetA",
            box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
            docking_mode="covalent",
            conjugate_paths=conjugates,
            covalent_residue="A:797",
        )

    mock_covalent.assert_called_once()
    assert df.iloc[0]["docking_mode"] == "covalent"
