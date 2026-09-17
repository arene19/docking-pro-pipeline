"""Typed PLIP contact classification (H-bond ≤ 3.5 Å vs aromatic vs polar)."""

from __future__ import annotations

import pandas as pd

from docking_pro.pipeline.plip_contact_types import (
    classify_plip_row,
    display_residue_label,
    looks_like_6wv3_vkor_fusion,
    residue_type_occupancy,
    typed_ligand_residue_map,
)


def _row(**kwargs) -> pd.Series:
    return pd.Series(kwargs)


def test_long_plip_ser_is_polar_not_hbond() -> None:
    assigned = classify_plip_row(_row(H_Bond_Residues="A:SER218(3.81A)"))
    _resn, kind, _note = assigned[("A", 218)]
    assert kind == "polar"


def test_long_plip_trp_is_aromatic_not_hbond() -> None:
    assigned = classify_plip_row(_row(H_Bond_Residues="A:TRP196(3.99A)"))
    assert assigned[("A", 196)][1] == "aromatic"


def test_long_plip_tyr_oh_is_polar_not_aromatic() -> None:
    assigned = classify_plip_row(_row(H_Bond_Residues="A:TYR276(3.58A)"))
    assert assigned[("A", 276)][1] == "polar"


def test_conventional_tyr_hbond_stays_hbond() -> None:
    assigned = classify_plip_row(_row(H_Bond_Residues="A:TYR276(2.95A)"))
    assert assigned[("A", 276)][1] == "hbond"


def test_hydrophobic_phe_is_aromatic_not_hydrophobic() -> None:
    assigned = classify_plip_row(_row(Hydrophobic_Residues="A:PHE192(3.68A), A:LEU257(3.56A)"))
    assert assigned[("A", 192)][1] == "aromatic"
    assert assigned[("A", 257)][1] == "hydrophobic"


def test_hydrophobic_thr_is_not_called_polar() -> None:
    assigned = classify_plip_row(_row(Hydrophobic_Residues="A:THR275(3.82A)"))
    assert assigned[("A", 275)][1] == "hydrophobic"


def test_hbond_outranks_halogen_on_same_residue() -> None:
    assigned = classify_plip_row(
        _row(
            H_Bond_Residues="A:ASN217(3.25A)",
            Halogen_Residues="A:ASN217(3.06A)",
        )
    )
    assert assigned[("A", 217)][1] == "hbond"


def test_pi_stack_outranks_salt_on_histidine() -> None:
    assigned = classify_plip_row(
        _row(
            Pi_Stacking_Residues="A:HIS92(3.91A)",
            Salt_Bridge_Residues="A:HIS92(4.65A)",
        )
    )
    assert assigned[("A", 92)][1] == "pi-stack"


def test_missing_distance_is_treated_as_hbond() -> None:
    assigned = classify_plip_row(_row(H_Bond_Residues="SER160"))
    assert assigned[("A", 160)][1] == "hbond"


def test_6wv3_fusion_remap_is_fail_closed() -> None:
    fusion = {("TYR", 276), ("ASN", 217), ("TRP", 196)}
    assert looks_like_6wv3_vkor_fusion("VKORC1_Human", fusion)
    assert display_residue_label("TYR", 276, remap_6wv3=True) == "Tyr139"
    assert not looks_like_6wv3_vkor_fusion("VKORC1", {("ASN", 217), ("PHE", 200)})
    assert not looks_like_6wv3_vkor_fusion("CA_IX", fusion)
    assert display_residue_label("ASN", 80, remap_6wv3=False) == "Asn80"


def test_typed_heatmap_map_uses_uniprot_when_fusion_markers_present() -> None:
    df = pd.DataFrame(
        [
            {
                "Receptor": "VKORC1_Human",
                "Ligand": "m_bromo_R",
                "H_Bond_Residues": "A:ASN217(2.86A), A:SER218(3.81A), A:TYR276(2.95A)",
                "Hydrophobic_Residues": "A:TRP196(3.48A), A:PHE192(3.68A)",
                "Pi_Stacking_Residues": None,
                "Halogen_Residues": None,
                "Salt_Bridge_Residues": None,
            }
        ]
    )
    cell, remap = typed_ligand_residue_map(df, receptor="VKORC1_Human")
    assert remap is True
    assert cell["m_bromo_R"]["Tyr139"] == "hbond"
    assert cell["m_bromo_R"]["Ser81"] == "polar"
    assert cell["m_bromo_R"]["Trp59"] == "aromatic"
    assert "TYR276" not in cell["m_bromo_R"]
    assert "Tyr276" not in cell["m_bromo_R"]


def test_fingerprint_occupancy_splits_hbond_and_aromatic() -> None:
    df = pd.DataFrame(
        [
            {
                "Receptor": "CA_IX",
                "Ligand": "m_bromo_R",
                "H_Bond_Residues": "A:GLN90(2.93A)",
                "Hydrophobic_Residues": "A:TRP208(3.71A)",
                "Pi_Stacking_Residues": "A:HIS92(3.91A)",
            }
        ]
    )
    table, remap = residue_type_occupancy(df, receptor="CA_IX")
    assert remap is False
    assert int(table.loc["Gln90", "hbond"]) == 1
    assert int(table.loc["Trp208", "aromatic"]) == 1
    assert int(table.loc["His92", "pi-stack"]) == 1
    assert int(table.loc["Trp208", "hydrophobic"]) == 0
    assert int(table.loc["Gln90", "hydrophobic"]) == 0
