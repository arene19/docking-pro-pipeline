"""A compound name must not leave the machine because its input file is gone.

PR 284 (local_6fc37577) established that ``local_names()`` discovers names by
globbing the station's *input* artefacts, so a ligand whose ``.sdf``/``.pdbqt``
was deleted, archived or tidied after a run is never mapped and goes into the
support bundle verbatim -- next to its docking score, in 8 of 11 real log shapes.

Their own test for it deletes the input and writes no output either, so nothing
on disk records the name; that case stays xfail, because no discovery-based
scheme can recover a name nothing recorded. These cover the case their fixture
does not: the ordinary one, where the ligand docked, its pose output is still on
disk, and only the input was removed.
"""

from __future__ import annotations

import pytest

LIGAND = "zolmitriptan"
TARGET = "FXIa"
SHORT = "J8"
LINE = "2026-08-29 14:13:43 | INFO | docking_pro.pipeline.vina_engine | docking {name} -> " + TARGET


@pytest.fixture()
def install(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    clear_paths_cache()
    get_project_root.cache_clear()
    for sub in ("pdbqt_ligands", "ligands", "proteins/raw", "pdbqt_receptors", "workspaces", "logs"):
        (tmp_path / sub).mkdir(parents=True, exist_ok=True)
    yield tmp_path
    clear_paths_cache()
    get_project_root.cache_clear()


def _bundle(line: str) -> tuple[str, dict[str, str]]:
    from docking_pro.api.report_routes import build_name_map, local_names, pseudonymise

    name_map = build_name_map(local_names())
    return pseudonymise(line, name_map), name_map


def test_red_control_nothing_on_disk_means_nothing_discovered(install) -> None:
    """The assertions below mean nothing if local_names() invents names.

    With neither an input artefact nor any pose output, the name must NOT be
    discovered -- this is the case that stays xfail in PR 284's own test.
    """
    out, name_map = _bundle(LINE.format(name=LIGAND))
    assert LIGAND not in name_map
    assert LIGAND in out, "with nothing on disk the name cannot be recovered; that is F1's residue"


def test_a_docked_ligand_is_recovered_from_results_when_its_input_is_gone(install) -> None:
    poses = install / "results" / "docked_poses" / TARGET
    poses.mkdir(parents=True)
    # The live shape, measured on the owner's install: the stem carries the target
    # between the name and the pipeline suffix, so one strip is not enough.
    (poses / f"{LIGAND}_ref_prot_1_{TARGET}_docked.pdbqt").write_text("ATOM\n", encoding="utf-8")
    assert not list((install / "pdbqt_ligands").iterdir()), "the input must be absent for this to mean anything"

    logged = f"{LIGAND}_ref_prot_1"
    out, name_map = _bundle(LINE.format(name=logged))
    assert logged in name_map, (
        "the log writes <name>_ref_prot_1 while the pose file is "
        f"<name>_ref_prot_1_{TARGET}_docked; the stem must reduce to the logged form"
    )
    assert LIGAND not in out, f"a docked compound's name still left the machine: {out!r}"
    assert TARGET in name_map, "the pose directory names the receptor"


def test_the_runs_archive_recovers_it_too(install) -> None:
    poses = install / "runs" / "run-2026-08-29T14-13-43" / "docked_poses" / TARGET
    poses.mkdir(parents=True)
    (poses / f"{LIGAND}_screening_results.csv").write_text("name,score\n", encoding="utf-8")

    out, name_map = _bundle(LINE.format(name=LIGAND))
    assert LIGAND in name_map, "an archived run records the name; it must be mapped"
    assert LIGAND not in out


def test_a_two_character_name_is_mapped_and_matched_on_boundaries(install) -> None:
    (install / "pdbqt_ligands" / f"{SHORT}.pdbqt").write_text("ATOM\n", encoding="utf-8")

    out, name_map = _bundle(LINE.format(name=SHORT))
    assert SHORT in name_map, "the floor is 2 now, so a two-character artefact is discovered"
    assert SHORT not in out, f"a two-character compound name survives the bundle: {out!r}"

    from docking_pro.api.report_routes import pseudonymise

    token = name_map[SHORT]
    # Boundary control: the whole point of not simply lowering the floor.
    assert "J80" in pseudonymise("pose J80 scored -7.1", name_map), "J8 must not match inside J80"
    assert token in pseudonymise("file J8_batch1.sdf", name_map), "_ separates, so J8_batch1 redacts"
    assert token not in pseudonymise("the J8X series", name_map), "J8 must not match inside J8X"


def test_regression_a_long_name_still_matches_as_a_substring(install) -> None:
    """Three characters and up keep the plain substring match they always had.

    Changing that would stop redacting things that are redacted today, which is
    the one direction this change must not move in.
    """
    (install / "pdbqt_ligands" / "aspirin.pdbqt").write_text("ATOM\n", encoding="utf-8")
    out, name_map = _bundle("docking aspirin2 and aspirin")
    assert "aspirin" not in out, f"a longer name stopped being redacted inside a word: {out!r}"
    assert name_map["aspirin"] in out


# The three real log shapes local_6fc37577 measured, lifted from their LOG_SHAPES
# rather than invented. They predicted that implementing "whole token" with \b
# would regress all three, because Python's \b counts "_" as a word character and
# the name is a PREFIX of a longer token in the real log. Verified standalone:
# \b leaves all three in the clear, including the one carrying the docking score.
# The committed rule uses an explicit alphanumeric boundary instead, so "_" is a
# separator and a digit is not.
_REAL_SHAPES = (
    "PLIP profile saved for {name}_prot_2 (score=-8.4)",
    "GNINA docking {name}_prot_2 -> FXIa (cnn_scoring=rescore)",
    "protonated structure written to /tmp/temp_{name}_prot_2_FXIa_FXIa_complex_protonated.pdb",
)


def test_the_real_log_shapes_a_short_name_leaked_through(install) -> None:
    (install / "pdbqt_ligands" / f"{SHORT}.pdbqt").write_text("ATOM\n", encoding="utf-8")
    from docking_pro.api.report_routes import build_name_map, local_names, pseudonymise

    name_map = build_name_map(local_names())
    for shape in _REAL_SHAPES:
        line = shape.format(name=SHORT)
        out = pseudonymise(line, name_map)
        assert SHORT not in out, f"a two-character name survived a real log shape: {out!r}"


def test_a_short_target_name_is_covered_too(install) -> None:
    """The floor applied to receptors and stations as well, not only ligands.

    local_6fc37577's correction: a target name is often the thing a lab least
    wants disclosed, and receptors are globbed the same way.
    """
    (install / "proteins" / "raw" / "F2.pdb").write_text("ATOM\n", encoding="utf-8")
    from docking_pro.api.report_routes import build_name_map, local_names, pseudonymise

    name_map = build_name_map(local_names())
    assert "F2" in name_map, "a two-character receptor must be discovered"
    out = pseudonymise("docking aspirin -> F2 (exhaustiveness=8)", name_map)
    assert "F2" not in out, f"a two-character target name survives: {out!r}"


@pytest.mark.xfail(
    strict=True,
    reason=(
        "KNOWN OVER-REDACTION, accepted rather than fixed (2026-12-29): a ligand "
        "literally named C1 or N1 matches inside a BARE, unlabelled SMILES, which "
        "redact_log_text does not catch -- it only redacts a labelled one. "
        "C1=CC=CC=C1 becomes <ligand-1>=CC=CC=<ligand-1>. That mangles a bundle; "
        "it does not leak a name, so it is the safe direction. Avoiding it means "
        "skipping short names inside _is_smiles() regions, which trades a "
        "readability cost for a leak risk if detection misses, and is the owner's "
        "call. Raised by local_6fc37577; reproduced here. strict=True: if this "
        "starts passing somebody has made pseudonymisation SMILES-aware, and this "
        "marker should go with a note saying so."
    ),
)
def test_a_two_character_name_does_not_mangle_a_bare_smiles(install) -> None:
    (install / "pdbqt_ligands" / "C1.pdbqt").write_text("ATOM\n", encoding="utf-8")
    from docking_pro.api.report_routes import build_name_map, local_names, pseudonymise

    name_map = build_name_map(local_names())
    line = "scored CC(=O)Oc1ccccc1C(=O)O and ring C1=CC=CC=C1 closed"
    out = pseudonymise(line, name_map)
    assert "C1=CC=CC=C1" in out, f"a bare SMILES was mangled by a short ligand name: {out!r}"


def test_the_csv_recovers_a_name_when_every_artefact_is_gone(install) -> None:
    """results/docking_results.csv is the run's record of record.

    local_6fc37577 measured it as covering 13 of 13 names in two live stations.
    It is NOT universal -- absent in the other two on the same install -- so it is
    an additional source, never a replacement.
    """
    results = install / "results"
    results.mkdir(parents=True, exist_ok=True)
    (results / "docking_results.csv").write_text(
        f"Ligand,FXIa,CA_IX\n{LIGAND}_ref_prot_1,-8.4,-7.1\n", encoding="utf-8"
    )
    assert not list((install / "pdbqt_ligands").iterdir())

    out, name_map = _bundle(LINE.format(name=f"{LIGAND}_ref_prot_1"))
    assert f"{LIGAND}_ref_prot_1" in name_map, "the CSV records the name; it must be mapped"
    assert LIGAND not in out, f"a name recorded only in the CSV left the machine: {out!r}"
