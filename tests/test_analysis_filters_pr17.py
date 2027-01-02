"""Regression tests for the PR 17 group: PLIP analysis, pharmacophore filters, run scoping.

Findings covered (docs/reviews/08-*.md, docs/reviews/11-*.md):

* 08#3 PLIP backfill guessed a receptor when none matched the target.
* 08#4 the PLIP subprocess wrote to pipes nobody drained until it exited.
* 08#5 the first PLIP interaction set was reported, cofactor or not.
* 08#6 stereoisomer expansion collapsed ``drug_R``/``drug_S`` into one key.
* 08#7 "replace" merged PLIP rows exactly like "additive".
* 11#8 a chain-qualified residue was satisfied by any contact on that chain.
* 11#9 the post-dock H-bond filter read PLIP rows from earlier runs.
* 11#13 the run archive held the whole cumulative results tree.

11#14 (clearing ``lig`` deleted ``lig_analog``'s pose) belongs to this group too,
but PR #9 fixes it and merges first, so it is left to that PR.
* 11#16 "comparable" scope fell back to every run when this one had no rows.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pandas as pd
import pytest

from docking_pro.paths import rel, set_active_station
from docking_pro.pipeline import analysis
from docking_pro.workflow import pharmacophore_filter as pf
from docking_pro.workflow.results_view import _comparable_subset
from docking_pro.workspace.manager import create_station, delete_station


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    station_id = create_station("Pr17Test")
    set_active_station(station_id)
    yield station_id, tmp_path
    set_active_station(None)
    delete_station(station_id)


# --------------------------------------------------------------------------- 08#3


def test_default_receptor_pdb_never_guesses_another_protein(station) -> None:
    """08#3: a target with no receptor of its own must not borrow one."""
    from docking_pro.pipeline import plip_backfill

    protonated = rel("proteins", "protonated")
    protonated.mkdir(parents=True, exist_ok=True)
    (protonated / "AAA_Decoy_protonated.pdb").write_text("ATOM\n", encoding="utf-8")

    assert plip_backfill._default_receptor_pdb("VKORC1_Human") == ""

    wanted = protonated / "VKORC1_Human_protonated.pdb"
    wanted.write_text("ATOM\n", encoding="utf-8")
    assert plip_backfill._default_receptor_pdb("VKORC1_Human") == str(wanted)


def test_default_receptor_pdb_respects_the_name_boundary(station) -> None:
    """Audit #23(a): target "T1" must not claim "T10_A_protonated".

    The match stripped underscores from both names before comparing, so the
    separator that ends the target's own name disappeared and ``T1`` matched
    ``T10...`` by prefix -- PLIP then profiled T1's poses against T10's protein
    and wrote the result under T1's name with ``PLIP_Status=ok``. Worse, "0"
    sorts before "_", so T10's file won even when T1's own receptor was on disk.
    """
    from docking_pro.pipeline import plip_backfill

    protonated = rel("proteins", "protonated")
    protonated.mkdir(parents=True, exist_ok=True)
    (protonated / "T10_A_protonated.pdb").write_text("ATOM\n", encoding="utf-8")

    assert plip_backfill._default_receptor_pdb("T1") == "", (
        "T1 borrowed T10's receptor"
    )
    # T10 itself still finds its own file: the probe can return a match.
    assert plip_backfill._default_receptor_pdb("T10") == str(
        protonated / "T10_A_protonated.pdb"
    )

    # And T1's own receptor wins over the longer neighbour that sorts first.
    t1 = protonated / "T1_A_protonated.pdb"
    t1.write_text("ATOM\n", encoding="utf-8")
    assert plip_backfill._default_receptor_pdb("T1") == str(t1)


# --------------------------------------------------------------------------- 08#4


class _FakeChatterProc:
    """A child that writes far more than one pipe buffer before exiting."""

    def __init__(self, stdout, stderr) -> None:
        self._stdout = stdout
        self._stderr = stderr
        self.returncode = None
        self.pid = 4242
        self._written = False

    def _emit(self) -> None:
        if self._written:
            return
        self._written = True
        if hasattr(self._stdout, "write"):
            for _ in range(4000):
                self._stdout.write("PLIP chatter line that fills any pipe buffer\n")
            self._stdout.write(json.dumps({"Interaction_Score": 7.5, "Ligand": "lig"}) + "\n")
            self._stdout.flush()

    def poll(self):
        self._emit()
        self.returncode = 0
        return self.returncode

    def wait(self, timeout=None):
        self.poll()
        return self.returncode


def test_plip_subprocess_streams_are_not_undrained_pipes(station, monkeypatch) -> None:
    """08#4: a chatty PLIP run must finish, not deadlock on a pipe nobody reads."""
    captured: dict[str, object] = {}

    def fake_popen(args, **kwargs):
        captured["stdout"] = kwargs.get("stdout")
        captured["stderr"] = kwargs.get("stderr")
        return _FakeChatterProc(kwargs.get("stdout"), kwargs.get("stderr"))

    monkeypatch.setattr(analysis.subprocess, "Popen", fake_popen)

    result = analysis._plip_subprocess_result(
        "receptor.pdb",
        "lig_T_docked.pdbqt",
        None,
        run_id="run_A",
        run_timestamp=None,
        merge_mode="additive",
        target_display_name="T",
        ligand_display_name="lig",
        max_poses=1,
        plip_weights=None,
    )

    assert captured["stdout"] is not subprocess.PIPE, "stdout is an undrained pipe (08#4)"
    assert captured["stderr"] is not subprocess.PIPE, "stderr is an undrained pipe (08#4)"
    assert hasattr(captured["stdout"], "write"), "the child's output must go to a real file"
    assert result == {"Interaction_Score": 7.5, "Ligand": "lig"}


# --------------------------------------------------------------------------- 08#5


def _write_pose(path: Path, resname: str, chain: str, resnum: int) -> Path:
    line = (
        f"HETATM    1  C1  {resname:>3} {chain}{resnum:>4}      "
        "11.000  12.000  13.000  1.00  0.00           C\n"
    )
    path.write_text(line, encoding="utf-8")
    return path


def test_pose_interaction_set_is_the_docked_ligand_not_a_cofactor(tmp_path) -> None:
    """08#5: with a cofactor in the receptor, PLIP reports several sets."""
    pose = _write_pose(tmp_path / "pose.pdb", "UNL", "Z", 1)
    key = analysis._pose_residue_key(pose)
    assert key == ("UNL", "Z", "1")

    sets = {"HEM:A:401": "cofactor", "UNL:Z:1": "pose", "NAD:A:402": "cofactor"}
    assert analysis._select_pose_interaction_set(sets, key) == "UNL:Z:1"


def test_unidentifiable_pose_reports_no_interactions(tmp_path) -> None:
    """08#5: when the pose cannot be matched, report nothing rather than a cofactor."""
    pose = _write_pose(tmp_path / "pose.pdb", "UNL", "Z", 1)
    key = analysis._pose_residue_key(pose)
    sets = {"HEM:A:401": "cofactor", "NAD:A:402": "cofactor"}
    assert analysis._select_pose_interaction_set(sets, key) is None
    assert analysis._select_pose_interaction_set({"HEM:A:401": "x", "NAD:A:402": "y"}, None) is None
    assert analysis._select_pose_interaction_set({"UNL:Z:1": "pose"}, None) == "UNL:Z:1"


# --------------------------------------------------------------------------- 08#6


def test_stereoisomer_expansion_keeps_both_library_entries() -> None:
    """08#6: drug_R and drug_S are two compounds, not one."""
    from docking_pro.chemistry.enantiomer_tools import expand_ligands_with_stereoisomers

    ligands = {"halo_R": "FC(Cl)Br", "halo_S": "FC(Cl)Br"}
    expanded, base_map = expand_ligands_with_stereoisomers(ligands, only_undefined=True)

    parents = set(base_map.values())
    assert parents == {"halo_R", "halo_S"}, f"a compound was overwritten: {base_map}"
    for name, parent in base_map.items():
        assert name in expanded
        assert parent in ligands
    assert len(expanded) == len(base_map)


# --------------------------------------------------------------------------- 08#7


def _stub_plip(monkeypatch) -> None:
    monkeypatch.setattr(analysis, "_pdbqt_has_unsupported_elements", lambda *a, **k: [])
    monkeypatch.setattr(
        analysis,
        "_analyze_plip_complex",
        lambda *a, **k: {
            "Num_H_Bonds": 1,
            "H_Bond_Residues": "ASP217",
            "Num_Total_Contacts": 1,
            "Interaction_Score": 3.0,
        },
    )


def _seed_profile(csv_path: Path) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [
            {"Receptor": "T", "Ligand": "old_lig", "run_id": "run_A", "Interaction_Score": 9.0},
            {"Receptor": "T", "Ligand": "other_lig", "run_id": "run_A", "Interaction_Score": 8.0},
        ]
    ).to_csv(csv_path, index=False)


def test_replace_merge_mode_drops_earlier_runs(station, monkeypatch, tmp_path) -> None:
    """08#7: a non-additive policy must not keep previous runs' PLIP rows."""
    _stub_plip(monkeypatch)
    pdbqt = tmp_path / "lig_T_docked.pdbqt"
    pdbqt.write_text(
        "MODEL 1\nHETATM    1  C1  UNL Z   1      11.000  12.000  13.000  1.00  0.00     C\nENDMDL\n",
        encoding="utf-8",
    )
    receptor = tmp_path / "T.pdb"
    receptor.write_text("ATOM\n", encoding="utf-8")

    csv_path = rel("results", "interaction_profile.csv")
    _seed_profile(csv_path)
    analysis._run_plip_analysis_impl(
        str(receptor),
        str(pdbqt),
        csv_path,
        run_id="run_B",
        merge_mode="replace",
        target_display_name="T",
        ligand_display_name="lig",
    )
    rows = pd.read_csv(csv_path)
    assert set(rows["run_id"].astype(str)) == {"run_B"}, "replace kept earlier runs (08#7)"

    _seed_profile(csv_path)
    analysis._run_plip_analysis_impl(
        str(receptor),
        str(pdbqt),
        csv_path,
        run_id="run_B",
        merge_mode="additive",
        target_display_name="T",
        ligand_display_name="lig",
    )
    rows = pd.read_csv(csv_path)
    assert set(rows["run_id"].astype(str)) == {"run_A", "run_B"}, "additive must still accumulate"


# --------------------------------------------------------------------------- 11#8


@pytest.mark.parametrize(
    ("found", "required", "expected"),
    [
        ("A:217", "A:217", True),
        ("ASP217", "A:217", True),
        ("A:99", "A:217", False),
        ("ASP1217", "A:217", False),
        ("ASP217", "A:17", False),
        ("B:217", "A:217", False),
    ],
)
def test_chain_qualified_residue_requires_that_residue(found, required, expected) -> None:
    """11#8: `A:217` means residue 217, not "anything on chain A"."""
    row = pd.Series({"H_Bond_Residues": found, "Key_Interactions_PLIP": "None"})
    assert pf.row_passes_hbond_filter(row, [required]) is expected


# --------------------------------------------------------------------------- 11#9


def _plip_frame() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Receptor": "T",
                "Ligand": "lig",
                "run_id": "run_A",
                "H_Bond_Residues": "ASP217",
                "Key_Interactions": "ASP217",
            },
            {
                "Receptor": "T",
                "Ligand": "lig",
                "run_id": "run_B",
                "H_Bond_Residues": "None",
                "Key_Interactions": "None",
            },
        ]
    )


def test_post_dock_filter_reads_only_this_run(station) -> None:
    """11#9: an earlier run's contact must not pass a ligand in this run."""
    screening = pd.DataFrame([{"ligand_name": "lig", "best_affinity": -8.0}])
    kept, skipped = pf.filter_screening_by_required_hbonds(
        screening,
        target_name="T",
        required_residues=["ASP217"],
        plip_df=_plip_frame(),
        run_id="run_B",
    )
    assert skipped == ["lig"], "run_A's contact satisfied a run_B filter (11#9)"
    assert kept.empty

    kept_a, skipped_a = pf.filter_screening_by_required_hbonds(
        screening,
        target_name="T",
        required_residues=["ASP217"],
        plip_df=_plip_frame(),
        run_id="run_A",
    )
    assert skipped_a == []
    assert len(kept_a) == 1


def test_unscored_ligand_is_reported_as_unscored(station) -> None:
    """11#9: "PLIP never scored it" is not the same as "it lacks the contact"."""
    screening = pd.DataFrame([{"ligand_name": "lig", "best_affinity": -8.0}])
    reasons: dict[str, str] = {}
    _, skipped = pf.filter_screening_by_required_hbonds(
        screening,
        target_name="T",
        required_residues=["ASP217"],
        plip_df=_plip_frame(),
        run_id="run_C",
        reasons=reasons,
    )
    assert skipped == ["lig"]
    assert "no interactions" in reasons["lig"].lower()


def test_profile_without_a_run_id_column_is_not_trusted(station) -> None:
    """11#9: the run scoping must not be a no-op on a profile that has no run_id column.

    That shape is reachable, not hypothetical: it is what ``plip_backfill``
    wrote for every row before it stamped them, and what any
    ``interaction_profile.csv`` written before the 11#9 fix looks like. With
    the column absent the filter used to fall through to ``iloc[-1]`` — the
    exact pre-fix behaviour — so an earlier run's contact passed a ligand in
    this run.
    """
    screening = pd.DataFrame([{"ligand_name": "lig", "best_affinity": -8.0}])
    legacy = pd.DataFrame(
        [
            {
                "Receptor": "T",
                "Ligand": "lig",
                "H_Bond_Residues": "ASP217",
                "Key_Interactions": "ASP217",
            }
        ]
    )
    assert "run_id" not in legacy.columns

    reasons: dict[str, str] = {}
    kept, skipped = pf.filter_screening_by_required_hbonds(
        screening,
        target_name="T",
        required_residues=["ASP217"],
        plip_df=legacy,
        run_id="run_B",
        reasons=reasons,
    )
    assert skipped == ["lig"], "an unattributed PLIP row satisfied a run_B filter (11#9)"
    assert kept.empty
    assert "no interactions" in reasons["lig"].lower()

    # With no run id requested there is nothing to scope against, so the same
    # row still reads normally — this must not become "always drop everything".
    kept_unscoped, skipped_unscoped = pf.filter_screening_by_required_hbonds(
        screening,
        target_name="T",
        required_residues=["ASP217"],
        plip_df=legacy,
    )
    assert skipped_unscoped == []
    assert len(kept_unscoped) == 1


# --------------------------------------------------------------------------- 11#13


def test_run_archive_holds_only_this_run(station) -> None:
    """11#13: a run folder must not archive other runs' rows and poses."""
    from docking_pro.workflow.run_manager import archive_run_outputs

    poses = rel("results", "docked_poses", "T")
    poses.mkdir(parents=True, exist_ok=True)
    (poses / "mine_T_docked.pdbqt").write_text("MODEL\n", encoding="utf-8")
    (poses / "theirs_T_docked.pdbqt").write_text("MODEL\n", encoding="utf-8")
    pd.DataFrame(
        [
            {"ligand_name": "mine", "run_id": "run_B", "docked_pdbqt": str(poses / "mine_T_docked.pdbqt")},
            {"ligand_name": "theirs", "run_id": "run_A", "docked_pdbqt": str(poses / "theirs_T_docked.pdbqt")},
        ]
    ).to_csv(poses / "T_screening_results.csv", index=False)

    profile = rel("results", "interaction_profile.csv")
    profile.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [
            {"Receptor": "T", "Ligand": "mine", "run_id": "run_B"},
            {"Receptor": "T", "Ligand": "theirs", "run_id": "run_A"},
        ]
    ).to_csv(profile, index=False)

    run_dir = rel("runs", "run_B")
    run_dir.mkdir(parents=True, exist_ok=True)
    archive_run_outputs(run_dir)

    archived_profile = pd.read_csv(run_dir / "interaction_profile.csv")
    assert set(archived_profile["run_id"].astype(str)) == {"run_B"}, "archived another run's rows (11#13)"

    archived_poses = run_dir / "docked_poses" / "T"
    assert (archived_poses / "mine_T_docked.pdbqt").exists()
    assert not (archived_poses / "theirs_T_docked.pdbqt").exists(), "archived another run's pose (11#13)"
    archived_screening = pd.read_csv(archived_poses / "T_screening_results.csv")
    assert set(archived_screening["run_id"].astype(str)) == {"run_B"}


# --------------------------------------------------------------------------- 11#16


def test_comparable_scope_fails_closed(station) -> None:
    """11#16: no rows for this run means no rows, not every run's rows."""
    frame = pd.DataFrame(
        [
            {"ligand_name": "a", "run_id": "run_A", "param_fingerprint": "fp_old"},
            {"ligand_name": "b", "run_id": "run_A", "param_fingerprint": "fp_old"},
        ]
    )
    assert _comparable_subset(frame, "run_B").empty, "comparable showed another run's rows (11#16)"
    assert len(_comparable_subset(frame, "run_A")) == 2
