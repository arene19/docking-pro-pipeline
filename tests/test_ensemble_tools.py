"""Tests for ensemble result collapse."""

from __future__ import annotations

import pandas as pd

from docking_pro.chemistry.ensemble_tools import collapse_ensemble_screening_results


def test_collapse_ensemble_keeps_best_affinity() -> None:
    df = pd.DataFrame(
        [
            {"ligand_name": "lig1", "best_affinity": -7.0, "ensemble_member": "frame_a"},
            {"ligand_name": "lig1", "best_affinity": -8.5, "ensemble_member": "frame_b"},
            {"ligand_name": "lig2", "best_affinity": -6.0, "ensemble_member": "frame_a"},
            {"ligand_name": "lig2", "best_affinity": -6.5, "ensemble_member": "frame_b"},
        ]
    )
    collapsed = collapse_ensemble_screening_results(df)
    assert len(collapsed) == 2
    lig1 = collapsed[collapsed["ligand_name"] == "lig1"].iloc[0]
    lig2 = collapsed[collapsed["ligand_name"] == "lig2"].iloc[0]
    assert lig1["best_affinity"] == -8.5
    assert lig2["best_affinity"] == -6.5
    assert lig1["ensemble_member"] == "frame_b"
    assert lig1["ensemble_score_spread"] == 1.5
    assert lig1["ensemble_frames_docked"] == 2
