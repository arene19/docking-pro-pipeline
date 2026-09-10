"""Sanity checks for PLIP interaction profiles on the Beta smoke-test station."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

INTERACTION_CSV = Path("workspaces/Beta_Smoke_Test/results/interaction_profile.csv")


@pytest.mark.skipif(not INTERACTION_CSV.is_file(), reason="Beta smoke-test PLIP output not present")
def test_beta_smoke_plip_contacts_are_plausible() -> None:
    """Backfilled PLIP rows should show standard contacts with sensible geometry."""
    df = pd.read_csv(INTERACTION_CSV)
    assert not df.empty
    assert (df["PLIP_Status"] == "ok").all()

    hiv_warfarin = df[(df["Receptor"] == "HIV_Protease") & (df["Ligand"] == "warfarin_S")].iloc[0]
    assert hiv_warfarin["Num_H_Bonds"] >= 1
    assert "ASP30" in str(hiv_warfarin["H_Bond_Residues"])
    assert float(str(hiv_warfarin["H_Bond_Residues"]).split("(")[1].split("A")[0]) < 3.5

    vkor_warfarin = df[(df["Receptor"] == "VKORC1_Human") & (df["Ligand"] == "warfarin_S")].iloc[0]
    assert vkor_warfarin["Num_H_Bonds"] >= 1
    assert "ASN217" in str(vkor_warfarin["H_Bond_Residues"])
