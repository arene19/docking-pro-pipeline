"""Tests for post-dock H-bond pharmacophore enforcement helpers."""

from __future__ import annotations

import pandas as pd

from docking_pro.workflow.pharmacophore_filter import filter_screening_by_required_hbonds


def test_multi_target_strict_filtering() -> None:
    screening = pd.DataFrame([{"ligand_name": "compound_x", "best_affinity": -8.5}])
    plip_target_a = pd.DataFrame(
        [{"Ligand": "compound_x", "Receptor": "VKOR", "H_Bond_Residues": "ASP217(2.9A)"}]
    )
    plip_target_b = pd.DataFrame(
        [{"Ligand": "compound_x", "Receptor": "Albumin", "H_Bond_Residues": "None"}]
    )

    passed_a, skipped_a = filter_screening_by_required_hbonds(
        screening,
        target_name="VKOR",
        required_residues=["ASP217"],
        plip_df=plip_target_a,
    )
    assert skipped_a == []
    assert len(passed_a) == 1

    passed_b, skipped_b = filter_screening_by_required_hbonds(
        screening,
        target_name="Albumin",
        required_residues=["ASP217"],
        plip_df=plip_target_b,
    )
    assert skipped_b == ["compound_x"]
    assert passed_b.empty
