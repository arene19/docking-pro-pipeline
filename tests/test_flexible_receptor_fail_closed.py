"""Tests for flexible receptor fail-closed behavior."""

from __future__ import annotations

from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

import pytest

from docking_pro.pipeline.docking_engine import prepare_flexible_receptor


@pytest.fixture
def flex_prep_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    receptor_pdb = tmp_path / "proteins" / "protonated" / "TargetA.pdb"
    receptor_pdb.parent.mkdir(parents=True)
    receptor_pdb.write_text("ATOM", encoding="utf-8")
    receptor_pdbqt = tmp_path / "pdbqt_receptors" / "TargetA.pdbqt"
    receptor_pdbqt.parent.mkdir(parents=True)
    receptor_pdbqt.write_text("REMARK receptor", encoding="utf-8")
    return str(receptor_pdb), str(receptor_pdbqt)


def test_prepare_flexible_receptor_raises_when_fail_closed(flex_prep_env) -> None:
    receptor_pdb, receptor_pdbqt = flex_prep_env
    flex_res = ["A:217"]
    failed = CompletedProcess(args=[], returncode=1, stdout="", stderr="mk_prepare failed")

    with patch("docking_pro.pipeline.docking_engine.subprocess.run", return_value=failed):
        with pytest.raises(ValueError, match="Flexible receptor prep failed"):
            prepare_flexible_receptor(
                receptor_pdb,
                receptor_pdbqt,
                "TargetA",
                flex_res_list=flex_res,
                allow_flexible_rigid_fallback=False,
            )


def test_prepare_flexible_receptor_falls_back_when_allowed(flex_prep_env) -> None:
    receptor_pdb, receptor_pdbqt = flex_prep_env
    flex_res = ["A:217"]
    failed = CompletedProcess(args=[], returncode=1, stdout="", stderr="mk_prepare failed")

    with patch("docking_pro.pipeline.docking_engine.subprocess.run", return_value=failed):
        rigid, flex = prepare_flexible_receptor(
            receptor_pdb,
            receptor_pdbqt,
            "TargetA",
            flex_res_list=flex_res,
            allow_flexible_rigid_fallback=True,
        )

    assert rigid == receptor_pdbqt
    assert flex is None


def test_prepare_flexible_receptor_builds_argument_list_without_shell(flex_prep_env) -> None:
    """P1-007 regression: command must be a list (no shell=True) with one token per flex residue."""
    receptor_pdb, receptor_pdbqt = flex_prep_env
    flex_res = ["A:217", "A:276"]
    ok = CompletedProcess(args=[], returncode=0, stdout="", stderr="")

    with patch("docking_pro.pipeline.docking_engine.subprocess.run", return_value=ok) as mock_run:
        # returncode 0 but no rigid_output on disk -> raises, which is fine; we only
        # need to inspect how subprocess.run was invoked.
        with pytest.raises(ValueError):
            prepare_flexible_receptor(
                receptor_pdb,
                receptor_pdbqt,
                "TargetA",
                flex_res_list=flex_res,
                allow_flexible_rigid_fallback=False,
            )

    args, kwargs = mock_run.call_args
    cmd = args[0]
    assert isinstance(cmd, list), "command must be an argument list, not a shell string"
    assert "shell" not in kwargs or kwargs["shell"] is not True
    assert cmd[0] == "mk_prepare_receptor.py"
    assert cmd.count("-f") == len(flex_res)
    for res in flex_res:
        assert res in cmd


def test_prepare_flexible_receptor_uses_cache_when_outputs_exist(flex_prep_env, tmp_path) -> None:
    receptor_pdb, receptor_pdbqt = flex_prep_env
    flex_res = ["A:217"]
    cache_dir = tmp_path / "results" / "pdbqt_receptors"
    cache_dir.mkdir(parents=True)
    pdb_name = Path(receptor_pdb).stem
    from docking_pro.pipeline.docking_engine import _flex_cache_key

    flex_key = _flex_cache_key(receptor_pdb, flex_res)
    rigid_cached = cache_dir / f"{pdb_name}_{flex_key}_rigid.pdbqt"
    flex_cached = cache_dir / f"{pdb_name}_{flex_key}_flex.pdbqt"
    rigid_cached.write_text("RIGID", encoding="utf-8")
    flex_cached.write_text("BEGIN_RES UNK A 217\nEND_RES UNK A 217\n", encoding="utf-8")

    with patch("docking_pro.pipeline.docking_engine.subprocess.run") as mock_run:
        rigid, flex = prepare_flexible_receptor(
            receptor_pdb,
            receptor_pdbqt,
            "TargetA",
            flex_res_list=flex_res,
            allow_flexible_rigid_fallback=False,
        )

    mock_run.assert_not_called()
    assert rigid == str(rigid_cached)
    assert flex == str(flex_cached)


def test_prepare_flexible_receptor_copies_unhashed_meeko_output(flex_prep_env, tmp_path) -> None:
    receptor_pdb, receptor_pdbqt = flex_prep_env
    flex_res = ["A:217", "A:276"]

    def fake_run(cmd, **_kwargs):
        out = Path(cmd[cmd.index("-o") + 1])
        Path(f"{out}_rigid.pdbqt").write_text("RIGID", encoding="utf-8")
        Path(f"{out}_flex.pdbqt").write_text(
            "BEGIN_RES UNK A 217\nEND_RES UNK A 217\n"
            "BEGIN_RES UNK A 276\nEND_RES UNK A 276\n",
            encoding="utf-8",
        )
        return CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    with patch("docking_pro.pipeline.docking_engine.subprocess.run", side_effect=fake_run):
        rigid, flex = prepare_flexible_receptor(
            receptor_pdb,
            receptor_pdbqt,
            "TargetA",
            flex_res_list=flex_res,
            allow_flexible_rigid_fallback=False,
        )

    from docking_pro.pipeline.docking_engine import _flex_cache_key

    flex_key = _flex_cache_key(receptor_pdb, flex_res)
    pdb_name = Path(receptor_pdb).stem
    expected_rigid = tmp_path / "results" / "pdbqt_receptors" / f"{pdb_name}_{flex_key}_rigid.pdbqt"
    expected_flex = tmp_path / "results" / "pdbqt_receptors" / f"{pdb_name}_{flex_key}_flex.pdbqt"
    assert Path(rigid) == expected_rigid
    assert Path(flex) == expected_flex
    assert expected_rigid.read_text(encoding="utf-8") == "RIGID"
    assert "BEGIN_RES UNK A 217" in expected_flex.read_text(encoding="utf-8")
    assert "BEGIN_RES UNK A 276" in expected_flex.read_text(encoding="utf-8")


def test_prepare_flexible_receptor_omitted_all_residues_falls_back(flex_prep_env) -> None:
    receptor_pdb, receptor_pdbqt = flex_prep_env
    flex_res = ["A:269", "A:272"]

    def fake_run(cmd, **_kwargs):
        out = Path(cmd[cmd.index("-o") + 1])
        Path(f"{out}_rigid.pdbqt").write_text("RIGID", encoding="utf-8")
        return CompletedProcess(
            args=cmd,
            returncode=0,
            stdout="",
            stderr="flexible residue A:269 has no movable atoms, omitting from flexres PDBQT",
        )

    with patch("docking_pro.pipeline.docking_engine.subprocess.run", side_effect=fake_run):
        rigid, flex = prepare_flexible_receptor(
            receptor_pdb,
            receptor_pdbqt,
            "TargetA",
            flex_res_list=flex_res,
            allow_flexible_rigid_fallback=True,
        )

    assert rigid == receptor_pdbqt
    assert flex is None


def test_prepare_flexible_receptor_rejects_flex_file_without_begin_res(flex_prep_env, tmp_path) -> None:
    receptor_pdb, receptor_pdbqt = flex_prep_env
    flex_res = ["A:217"]
    cache_dir = tmp_path / "results" / "pdbqt_receptors"
    cache_dir.mkdir(parents=True)
    pdb_name = Path(receptor_pdb).stem
    from docking_pro.pipeline.docking_engine import _flex_cache_key

    flex_key = _flex_cache_key(receptor_pdb, flex_res)
    (cache_dir / f"{pdb_name}_{flex_key}_rigid.pdbqt").write_text("RIGID", encoding="utf-8")
    (cache_dir / f"{pdb_name}_{flex_key}_flex.pdbqt").write_text("FLEX", encoding="utf-8")

    with pytest.raises(ValueError, match=r"A:217"):
        prepare_flexible_receptor(
            receptor_pdb,
            receptor_pdbqt,
            "TargetA",
            flex_res_list=flex_res,
            allow_flexible_rigid_fallback=False,
        )
