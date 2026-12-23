"""Receptor-preparation policy: resolution, structure filtering, and recording.

Covers the explicit waters/ions/cofactors choices, the legacy
``retain_heterogens`` mapping, the pH that actually reaches the protonation
stage, and the prep record that lands in the run manifest.
"""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from docking_pro.pipeline import protein_prep
from docking_pro.pipeline.prep_policy import (
    BUFFER_RESNAMES,
    SOLVENT_RESNAMES,
    ION_RESNAMES,
    WATER_RESNAMES,
    ReceptorPrepPolicy,
    ReceptorPrepRecord,
    classify_heteroresidue,
)

# A two-residue peptide plus one water, one zinc, one glycerol and one heme —
# enough to exercise every policy category without a network fetch.
MINI_PDB = """\
ATOM      1  N   ALA A   1      11.104   6.134  -6.504  1.00 20.00           N
ATOM      2  CA  ALA A   1      11.639   6.399  -5.147  1.00 20.00           C
ATOM      3  C   ALA A   1      12.930   5.628  -4.966  1.00 20.00           C
ATOM      4  O   ALA A   1      13.671   5.858  -4.005  1.00 20.00           O
ATOM      5  CB  ALA A   1      10.636   6.056  -4.051  1.00 20.00           C
ATOM      6  N   GLY A   2      13.228   4.700  -5.880  1.00 20.00           N
ATOM      7  CA  GLY A   2      14.441   3.901  -5.830  1.00 20.00           C
ATOM      8  C   GLY A   2      14.340   2.786  -6.860  1.00 20.00           C
ATOM      9  O   GLY A   2      15.247   1.956  -6.937  1.00 20.00           O
HETATM   10 ZN    ZN A 101      18.000   6.000  -5.000  1.00 20.00          ZN
HETATM   11  C1  GOL A 102      20.000   8.000  -5.000  1.00 30.00           C
HETATM   12  O1  GOL A 102      20.800   8.900  -5.400  1.00 30.00           O
HETATM   13 FE   HEM A 103      24.000  10.000  -5.000  1.00 25.00          FE
HETATM   14  O   HOH A 201      30.000  12.000  -5.000  1.00 40.00           O
HETATM   15  O   HOH A 202      31.000  13.000  -5.000  1.00 40.00           O
END
"""


@pytest.fixture()
def mini_pdb(tmp_path: Path) -> Path:
    path = tmp_path / "mini.pdb"
    path.write_text(MINI_PDB, encoding="utf-8")
    return path


# --------------------------------------------------------------------------
# Residue classification
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("resname", "expected"),
    [
        ("HOH", "water"),
        ("WAT", "water"),
        ("ZN", "ion"),
        ("MG", "ion"),
        ("CL", "ion"),
        ("GOL", "buffer"),
        ("SO4", "buffer"),
        ("PEG", "buffer"),
        ("HEM", "cofactor"),
        ("NAD", "cofactor"),
        ("STI", "cofactor"),
    ],
)
def test_classify_heteroresidue(resname: str, expected: str) -> None:
    assert classify_heteroresidue(resname) == expected


def test_unknown_heteroresidue_is_treated_as_cofactor() -> None:
    """An unrecognised HETATM must never be silently dismissed as solvent."""
    assert classify_heteroresidue("ZZZ") == "cofactor"
    assert classify_heteroresidue("X01") == "cofactor"


def test_residue_categories_are_disjoint() -> None:
    assert not WATER_RESNAMES & ION_RESNAMES
    assert not WATER_RESNAMES & BUFFER_RESNAMES
    assert not ION_RESNAMES & BUFFER_RESNAMES


def test_legacy_solvent_set_is_not_widened() -> None:
    """The policy-free path must strip exactly what it always stripped.

    Widening this set would make metals such as Zn disappear during chain
    extraction instead of being removed (and warned about) downstream.
    """
    assert "ZN" not in SOLVENT_RESNAMES
    assert "HEM" not in SOLVENT_RESNAMES
    assert {"HOH", "GOL", "NA", "MG"} <= SOLVENT_RESNAMES


# --------------------------------------------------------------------------
# Policy resolution
# --------------------------------------------------------------------------


def test_default_policy_matches_historical_prep_behaviour() -> None:
    policy = ReceptorPrepPolicy.from_config({}, {})
    assert (policy.waters, policy.ions, policy.cofactors) == ("remove", "remove", "remove")
    assert policy.rebuild_missing_loops is True
    assert policy.complete_side_chains is True
    assert policy.ph == pytest.approx(7.4)


def test_policy_takes_ph_from_workflow() -> None:
    policy = ReceptorPrepPolicy.from_config({}, {"physiological_ph": 6.5})
    assert policy.ph == pytest.approx(6.5)


def test_receptor_prep_ph_overrides_workflow_ph() -> None:
    policy = ReceptorPrepPolicy.from_config({"prep_ph": 8.0}, {"physiological_ph": 6.5})
    assert policy.ph == pytest.approx(8.0)


def test_legacy_retain_heterogens_keeps_ions_and_cofactors_but_not_waters() -> None:
    policy = ReceptorPrepPolicy.from_config({"retain_heterogens": True}, {})
    assert policy.ions == "keep"
    assert policy.cofactors == "keep"
    assert policy.waters == "remove"
    assert policy.keeps_any_heterogen is True


def test_legacy_receptor_flag_outranks_workflow_prep_defaults() -> None:
    """A project saved before this policy existed must not lose its cofactor.

    The shipped workflow defaults say ``remove``; a receptor that explicitly
    asked to retain heterogens has to win, or upgrading the app would silently
    change that target's science.
    """
    workflow = {"prep_ions": "remove", "prep_cofactors": "remove"}
    policy = ReceptorPrepPolicy.from_config({"retain_heterogens": True}, workflow)
    assert policy.ions == "keep"
    assert policy.cofactors == "keep"


def test_explicit_receptor_keys_outrank_legacy_flag() -> None:
    policy = ReceptorPrepPolicy.from_config(
        {"retain_heterogens": True, "prep_cofactors": "remove", "prep_waters": "keep"},
        {},
    )
    assert policy.cofactors == "remove"
    assert policy.ions == "keep"  # still from the legacy flag
    assert policy.waters == "keep"


def test_workflow_prep_defaults_apply_without_legacy_flag() -> None:
    policy = ReceptorPrepPolicy.from_config({}, {"prep_ions": "keep"})
    assert policy.ions == "keep"
    assert policy.cofactors == "remove"


def test_policy_keeps_helper_follows_category() -> None:
    policy = ReceptorPrepPolicy(ions="keep", cofactors="remove", waters="remove")
    assert policy.keeps("ZN") is True
    assert policy.keeps("HEM") is False
    assert policy.keeps("HOH") is False
    # Buffers have no knob and are never kept.
    assert ReceptorPrepPolicy(cofactors="keep").keeps("GOL") is False


# --------------------------------------------------------------------------
# Structure filtering
# --------------------------------------------------------------------------


def _resnames(pdb_path: Path) -> list[str]:
    names: list[str] = []
    for line in pdb_path.read_text(encoding="utf-8").splitlines():
        if line.startswith(("ATOM", "HETATM")):
            names.append(line[17:20].strip().upper())
    return names


def test_clean_protein_without_policy_keeps_historical_behaviour(mini_pdb: Path, tmp_path: Path) -> None:
    out = Path(
        protein_prep.clean_protein(mini_pdb, chain_ids=["A"], output_dir=tmp_path / "legacy")
    )
    names = set(_resnames(out))
    assert "ALA" in names
    # Cofactors and metals were never in the flat solvent set — they survived
    # chain extraction and were removed downstream by PDBFixer instead.
    assert "HEM" in names
    assert "ZN" in names
    assert not names & {"HOH", "GOL"}


def test_clean_protein_keeps_ions_when_policy_says_keep(mini_pdb: Path, tmp_path: Path) -> None:
    policy = ReceptorPrepPolicy(ions="keep", cofactors="remove", waters="remove")
    record = ReceptorPrepRecord(policy=policy)
    out = Path(
        protein_prep.clean_protein(
            mini_pdb,
            chain_ids=["A"],
            output_dir=tmp_path / "ions",
            policy=policy,
            record=record,
        )
    )
    names = set(_resnames(out))
    assert "ZN" in names
    assert "HEM" not in names
    assert "GOL" not in names
    assert "HOH" not in names
    assert record.ions_kept == ["ZN"]
    assert record.cofactors_removed == ["HEM"]
    assert record.buffers_removed == ["GOL"]
    assert record.waters_removed == 2


def test_clean_protein_keeps_waters_and_cofactors_when_asked(mini_pdb: Path, tmp_path: Path) -> None:
    policy = ReceptorPrepPolicy(waters="keep", ions="keep", cofactors="keep")
    record = ReceptorPrepRecord(policy=policy)
    out = Path(
        protein_prep.clean_protein(
            mini_pdb,
            chain_ids=["A"],
            output_dir=tmp_path / "all",
            policy=policy,
            record=record,
        )
    )
    names = set(_resnames(out))
    assert {"ZN", "HEM", "HOH"} <= names
    assert "GOL" not in names  # buffers are always dropped
    assert record.waters_kept == 2
    assert record.waters_removed == 0


def test_policy_never_drops_polymer_residues(mini_pdb: Path, tmp_path: Path) -> None:
    """Amino acids are classified by HETATM flag, not by name.

    Regression guard: classifying by residue name alone would make every amino
    acid an unknown "cofactor" and delete the entire protein when cofactors
    are set to remove.
    """
    policy = ReceptorPrepPolicy(waters="remove", ions="remove", cofactors="remove")
    record = ReceptorPrepRecord(policy=policy)
    out = Path(
        protein_prep.clean_protein(
            mini_pdb,
            chain_ids=["A"],
            output_dir=tmp_path / "polymer",
            policy=policy,
            record=record,
        )
    )
    names = _resnames(out)
    assert "ALA" in names
    assert "GLY" in names
    assert record.cofactors_removed == ["HEM"]


# --------------------------------------------------------------------------
# pH actually reaching the protonation stage
# --------------------------------------------------------------------------


def test_policy_ph_overrides_the_ph_argument(tmp_path: Path) -> None:
    """The policy is authoritative for pH, including on the OpenBabel path.

    Receptor protonation previously ignored the configured pH entirely (the
    orchestrator never passed it), so this asserts the plumbed value.
    """
    input_pdb = tmp_path / "in.pdb"
    input_pdb.write_text("ATOM\n", encoding="utf-8")
    output_pdb = tmp_path / "out.pdb"
    policy = ReceptorPrepPolicy(ph=6.2)
    record = ReceptorPrepRecord(policy=policy)

    ok = MagicMock(returncode=0)
    with patch.dict("sys.modules", {"pdbfixer": None, "openmm.app": None}):
        with patch.object(protein_prep.subprocess, "run", return_value=ok) as mock_run:
            protein_prep.add_hydrogens_pdbfixer(
                input_pdb,
                output_pdb,
                pH=7.4,
                policy=policy,
                record=record,
            )

    cmd = [str(part) for part in mock_run.call_args[0][0]]
    # 07#8: this asserted `--pH`, which Open Babel does not accept and silently
    # ignores. The policy's pH is still what gets passed; the flag is `-p`.
    assert "--pH" not in cmd
    assert "-p" in cmd
    assert cmd[cmd.index("-p") + 1] == "6.20"
    assert record.protonation_engine == "openbabel"
    assert any("6.20" in note for note in record.notes)


def test_openbabel_fallback_record_does_not_claim_rebuilt_geometry(tmp_path: Path) -> None:
    input_pdb = tmp_path / "in.pdb"
    input_pdb.write_text("ATOM\n", encoding="utf-8")
    output_pdb = tmp_path / "out.pdb"
    policy = ReceptorPrepPolicy()
    record = ReceptorPrepRecord(policy=policy)
    record.missing_residues_modelled = ["A:3 residue(s) after 42"]

    ok = MagicMock(returncode=0)
    with patch.dict("sys.modules", {"pdbfixer": None, "openmm.app": None}):
        with patch.object(protein_prep.subprocess, "run", return_value=ok):
            protein_prep.add_hydrogens_pdbfixer(
                input_pdb, output_pdb, policy=policy, record=record
            )

    assert record.missing_residues_modelled == []
    assert any("NOT rebuilt" in note for note in record.notes)


# --------------------------------------------------------------------------
# Record serialisation
# --------------------------------------------------------------------------


def test_record_serialises_policy_and_actions() -> None:
    record = ReceptorPrepRecord(policy=ReceptorPrepPolicy(ph=7.0, ions="keep"))
    record.ions_kept = ["ZN", "ZN"]
    record.cofactors_removed = ["HEM"]
    record.waters_removed = 83
    record.missing_residues_modelled = ["A:4 residue(s) after 128"]
    payload = record.as_dict()

    assert payload["ph"] == pytest.approx(7.0)
    assert payload["policy"]["ions"] == "keep"
    assert payload["ions_kept"] == ["ZN"]  # de-duplicated for the manifest
    assert payload["cofactors_removed"] == ["HEM"]
    assert payload["waters_removed"] == 83
    assert payload["missing_residues_modelled"] == ["A:4 residue(s) after 128"]


def test_heterogens_stripped_excludes_waters_and_buffers() -> None:
    record = ReceptorPrepRecord()
    record.waters_removed = 100
    record.buffers_removed = ["GOL"]
    record.ions_removed = ["MG"]
    record.cofactors_removed = ["NAD"]
    assert record.heterogens_stripped == ["MG", "NAD"]


# --------------------------------------------------------------------------
# Deterministic toolchain resolution
# --------------------------------------------------------------------------


@pytest.mark.skipif(
    os.name != "posix",
    reason=(
        "The case hard-codes a ':'-joined cleaned PATH, matching clean_subprocess_env, "
        "which is POSIX-only by construction. Off POSIX shutil.which splits on ';' so "
        "nothing resolves, and the failure is the test's separator, not the product. "
        "The off-POSIX behaviour is covered in tests/test_pipeline_utils.py by "
        "test_off_posix_the_preference_under_reports_a_tool_that_is_on_the_real_path."
    ),
)
def test_preferred_tool_resolves_against_the_cleaned_path(tmp_path: Path, monkeypatch) -> None:
    """The reported prep tool must match what will actually be executed.

    ``subprocess`` resolves a bare program name with the parent's PATH while
    the prep commands run with ``clean_subprocess_env()``'s PATH. When those
    disagree the app silently drops to a lower-fidelity toolchain, so the
    preference is resolved against the cleaned PATH.
    """
    from docking_pro.pipeline import pipeline_utils

    tool_dir = tmp_path / "venv_bin"
    tool_dir.mkdir()
    meeko = tool_dir / "mk_prepare_receptor.py"
    meeko.write_text("#!/bin/sh\n", encoding="utf-8")
    meeko.chmod(0o755)

    # Parent PATH deliberately does NOT contain the tool directory.
    monkeypatch.setenv("PATH", "/nonexistent-bin")
    monkeypatch.setattr(
        pipeline_utils,
        "clean_subprocess_env",
        lambda: {"PATH": f"{tool_dir}:/usr/bin:/bin"},
    )

    assert pipeline_utils.resolve_tool_path("mk_prepare_receptor.py") == str(meeko)
    assert protein_prep.preferred_receptor_prep_tool() == "meeko"


def test_preferred_tool_falls_back_when_nothing_is_installed(monkeypatch) -> None:
    from docking_pro.pipeline import pipeline_utils

    monkeypatch.setattr(pipeline_utils, "clean_subprocess_env", lambda: {"PATH": "/nonexistent-bin"})
    assert protein_prep.preferred_receptor_prep_tool() == "openbabel"


# --- Receptor preparation determinism ------------------------------------


def test_deterministic_openmm_is_reproducible_and_restores_global_state():
    """Receptor prep must be reproducible without hijacking the process.

    OpenMM's Modeller places hydrogens at random positions drawn from the
    stdlib RNG and minimises them on a multi-threaded CPU platform, so prep
    is only reproducible if both the RNG and the thread count are pinned —
    but pinning them permanently would change unrelated code in the process.
    """
    import random

    from docking_pro.pipeline.protein_prep import PREP_RANDOM_SEED, _deterministic_openmm

    random.seed(1234)
    before = random.random()

    with _deterministic_openmm():
        first = [random.random() for _ in range(3)]
    with _deterministic_openmm():
        second = [random.random() for _ in range(3)]
    assert first == second, "seeded prep block is not reproducible"

    # The caller's RNG stream continues exactly where it would have without us.
    random.seed(1234)
    assert random.random() == before
    expected_next = random.random()

    random.seed(1234)
    random.random()
    with _deterministic_openmm():
        random.random()
    assert random.random() == expected_next, "global RNG state was not restored"

    assert isinstance(PREP_RANDOM_SEED, int)


def test_deterministic_openmm_pins_and_restores_the_cpu_thread_count():
    """The CPU platform must be single-threaded inside the block only.

    OpenMM's CPU platform sums forces in a thread-dependent order, so prep is
    not reproducible on more than one thread. Setting OPENMM_CPU_THREADS at
    this point would do nothing — the plugin reads it when it loads — hence
    the platform property.
    """
    from docking_pro.pipeline.protein_prep import _deterministic_openmm

    openmm = pytest.importorskip("openmm")
    platform = openmm.Platform.getPlatformByName("CPU")
    outside = platform.getPropertyDefaultValue("Threads")

    with _deterministic_openmm() as pinned:
        assert pinned is not None
        assert platform.getPropertyDefaultValue("Threads") == "1"

    assert platform.getPropertyDefaultValue("Threads") == outside


def test_deterministic_openmm_still_seeds_when_openmm_is_missing(monkeypatch):
    """Prep must not crash on a host without OpenMM; PDBFixer is optional."""
    import builtins
    import random

    from docking_pro.pipeline import protein_prep

    real_import = builtins.__import__

    def _no_openmm(name, *args, **kwargs):
        if name == "openmm":
            raise ImportError("no openmm here")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _no_openmm)

    with protein_prep._deterministic_openmm() as pinned:
        assert pinned is None
        drawn = random.random()
    with protein_prep._deterministic_openmm():
        assert random.random() == drawn
