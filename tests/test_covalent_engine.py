"""Tests for covalent Vina engine."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd

from docking_pro.pipeline.covalent_engine import (
    run_covalent_vina_docking,
    verify_covalent_tether,
    virtual_screening_covalent,
)
from docking_pro.pipeline.docking_engine import DockingResult

# Minimal but realistic Meeko tethered flexible-residue PDBQT: a genuine
# covalent conjugate must have BEGIN_RES/END_RES markers identifying the
# reactive residue (chain:resnum), unlike a plain ligand PDBQT.
TETHERED_CONJUGATE_PDBQT = """REMARK  covalent conjugate for lig1
BEGIN_RES CYS A 797
ROOT
ATOM      1  CA  CYS A 797       1.000   1.000   1.000  1.00  0.00     0.000 C
ENDROOT
END_RES CYS A 797
"""


def _write_tethered_conjugate(path, covalent_residue: str = "A:797") -> None:
    chain, resnum = covalent_residue.split(":")
    path.write_text(
        f"REMARK  covalent conjugate\nBEGIN_RES CYS {chain} {resnum}\nROOT\n"
        f"ATOM      1  CA  CYS {chain} {resnum}       1.000   1.000   1.000  "
        "1.00  0.00     0.000 C\nENDROOT\n"
        f"END_RES CYS {chain} {resnum}\n",
        encoding="utf-8",
    )


def test_run_covalent_vina_docking_uses_flexres_only(tmp_path, monkeypatch) -> None:
    # Run the Vina search in-process, as the worker subprocess does, so the
    # patched Vina applies.
    monkeypatch.setenv("_DOCKING_PRO_VINA_WORKER", "1")
    mock_vina = MagicMock()
    mock_vina.energies.return_value = [[-8.5, 0.0, 0.0, 0.0, 0.0, 0.0]]
    receptor = tmp_path / "rec.pdbqt"
    conjugate = tmp_path / "conj.pdbqt"
    output = tmp_path / "out.pdbqt"
    receptor.write_text("REMARK rec\n", encoding="utf-8")
    _write_tethered_conjugate(conjugate, "A:797")

    with patch("docking_pro.pipeline.covalent_engine.Vina", return_value=mock_vina):
        result = run_covalent_vina_docking(
            receptor_pdbqt=str(receptor),
            conjugate_pdbqt=str(conjugate),
            output_pdbqt=str(output),
            box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
            ligand_name="lig1",
            target_name="TargetA",
            num_modes=1,
            covalent_residue="A:797",
        )

    mock_vina.set_receptor.assert_called_once_with(
        rigid_pdbqt_filename=str(receptor),
        flex_pdbqt_filename=str(conjugate),
    )
    mock_vina.compute_vina_maps.assert_called_once()
    assert mock_vina.compute_vina_maps.call_args.kwargs.get("force_even_voxels") is True
    mock_vina.set_ligand_from_file.assert_not_called()
    assert result.success
    assert result.scoring_engine == "vina_covalent"


# --- P1-008: dock-time covalent sanity check ---


def test_verify_covalent_tether_accepts_valid_flexres_pdbqt(tmp_path) -> None:
    conjugate = tmp_path / "conj.pdbqt"
    _write_tethered_conjugate(conjugate, "A:797")
    ok, reason = verify_covalent_tether(str(conjugate), "A:797")
    assert ok
    assert reason == ""


def test_verify_covalent_tether_rejects_plain_ligand_pdbqt(tmp_path) -> None:
    """A plain (non-covalent) ligand PDBQT has no BEGIN_RES/END_RES markers."""
    conjugate = tmp_path / "plain_ligand.pdbqt"
    conjugate.write_text("REMARK  plain ligand\nROOT\nATOM      1  C1  LIG     1       0.0 0.0 0.0\nENDROOT\n", encoding="utf-8")
    ok, reason = verify_covalent_tether(str(conjugate), "A:797")
    assert not ok
    assert "BEGIN_RES" in reason


def test_verify_covalent_tether_rejects_residue_mismatch(tmp_path) -> None:
    """A conjugate tethered to a different residue than requested must fail."""
    conjugate = tmp_path / "conj_wrong_residue.pdbqt"
    _write_tethered_conjugate(conjugate, "A:797")
    ok, reason = verify_covalent_tether(str(conjugate), "A:123")
    assert not ok
    assert "does not match" in reason


def test_run_covalent_vina_docking_refuses_when_tether_unverified(tmp_path) -> None:
    """P1-008: a stale/plain PDBQT must not be docked and labeled covalent."""
    mock_vina = MagicMock()
    receptor = tmp_path / "rec.pdbqt"
    conjugate = tmp_path / "plain.pdbqt"
    output = tmp_path / "out.pdbqt"
    receptor.write_text("REMARK rec\n", encoding="utf-8")
    conjugate.write_text("REMARK  plain ligand with no flexres markers\n", encoding="utf-8")

    with patch("docking_pro.pipeline.covalent_engine.Vina", return_value=mock_vina):
        result = run_covalent_vina_docking(
            receptor_pdbqt=str(receptor),
            conjugate_pdbqt=str(conjugate),
            output_pdbqt=str(output),
            box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
            ligand_name="lig1",
            target_name="TargetA",
            num_modes=1,
            covalent_residue="A:797",
        )

    assert not result.success
    assert "covalent sanity check failed" in (result.error or "")
    mock_vina.set_receptor.assert_not_called()


def test_virtual_screening_covalent_records_mode_when_tether_unverified(tmp_path) -> None:
    """A failed covalent dock still records the covalent flexres mode that ran."""
    conjugate = tmp_path / "lig1_covalent.pdbqt"
    conjugate.write_text("REMARK plain\n", encoding="utf-8")
    receptor = tmp_path / "rec.pdbqt"
    receptor.write_text("REMARK rec\n", encoding="utf-8")

    fake_result = DockingResult(
        ligand_name="lig1",
        target_name="TargetA",
        best_affinity=float("inf"),
        all_affinities=[],
        docked_pdbqt=str(tmp_path / "out.pdbqt"),
        success=False,
        error="covalent sanity check failed: no BEGIN_RES markers",
        runtime_seconds=0.01,
        scoring_engine="vina_covalent",
    )

    with patch(
        "docking_pro.pipeline.covalent_engine.run_covalent_vina_docking",
        return_value=fake_result,
    ):
        df = virtual_screening_covalent(
            conjugate_paths={"lig1": conjugate},
            receptor_pdbqt=str(receptor),
            target_name="TargetA",
            box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
            output_dir=tmp_path / "poses",
            covalent_residue="A:797",
            ligand_meta={"lig1": {"warhead": "acrylamide"}},
        )

    assert bool(df.iloc[0]["success"]) is False
    assert df.iloc[0]["docking_mode"] == "covalent"
    assert df.iloc[0]["docking_mode_used"] == "FLEX"


def test_virtual_screening_covalent(tmp_path) -> None:
    conjugate = tmp_path / "lig1_covalent.pdbqt"
    conjugate.write_text("REMARK conj\n", encoding="utf-8")
    receptor = tmp_path / "rec.pdbqt"
    receptor.write_text("REMARK rec\n", encoding="utf-8")

    fake_result = DockingResult(
        ligand_name="lig1",
        target_name="TargetA",
        best_affinity=-8.0,
        all_affinities=[-8.0],
        docked_pdbqt=str(tmp_path / "out.pdbqt"),
        success=True,
        runtime_seconds=1.0,
        scoring_engine="vina_covalent",
    )

    with patch(
        "docking_pro.pipeline.covalent_engine.run_covalent_vina_docking",
        return_value=fake_result,
    ):
        df = virtual_screening_covalent(
            conjugate_paths={"lig1": conjugate},
            receptor_pdbqt=str(receptor),
            target_name="TargetA",
            box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
            output_dir=tmp_path / "poses",
            covalent_residue="A:797",
            ligand_meta={"lig1": {"warhead": "acrylamide"}},
        )

    assert isinstance(df, pd.DataFrame)
    assert df.iloc[0]["docking_mode"] == "covalent"
    assert df.iloc[0]["docking_mode_used"] == "FLEX"
    assert df.iloc[0]["covalent_residue"] == "A:797"


def test_virtual_screening_covalent_records_mode_when_runtime_not_positive(tmp_path) -> None:
    conjugate = tmp_path / "lig1_covalent.pdbqt"
    conjugate.write_text("REMARK conj\n", encoding="utf-8")
    receptor = tmp_path / "rec.pdbqt"
    receptor.write_text("REMARK rec\n", encoding="utf-8")

    fake_result = DockingResult(
        ligand_name="lig1",
        target_name="TargetA",
        best_affinity=-8.0,
        all_affinities=[-8.0],
        docked_pdbqt=str(tmp_path / "out.pdbqt"),
        success=True,
        runtime_seconds=0.0,
        scoring_engine="vina_covalent",
    )

    with patch(
        "docking_pro.pipeline.covalent_engine.run_covalent_vina_docking",
        return_value=fake_result,
    ):
        df = virtual_screening_covalent(
            conjugate_paths={"lig1": conjugate},
            receptor_pdbqt=str(receptor),
            target_name="TargetA",
            box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
            output_dir=tmp_path / "poses",
            covalent_residue="A:797",
            ligand_meta={"lig1": {"warhead": "acrylamide"}},
        )

    assert isinstance(df, pd.DataFrame)
    assert bool(df.iloc[0]["success"]) is True
    assert df.iloc[0]["docking_mode"] == "covalent"
    assert df.iloc[0]["docking_mode_used"] == "FLEX"


def test_virtual_screening_covalent_merge_dedupes_by_ligand_name(tmp_path) -> None:
    """P1-006 regression: re-docking an already-docked ligand must not duplicate rows."""
    conjugate = tmp_path / "lig1_covalent.pdbqt"
    conjugate.write_text("REMARK conj\n", encoding="utf-8")
    receptor = tmp_path / "rec.pdbqt"
    receptor.write_text("REMARK rec\n", encoding="utf-8")

    out_dir = tmp_path / "poses"
    out_dir.mkdir()
    csv_path = out_dir / "TargetA_screening_results.csv"
    pd.DataFrame(
        [
            {"ligand_name": "lig1", "best_affinity": -5.0, "docking_mode": "covalent"},
            {"ligand_name": "lig_old", "best_affinity": -6.0, "docking_mode": "covalent"},
        ]
    ).to_csv(csv_path, index=False)

    fake_result = DockingResult(
        ligand_name="lig1",
        target_name="TargetA",
        best_affinity=-9.5,
        all_affinities=[-9.5],
        docked_pdbqt=str(tmp_path / "out.pdbqt"),
        success=True,
        runtime_seconds=1.0,
        scoring_engine="vina_covalent",
    )

    with patch(
        "docking_pro.pipeline.covalent_engine.run_covalent_vina_docking",
        return_value=fake_result,
    ):
        df = virtual_screening_covalent(
            conjugate_paths={"lig1": conjugate},
            receptor_pdbqt=str(receptor),
            target_name="TargetA",
            box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
            output_dir=out_dir,
            covalent_residue="A:797",
            ligand_meta={"lig1": {"warhead": "acrylamide"}},
        )

    assert sorted(df["ligand_name"]) == ["lig1", "lig_old"]
    assert float(df.loc[df["ligand_name"] == "lig1", "best_affinity"].iloc[0]) == -9.5


def test_virtual_screening_covalent_merge_preserves_history_on_corrupt_csv(tmp_path) -> None:
    """P1-006 area: unreadable CSV must be preserved as .corrupt, not silently discarded."""
    conjugate = tmp_path / "lig1_covalent.pdbqt"
    conjugate.write_text("REMARK conj\n", encoding="utf-8")
    receptor = tmp_path / "rec.pdbqt"
    receptor.write_text("REMARK rec\n", encoding="utf-8")

    out_dir = tmp_path / "poses"
    out_dir.mkdir()
    csv_path = out_dir / "TargetA_screening_results.csv"
    csv_path.write_text("ligand_name,best_affinity\na,1\nb,2,3,4,5\n", encoding="utf-8")

    fake_result = DockingResult(
        ligand_name="lig1",
        target_name="TargetA",
        best_affinity=-9.5,
        all_affinities=[-9.5],
        docked_pdbqt=str(tmp_path / "out.pdbqt"),
        success=True,
        runtime_seconds=1.0,
        scoring_engine="vina_covalent",
    )

    with patch(
        "docking_pro.pipeline.covalent_engine.run_covalent_vina_docking",
        return_value=fake_result,
    ):
        df = virtual_screening_covalent(
            conjugate_paths={"lig1": conjugate},
            receptor_pdbqt=str(receptor),
            target_name="TargetA",
            box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
            output_dir=out_dir,
            covalent_residue="A:797",
            ligand_meta={"lig1": {"warhead": "acrylamide"}},
        )

    assert list(df["ligand_name"]) == ["lig1"]
    assert (out_dir / (csv_path.name + ".corrupt")).is_file()
