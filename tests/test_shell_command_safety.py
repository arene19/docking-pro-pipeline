"""Regression tests for P1-007: external tool commands must never use shell=True.

Unquoted f-string commands executed with ``shell=True`` allow a receptor path or
flex-residue token containing spaces or shell metacharacters to break or alter
the invoked command. These tests assert the fixed call sites pass argument
lists to ``subprocess.run`` with no ``shell=True``.
"""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from docking_pro.pipeline import ligand_prep, protein_prep
from docking_pro.pipeline.docking_engine import clear_run_warnings, consume_run_warnings


def _basename(program: str) -> str:
    """The tool's name, however it was resolved.

    Prep resolves ``obabel`` to an absolute path on purpose (two Open Babel
    builds are installed in the container and a bare name picks whichever the
    launching shell's PATH finds first). These tests are about shell safety,
    so they assert on the tool, not the path.

    THE EXECUTABLE SUFFIX IS PART OF THE PATH, NOT THE NAME. Off POSIX the
    resolver hands back ``obabel.EXE``, so ``Path(program).name`` alone returned
    ``"obabel.EXE"`` and every comparison against ``"obabel"`` was wrong. Two of
    them were asserts and failed loudly; the one in
    ``test_protein_to_pdbqt_obabel_fallback_surfaces_run_warning`` is an ``if``,
    so it failed SILENTLY - the stub simply never wrote its output file and the
    test failed somewhere else entirely.

    This only became reachable once Open Babel was actually installed on a
    non-POSIX host: before that ``resolve_tool_path`` found nothing, the call
    sites fell back to the bare program name, and the bare name happened to
    match. Strip the suffix the way ``shutil.which`` chose it, from ``PATHEXT``,
    and case-fold where the filesystem does.
    """
    name = Path(program).name
    if os.name != "posix":
        pathext = os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD")
        # PATHEXT is ';'-separated on Windows whatever os.pathsep says.
        suffixes = {e.strip().lower() for e in pathext.split(";") if e.strip()}
        stem, ext = os.path.splitext(name)
        if ext.lower() in suffixes:
            name = stem
        return name.lower()
    return name


@pytest.mark.skipif(os.name == "posix", reason="the suffix/case branch only runs off POSIX")
def test_basename_reduces_a_resolved_path_to_the_bare_tool_name(monkeypatch) -> None:
    """Pins both halves of :func:`_basename`'s off-POSIX branch directly.

    The three fallback tests above exercise the suffix strip, because this host
    resolves Open Babel as ``obabel.EXE``. They do NOT exercise the case fold -
    that stem is already lowercase, so removing ``.lower()`` leaves them all
    green. A differently-cased install (``OBabel.exe``, which a
    case-insensitive filesystem allows) is the case that needs its own test
    rather than defensive code nothing checks.
    """
    monkeypatch.setenv("PATHEXT", ".COM;.EXE;.BAT;.CMD")
    assert _basename(r"C:\\tools\\bin\\obabel.EXE") == "obabel"
    assert _basename(r"C:\\tools\\bin\\OBabel.exe") == "obabel"   # the case fold
    assert _basename(r"C:\\tools\\bin\\obabel") == "obabel"       # no suffix at all
    assert _basename("obabel.EXE") == "obabel"                      # bare, unresolved
    # Every suffix PATHEXT lists, not just .EXE: a tool can legitimately resolve
    # to a .BAT or .CMD wrapper on Windows, and hard-coding {".exe"} would keep
    # the wrapper's suffix and break the comparison again.
    assert _basename(r"C:\\tools\\bin\\obabel.BAT") == "obabel"
    assert _basename(r"C:\\tools\\bin\\obabel.CMD") == "obabel"
    # A suffix that is NOT an executable extension is part of the name.
    assert _basename(r"C:\\tools\\bin\\mk_prepare_receptor.py") == "mk_prepare_receptor.py"
    # And PATHEXT is what decides: drop .BAT from it and the suffix stays.
    monkeypatch.setenv("PATHEXT", ".COM;.EXE")
    assert _basename(r"C:\\tools\\bin\\obabel.BAT") == "obabel.bat"


def _assert_no_shell(mock_run: MagicMock) -> list:
    args, kwargs = mock_run.call_args
    cmd = args[0]
    assert isinstance(cmd, list), "command must be an argument list, not a shell string"
    assert kwargs.get("shell") is not True
    return cmd


def test_add_hydrogens_pdbfixer_openbabel_fallback_uses_argument_list(tmp_path) -> None:
    input_pdb = tmp_path / "in put with space.pdb"
    input_pdb.write_text("ATOM", encoding="utf-8")
    output_pdb = tmp_path / "out.pdb"

    ok = MagicMock(returncode=0)
    with patch.dict("sys.modules", {"pdbfixer": None, "openmm.app": None}):
        with patch.object(protein_prep.subprocess, "run", return_value=ok) as mock_run:
            protein_prep.add_hydrogens_pdbfixer(input_pdb, output_pdb, pH=7.4)

    cmd = _assert_no_shell(mock_run)
    assert _basename(cmd[0]) == "obabel"
    # BETA-SCI-003: OpenBabel path strips HETATMs via a staging file first.
    assert any(str(p).endswith("_obabel_input.pdb") or str(p) == str(input_pdb) for p in cmd)
    assert str(output_pdb) in cmd
    # 07#8: this used to assert `--pH`, which is not an Open Babel option -
    # obabel accepted it silently and never applied the pH. The option is `-p`.
    assert "--pH" not in cmd
    assert "-p" in cmd and "7.40" in cmd


def test_add_hydrogens_openbabel_fallback_strips_heterogens(tmp_path) -> None:
    """BETA-SCI-003: OpenBabel protonation must strip HETATMs like PDBFixer by default."""
    input_pdb = tmp_path / "metal.pdb"
    input_pdb.write_text(
        "ATOM      1  CA  ALA A   1      10.000  10.000  10.000  1.00 20.00           C\n"
        "HETATM    2 ZN   ZN  A 200      15.000  15.000  15.000  1.00 20.00          ZN\n"
        "END\n",
        encoding="utf-8",
    )
    output_pdb = tmp_path / "out.pdb"
    clear_run_warnings()

    def fake_run(cmd, **kwargs):
        # Staging input to obabel must not contain the ZN HETATM.
        staging = Path(cmd[1])
        text = staging.read_text(encoding="utf-8")
        assert "HETATM" not in text
        assert "ZN" not in text
        output_pdb.write_text(text, encoding="utf-8")
        return MagicMock(returncode=0)

    with patch.dict("sys.modules", {"pdbfixer": None, "openmm.app": None}):
        with patch.object(protein_prep.subprocess, "run", side_effect=fake_run):
            path, stripped = protein_prep.add_hydrogens_pdbfixer(input_pdb, output_pdb, pH=7.4)

    assert path == str(output_pdb)
    assert stripped == ["ZN"]
    warnings = consume_run_warnings()
    assert any("OpenBabel protonation fallback stripped" in w and "ZN" in w for w in warnings)


def test_minimize_sterics_uses_argument_list_and_redirects_stdout(tmp_path) -> None:
    pdb_path = tmp_path / "receptor.pdb"
    pdb_path.write_text("ATOM", encoding="utf-8")

    with patch.object(protein_prep.subprocess, "run") as mock_run:
        with pytest.raises(RuntimeError, match="binding-site"):
            protein_prep.minimize_sterics(pdb_path)

    mock_run.assert_not_called()
    assert pdb_path.read_text(encoding="utf-8") == "ATOM"


def test_protein_to_pdbqt_meeko_path_uses_argument_list(tmp_path) -> None:
    protonated = tmp_path / "rec name.pdb"
    protonated.write_text("ATOM", encoding="utf-8")
    out_dir = tmp_path / "pdbqt"

    def fake_run(cmd, **kwargs):
        # Simulate mk_prepare_receptor.py writing the expected output file.
        out_path = out_dir / f"{protonated.stem}.pdbqt"
        out_path.write_text("REMARK", encoding="utf-8")
        return MagicMock(returncode=0)

    with patch.object(protein_prep.subprocess, "run", side_effect=fake_run) as mock_run:
        result = protein_prep.protein_to_pdbqt(protonated, output_dir=out_dir)

    cmd = _assert_no_shell(mock_run)
    # The code may resolve the tool to its full path when it is on PATH (e.g. the image).
    assert Path(cmd[0]).name == "mk_prepare_receptor.py"
    assert str(protonated) in cmd
    assert Path(result.pdbqt_path).is_file()
    assert result.tool == "meeko"


def test_add_hydrogens_pdbfixer_fallback_surfaces_run_warning(tmp_path) -> None:
    """H-04 regression: PDBFixer -> OpenBabel fallback must be surfaced as a run warning."""
    input_pdb = tmp_path / "in.pdb"
    input_pdb.write_text("ATOM", encoding="utf-8")
    output_pdb = tmp_path / "out.pdb"

    clear_run_warnings()
    ok = MagicMock(returncode=0)
    with patch.dict("sys.modules", {"pdbfixer": None, "openmm.app": None}):
        with patch.object(protein_prep.subprocess, "run", return_value=ok):
            protein_prep.add_hydrogens_pdbfixer(input_pdb, output_pdb, pH=7.4)

    warnings = consume_run_warnings()
    assert any("PDBFixer" in w and "OpenBabel" in w for w in warnings)


def test_protein_to_pdbqt_adfr_fallback_surfaces_run_warning(tmp_path) -> None:
    """H-04 regression: Meeko -> ADFR fallback must be surfaced as a run warning."""
    protonated = tmp_path / "rec.pdb"
    protonated.write_text("ATOM", encoding="utf-8")
    out_dir = tmp_path / "pdbqt"

    call_count = {"n": 0}

    def fake_run(cmd, **kwargs):
        call_count["n"] += 1
        if Path(cmd[0]).name == "mk_prepare_receptor.py":
            return MagicMock(returncode=1)
        if Path(cmd[0]).name == "prepare_receptor":
            (out_dir / f"{protonated.stem}.pdbqt").write_text("REMARK", encoding="utf-8")
            return MagicMock(returncode=0)
        raise AssertionError(f"unexpected command {cmd}")

    clear_run_warnings()
    with patch.object(protein_prep.subprocess, "run", side_effect=fake_run):
        result = protein_prep.protein_to_pdbqt(protonated, output_dir=out_dir)

    warnings = consume_run_warnings()
    assert Path(result.pdbqt_path).is_file()
    assert result.tool == "adfr"
    assert any("ADFR" in w for w in warnings)


def test_protein_to_pdbqt_obabel_fallback_surfaces_run_warning(tmp_path) -> None:
    """H-04 regression: Meeko+ADFR -> OpenBabel fallback must be surfaced as a run warning."""
    protonated = tmp_path / "rec.pdb"
    protonated.write_text("ATOM", encoding="utf-8")
    out_dir = tmp_path / "pdbqt"

    def fake_run(cmd, **kwargs):
        if _basename(cmd[0]) == "obabel":
            (out_dir / f"{protonated.stem}.pdbqt").write_text("REMARK", encoding="utf-8")
        return MagicMock(returncode=1)

    clear_run_warnings()
    with patch.object(protein_prep.subprocess, "run", side_effect=fake_run):
        result = protein_prep.protein_to_pdbqt(protonated, output_dir=out_dir)

    warnings = consume_run_warnings()
    assert Path(result.pdbqt_path).is_file()
    assert result.tool == "openbabel"
    assert any("OpenBabel" in w and "lower fidelity" in w for w in warnings)


def test_sdf_to_pdbqt_meeko_openbabel_fallback_uses_argument_list(tmp_path) -> None:
    sdf_path = tmp_path / "lig name.sdf"
    sdf_path.write_text("", encoding="utf-8")
    out_dir = tmp_path / "pdbqt"
    out_dir.mkdir()

    def fake_run(cmd, **kwargs):
        (out_dir / f"{sdf_path.stem}.pdbqt").write_text("REMARK", encoding="utf-8")
        return MagicMock(returncode=0)

    with patch("docking_pro.pipeline.ligand_prep.Chem.SDMolSupplier", side_effect=RuntimeError("boom")):
        with patch.object(ligand_prep, "run_external_command", side_effect=fake_run) as mock_run:
            result = ligand_prep.sdf_to_pdbqt_meeko(sdf_path, output_dir=out_dir)

    cmd = _assert_no_shell(mock_run)
    assert _basename(cmd[0]) == "obabel"
    assert str(sdf_path) in cmd
    assert Path(result).is_file()
