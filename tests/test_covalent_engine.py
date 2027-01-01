"""Tests for covalent Vina engine."""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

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


def test_run_covalent_vina_docking_never_reports_a_pose_it_did_not_get(
    tmp_path, monkeypatch
) -> None:
    """A refused search must stay ``success=False`` with an infinite affinity.

    This replaces ``test_run_covalent_vina_docking_uses_flexres_only``, which
    asserted ``set_ligand_from_file.assert_not_called()`` against a MagicMock.
    A MagicMock answers every call, so that test passed on a protocol real Vina
    refuses outright -- it pinned the defect rather than the requirement (see
    ``docs/reviews/COVALENT-VINA-PROTOCOL-2027-01-01.md``). What must never
    regress is the outcome: whatever the engine does, a run that produced no
    energies is not allowed to reach the results table as a number.
    """
    monkeypatch.setenv("_DOCKING_PRO_VINA_WORKER", "1")
    mock_vina = MagicMock()
    mock_vina.dock.side_effect = RuntimeError(
        "\n\nVina runtime error: Cannot do the global search. "
        "Ligand(s) was(ere) not initialized.\n"
    )
    receptor = tmp_path / "rec.pdbqt"
    conjugate = tmp_path / "conj.pdbqt"
    receptor.write_text("REMARK rec\n", encoding="utf-8")
    _write_tethered_conjugate(conjugate, "A:797")

    with patch("docking_pro.pipeline.covalent_engine.Vina", return_value=mock_vina):
        result = run_covalent_vina_docking(
            receptor_pdbqt=str(receptor),
            conjugate_pdbqt=str(conjugate),
            output_pdbqt=str(tmp_path / "out.pdbqt"),
            box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
            ligand_name="lig1",
            target_name="TargetA",
            num_modes=1,
            covalent_residue="A:797",
        )

    assert result.success is False
    assert result.best_affinity == float("inf")
    assert result.all_affinities == []
    assert "not initialized" in (result.error or "")


# --------------------------------------------------------------------------
# the real engine, not a stand-in
# --------------------------------------------------------------------------

#: Module-level skipping would also skip the stand-in tests, which must run
#: wherever the suite runs; only the two below need the real wheel, which is
#: installed in the container leg and not on the host.
requires_vina = pytest.mark.skipif(
    importlib.util.find_spec("vina") is None,
    reason="the vina wheel is only installed in the container leg",
)

COVALENT_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "covalent"
#: Real Meeko 0.7.1 tethered output: acrylamide_probe (C=CC(=O)Nc1ccccc1)
#: conjugated to CYS A:277 of 6WV3, ROOT = that residue's own CA, which sits
#: 0.001 A from the crystal's CA. 18 atoms, 7 torsions.
REAL_CONJUGATE = COVALENT_FIXTURES / "acrylamide_probe_CYS277_conjugate.pdbqt"
#: The same site as a rigid receptor PDBQT, 12 A around that CA, with A:277's
#: CA/CB/SG removed because the conjugate carries them -- what a tethered run
#: needs, and what the orchestrator does not currently build.
REAL_POCKET = COVALENT_FIXTURES / "6WV3_A277_pocket_carved.pdbqt"
#: The conjugate's own CA, so the box is centred where the tether is.
REAL_BOX = {"center": [-7.788, 31.177, 57.988], "size": [24.0, 24.0, 24.0]}


@requires_vina
def test_real_vina_refuses_a_flexible_residue_with_no_ligand() -> None:
    """Why the test below is expected to fail, stated against the real library.

    Measured on ``vina==1.2.7``: with the conjugate as the only flexible layer
    every entry point that could produce a number refuses, so no calling
    convention rescues the flexres-only protocol. If a future Vina lifts this,
    this test fails and the protocol becomes available.
    """
    from vina import Vina

    v = Vina(sf_name="vina", cpu=1, seed=42, verbosity=0)
    v.set_receptor(
        rigid_pdbqt_filename=str(REAL_POCKET),
        flex_pdbqt_filename=str(REAL_CONJUGATE),
    )
    v.compute_vina_maps(
        center=REAL_BOX["center"], box_size=REAL_BOX["size"], force_even_voxels=True
    )
    for call in (
        lambda: v.dock(exhaustiveness=1, n_poses=1, min_rmsd=1.0),
        lambda: v.optimize(max_steps=1),
        lambda: v.score(),
        lambda: v.randomize(),
    ):
        with pytest.raises(RuntimeError, match="not initialized"):
            call()
    # And the conjugate is not loadable as a ligand either: its BEGIN_RES tag
    # is rejected by the ligand parser.
    v2 = Vina(sf_name="vina", cpu=1, seed=42, verbosity=0)
    v2.set_receptor(rigid_pdbqt_filename=str(REAL_POCKET))
    with pytest.raises(TypeError, match="Unknown or inappropriate tag"):
        v2.set_ligand_from_file(str(REAL_CONJUGATE))


@requires_vina
@pytest.mark.xfail(
    strict=True,
    reason=(
        "covalent runs are refused in this build, and this is why: AutoDock Vina "
        "1.2.7 refuses every search entry point with a flexible residue and no "
        "ligand, and the engine Meeko documents for tethered docking "
        "(AutoDock-GPU) is not in the image. The owner chose refusal over an "
        "unbenchmarked protocol on 2027-01-01; "
        "docs/reviews/COVALENT-VINA-PROTOCOL-2027-01-01.md records that decision "
        "and the candidates it was made between. This test is the requirement, "
        "not the protocol: when an engine that can search the tether ships, it "
        "passes and the marker comes off."
    ),
)
def test_real_vina_covalent_run_returns_a_pose(tmp_path, monkeypatch) -> None:
    """A covalent run must come back with a pose and a finite score.

    The requirement a lab cares about, asserted against the real engine on a
    real Meeko conjugate -- the thing no mock can tell you. It does not pin a
    protocol: any of the candidates in the review doc satisfies it.
    """
    monkeypatch.setenv("_DOCKING_PRO_VINA_WORKER", "1")
    output = tmp_path / "acrylamide_probe_covalent_out.pdbqt"
    result = run_covalent_vina_docking(
        receptor_pdbqt=str(REAL_POCKET),
        conjugate_pdbqt=str(REAL_CONJUGATE),
        output_pdbqt=str(output),
        box_params=dict(REAL_BOX),
        ligand_name="acrylamide_probe",
        target_name="VKORC1_Human",
        exhaustiveness=1,
        num_modes=3,
        warhead="acrylamide",
        covalent_residue="A:277",
    )

    assert result.success is True, result.error
    assert math.isfinite(result.best_affinity), result.error
    assert result.all_affinities
    assert output.is_file()


@requires_vina
def test_the_real_conjugate_fixture_is_what_the_tether_check_accepts() -> None:
    """The fixtures above are a genuine tether, not a stand-in that resembles one.

    Without this, the two tests above could be passing or failing because of a
    malformed fixture rather than because of the engine.
    """
    ok, reason = verify_covalent_tether(str(REAL_CONJUGATE), "A:277")
    assert ok, reason
    wrong_ok, wrong_reason = verify_covalent_tether(str(REAL_CONJUGATE), "A:123")
    assert not wrong_ok
    assert "does not match" in wrong_reason
    text = REAL_CONJUGATE.read_text(encoding="utf-8")
    assert "BEGIN_RES CYS A 277" in text
    # The ROOT is the residue's own CA: that is what anchors the conjugate.
    root = text.split("ROOT", 1)[1].split("ENDROOT", 1)[0].strip().splitlines()
    assert len(root) == 1 and root[0][12:16].strip() == "CA", root
    # The carved receptor must not also carry the atoms the conjugate brings.
    pocket = REAL_POCKET.read_text(encoding="utf-8")
    present = {
        line[12:16].strip()
        for line in pocket.splitlines()
        if line.startswith(("ATOM", "HETATM"))
        and line[21:22] == "A"
        and line[22:26].strip() == "277"
    }
    assert present == {"N", "HN", "C", "O"}, present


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
