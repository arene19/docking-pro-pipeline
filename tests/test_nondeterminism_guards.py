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

import importlib.metadata
import json
import os
import random
from pathlib import Path

from docking_pro.chemistry.enantiomer_tools import (
    count_undefined_chiral_centers,
    enumerate_stereoisomers,
)
from docking_pro.validation.benchmark_redocking import (
    RedockOutcome,
    count_protonation_engines,
    count_receptor_prep_tools,
    outcomes_to_csv,
    render_markdown_report,
    source_pdb_sha256,
)
from docking_pro.workflow.run_manager import (
    PREP_TIER_MISSING,
    PROTONATION_LIBRARY_MISSING,
    PROTONATION_LIBRARY_UNKNOWN_VERSION,
    snapshot_environment_versions,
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
    """A mixture is named tier by tier, not bucketed as "not Meeko".

    Counts chosen so they cannot be mistaken for the 19-complex set. An earlier
    draft of this test used 14 Meeko / 5 OpenBabel, the real split documented in
    ``docs/VALIDATION.md``, and a reader took the example line for a measurement
    of the published run -- which it never was, and which it names the wrong tier
    for in any case: ADFR is in the image now, so the five that fell through to
    OpenBabel in December should come back as ADFR, not as Meeko.

    Keeping ``adfr`` and ``openbabel`` apart is the point of the assertion below.
    Collapsing them would make the two interesting outcomes -- the middle tier
    working, and the middle tier present but not reached -- read identically.
    """
    outcomes = [_outcome(f"M{i}", "meeko") for i in range(3)]
    outcomes += [_outcome(f"A{i}", "adfr") for i in range(2)]
    outcomes += [_outcome("B0", "openbabel")]
    payload = {
        "outcomes": [o.as_dict() for o in outcomes],
        "summary": {},
        "settings": {"engines": ["vina"]},
    }

    report = render_markdown_report(payload)
    assert "- Receptor prep: meeko 3, adfr 2, openbabel 1" in report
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


def test_an_artefact_from_before_the_field_existed_claims_no_tally() -> None:
    """Re-rendering a pre-field run must print no prep line at all.

    The published 2026-12-06 artefacts have no ``receptor_prep_tool`` on any
    row, because the field did not exist when they were written. Someone will
    re-render them with this code. A roll-up reading "meeko 19" there would be a
    fabricated measurement of a run that was, in fact, 14 Meeko and 5 OpenBabel,
    and it would be fabricated in the one line a reader comparing two dated
    figures looks at first. Silence is the only honest output.
    """
    published = Path("docs/validation/2026-12-06/default_results.json")
    payload = json.loads(published.read_text(encoding="utf-8"))
    assert payload["outcomes"], "fixture guard: the published run has outcomes"
    assert not any(
        row.get("receptor_prep_tool") for row in payload["outcomes"]
    ), "fixture guard: this artefact predates the field"

    report = render_markdown_report(payload)
    assert "- Receptor prep:" not in report
    assert "mixes receptor-preparation toolchains" not in report
    # and the rest of the report still renders, so the guard is not vacuous
    assert "# Redocking benchmark" in report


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


# ---------------------------------------------------------------------------
# Hazard 4: the artefact cannot say which prep tiers the image had.
#
# Which tier prepared a receptor is resolved from PATH per receptor, so it is a
# property of the image. ``docs/VALIDATION.md`` records that ADFR was absent for
# the 2026-12-06 figures -- ``prepare_receptor`` exited 127 every time, so five
# Meeko failures fell straight to OpenBabel -- but no run artefact this product
# has ever written could say so. Prose beside a published number is not a record.
# ---------------------------------------------------------------------------


def test_the_environment_records_whether_each_prep_tier_resolves() -> None:
    """All three tiers get an entry, and a resolved one names a real file."""
    env = snapshot_environment_versions()

    for label in ("meeko_mk_prepare_receptor", "adfr_prepare_receptor", "openbabel_obabel"):
        assert label in env, f"{label} missing: a reader cannot tell absent from unprobed"
        value = env[label]
        # The empty-string check is not decoration: ``Path("").exists()`` is True
        # -- it resolves to the working directory -- so without it a blank value
        # passes as "a real path" and this assertion cannot fail. Found by
        # mutating the sentinel to "" and watching this test stay green.
        assert value, f"{label} is blank, which says nothing"
        assert value == PREP_TIER_MISSING or Path(value).exists(), (
            f"{label} claims {value!r}, which is neither the missing sentinel nor a real path"
        )

    assert env["receptor_prep_preference"] in {"meeko", "adfr", "openbabel"}


def test_the_december_image_reconstructed_records_itself_as_such(monkeypatch) -> None:
    """The probe can fail, and the configuration it has to catch is the real one.

    Reconstructs the 2026-12-06 image: Meeko importable but ADFR's
    ``prepare_receptor`` not on PATH. The artefact must then say the middle tier
    is missing and that the preference has degraded, rather than quietly omitting
    the key -- which is the state the published run was actually in, and which it
    could not report.

    Both bindings are patched because ``protein_prep`` imports the resolver into
    its own namespace; patching one would leave the preference reporting the real
    machine and make this test agree with itself for the wrong reason.
    """

    def _only_obabel(name: str) -> str | None:
        return "/usr/bin/obabel" if name == "obabel" else None

    monkeypatch.setattr(
        "docking_pro.workflow.run_manager.resolve_tool_path", _only_obabel
    )
    monkeypatch.setattr(
        "docking_pro.pipeline.protein_prep.resolve_tool_path", _only_obabel
    )

    env = snapshot_environment_versions()

    assert env["adfr_prepare_receptor"] == PREP_TIER_MISSING
    assert env["meeko_mk_prepare_receptor"] == PREP_TIER_MISSING
    assert env["openbabel_obabel"] == "/usr/bin/obabel"
    assert env["receptor_prep_preference"] == "openbabel"


def test_a_tool_that_exists_but_is_unreachable_reports_the_sentinel(
    tmp_path: Path, monkeypatch
) -> None:
    """Installed and reachable are different facts, and this field reports the second.

    ``clean_subprocess_env`` pins the PATH the pipeline dispatches on: on POSIX
    the virtualenv's ``bin``, ``/opt/venv/bin`` when present, then
    ``/usr/local/bin``, ``/usr/bin``, ``/bin``, with nothing inherited. An ADFR
    suite at ``/opt/ADFRsuite/bin`` -- its ordinary layout -- is therefore on
    disk and off that PATH at once, and the snapshot must report the sentinel,
    because the sentinel is what decides which tier runs.

    The case was untested when the field shipped, and the gap was not academic:
    the wording then read "not found on PATH", which states a conclusion about
    existence that this function has no way to reach. A test naming the
    distinction is what keeps the next reader from "clarifying" it back.
    """
    installed = tmp_path / "ADFRsuite" / "bin" / "prepare_receptor"
    installed.parent.mkdir(parents=True)
    installed.write_text("#!/bin/sh\n", encoding="utf-8")
    # The premise, asserted rather than assumed: the binary really is on disk.
    assert installed.is_file()

    monkeypatch.setattr(
        "docking_pro.workflow.run_manager.resolve_tool_path", lambda name: None
    )
    env = snapshot_environment_versions()

    assert env["adfr_prepare_receptor"] == PREP_TIER_MISSING
    # Deliberately a claim about the wording, which is what was wrong. "found"
    # asserts the tool is not there; the function only ever learns that the
    # resolver returned nothing.
    assert "found" not in PREP_TIER_MISSING, (
        f"{PREP_TIER_MISSING!r} claims the tool was not found, which is a claim "
        "about existence this snapshot cannot make"
    )


# ---------------------------------------------------------------------------
# Hazard 5: the other silent fallback. ``add_hydrogens_pdbfixer`` catches
# ImportError and protonates with OpenBabel instead, warning that missing
# residues and atoms will not be rebuilt. So a run without PDBFixer is a
# different pipeline, not a broken one -- and neither library appeared in the
# environment snapshot, while the per-receptor ``record.protonation_engine``
# that says which actually ran reaches no published artefact.
# ---------------------------------------------------------------------------


def test_both_protonation_libraries_get_an_entry() -> None:
    """Present or absent, each is stated. An omitted key says nothing."""
    env = snapshot_environment_versions()

    for name in ("pdbfixer", "openmm"):
        assert name in env, f"{name} missing: absent and unprobed read identically"
        assert env[name], f"{name} is blank, which says nothing"


def test_a_missing_protonation_library_is_named_as_missing(monkeypatch) -> None:
    """The branch that matters: the run silently protonates with OpenBabel."""
    monkeypatch.setattr("importlib.util.find_spec", lambda name: None)

    env = snapshot_environment_versions()

    assert env["pdbfixer"] == PROTONATION_LIBRARY_MISSING
    assert env["openmm"] == PROTONATION_LIBRARY_MISSING


def test_a_library_installed_without_metadata_is_present_not_absent(monkeypatch) -> None:
    """A conda OpenMM often has no distribution metadata.

    Reporting it as absent would be the worse error of the two: it would say the
    run fell back to OpenBabel protonation when it did not. Importability is the
    fact that changes behaviour; the version is provenance on top of it.
    """

    def _no_metadata(name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr("importlib.util.find_spec", lambda name: object())
    monkeypatch.setattr("importlib.metadata.version", _no_metadata)

    env = snapshot_environment_versions()

    assert env["openmm"] == PROTONATION_LIBRARY_UNKNOWN_VERSION
    assert env["pdbfixer"] == PROTONATION_LIBRARY_UNKNOWN_VERSION
    assert env["openmm"] != PROTONATION_LIBRARY_MISSING


def test_a_version_is_reported_when_the_distribution_has_one(monkeypatch) -> None:
    """The probe can fail: it must not report the sentinel unconditionally."""
    monkeypatch.setattr("importlib.util.find_spec", lambda name: object())
    monkeypatch.setattr("importlib.metadata.version", lambda name: f"9.9.9-{name}")

    env = snapshot_environment_versions()

    assert env["pdbfixer"] == "9.9.9-pdbfixer"
    assert env["openmm"] == "9.9.9-openmm"


def _outcome2(pdb_id: str, prep_tool: str, protonation: str) -> RedockOutcome:
    return RedockOutcome(
        pdb_id=pdb_id,
        engine="vina",
        status="pass",
        rmsd_angstrom=0.95,
        native_ligand_resname="STI",
        receptor_prep_tool=prep_tool,
        protonation_engine=protonation,
        detail="ok",
    )


def test_the_protonation_engine_reaches_all_three_published_artefacts() -> None:
    """JSON, CSV and the summary. Dropping any one hides the second fallback."""
    outcome = _outcome2("1ABC", "meeko", "openbabel")
    payload = {
        "outcomes": [outcome.as_dict()],
        "summary": {},
        "settings": {"engines": ["vina"]},
    }

    assert outcome.as_dict()["protonation_engine"] == "openbabel"

    csv = outcomes_to_csv(payload)
    columns = csv.splitlines()[0].split(",")
    assert "protonation_engine" in columns
    assert csv.splitlines()[1].split(",")[columns.index("protonation_engine")] == "openbabel"
    assert columns[-1] == "detail"

    assert "- Protonation: openbabel 1" in render_markdown_report(payload)


def test_a_run_that_mixed_protonation_engines_says_so() -> None:
    """The OpenBabel fallback does not rebuild missing residues or atoms."""
    outcomes = [_outcome2(f"P{i}", "meeko", "pdbfixer") for i in range(3)]
    outcomes += [_outcome2("B0", "meeko", "openbabel")]
    payload = {
        "outcomes": [o.as_dict() for o in outcomes],
        "summary": {},
        "settings": {"engines": ["vina"]},
    }

    report = render_markdown_report(payload)
    assert "- Protonation: pdbfixer 3, openbabel 1" in report
    assert "mixes protonation engines" in report
    # The probe can fail: a single-engine run must not be warned about.
    single = {
        "outcomes": [_outcome2("P0", "meeko", "pdbfixer").as_dict()],
        "summary": {},
        "settings": {"engines": ["vina"]},
    }
    assert "mixes protonation engines" not in render_markdown_report(single)


def test_an_unrecorded_protonation_engine_is_not_counted_as_openbabel() -> None:
    """Empty means "not recorded", and the two must never be merged.

    ``preparation`` is empty for prep with no explicit policy and for a cache
    sidecar that could not be read. Bucketing those as the fallback would assert
    that a run docked into un-rebuilt structures -- a false claim about the
    chemistry, not a gap in the record, which is the worse of the two errors.
    """
    rows = [
        _outcome2("A", "meeko", "").as_dict(),
        _outcome2("B", "meeko", "").as_dict(),
    ]
    assert count_protonation_engines(rows) == {}
    assert "- Protonation:" not in render_markdown_report(
        {"outcomes": rows, "summary": {}, "settings": {"engines": ["vina"]}}
    )
    # and the receptor tally over the same rows is unaffected, so the two
    # toolchain fields are read independently
    assert count_receptor_prep_tools(rows) == {"meeko": 2}
