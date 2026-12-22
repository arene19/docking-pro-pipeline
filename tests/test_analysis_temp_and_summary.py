"""08#8 and 08#9: PLIP temp-file isolation, and a failed ligand in the summary.

08#8 - `_run_plip_analysis_impl` named its scratch files from a prefix shared by
any two ligands whose stems agree up to the first underscore, and cleaned up
with a glob built from that same prefix, so one call deleted another's poses.

08#9 - `generate_summary_report` crashed on a screening row that carries no
numeric score instead of reporting that ligand as failed.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from docking_pro.pipeline import analysis as analysis_mod
from docking_pro.pipeline.analysis import generate_summary_report


# --------------------------------------------------------------------------
# 08#8


def _fake_pdbqt(tmp_path: Path, stem: str) -> Path:
    path = tmp_path / f"{stem}.pdbqt"
    path.write_text(
        "MODEL 1\n"
        "ATOM      1  C   LIG A 001      11.000  12.000  13.000  1.00  0.00     C\n"
        "ENDMDL\n",
        encoding="utf-8",
    )
    return path


def _run_capturing_paths(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    pdbqt: Path,
    results_dir: Path,
) -> list[Path]:
    """Run the PLIP helper far enough to see which scratch paths it uses.

    ``rel`` is redirected at the module so ``rel("results", ...)`` lands in
    ``results_dir``; without that the scratch paths go to the real station
    folder and every assertion below is vacuous.
    """
    seen: list[Path] = []

    def fake_rel(*parts: str) -> Path:
        if parts and parts[0] == "results":
            return results_dir.joinpath(*parts[1:])
        return tmp_path.joinpath(*parts)

    monkeypatch.setattr(analysis_mod, "rel", fake_rel)

    def fake_model_to_pdb(src, dest, model_index=0):
        seen.append(Path(dest))
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_text("ATOM      1  C   LIG A 001\n", encoding="utf-8")
        return True

    def fake_analyze(receptor_pdb, ligand_pdb, complex_pdb, plip_weights=None):
        seen.append(Path(complex_pdb))
        return {"Interaction_Score": 1.0, "Num_Total_Contacts": 1}

    monkeypatch.setattr(analysis_mod, "_pdbqt_model_to_pdb", fake_model_to_pdb)
    monkeypatch.setattr(analysis_mod, "_analyze_plip_complex", fake_analyze)
    monkeypatch.setattr(analysis_mod, "_pdbqt_has_unsupported_elements", lambda *a, **k: [])

    analysis_mod._run_plip_analysis_impl(
        receptor_pdb=str(tmp_path / "receptor.pdb"),
        docked_ligand_pdbqt=str(pdbqt),
        output_csv=results_dir / "interaction_profile.csv",
    )
    return seen


def test_scratch_files_do_not_land_in_results(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    results = tmp_path / "results"
    results.mkdir()
    seen = _run_capturing_paths(monkeypatch, tmp_path, _fake_pdbqt(tmp_path, "lig_1_docked"), results)

    assert seen, "the helper never produced a pose path"
    for path in seen:
        assert results not in path.parents, f"{path} is still written into results/"


def test_two_ligands_sharing_a_prefix_get_different_scratch_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`lig_1` and `lig_2` both reduced to the prefix `lig`."""
    results = tmp_path / "results"
    results.mkdir()
    first = _run_capturing_paths(monkeypatch, tmp_path, _fake_pdbqt(tmp_path, "lig_1"), results)
    second = _run_capturing_paths(monkeypatch, tmp_path, _fake_pdbqt(tmp_path, "lig_2"), results)

    assert first and second
    assert set(first).isdisjoint(set(second)), (
        f"shared scratch paths between the two calls: {set(first) & set(second)}"
    )


def test_scratch_directory_is_removed_afterwards(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    results = tmp_path / "results"
    results.mkdir()
    seen = _run_capturing_paths(monkeypatch, tmp_path, _fake_pdbqt(tmp_path, "lig_1"), results)

    for path in seen:
        assert not path.exists(), f"{path} survived the call"
        assert not path.parent.exists(), f"{path.parent} survived the call"


def test_a_concurrent_callers_files_are_not_deleted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The old cleanup glob matched `results/temp_<prefix>_pose*.pdb`."""
    results = tmp_path / "results"
    results.mkdir()
    victim = results / "temp_lig_pose0.pdb"
    victim.write_text("another analysis's pose\n", encoding="utf-8")

    _run_capturing_paths(monkeypatch, tmp_path, _fake_pdbqt(tmp_path, "lig_2"), results)

    assert victim.exists(), "the cleanup glob still reaches another call's pose file"
    assert victim.read_text(encoding="utf-8") == "another analysis's pose\n"


# --------------------------------------------------------------------------
# 08#9


def _admet() -> pd.DataFrame:
    return pd.DataFrame(columns=["Name", "QED", "MW", "LogP", "Lipinski", "SA_Pass"])


def test_a_nan_score_was_already_reported_and_still_is(tmp_path: Path) -> None:
    """Guard against a regression: this shape never raised, and must not start."""
    screening = {
        "TargetA": pd.DataFrame(
            [
                {"ligand_name": "good_lig", "best_affinity": -9.4},
                {"ligand_name": "broken_lig", "best_affinity": np.nan, "error": "boom"},
            ]
        )
    }
    text = generate_summary_report(screening, _admet(), output_path=tmp_path / "summary.txt")
    assert "[FAIL] broken_lig" in text
    assert "-9.40" in text


def test_the_whole_report_still_lands_on_disk(tmp_path: Path) -> None:
    out = tmp_path / "summary.txt"
    screening = {"TargetA": pd.DataFrame([{"ligand_name": "broken_lig", "error": "boom"}])}
    generate_summary_report(screening, _admet(), output_path=out)

    assert out.is_file()
    assert "No successful dockings for this target" in out.read_text(encoding="utf-8")


def test_frame_with_no_score_column_at_all_reports_rather_than_raises(tmp_path: Path) -> None:
    """The trigger from the finding: the failure path writes only these two keys.

    `row.get(score_col, row.get("best_affinity"))` then returns None, and
    `np.isfinite(None)` raised TypeError out of the whole report.
    """
    screening = {
        "TargetA": pd.DataFrame([{"ligand_name": "lig", "error": "engine exited 1"}])
    }
    text = generate_summary_report(screening, _admet(), output_path=tmp_path / "s.txt")
    assert "[FAIL] lig" in text
    assert "engine exited 1" in text


@pytest.mark.parametrize("bad", ["n/a", "failed", ""])
def test_a_non_numeric_score_beside_a_good_one_reports_rather_than_raises(
    tmp_path: Path, bad: str
) -> None:
    """A non-numeric cell makes the column object dtype, which is what raised."""
    screening = {
        "TargetA": pd.DataFrame(
            [
                {"ligand_name": "good_lig", "best_affinity": -9.4},
                {"ligand_name": "bad_lig", "best_affinity": bad, "error": "x"},
            ]
        )
    }
    text = generate_summary_report(screening, _admet(), output_path=tmp_path / "s.txt")
    assert "[FAIL] bad_lig" in text
    assert "good_lig" in text
    assert "-9.40" in text


def test_a_numeric_string_score_is_still_read_as_a_score(tmp_path: Path) -> None:
    """`np.isfinite("-9.4")` raised too; coercion accepts it."""
    screening = {"TargetA": pd.DataFrame([{"ligand_name": "lig", "best_affinity": "-9.4"}])}
    text = generate_summary_report(screening, _admet(), output_path=tmp_path / "s.txt")
    assert "-9.40" in text
    assert "[FAIL]" not in text
