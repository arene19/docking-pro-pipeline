"""The first-class "keep metals and cofactors" receptor-prep option.

The behaviour itself is not new — the validation benchmark has reached it
through ``--keep-ions`` / ``--keep-cofactors`` since those flags existed, by
setting ``prep_ions`` and ``prep_cofactors`` by hand. What is new is that it is
one named switch, reachable from the API and the Setup UI, so docking a
metalloprotein into a pocket that still has its metal is a choice a user can
make rather than a thing they have to know to assemble.

The thing these tests mostly guard is that **the default did not move**. A
change here that silently started retaining heterogens would alter every
existing project's receptor without anyone asking for it, and the published
redocking numbers in ``docs/VALIDATION.md`` were measured on the old default.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.pipeline.prep_policy import (
    KEEP_METALS_AND_COFACTORS_KEY,
    ReceptorPrepPolicy,
    ReceptorPrepRecord,
    classify_heteroresidue,
)
from docking_pro.pipeline.protein_prep import (
    KEEP_METALS_AND_COFACTORS_HELP,
    KEEP_METALS_AND_COFACTORS_LABEL,
    clean_protein,
    keep_metals_and_cofactors_overrides,
)

#: A minimal receptor with one residue, a catalytic zinc, a crystallographic
#: water and a glycerol cryoprotectant — one of each prep-policy category.
RECEPTOR_PDB = """ATOM      1  N   ALA A   1      10.000  10.000  10.000  1.00 20.00           N
ATOM      2  CA  ALA A   1      11.000  10.000  10.000  1.00 20.00           C
ATOM      3  C   ALA A   1      12.000  10.000  10.000  1.00 20.00           C
ATOM      4  O   ALA A   1      13.000  10.000  10.000  1.00 20.00           O
ATOM      5  CB  ALA A   1      11.000  11.000  10.000  1.00 20.00           C
HETATM    6 ZN    ZN A 101      11.500  12.000  10.000  1.00 15.00          ZN
HETATM    7  O   HOH A 201      15.000  15.000  15.000  1.00 30.00           O
HETATM    8  C1  GOL A 301      18.000  18.000  18.000  1.00 40.00           C
END
"""


@pytest.fixture
def receptor(tmp_path: Path) -> Path:
    path = tmp_path / "metalloprotein.pdb"
    path.write_text(RECEPTOR_PDB, encoding="utf-8")
    return path


def _resnames(pdb_path: str | Path) -> set[str]:
    return {
        line[17:20].strip().upper()
        for line in Path(pdb_path).read_text(encoding="utf-8").splitlines()
        if line.startswith(("ATOM", "HETATM"))
    }


# ---------------------------------------------------------------------------
# Policy resolution.
# ---------------------------------------------------------------------------


def test_the_default_still_removes_metals_and_cofactors() -> None:
    policy = ReceptorPrepPolicy.from_config({}, {})
    assert policy.ions == "remove"
    assert policy.cofactors == "remove"
    assert policy.keeps_any_heterogen is False


def test_the_switch_keeps_ions_and_cofactors() -> None:
    policy = ReceptorPrepPolicy.from_config({KEEP_METALS_AND_COFACTORS_KEY: True}, {})
    assert policy.ions == "keep"
    assert policy.cofactors == "keep"


def test_the_switch_does_not_keep_waters() -> None:
    """Waters are a separate decision, and the switch must not make it."""
    policy = ReceptorPrepPolicy.from_config({KEEP_METALS_AND_COFACTORS_KEY: True}, {})
    assert policy.waters == "remove"


def test_an_explicit_dropdown_still_wins_over_the_switch() -> None:
    """Somebody who set prep_ions=remove alongside the switch meant it.

    Letting the one-switch form override the per-category keys would make the
    finer control a lie, which is worse than not having it.
    """
    policy = ReceptorPrepPolicy.from_config(
        {KEEP_METALS_AND_COFACTORS_KEY: True, "prep_ions": "remove"}, {}
    )
    assert policy.ions == "remove"
    assert policy.cofactors == "keep"


def test_the_switch_set_false_is_not_the_same_as_unset() -> None:
    """False must not fall through to a workflow default that says keep."""
    policy = ReceptorPrepPolicy.from_config(
        {KEEP_METALS_AND_COFACTORS_KEY: False}, {"prep_ions": "keep"}
    )
    assert policy.ions == "keep", "an explicit workflow prep_ions still applies"
    unset = ReceptorPrepPolicy.from_config({}, {KEEP_METALS_AND_COFACTORS_KEY: True})
    assert unset.ions == "keep", "the switch resolves at workflow level too"


@pytest.mark.parametrize("raw", [True, "true", "yes", "1", "keep", "on"])
def test_truthy_spellings_all_turn_the_switch_on(raw) -> None:
    policy = ReceptorPrepPolicy.from_config({KEEP_METALS_AND_COFACTORS_KEY: raw}, {})
    assert policy.ions == "keep"


@pytest.mark.parametrize("raw", [False, "false", "no", "0", "off"])
def test_falsy_spellings_leave_the_default_alone(raw) -> None:
    policy = ReceptorPrepPolicy.from_config({KEEP_METALS_AND_COFACTORS_KEY: raw}, {})
    assert policy.ions == "remove"
    assert policy.cofactors == "remove"


def test_the_switch_expands_to_the_same_keys_the_benchmark_script_sets() -> None:
    """One definition of what "keep metals and cofactors" means."""
    assert keep_metals_and_cofactors_overrides() == {
        "prep_ions": "keep",
        "prep_cofactors": "keep",
    }


# ---------------------------------------------------------------------------
# What actually reaches the prepared structure.
# ---------------------------------------------------------------------------


def test_default_prep_removes_the_metal(receptor: Path) -> None:
    record = ReceptorPrepRecord(policy=ReceptorPrepPolicy.from_config({}, {}))
    out = clean_protein(
        str(receptor), policy=record.policy, record=record, output_dir=receptor.parent
    )
    names = _resnames(out)
    assert "ALA" in names
    assert "ZN" not in names, "the shipped default must keep stripping heterogens"
    assert "HOH" not in names
    assert "GOL" not in names
    assert "ZN" in record.ions_removed


def test_keep_metals_prep_retains_the_metal(receptor: Path) -> None:
    policy = ReceptorPrepPolicy.from_config({KEEP_METALS_AND_COFACTORS_KEY: True}, {})
    record = ReceptorPrepRecord(policy=policy)
    out = clean_protein(
        str(receptor),
        policy=policy,
        record=record,
        output_suffix="keepmetals",
        output_dir=receptor.parent,
    )
    names = _resnames(out)
    assert "ZN" in names, "the whole point of the option"
    assert "ALA" in names
    # Buffers have no knob and are still removed; waters are not part of this
    # switch, so they go too.
    assert "GOL" not in names
    assert "HOH" not in names
    assert "ZN" in record.ions_kept
    assert "GOL" in record.buffers_removed


def test_glycerol_is_a_buffer_and_zinc_is_an_ion() -> None:
    """Guards the classification the two tests above rest on."""
    assert classify_heteroresidue("ZN") == "ion"
    assert classify_heteroresidue("GOL") == "buffer"
    assert classify_heteroresidue("HOH") == "water"


def test_the_prepared_structure_is_recorded_either_way(receptor: Path) -> None:
    """A reviewer must be able to tell which receptor produced a result."""
    for keep in (False, True):
        policy = ReceptorPrepPolicy.from_config({KEEP_METALS_AND_COFACTORS_KEY: keep}, {})
        record = ReceptorPrepRecord(policy=policy)
        clean_protein(
            str(receptor),
            policy=policy,
            record=record,
            output_suffix=f"keep{keep}",
            output_dir=receptor.parent,
        )
        payload = record.as_dict()
        assert payload["policy"]["ions"] == ("keep" if keep else "remove")
        assert ("ZN" in payload["ions_kept"]) is keep
        assert ("ZN" in payload["ions_removed"]) is (not keep)


# ---------------------------------------------------------------------------
# The UI copy, which is what a user actually reads.
# ---------------------------------------------------------------------------


def test_the_option_is_labelled_and_explained() -> None:
    assert KEEP_METALS_AND_COFACTORS_LABEL == "Keep metals and cofactors"
    assert "metalloprotein" in KEEP_METALS_AND_COFACTORS_HELP
    assert "wrong pocket" in KEEP_METALS_AND_COFACTORS_HELP


def test_the_setup_ui_offers_the_switch() -> None:
    """The option has to be reachable, not merely implemented."""
    repo_root = Path(__file__).resolve().parents[1]
    setup_page = (repo_root / "web" / "src" / "pages" / "SetupPage.tsx").read_text(
        encoding="utf-8"
    )
    assert KEEP_METALS_AND_COFACTORS_KEY in setup_page
    assert KEEP_METALS_AND_COFACTORS_LABEL in setup_page
    api_client = (repo_root / "web" / "src" / "api.ts").read_text(encoding="utf-8")
    assert KEEP_METALS_AND_COFACTORS_KEY in api_client
