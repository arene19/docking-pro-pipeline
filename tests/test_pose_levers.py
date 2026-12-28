"""Tests for the pose-accuracy lever harness and the set/split it runs on.

The split tests are the point of this file: they are what stops the held-out
subset from quietly turning into a second tuning set. They assert the
properties the split claims about itself - disjoint complexes, disjoint
protein systems, every published complex on the tuning side - against the
committed files rather than against a description of them.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from docking_pro.validation import pose_levers
from docking_pro.validation.pose_levers import (
    SUCCESS_RMSD_ANGSTROM,
    _ranks,
    assert_tuning_only,
    load_split,
    mode_affinities,
    score_policy,
    select_pose,
    split_pdbqt_models,
    wilson_interval,
)

SETS_DIR = Path(pose_levers.__file__).resolve().parent / "benchmark_sets"

#: The 19 complexes behind the published 2026-12-06 figure.
PUBLISHED_19 = {
    "10GS", "1BCU", "1E66", "1F8D", "1GPK", "1H23", "1HFS", "1HNN", "1LOL",
    "1NVQ", "1O3F", "1OYT", "1PS3", "1Q8T", "1SLN", "1YC1", "2BRB", "2GSS",
    "4TMN",
}


@pytest.fixture(scope="module")
def pose_set() -> dict:
    return json.loads((SETS_DIR / "casf2013_pose_v1.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def split() -> dict:
    return json.loads((SETS_DIR / "casf2013_pose_v1_split.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# The set and the split
# ---------------------------------------------------------------------------


def test_set_loads_through_the_shipped_benchmark_loader() -> None:
    from docking_pro.validation.benchmark_redocking import load_benchmark_set

    loaded = load_benchmark_set("casf2013_pose_v1")
    assert loaded.name == "casf2013_pose_v1"
    assert len(loaded.complexes) == 94


def test_native_ligand_is_not_hard_coded() -> None:
    """The harness must still discover the ligand and record what it chose."""
    from docking_pro.validation.benchmark_redocking import load_benchmark_set

    loaded = load_benchmark_set("casf2013_pose_v1")
    assert {c.native_ligand_resname for c in loaded.complexes} == {None}


def test_split_halves_are_disjoint(split: dict) -> None:
    tuning, held_out = set(split["tuning"]), set(split["held_out"])
    assert tuning and held_out
    assert not tuning & held_out


def test_split_covers_the_set_exactly(pose_set: dict, split: dict) -> None:
    in_set = {c["pdb_id"] for c in pose_set["complexes"]}
    assert in_set == set(split["tuning"]) | set(split["held_out"])


def test_every_published_complex_is_on_the_tuning_side(split: dict) -> None:
    """They have already influenced the code; held-out must not contain them."""
    assert PUBLISHED_19 <= set(split["tuning"])
    assert not PUBLISHED_19 & set(split["held_out"])


def test_no_protein_system_spans_both_halves(pose_set: dict, split: dict) -> None:
    """A near-duplicate receptor in both halves would leak tuning into the benchmark."""
    system_of = {c["pdb_id"]: c["protein_system"] for c in pose_set["complexes"]}
    tuning_systems = {system_of[p] for p in split["tuning"]}
    held_out_systems = {system_of[p] for p in split["held_out"]}
    assert not tuning_systems & held_out_systems


def test_held_out_has_one_complex_per_system(pose_set: dict, split: dict) -> None:
    system_of = {c["pdb_id"]: c["protein_system"] for c in pose_set["complexes"]}
    systems = [system_of[p] for p in split["held_out"]]
    assert len(systems) == len(set(systems))


def test_held_out_is_declared_unmeasured(split: dict) -> None:
    assert split["held_out_status"] == "UNMEASURED"


def test_every_exclusion_carries_a_reason(pose_set: dict) -> None:
    assert pose_set["excluded"]
    for pdb_id, info in pose_set["excluded"].items():
        assert info["criterion"], pdb_id
        assert info["reason"], pdb_id


def test_metal_coordinated_complexes_are_kept_not_excluded(pose_set: dict) -> None:
    """Dropping them would remove every metalloenzyme and flatter the number."""
    kept_metal = [c for c in pose_set["complexes"] if c["metal_coordinated"]]
    assert len(kept_metal) >= 10
    criteria = {info["criterion"] for info in pose_set["excluded"].values()}
    assert "metal_coordinated" not in criteria


def test_no_upper_ligand_size_cut(pose_set: dict) -> None:
    assert pose_set["selection_criteria"]["max_ligand_heavy_atoms"] is None
    assert max(c["ligand_heavy_atoms"] for c in pose_set["complexes"]) > 60


# ---------------------------------------------------------------------------
# The tuning guard
# ---------------------------------------------------------------------------


def test_tuning_guard_accepts_tuning_ids(split: dict) -> None:
    sample = split["tuning"][:3]
    assert assert_tuning_only(sample, split) == [p.upper() for p in sample]


def test_tuning_guard_refuses_a_held_out_id(split: dict) -> None:
    with pytest.raises(ValueError, match="HELD-OUT"):
        assert_tuning_only([split["held_out"][0]], split)


def test_tuning_guard_refuses_an_unknown_id(split: dict) -> None:
    with pytest.raises(ValueError, match="Not in the tuning subset"):
        assert_tuning_only(["9ZZZ"], split)


def test_tuning_guard_reads_the_committed_split_by_default() -> None:
    loaded = load_split()
    assert loaded["set"] == "casf2013_pose_v1"
    with pytest.raises(ValueError):
        assert_tuning_only([loaded["held_out"][0]])


# ---------------------------------------------------------------------------
# Reading a docked PDBQT
# ---------------------------------------------------------------------------


MULTI_MODEL = """MODEL 1
REMARK VINA RESULT:   -9.1   0.000   0.000
ATOM      1  C   UNL     1       1.000   2.000   3.000  0.00  0.00    +0.000 C
ENDMDL
MODEL 2
REMARK VINA RESULT:   -8.4   1.234   2.345
ATOM      1  C   UNL     1       1.500   2.000   3.000  0.00  0.00    +0.000 C
ENDMDL
MODEL 3
REMARK VINA RESULT:   -7.2   3.100   5.600
ATOM      1  C   UNL     1       9.500   2.000   3.000  0.00  0.00    +0.000 C
ENDMDL
"""


def test_split_pdbqt_models(tmp_path: Path) -> None:
    path = tmp_path / "docked.pdbqt"
    path.write_text(MULTI_MODEL, encoding="utf-8")
    models = split_pdbqt_models(path)
    assert len(models) == 3
    assert "1.000   2.000" in models[0]
    assert "9.500" in models[2]
    assert "MODEL" not in models[0]


def test_split_pdbqt_models_handles_a_single_pose_without_model_records(tmp_path: Path) -> None:
    path = tmp_path / "one.pdbqt"
    path.write_text(
        "REMARK VINA RESULT:   -9.1   0.000   0.000\n"
        "ATOM      1  C   UNL     1       1.000   2.000   3.000  0.00  0.00    +0.000 C\n",
        encoding="utf-8",
    )
    assert len(split_pdbqt_models(path)) == 1


def test_mode_affinities(tmp_path: Path) -> None:
    path = tmp_path / "docked.pdbqt"
    path.write_text(MULTI_MODEL, encoding="utf-8")
    assert mode_affinities(path) == [-9.1, -8.4, -7.2]


# ---------------------------------------------------------------------------
# Ranking and selection
# ---------------------------------------------------------------------------


def test_ranks_are_competition_ranks_with_ties_sharing_the_best_rank() -> None:
    assert _ranks([-9.0, -8.0, -8.0, -7.0], ascending=True) == [1.0, 2.0, 2.0, 4.0]


def test_ranks_leave_missing_values_missing() -> None:
    assert _ranks([-9.0, None, -7.0], ascending=True) == [1.0, None, 2.0]


def _run(poses: list[dict], status: str = "pass") -> dict:
    return {"pdb_id": "TEST", "status": status, "poses": poses, "detail": ""}


def test_vina_top_is_the_first_mode() -> None:
    run = _run([
        {"mode_index": 1, "vina_affinity": -9.0, "rmsd_angstrom": 4.0, "rescores": {}},
        {"mode_index": 2, "vina_affinity": -8.0, "rmsd_angstrom": 0.9, "rescores": {}},
    ])
    assert select_pose(run, "vina_top") == 0


def test_oracle_takes_the_lowest_rmsd_in_the_ensemble() -> None:
    run = _run([
        {"mode_index": 1, "vina_affinity": -9.0, "rmsd_angstrom": 4.0, "rescores": {}},
        {"mode_index": 2, "vina_affinity": -8.0, "rmsd_angstrom": 0.9, "rescores": {}},
    ])
    assert select_pose(run, "oracle") == 1


def test_vinardo_top_uses_the_rescore_not_the_vina_score() -> None:
    run = _run([
        {"mode_index": 1, "vina_affinity": -9.0, "rmsd_angstrom": 4.0,
         "rescores": {"vinardo": -5.0}},
        {"mode_index": 2, "vina_affinity": -8.0, "rmsd_angstrom": 0.9,
         "rescores": {"vinardo": -7.5}},
    ])
    assert select_pose(run, "vinardo_top") == 1


def test_consensus_averages_ranks_and_breaks_ties_by_vina_order() -> None:
    # Vina ranks 1,2,3; Vinardo ranks 3,1,2 -> means 2.0, 1.5, 2.5.
    run = _run([
        {"mode_index": 1, "vina_affinity": -9.0, "rmsd_angstrom": 4.0,
         "rescores": {"vinardo": -5.0}},
        {"mode_index": 2, "vina_affinity": -8.0, "rmsd_angstrom": 0.9,
         "rescores": {"vinardo": -7.5}},
        {"mode_index": 3, "vina_affinity": -7.0, "rmsd_angstrom": 3.0,
         "rescores": {"vinardo": -6.0}},
    ])
    assert select_pose(run, "consensus") == 1


def test_consensus_falls_back_to_vina_order_when_nothing_was_rescored() -> None:
    run = _run([
        {"mode_index": 1, "vina_affinity": -9.0, "rmsd_angstrom": 4.0, "rescores": {}},
        {"mode_index": 2, "vina_affinity": -8.0, "rmsd_angstrom": 0.9, "rescores": {}},
    ])
    assert select_pose(run, "consensus") == 0


def test_validity_filter_skips_a_pose_that_failed_a_check() -> None:
    run = _run([
        {"mode_index": 1, "vina_affinity": -9.0, "rmsd_angstrom": 4.0, "rescores": {},
         "validity": {"valid": False, "failures": ["no_receptor_clash"]}},
        {"mode_index": 2, "vina_affinity": -8.0, "rmsd_angstrom": 0.9, "rescores": {},
         "validity": {"valid": True, "failures": []}},
    ])
    assert select_pose(run, "valid_vina_top") == 1


def test_validity_filter_keeps_an_unchecked_pose() -> None:
    """``None`` means "not checked", which must not read as invalid."""
    run = _run([
        {"mode_index": 1, "vina_affinity": -9.0, "rmsd_angstrom": 4.0, "rescores": {},
         "validity": {"valid": None, "failures": []}},
        {"mode_index": 2, "vina_affinity": -8.0, "rmsd_angstrom": 0.9, "rescores": {}},
    ])
    assert select_pose(run, "valid_vina_top") == 0


def test_validity_filter_falls_back_when_every_pose_is_invalid() -> None:
    """Returning nothing would silently shrink the denominator."""
    run = _run([
        {"mode_index": 1, "vina_affinity": -9.0, "rmsd_angstrom": 4.0, "rescores": {},
         "validity": {"valid": False}},
        {"mode_index": 2, "vina_affinity": -8.0, "rmsd_angstrom": 0.9, "rescores": {},
         "validity": {"valid": False}},
    ])
    assert select_pose(run, "valid_vina_top") == 0


def test_unknown_policy_raises() -> None:
    with pytest.raises(ValueError, match="Unknown selection policy"):
        select_pose(_run([{"mode_index": 1, "rmsd_angstrom": 1.0, "rescores": {}}]), "magic")


# ---------------------------------------------------------------------------
# Scoring a policy
# ---------------------------------------------------------------------------


def _payload(runs: list[dict]) -> dict:
    return {"arm": "t", "set": "s", "pdb_ids": [r["pdb_id"] for r in runs], "runs": runs}


def test_score_policy_counts_errors_separately_and_never_drops_them() -> None:
    runs = [
        {"pdb_id": "AAAA", "status": "pass", "detail": "",
         "poses": [{"mode_index": 1, "vina_affinity": -9.0, "rmsd_angstrom": 1.0,
                    "rescores": {}}]},
        {"pdb_id": "BBBB", "status": "error", "detail": "boom", "poses": []},
        {"pdb_id": "CCCC", "status": "no_native_ligand", "detail": "", "poses": []},
    ]
    scored = score_policy(_payload(runs), "vina_top")
    assert scored["n_complexes"] == 3
    assert scored["n_evaluated"] == 1
    assert scored["n_errors"] == 1 and scored["errors"] == ["BBBB"]
    assert scored["n_no_ligand"] == 1 and scored["no_ligand"] == ["CCCC"]
    assert {row["pdb_id"] for row in scored["per_complex"]} == {"AAAA", "BBBB"}


def test_success_rate_denominator_is_evaluated_complexes() -> None:
    runs = [
        {"pdb_id": "AAAA", "status": "pass", "detail": "",
         "poses": [{"mode_index": 1, "rmsd_angstrom": 1.0, "rescores": {}}]},
        {"pdb_id": "BBBB", "status": "pass", "detail": "",
         "poses": [{"mode_index": 1, "rmsd_angstrom": 3.0, "rescores": {}}]},
        {"pdb_id": "CCCC", "status": "error", "detail": "", "poses": []},
    ]
    scored = score_policy(_payload(runs), "vina_top")
    assert scored["n_evaluated"] == 2
    assert scored["n_pass"] == 1
    assert scored["success_rate_pct"] == 50.0


def test_success_criterion_matches_the_published_one() -> None:
    assert SUCCESS_RMSD_ANGSTROM == 2.0
    runs = [
        {"pdb_id": "AAAA", "status": "pass", "detail": "",
         "poses": [{"mode_index": 1, "rmsd_angstrom": 1.999, "rescores": {}}]},
        {"pdb_id": "BBBB", "status": "pass", "detail": "",
         "poses": [{"mode_index": 1, "rmsd_angstrom": 2.001, "rescores": {}}]},
    ]
    scored = score_policy(_payload(runs), "vina_top")
    assert scored["n_pass"] == 1


# ---------------------------------------------------------------------------
# The interval that keeps a small-n difference honest
# ---------------------------------------------------------------------------


def test_wilson_interval_matches_the_published_figure() -> None:
    """15/19 is the published 78.9 %; its 95 % interval is about 56-92 %."""
    low, high = wilson_interval(15, 19)
    assert 54.0 <= low <= 58.0
    assert 91.0 <= high <= 94.0


def test_wilson_interval_narrows_as_n_grows() -> None:
    narrow = wilson_interval(46, 58)
    wide = wilson_interval(15, 19)
    assert (narrow[1] - narrow[0]) < (wide[1] - wide[0])


def test_wilson_interval_of_an_empty_set_is_degenerate() -> None:
    assert wilson_interval(0, 0) == (0.0, 0.0)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _summary(arm: str, passes: dict[str, int], evaluated: int = 10) -> dict:
    return {
        "arm": arm,
        "set": "casf2013_pose_v1",
        "subset": "tuning",
        "settings": {},
        "cost": {"dock_seconds_median_per_complex": 30.0},
        "policies": {
            policy: {
                "policy": policy,
                "n_pass": n,
                "n_evaluated": evaluated,
                "success_rate_pct": round(100.0 * n / evaluated, 1),
                "median_rmsd_angstrom": 1.1,
                "success_rate_ci95_pct": list(wilson_interval(n, evaluated)),
            }
            for policy, n in passes.items()
        },
    }


def test_render_lever_table_quotes_deltas_in_complexes_not_percentages() -> None:
    from docking_pro.validation.pose_levers import render_lever_table

    summaries = [
        _summary("baseline", {"vina_top": 7, "consensus": 7, "valid_vina_top": 7, "oracle": 9}),
        _summary("pad10", {"vina_top": 5, "consensus": 6, "valid_vina_top": 5, "oracle": 8}),
    ]
    table = render_lever_table(summaries)
    assert "95 % CI" in table          # the baseline carries its interval
    assert "-2 complexes" in table     # and others a delta in complexes
    assert "7/10" in table and "5/10" in table


def test_render_lever_table_says_no_change_rather_than_plus_zero() -> None:
    from docking_pro.validation.pose_levers import render_lever_table

    summaries = [
        _summary("baseline", {"vina_top": 7, "consensus": 7, "valid_vina_top": 7, "oracle": 9}),
        _summary("keepions", {"vina_top": 7, "consensus": 7, "valid_vina_top": 7, "oracle": 9}),
    ]
    table = render_lever_table(summaries)
    assert "no change" in table
    assert "+0 complexes" not in table


def test_every_arm_in_arms_table_has_a_label() -> None:
    """A table row that cannot say what it changed is not a result."""
    from docking_pro.validation.pose_levers import ARM_LABELS

    assert "baseline" in ARM_LABELS
    for label in ARM_LABELS.values():
        assert label and not label.startswith("arm")


# ---------------------------------------------------------------------------
# The set builder's own determinism
# ---------------------------------------------------------------------------


def test_primary_description_picks_the_longest_chain_not_the_first() -> None:
    """RCSB does not order polymer_entities, so "first" made rebuilds disagree."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "build_pose_benchmark_set",
        Path(__file__).resolve().parents[1] / "scripts" / "build_pose_benchmark_set.py",
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    entry = {
        "polymer_entities": [
            {"rcsb_polymer_entity": {"pdbx_description": "Peptide ASVSA"},
             "entity_poly": {"rcsb_sample_sequence_length": 5}},
            {"rcsb_polymer_entity": {"pdbx_description": "Serine/threonine-protein kinase Chk1"},
             "entity_poly": {"rcsb_sample_sequence_length": 289}},
        ]
    }
    assert module.primary_description(entry) == "Serine/threonine-protein kinase Chk1"
    reversed_entry = {"polymer_entities": list(reversed(entry["polymer_entities"]))}
    assert module.primary_description(reversed_entry) == module.primary_description(entry)


def test_every_complex_carries_a_protein_label(pose_set: dict) -> None:
    for complex_record in pose_set["complexes"]:
        assert complex_record["protein"], complex_record["pdb_id"]


def _builder_module():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "build_pose_benchmark_set",
        Path(__file__).resolve().parents[1] / "scripts" / "build_pose_benchmark_set.py",
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_builder_refuses_to_redraw_a_frozen_split(tmp_path: Path, split: dict) -> None:
    """A re-run must not be able to move a complex between the halves."""
    module = _builder_module()
    path = tmp_path / "casf2013_pose_v1_split.json"
    path.write_text(json.dumps(split, indent=2), encoding="utf-8")

    redrawn = dict(split)
    redrawn["tuning"] = split["tuning"] + [split["held_out"][0]]
    redrawn["held_out"] = split["held_out"][1:]
    redrawn["frozen_at"] = "2099-01-01T00:00:00+00:00"

    with pytest.raises(module.FrozenSplitError, match="REFUSING to overwrite"):
        module.apply_freeze_guard(path, redrawn)


def test_builder_keeps_the_original_freeze_date_on_an_unchanged_rebuild(
    tmp_path: Path, split: dict
) -> None:
    module = _builder_module()
    path = tmp_path / "casf2013_pose_v1_split.json"
    path.write_text(json.dumps(split, indent=2), encoding="utf-8")

    rebuilt = dict(split)
    rebuilt["frozen_at"] = "2099-01-01T00:00:00+00:00"
    guarded = module.apply_freeze_guard(path, rebuilt)
    assert guarded["frozen_at"] == split["frozen_at"]


def test_builder_writes_a_split_where_none_exists(tmp_path: Path, split: dict) -> None:
    module = _builder_module()
    path = tmp_path / "absent.json"
    assert module.apply_freeze_guard(path, split) == split
