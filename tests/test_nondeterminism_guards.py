"""Guards for two run-to-run variation hazards found by the 2026-12-28 audit.

Both are things the product currently gets right *by accident of a dependency*
or that it did not record at all, so nothing would have told us if they changed.

1. ``benchmark_redocking.source_pdb_sha256`` — a published docking-power figure is
   measured against whatever ``files.rcsb.org`` served that day (``download_pdb``
   pins no version, ``run-validation-benchmark.sh`` passes ``--fresh``). Without a
   recorded content hash, a re-run that disagrees with a published number cannot be
   told apart from a re-run whose input was revised. These tests pin that the hash
   is content-only, so it survives a workspace rebuild, and that it reaches both
   published artefacts.

2. ``benchmark_redocking``'s ``receptor_prep_tool`` — the receptor PDBQT toolchain is
   chosen from ``PATH`` at run time (Meeko -> ADFR -> OpenBabel per receptor), so it is a
   property of the *image*, not of the benchmark set or the seed, and the run record said
   nothing about it. ``docs/VALIDATION.md`` has five of the nineteen 2026-12-06 receptors
   falling back to OpenBabel because ADFR was absent from the image — reconstructed from
   prose after the fact, which is the discrimination those figures turn on. These tests
   pin that the tool reaches all three published artefacts, and that a run which mixed
   toolchains says so rather than presenting one number as though it were one pipeline.
   The link from real receptor prep to the field is covered end to end in
   ``tests/test_redocking_validation.py``, which runs the real prep with a faked Vina.

3. RDKit's stereoisomer sampler — ``enumerate_stereoisomers`` asks for a *subset*
   whenever a ligand has more undefined centres than ``max_isomers`` (the shipped
   default cap is 8, so 4 undefined centres is enough), and it passes no ``rand=``.
   RDKit 2025.09.6 and 2026.09.1 self-seed deterministically from the molecule's
   atom degrees and atomic numbers, which is the only reason the product is
   reproducible here; RDKit's own docstring in that module still says a caller
   "need[s] to provide a random number seed" for consistency across runs, and
   ``requirements.txt`` allows ``rdkit>=2024.3.1,<2026``. If a future wheel reverts
   to the process-wide ``random`` module, which 8 of 16 isomers a customer docks
   becomes a coin flip. This test fails if that happens, instead of the product
   silently randomising.
"""

from __future__ import annotations

import os
import random
from pathlib import Path

from docking_pro.chemistry.enantiomer_tools import (
    count_undefined_chiral_centers,
    enumerate_stereoisomers,
)
from docking_pro.validation.benchmark_redocking import (
    RedockOutcome,
    count_receptor_prep_tools,
    outcomes_to_csv,
    render_markdown_report,
    source_pdb_sha256,
)

# Four undefined tetrahedral centres -> 16 possible isomers, over the shipped cap
# of 8, so RDKit takes the sampling branch rather than enumerating in order.
_OVER_CAP_SMILES = "OCC(O)C(O)C(O)C(O)C=O"
_SHIPPED_CAP = 8


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_source_fingerprint_ignores_mtime_so_a_restored_workspace_still_matches(
    tmp_path: Path,
) -> None:
    """A re-copied or restored structure is the same structure.

    This is the one behaviour that separates this helper from
    ``cache_fingerprint.file_content_fingerprint``, which mixes ``st_mtime_ns`` in
    on purpose. If someone "simplifies" this to call that one instead, two runs
    over an identical input would report different fingerprints and the field
    would answer the opposite of the question it exists for.
    """
    pdb = _write(tmp_path / "1ABC.pdb", "ATOM      1  CA  ALA A   1       0.0 0.0 0.0\n")
    before = source_pdb_sha256(pdb)

    os.utime(pdb, (1_000_000_000, 1_000_000_000))
    assert source_pdb_sha256(pdb) == before

    copy = _write(tmp_path / "copy.pdb", pdb.read_text(encoding="utf-8"))
    assert source_pdb_sha256(copy) == before


def test_source_fingerprint_moves_when_one_atom_moves(tmp_path: Path) -> None:
    """The probe can fail: a changed structure must change the hash."""
    original = "ATOM      1  CA  ALA A   1       0.0 0.0 0.0\n"
    a = _write(tmp_path / "a.pdb", original)
    b = _write(tmp_path / "b.pdb", original.replace("0.0 0.0 0.0", "0.1 0.0 0.0"))
    assert source_pdb_sha256(a) != source_pdb_sha256(b)


def test_source_fingerprint_is_none_when_the_structure_cannot_be_read(
    tmp_path: Path,
) -> None:
    """A missing input is recorded as unknown, never as a hash of nothing."""
    assert source_pdb_sha256(tmp_path / "absent.pdb") is None


def test_the_fingerprint_reaches_both_published_artefacts() -> None:
    """It is no use in the dataclass if the JSON or the CSV drops it."""
    outcome = RedockOutcome(
        pdb_id="1ABC",
        engine="vina",
        status="pass",
        rmsd_angstrom=0.95,
        source_pdb_sha256="deadbeef",
        detail="ok",
    )
    assert outcome.as_dict()["source_pdb_sha256"] == "deadbeef"

    csv = outcomes_to_csv({"outcomes": [outcome.as_dict()]})
    header, row = csv.strip().splitlines()
    assert "source_pdb_sha256" in header.split(",")
    columns = header.split(",")
    # The free-text detail is quoted and stays last, so a positional read of any
    # earlier column is safe. Asserting *that*, rather than the fingerprint's
    # index, so adding a column does not make this test fail for no reason.
    assert columns[-1] == "detail"
    assert row.split(",")[columns.index("source_pdb_sha256")] == "deadbeef"


def test_the_shipped_cap_really_does_take_rdkits_sampling_branch() -> None:
    """Without this, the guard below could pass on a molecule under the cap.

    A fixture that exercises only the ordered-enumeration branch would test the
    fixture, not the sampler.
    """
    assert count_undefined_chiral_centers(_OVER_CAP_SMILES) == 4
    assert 2**4 > _SHIPPED_CAP
    entries = enumerate_stereoisomers(
        "SUGAR", _OVER_CAP_SMILES, max_isomers=_SHIPPED_CAP, only_unassigned=True
    )
    assert len(entries) == _SHIPPED_CAP


def test_stereoisomer_subset_does_not_depend_on_the_process_rng() -> None:
    """The regression guard.

    RDKit samples the subset from ``random.Random(seed)`` where ``seed`` is derived
    from the molecule. If it ever falls back to the process-wide ``random`` module,
    moving the global RNG between two calls will move the subset — which is exactly
    the failure a customer would see as "the same seed gave me different compounds".
    """
    subsets = []
    for global_seed in (1, 999_983, 7_777_777):
        random.seed(global_seed)
        subsets.append(
            tuple(
                sorted(
                    smiles
                    for _name, smiles in enumerate_stereoisomers(
                        "SUGAR",
                        _OVER_CAP_SMILES,
                        max_isomers=_SHIPPED_CAP,
                        only_unassigned=True,
                    )
                )
            )
        )

    assert len(set(subsets)) == 1, (
        "Stereoisomer sampling now depends on the process RNG: three calls with "
        "different global random seeds returned different isomer subsets. RDKit's "
        "self-seeding has changed, so enumerate_stereoisomers must pass an explicit "
        "rand= to StereoEnumerationOptions. Note that doing so changes which "
        "isomers customers dock, so it is a deliberate behaviour change, not a "
        "silent fix."
    )


def _outcome(pdb_id: str, prep_tool: str, **kw) -> RedockOutcome:
    return RedockOutcome(
        pdb_id=pdb_id,
        engine="vina",
        status="pass",
        rmsd_angstrom=0.95,
        native_ligand_resname="STI",
        receptor_prep_tool=prep_tool,
        detail="ok",
        **kw,
    )


def test_the_prep_tool_reaches_all_three_published_artefacts() -> None:
    """JSON, CSV and the human-readable summary. Dropping any one hides it."""
    outcome = _outcome("1ABC", "openbabel")
    assert outcome.as_dict()["receptor_prep_tool"] == "openbabel"

    payload = {"outcomes": [outcome.as_dict()], "summary": {}, "settings": {"engines": ["vina"]}}

    csv = outcomes_to_csv(payload)
    header, row = csv.strip().splitlines()
    columns = header.split(",")
    assert row.split(",")[columns.index("receptor_prep_tool")] == "openbabel"
    # Free-text detail stays last and quoted, so positional reads stay safe.
    assert columns[-1] == "detail"

    report = render_markdown_report(payload)
    assert "| Prep |" in report
    assert "openbabel" in report


def test_a_run_that_mixed_prep_toolchains_says_so() -> None:
    """The 2026-12-06 case: 14 Meeko, 5 OpenBabel, published as one number."""
    outcomes = [_outcome(f"M{i}", "meeko") for i in range(14)]
    outcomes += [_outcome(f"O{i}", "openbabel") for i in range(5)]
    payload = {
        "outcomes": [o.as_dict() for o in outcomes],
        "summary": {},
        "settings": {"engines": ["vina"]},
    }

    report = render_markdown_report(payload)
    assert "- Receptor prep: meeko 14, openbabel 5" in report
    assert "mixes receptor-preparation toolchains" in report


def test_a_single_toolchain_run_is_not_warned_about() -> None:
    """The probe can fail: the warning must key on the mixture, not just appear.

    Without this, a warning hard-coded into every report would pass the test
    above while telling a reader nothing.
    """
    payload = {
        "outcomes": [_outcome(f"M{i}", "meeko").as_dict() for i in range(19)],
        "summary": {},
        "settings": {"engines": ["vina"]},
    }
    report = render_markdown_report(payload)
    assert "- Receptor prep: meeko 19" in report
    assert "mixes receptor-preparation toolchains" not in report


def test_prep_tool_tally_is_ordered_by_fidelity_and_skips_complexes_with_no_prep() -> None:
    """Best fidelity first, and a complex prep never ran for is not a tool.

    Bucketing a no-ligand complex as ``"unknown"`` would overstate how much of a
    run is unaccounted for, and ``"unknown"`` already means something specific:
    a receptor cached before the prep sidecar existed.
    """
    rows = [
        {"receptor_prep_tool": "openbabel"},
        {"receptor_prep_tool": "meeko"},
        {"receptor_prep_tool": ""},
        {"receptor_prep_tool": None},
        {},
        {"receptor_prep_tool": "unknown"},
        {"receptor_prep_tool": "adfr"},
        {"receptor_prep_tool": "MEEKO"},
    ]
    assert list(count_receptor_prep_tools(rows).items()) == [
        ("meeko", 2),
        ("adfr", 1),
        ("openbabel", 1),
        ("unknown", 1),
    ]


def test_an_unrecognised_prep_tool_is_counted_rather_than_dropped() -> None:
    """A tool name this code does not know about must still be visible."""
    tally = count_receptor_prep_tools(
        [{"receptor_prep_tool": "meeko"}, {"receptor_prep_tool": "some_new_tier"}]
    )
    assert tally == {"meeko": 1, "some_new_tier": 1}
    assert list(tally) == ["meeko", "some_new_tier"]
