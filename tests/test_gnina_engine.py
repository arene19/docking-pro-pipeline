"""Tests for GNINA CLI docking engine."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from docking_pro.pipeline import gnina_engine


@pytest.fixture(autouse=True)
def _gnina_edition_available(monkeypatch):
    """These tests exercise GNINA's own logic, as in the GPU edition.

    The CPU-edition refusal is covered in tests/test_gnina_gpu_only.py.
    """
    monkeypatch.setattr(gnina_engine, "require_gnina_available", lambda: None)


SAMPLE_GNINA_LOG = """
mode |  affinity  |  intramol  |  CNNscore  |  CNNaffinity
-----+------------+------------+------------+-------------
   1       -8.50        -0.12       0.842         -9.10
   2       -7.90        -0.08       0.701         -8.20
Affinity: -8.50 (kcal/mol)
CNNscore: 0.842
CNNaffinity: -9.10 (kcal/mol)
"""


def test_parse_gnina_log_extracts_scores() -> None:
    aff, cnn, cnn_aff = gnina_engine.parse_gnina_log(SAMPLE_GNINA_LOG)
    assert aff == [-8.50, -7.90]
    assert cnn == [0.842, 0.701]
    assert cnn_aff == [-9.10, -8.20]


# 07#6. No real ``--cnn_scoring none`` GNINA log is available in the repo (GNINA ships
# only in the GPU image), so these tables are hand-written from the documented layouts
# and are NOT captured output. They cover the failure mode, not GNINA's exact format.
THREE_COLUMN_TABLE = """
mode |  affinity  |  intramol
-----+------------+------------
   1       -8.50        -0.12
   2       -7.90        -0.08
"""

VINA_STYLE_TABLE = """
mode |  affinity  | dist from best mode
     | (kcal/mol) | rmsd l.b.| rmsd u.b.
-----+------------+----------+----------
   1       -8.50      0.000      0.000
   2       -7.90      1.200      2.300
Using random seed: 1234
"""


@pytest.mark.parametrize("table", [THREE_COLUMN_TABLE, VINA_STYLE_TABLE])
def test_parse_gnina_log_short_table_is_not_read_across_rows(table: str) -> None:
    """A row with fewer than 5 columns must not borrow numbers from the next row."""
    aff, cnn, cnn_aff = gnina_engine.parse_gnina_log(table)
    assert aff == [-8.50, -7.90]
    assert cnn == []
    assert cnn_aff == []


def test_short_table_scores_best_affinity_and_no_cnn_affinity(tmp_path: Path) -> None:
    """Vina-only results keep a real best_affinity and no bogus CNN affinity.

    ``best_cnn_affinity`` being set is what sends the screening CSV down the
    CNN-affinity (descending) sort, so it has to stay unset here.
    """
    result = gnina_engine.DockingResult(
        ligand_name="lig", target_name="tgt", best_affinity=0.0
    )
    aff, cnn, cnn_aff = gnina_engine.parse_gnina_log(THREE_COLUMN_TABLE)
    gnina_engine._apply_gnina_scores(
        result, aff, cnn, cnn_aff, 99.0, str(tmp_path / "missing.pdbqt")
    )
    assert result.best_affinity == -8.50
    assert result.best_cnn_score is None
    assert result.best_cnn_affinity is None


def test_parse_gnina_log_ignores_bare_integer_lines() -> None:
    log = "Using 4 threads\n   12    34\n" + THREE_COLUMN_TABLE
    aff, _, _ = gnina_engine.parse_gnina_log(log)
    assert aff == [-8.50, -7.90]


def test_build_gnina_command_includes_box_and_cnn_flags() -> None:
    with patch.object(gnina_engine, "gnina_binary", return_value="/usr/local/bin/gnina"):
        with patch.object(gnina_engine, "gnina_runtime_flags", return_value=["--no_gpu"]):
            cmd = gnina_engine.build_gnina_command(
                receptor_pdbqt="/rec.pdbqt",
                ligand_pdbqt="/lig.pdbqt",
                output_pdbqt="/out.pdbqt",
                box_params={"center": [1.0, 2.0, 3.0], "size": [20.0, 20.0, 20.0]},
                exhaustiveness=16,
                num_modes=9,
                min_rmsd=1.0,
                seed=42,
                cnn_scoring="rescore",
                cnn_model=None,
                receptor_flex=None,
                n_cpu=4,
            )
    assert cmd[0] == "/usr/local/bin/gnina"
    assert "--cnn_scoring" in cmd and "rescore" in cmd
    assert "--min_rmsd_filter" in cmd and "1.0" in cmd
    assert "--no_gpu" in cmd
    assert "--center_x" in cmd and "1.0" in cmd
    assert "--pose_sort_order" in cmd and "CNNscore" in cmd


def test_run_gnina_docking_parses_subprocess_output(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    out_file = tmp_path / "lig_target_docked.pdbqt"
    out_file.write_text("MODEL", encoding="utf-8")

    mock_proc = MagicMock()
    mock_proc.returncode = 0
    mock_proc.poll.return_value = 0
    mock_proc.communicate.return_value = (SAMPLE_GNINA_LOG, "")

    def _popen(*_args, **_kwargs):
        out_file.write_text("MODEL", encoding="utf-8")
        return mock_proc

    with patch.object(gnina_engine, "gnina_binary", return_value="/usr/local/bin/gnina"), patch.object(
        gnina_engine, "prepare_flexible_receptor", return_value=("/rec.pdbqt", None)
    ), patch.object(gnina_engine.subprocess, "Popen", side_effect=_popen):
        result = gnina_engine.run_gnina_docking(
            receptor_pdbqt="/rec.pdbqt",
            ligand_pdbqt="/lig.pdbqt",
            output_pdbqt=str(out_file),
            box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
        )

    assert result.success
    assert result.scoring_engine == "gnina"
    assert result.best_affinity == -8.50
    assert result.best_cnn_score == 0.842
    assert result.best_cnn_affinity == -9.10


def test_run_gnina_docking_requires_pro_tier(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    with pytest.raises(PermissionError):
        gnina_engine.run_gnina_docking(
            receptor_pdbqt="/rec.pdbqt",
            ligand_pdbqt="/lig.pdbqt",
            output_pdbqt="/out.pdbqt",
            box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
        )


def test_virtual_screening_gnina_merge_preserves_history_on_corrupt_csv(tmp_path: Path, monkeypatch) -> None:
    """P1-005 regression: a corrupt/unreadable CSV must not silently discard old rows."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    ligand_dir = tmp_path / "ligands"
    ligand_dir.mkdir()
    (ligand_dir / "lig_new.pdbqt").write_text("REMARK lig\n", encoding="utf-8")

    out_dir = tmp_path / "poses"
    out_dir.mkdir()
    csv_path = out_dir / "TargetA_screening_results.csv"
    csv_path.write_text("ligand_name,best_affinity\na,1\nb,2,3,4,5\n", encoding="utf-8")

    fake_result = gnina_engine.DockingResult(
        ligand_name="lig_new",
        target_name="TargetA",
        best_affinity=-7.0,
        all_affinities=[-7.0],
        docked_pdbqt=str(out_dir / "lig_new_TargetA_docked.pdbqt"),
        success=True,
        runtime_seconds=1.0,
        scoring_engine="gnina",
    )

    with patch.object(gnina_engine, "run_gnina_docking", return_value=fake_result):
        df = gnina_engine.virtual_screening_gnina(
            ligand_pdbqt_dir=str(ligand_dir),
            receptor_pdbqt="/rec.pdbqt",
            target_name="TargetA",
            box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
            output_dir=out_dir,
        )

    assert list(df["ligand_name"]) == ["lig_new"]
    assert (out_dir / (csv_path.name + ".corrupt")).is_file()


def test_virtual_screening_gnina_merge_dedupes_by_ligand_name(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    ligand_dir = tmp_path / "ligands"
    ligand_dir.mkdir()
    (ligand_dir / "lig_a.pdbqt").write_text("REMARK lig\n", encoding="utf-8")

    out_dir = tmp_path / "poses"
    out_dir.mkdir()
    csv_path = out_dir / "TargetA_screening_results.csv"
    pd.DataFrame(
        [
            {"ligand_name": "lig_a", "best_affinity": -5.0, "success": True},
            {"ligand_name": "lig_old", "best_affinity": -6.0, "success": True},
        ]
    ).to_csv(csv_path, index=False)

    fake_result = gnina_engine.DockingResult(
        ligand_name="lig_a",
        target_name="TargetA",
        best_affinity=-9.0,
        all_affinities=[-9.0],
        docked_pdbqt=str(out_dir / "lig_a_TargetA_docked.pdbqt"),
        success=True,
        runtime_seconds=1.0,
        scoring_engine="gnina",
    )

    with patch.object(gnina_engine, "run_gnina_docking", return_value=fake_result):
        df = gnina_engine.virtual_screening_gnina(
            ligand_pdbqt_dir=str(ligand_dir),
            receptor_pdbqt="/rec.pdbqt",
            target_name="TargetA",
            box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
            output_dir=out_dir,
        )

    assert sorted(df["ligand_name"]) == ["lig_a", "lig_old"]
    assert float(df.loc[df["ligand_name"] == "lig_a", "best_affinity"].iloc[0]) == -9.0


def test_virtual_screening_gnina_warns_on_param_fingerprint_mismatch(tmp_path: Path, monkeypatch) -> None:
    """GNINA additive merge must warn on parameter-fingerprint mismatch, matching Vina/covalent."""
    from docking_pro.pipeline.docking_engine import clear_run_warnings, consume_run_warnings

    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    clear_run_warnings()

    ligand_dir = tmp_path / "ligands"
    ligand_dir.mkdir()
    (ligand_dir / "lig_new.pdbqt").write_text("REMARK lig\n", encoding="utf-8")

    out_dir = tmp_path / "poses"
    out_dir.mkdir()
    csv_path = out_dir / "TargetA_screening_results.csv"
    pd.DataFrame(
        [
            {
                "ligand_name": "lig_old",
                "best_affinity": -6.0,
                "success": True,
                "param_fingerprint": "fp_old",
            },
        ]
    ).to_csv(csv_path, index=False)

    fake_result = gnina_engine.DockingResult(
        ligand_name="lig_new",
        target_name="TargetA",
        best_affinity=-7.0,
        all_affinities=[-7.0],
        docked_pdbqt=str(out_dir / "lig_new_TargetA_docked.pdbqt"),
        success=True,
        runtime_seconds=1.0,
        scoring_engine="gnina",
    )

    with patch.object(gnina_engine, "run_gnina_docking", return_value=fake_result):
        df = gnina_engine.virtual_screening_gnina(
            ligand_pdbqt_dir=str(ligand_dir),
            receptor_pdbqt="/rec.pdbqt",
            target_name="TargetA",
            box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
            output_dir=out_dir,
            param_fingerprint="fp_new",
        )

    assert "fp_new" in set(df.loc[df["ligand_name"] == "lig_new", "param_fingerprint"])
    warnings = consume_run_warnings()
    assert any("mixes parameter fingerprints" in w and "TargetA" in w for w in warnings)


def test_gnina_runtime_flags_respects_env(monkeypatch) -> None:
    monkeypatch.setenv("GNINA_GPU", "0")
    assert gnina_engine.is_gnina_gpu_mode() is False
    assert gnina_engine.gnina_runtime_flags() == ["--no_gpu"]
    monkeypatch.setenv("GNINA_GPU", "1")
    assert gnina_engine.is_gnina_gpu_mode() is True
    assert gnina_engine.gnina_runtime_flags() == []
