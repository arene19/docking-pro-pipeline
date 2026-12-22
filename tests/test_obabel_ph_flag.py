"""07#8: the Open Babel protonation fallback must apply the pH it records.

`--pH` is not an Open Babel option. `obabel` keeps no whitelist for long
options: it stores an unrecognised `--name` in its general-options map under
that name, and `OBMol::DoTransformations` only ever looks up the single-letter
keys "p" and "h". So `--pH 7.4` was accepted with no error and no non-zero exit,
and nothing read it. What remained was `-h`, which adds hydrogens in their
neutral form - the wrong charge states for Asp, Glu, Lys and His - while the
prep record and the manifest asserted that pH 7.40 had been applied.

`-h` also cannot simply be left in place beside `-p`: Open Babel applies `-h`
first and then skips `-p`, warning but not failing.

Open Babel is not installed here, so these tests assert the command that is
built and the record that is written, not the chemistry of a real conversion.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from docking_pro.pipeline import protein_prep


def _fallback_command(tmp_path: Path, pH: float = 7.4, text: str = "ATOM\n") -> list:
    """Run the OpenBabel fallback with PDBFixer unavailable; return its argv."""
    input_pdb = tmp_path / "in.pdb"
    input_pdb.write_text(text, encoding="utf-8")
    output_pdb = tmp_path / "out.pdb"

    ok = MagicMock(returncode=0)
    with patch.dict("sys.modules", {"pdbfixer": None, "openmm.app": None}):
        with patch.object(protein_prep.subprocess, "run", return_value=ok) as mock_run:
            protein_prep.add_hydrogens_pdbfixer(input_pdb, output_pdb, pH=pH)
    return list(mock_run.call_args[0][0])


def test_the_command_uses_the_option_open_babel_actually_has(tmp_path: Path) -> None:
    cmd = _fallback_command(tmp_path)

    assert "--pH" not in cmd, "--pH is not an Open Babel option; it is silently ignored"
    assert "-p" in cmd
    assert cmd[cmd.index("-p") + 1] == "7.40"


def test_neutral_hydrogen_flag_is_not_passed_alongside(tmp_path: Path) -> None:
    """With both set, Open Babel runs -h and skips -p with only a warning."""
    cmd = _fallback_command(tmp_path)
    assert "-h" not in cmd


@pytest.mark.parametrize("pH", [5.0, 7.4, 8.25])
def test_the_requested_ph_is_the_one_passed(tmp_path: Path, pH: float) -> None:
    cmd = _fallback_command(tmp_path, pH=pH)
    assert cmd[cmd.index("-p") + 1] == f"{pH:.2f}"


def test_the_heterogen_stripping_path_passes_the_ph_too(tmp_path: Path) -> None:
    """The second call site took the same wrong flag."""
    cmd = _fallback_command(
        tmp_path,
        text=(
            "ATOM      1  CA  ALA A   1      10.000  10.000  10.000  1.00 20.00           C\n"
            "HETATM    2 ZN   ZN  A 200      15.000  15.000  15.000  1.00 20.00          ZN\n"
            "END\n"
        ),
    )
    assert str(cmd[1]).endswith("_obabel_input.pdb"), "expected the staging path"
    assert "--pH" not in cmd
    assert "-p" in cmd and cmd[cmd.index("-p") + 1] == "7.40"


# --------------------------------------------------------------------------
# the manifest


class _Record:
    def __init__(self) -> None:
        self.notes: list[str] = []
        self.protonation_engine = ""
        self.missing_residues_modelled: list = []
        self.missing_side_chains_completed: list = []


def _run_fallback_with_record(tmp_path: Path, run_result) -> _Record:
    input_pdb = tmp_path / "in.pdb"
    input_pdb.write_text("ATOM\n", encoding="utf-8")
    record = _Record()
    with patch.dict("sys.modules", {"pdbfixer": None, "openmm.app": None}):
        with patch.object(protein_prep.subprocess, "run", side_effect=run_result):
            protein_prep.add_hydrogens_pdbfixer(
                input_pdb, tmp_path / "out.pdb", pH=7.4, record=record
            )
    return record


def test_the_record_says_which_tool_and_which_ph(tmp_path: Path) -> None:
    record = _run_fallback_with_record(tmp_path, lambda *a, **k: MagicMock(returncode=0))

    assert record.protonation_engine == "openbabel"
    note = " ".join(record.notes)
    assert "OpenBabel" in note
    assert "7.40" in note


def test_a_failed_conversion_leaves_no_ph_claim_in_the_record(tmp_path: Path) -> None:
    """The note used to be appended before the command ran."""
    def explode(*args, **kwargs):
        raise RuntimeError("obabel failed")

    input_pdb = tmp_path / "in.pdb"
    input_pdb.write_text("ATOM\n", encoding="utf-8")
    record = _Record()

    with patch.dict("sys.modules", {"pdbfixer": None, "openmm.app": None}):
        with patch.object(protein_prep.subprocess, "run", side_effect=explode):
            with pytest.raises(Exception):
                protein_prep.add_hydrogens_pdbfixer(
                    input_pdb, tmp_path / "out.pdb", pH=7.4, record=record
                )

    assert not any("pH 7.40" in n for n in record.notes), (
        f"the record claims a protonation that never ran: {record.notes}"
    )


# --------------------------------------------------------------------------
# pH validation


@pytest.mark.parametrize("good", [0.0, 7.0, 7.4, 14.0, "7.4"])
def test_a_usable_ph_is_accepted(good: object) -> None:
    assert protein_prep._validated_ph(good) == float(good)


@pytest.mark.parametrize("bad", ["abc", None, float("nan"), float("inf"), -1.0, 15.0])
def test_an_unusable_ph_fails_loudly(bad: object) -> None:
    """Open Babel reads this with strtod, which turns junk into 0.0 in silence."""
    with pytest.raises(ValueError):
        protein_prep._validated_ph(bad)
