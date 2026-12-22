"""09#1: the native-ligand residue name must not reach the ChimeraX script unchecked.

The exported ``<compound>_load.cxc`` is a script the route's own caption tells a
user to open, and ChimeraX separates commands on newlines. A residue name
carrying a newline therefore turns into extra ChimeraX commands.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.shared.residue_names import is_valid_pdb_resname
from docking_pro.viz.chimerax_export import _cxc_safe_path, generate_universal_cxc


@pytest.mark.parametrize("value", ["LIG", "STI", "MK1", "ZZZ", "A", "1", "HOH", "zn"])
def test_real_residue_names_are_accepted(value: str) -> None:
    assert is_valid_pdb_resname(value)


@pytest.mark.parametrize(
    "value",
    [
        "LIG\nopen /tmp/payload.py",  # the reported form
        "LIG\r\nopen payload.py",
        "LIG open payload.py",  # a space already starts a new argument
        "LIG;open payload.py",
        'LIG"',
        "NOPE",  # 4 characters cannot match a PDB residue-name field
        "",
        None,
        3,
    ],
)
def test_names_that_are_not_residue_names_are_rejected(value: object) -> None:
    assert not is_valid_pdb_resname(value)


def _write_script(tmp_path: Path, resname: str) -> list[str]:
    out = tmp_path / "cmpd_load.cxc"
    generate_universal_cxc(
        receptor_pdb_rel="receptor.pdb",
        docked_pose_rel="pose.pdb",
        output_cxc_path=out,
        raw_crystal_rel="crystal.pdb",
        native_resname=resname,
    )
    return out.read_text(encoding="utf-8").splitlines()


def test_valid_resname_still_writes_the_native_reference_block(tmp_path: Path) -> None:
    lines = _write_script(tmp_path, "STI")
    assert 'open "crystal.pdb"' in lines
    assert "show #3:STI" in lines


def test_newline_in_resname_does_not_become_a_chimerax_command(tmp_path: Path) -> None:
    lines = _write_script(tmp_path, "LIG\nopen /tmp/payload.py")

    # The injected command must not appear as a line of its own, and the
    # reference block must be dropped rather than written with a broken spec.
    assert not any(line.strip().startswith("open /tmp/payload.py") for line in lines)
    assert not any("payload.py" in line for line in lines)
    assert not any(line.startswith("show #3:") for line in lines)
    assert 'open "crystal.pdb"' not in lines
    assert "# Native crystal reference omitted: invalid native_ligand_resname" in lines


def test_omission_note_does_not_echo_the_rejected_name(tmp_path: Path) -> None:
    """A comment carrying the value would re-introduce the newline."""
    lines = _write_script(tmp_path, "LIG\necho surprise")
    assert not any("surprise" in line for line in lines)


def test_the_rest_of_the_script_is_unaffected(tmp_path: Path) -> None:
    lines = _write_script(tmp_path, "LIG\nopen payload.py")
    assert 'open "receptor.pdb"' in lines
    assert 'open "pose.pdb"' in lines
    assert "hbonds #1 restrict #2 color #f1c40f lineWidth 2.5" in lines


@pytest.mark.parametrize("bad", ['pose".pdb', "pose\n.pdb", "pose\r.pdb"])
def test_paths_carrying_a_quote_or_newline_are_refused(bad: str) -> None:
    with pytest.raises(ValueError):
        _cxc_safe_path(bad)


def test_ordinary_paths_pass_through_unchanged() -> None:
    assert _cxc_safe_path("../clean/receptor A.pdb") == "../clean/receptor A.pdb"
