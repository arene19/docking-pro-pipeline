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
    (poses / f"{LIGAND}_out.pdbqt").write_text("ATOM\n", encoding="utf-8")
    assert not list((install / "pdbqt_ligands").iterdir()), "the input must be absent for this to mean anything"

    out, name_map = _bundle(LINE.format(name=LIGAND))
    assert LIGAND in name_map, "the pose output records the name; it must be mapped"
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
