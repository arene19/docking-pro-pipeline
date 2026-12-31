"""Tests for the pose-accuracy lever harness and the set/split it runs on.

The split tests are the point of this file: they are what stops the held-out
subset from quietly turning into a second tuning set. They assert the
properties the split claims about itself - disjoint complexes, disjoint
protein systems, every published complex on the tuning side - against the
committed files rather than against a description of them.
"""

from __future__ import annotations

import json
import sys
import os
from pathlib import Path

import pytest

from docking_pro.validation import pose_levers
from docking_pro.validation.pose_levers import (
    held_out_status_text as pl_held_out_status_text,
    SUCCESS_RMSD_ANGSTROM,
    _ranks,
    assert_tuning_only,
    clopper_pearson_interval,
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


def test_held_out_is_sealed_against_a_second_run(split: dict) -> None:
    """GATE DIRECTION: refuses

    Was ``test_held_out_is_declared_unmeasured``, asserting the literal
    ``UNMEASURED``.  That assertion was correct for as long as the subset had
    never been docked, and it had to change in the run's own commit: leaving it
    would have made the authorised run red, and deleting it would have retired
    the only mechanical statement that the half is not silently re-dockable.

    So it is strengthened rather than retired, which is the stronger claim once
    the run has happened: the status must *name* a date, an arm and a commit in
    the exact wording ``held_out_status_text`` builds and the gate matches, and
    the docking gate must now refuse **every** token -- including the one that
    opened it.  A hand-written status in some other wording would pass a
    "not UNMEASURED" test and silently lock the published figure out of its own
    provenance, so the wording is what gets asserted.
    """
    status = split["held_out_status"]
    assert status != "UNMEASURED"
    assert status.startswith("MEASURED "), status
    assert "by arm heldout58-2026-12-30 at commit " in status, status

    from docking_pro.validation.pose_levers import refuse_held_out

    # The docking gate is shut for everyone now, the authorised token included.
    with pytest.raises(ValueError) as caught:
        refuse_held_out(split["held_out"][:1], split,
                        authorisation="heldout58-2026-12-30",
                        require_unmeasured=True)
    # The message, not just the type: a refusal that does not say which
    # complexes and why is the thing the earlier gate tests exist to prevent.
    assert "a second time" in str(caught.value)
    assert split["held_out"][0] in str(caught.value)
    # ... while the rate gate still accepts the arm the status names, so the
    # published figure stays re-derivable from its own artefacts. This call
    # RETURNS the held-out ids it found and does not raise; the function
    # signals refusal by raising, never by the value, so asserting [] here
    # would be asserting the wrong thing about a passing call.
    assert refuse_held_out(split["held_out"][:1], split,
                           authorisation="heldout58-2026-12-30") == [
        split["held_out"][0].upper()]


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
    """GATE DIRECTION: refuses."""
    with pytest.raises(ValueError, match="HELD-OUT"):
        assert_tuning_only([split["held_out"][0]], split)


def test_tuning_guard_refuses_an_unknown_id(split: dict) -> None:
    with pytest.raises(ValueError, match="Not in the tuning subset"):
        assert_tuning_only(["9ZZZ"], split)


def test_tuning_guard_reads_the_committed_split_by_default() -> None:
    """GATE DIRECTION: refuses."""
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
    """15/19 was the figure published until 2026-12-30 (78.9 %).

    Pinned as an estimator test, not as the headline: ``docs/VALIDATION.md``
    still prints this interval beside the withdrawn figure, and
    ``docs/decisions/POSE_ACCURACY_LEVERS.md`` is written against it throughout.
    The current published rate is 10/19; see
    ``test_validation_publication.py``.
    """
    assert wilson_interval(15, 19) == (56.7, 91.5)


def test_clopper_pearson_matches_the_exact_beta_quantiles() -> None:
    """Pinned to the published figure's exact interval, cross-checked on SciPy.

    The bisection exists so the harness needs no SciPy; this asserts it gets
    the same answer where SciPy happens to be installed, so the doc's claim
    that the two agree stays true rather than staying written down.
    """
    assert clopper_pearson_interval(15, 19) == (54.4, 93.9)
    beta = pytest.importorskip("scipy.stats").beta
    for passed, total in ((15, 19), (26, 36), (46, 58), (1, 3)):
        low = float(beta.ppf(0.025, passed, total - passed + 1)) * 100
        high = float(beta.ppf(0.975, passed + 1, total - passed)) * 100
        ours = clopper_pearson_interval(passed, total)
        assert abs(ours[0] - low) < 0.06, (passed, total, ours, low)
        assert abs(ours[1] - high) < 0.06, (passed, total, ours, high)


def test_clopper_pearson_is_never_narrower_than_wilson() -> None:
    """It is the conservative one; that is the whole reason to offer it."""
    for passed, total in ((0, 10), (1, 3), (15, 19), (26, 36), (46, 58), (10, 10)):
        low_w, high_w = wilson_interval(passed, total)
        low_c, high_c = clopper_pearson_interval(passed, total)
        assert low_c <= low_w + 1e-9, (passed, total)
        assert high_c >= high_w - 1e-9, (passed, total)


def test_clopper_pearson_edges_are_closed() -> None:
    assert clopper_pearson_interval(0, 10)[0] == 0.0
    assert clopper_pearson_interval(10, 10)[1] == 100.0
    assert clopper_pearson_interval(0, 0) == (0.0, 0.0)


def test_the_two_estimators_nearly_agree_once_n_is_the_held_out_size() -> None:
    """The divergence that forces a label is a small-n artefact, not a habit."""
    low_w, high_w = wilson_interval(46, 58)
    low_c, high_c = clopper_pearson_interval(46, 58)
    assert abs(low_c - low_w) < 1.5 and abs(high_c - high_w) < 1.5
    assert abs(clopper_pearson_interval(15, 19)[0] - wilson_interval(15, 19)[0]) > 2.0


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


# ---------------------------------------------------------------------------
# Guarding the machine window: checkpointing and fail-fast
# ---------------------------------------------------------------------------


class _FakeRedock:
    """Stands in for RedockingResult without docking anything."""

    def __init__(self, status: str = "error", detail: str = "Docking run failed: boom") -> None:
        self.status = status
        self.detail = detail
        self.rmsd_angstrom = None
        self.native_ligand_resname = "LIG"
        self.native_ligand_chain = "A"
        self.ligand_chemistry_source = "ccd"


@pytest.fixture
def stub_docking(monkeypatch, tmp_path: Path):
    """Make run_arm reach its own bookkeeping without touching Vina."""
    import docking_pro.pipeline.protein_prep as protein_prep
    import docking_pro.validation.benchmark_redocking as redocking
    import docking_pro.validation.receptor_validation as receptor_validation

    fake_pdb = tmp_path / "FAKE.pdb"
    fake_pdb.write_text("END\n", encoding="utf-8")
    monkeypatch.setattr(protein_prep, "download_pdb", lambda pdb_id, dest: str(fake_pdb))
    monkeypatch.setattr(
        redocking, "discover_native_ligand",
        lambda path: {"resname": "LIG", "chain": "A", "resnum": 1, "n_heavy": 20},
    )
    monkeypatch.setattr(
        receptor_validation, "validate_target_redocking",
        lambda *a, **k: _FakeRedock(),
    )
    return fake_pdb


def test_fail_fast_stops_at_the_first_poseless_complex(stub_docking, split: dict) -> None:
    """36 complexes that cannot dock cost a whole machine window; one is enough."""
    from docking_pro.validation.pose_levers import run_arm

    with pytest.raises(RuntimeError, match="produced no pose"):
        run_arm(split["tuning"][:4], arm="t", fail_fast=True)


def test_fail_fast_can_be_overridden(stub_docking, split: dict) -> None:
    from docking_pro.validation.pose_levers import run_arm

    payload = run_arm(split["tuning"][:2], arm="t", fail_fast=False)
    assert payload["n_done"] == 2
    assert payload["complete"] is True
    assert all(r["status"] == "error" for r in payload["runs"])


def test_checkpoint_is_rewritten_after_every_complex(
    stub_docking, split: dict, tmp_path: Path
) -> None:
    """An arm interrupted at complex 30 must leave 29 results, not nothing."""
    from docking_pro.validation.pose_levers import run_arm

    seen: list[int] = []
    checkpoint = tmp_path / "arms" / "t.json"

    def spy(message: str) -> None:
        if checkpoint.is_file():
            seen.append(json.loads(checkpoint.read_text(encoding="utf-8"))["n_done"])

    run_arm(split["tuning"][:3], arm="t", fail_fast=False,
            checkpoint_path=checkpoint, progress=spy)
    assert checkpoint.is_file()
    assert json.loads(checkpoint.read_text(encoding="utf-8"))["n_done"] == 3
    # The checkpoint was seen partway, not only at the end.
    assert seen and min(seen) < 3


def test_an_incomplete_arm_says_so(stub_docking, split: dict, tmp_path: Path) -> None:
    """A partial arm must not read as a finished one in the report."""
    from docking_pro.validation.pose_levers import run_arm, summarize_arm

    checkpoint = tmp_path / "t.json"
    run_arm(split["tuning"][:2], arm="t", fail_fast=False, checkpoint_path=checkpoint)
    partial = json.loads(checkpoint.read_text(encoding="utf-8"))
    # The last checkpoint written during the loop is the incomplete one.
    assert "complete" in partial
    partial["complete"] = False
    assert summarize_arm(partial)["complete"] is False


def test_atomic_write_text_leaves_no_temp_file_behind(tmp_path: Path) -> None:
    from docking_pro.validation.pose_levers import atomic_write_text

    target = tmp_path / "arm.json"
    atomic_write_text(target, '{"a": 1}\n')
    assert target.read_text(encoding="utf-8") == '{"a": 1}\n'
    assert sorted(p.name for p in tmp_path.iterdir()) == ["arm.json"]


def test_an_interrupted_write_does_not_empty_the_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The failure mode this replaces: ``Path.write_text`` truncates the
    destination *before* writing, so a process killed in that gap - or a disk
    that fills - leaves an empty file and an exception that says nothing about
    the loss.  The checkpoint is what makes a stopped machine window
    recoverable, so emptying it costs every complex already docked.
    """
    from docking_pro.validation import pose_levers

    target = tmp_path / "arm.json"
    pose_levers.atomic_write_text(target, '{"n_done": 29}\n')

    def boom(src: object, dst: object) -> None:
        raise OSError("interrupted at the worst possible moment")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        pose_levers.atomic_write_text(target, '{"n_done": 30}\n')

    assert target.read_text(encoding="utf-8") == '{"n_done": 29}\n'
    assert sorted(p.name for p in tmp_path.iterdir()) == ["arm.json"]


def test_the_checkpoint_is_written_through_the_atomic_writer(
    stub_docking, split: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Not a grep over the source: the writer is swapped for a spy and the arm
    is actually run, so the test fails if the call site drifts back."""
    from docking_pro.validation import pose_levers

    real = pose_levers.atomic_write_text
    calls: list[Path] = []

    def spy(path: object, text: str) -> Path:
        calls.append(Path(str(path)))
        return real(path, text)

    monkeypatch.setattr(pose_levers, "atomic_write_text", spy)
    checkpoint = tmp_path / "arms" / "t.json"
    pose_levers.run_arm(
        split["tuning"][:2], arm="t", fail_fast=False, checkpoint_path=checkpoint
    )
    assert len(calls) == 2
    assert all(path == checkpoint for path in calls)


# ---------------------------------------------------------------------------
# The post-docking passes must be visible from outside while they run
# ---------------------------------------------------------------------------


_TWO_MODEL_PDBQT = """\
MODEL 1
REMARK VINA RESULT:    -8.1      0.000      0.000
ATOM      1  C   LIG d   1       1.000   1.000   1.000  0.00  0.00    +0.000 C
ENDMDL
MODEL 2
REMARK VINA RESULT:    -7.2      1.400      2.100
ATOM      1  C   LIG d   1       2.000   1.000   1.000  0.00  0.00    +0.000 C
ENDMDL
"""


def _payload_with_runs(tmp_path: Path, n: int) -> dict:
    docked = tmp_path / "docked.pdbqt"
    docked.write_text(_TWO_MODEL_PDBQT, encoding="utf-8")
    receptor = tmp_path / "rec.pdbqt"
    receptor.write_text("ATOM      1  N   ALA A   1       0.000   0.000   0.000\n",
                        encoding="utf-8")
    return {
        "arm": "t",
        "runs": [
            {
                "pdb_id": f"X{i:03d}",
                "docked_pdbqt": str(docked),
                "receptor_pdbqt": str(receptor),
                "box_center": [0.0, 0.0, 0.0],
                "box_size": [20.0, 20.0, 20.0],
                "poses": [
                    {"mode_index": 1, "vina_affinity": -8.1},
                    {"mode_index": 2, "vina_affinity": -7.2},
                ],
            }
            for i in range(n)
        ],
    }


def test_the_validity_pass_reports_and_checkpoints_each_complex(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The defect this fixes: on 2026-12-28 the validity pass ran 17 minutes
    silently and could not be told apart from a hang, because it logged nothing
    and wrote nothing until it returned.
    """
    from docking_pro.pipeline import pose_validity
    from docking_pro.validation.pose_levers import validate_arm

    class _Verdict:
        def as_dict(self) -> dict:
            return {"valid": True, "checks": {}}

    monkeypatch.setattr(pose_validity, "posebusters_available", lambda: True)
    monkeypatch.setattr(
        pose_validity, "check_pose_from_pdbqt", lambda *a, **k: _Verdict()
    )

    payload = _payload_with_runs(tmp_path, 3)
    checkpoint = tmp_path / "arms" / "t.json"
    seen: list[str] = []
    n_done_at_each_step: list[int] = []

    def progress(message: str) -> None:
        seen.append(message)
        n_done_at_each_step.append(
            json.loads(checkpoint.read_text(encoding="utf-8"))["validity_n_done"]
            if checkpoint.is_file()
            else -1
        )

    validate_arm(payload, progress=progress, checkpoint_path=checkpoint)

    assert [m.split()[0] for m in seen] == ["[1/3]", "[2/3]", "[3/3]"]
    # The checkpoint is written before the next complex starts, not at the end.
    assert n_done_at_each_step == [1, 2, 3]
    assert json.loads(checkpoint.read_text(encoding="utf-8"))["validity_n_done"] == 3
    assert all(p["validity"]["valid"] is True
               for run in payload["runs"] for p in run["poses"])


def test_a_skipped_complex_is_still_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pass that goes quiet on the complexes it skips looks exactly like one
    that has stopped, so the skip must advance the counter too."""
    from docking_pro.pipeline import pose_validity
    from docking_pro.validation.pose_levers import validate_arm

    monkeypatch.setattr(pose_validity, "posebusters_available", lambda: True)
    monkeypatch.setattr(pose_validity, "check_pose_from_pdbqt",
                        lambda *a, **k: pytest.fail("should not be called"))

    payload = _payload_with_runs(tmp_path, 2)
    for run in payload["runs"]:
        run["poses"] = []
    seen: list[str] = []
    validate_arm(payload, progress=seen.append, checkpoint_path=tmp_path / "t.json")
    assert len(seen) == 2
    assert payload["validity_n_done"] == 2


def test_the_rescore_pass_reports_and_checkpoints_each_complex(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same guarantee for the rescore pass, with a stand-in for Vina so the
    test does not need the engine installed."""
    import sys
    import types

    class _FakeVina:
        def __init__(self, **kwargs: object) -> None:
            self.kwargs = kwargs

        def set_receptor(self, path: str) -> None:
            self.receptor = path

        def compute_vina_maps(self, center: list, box_size: list) -> None:
            self.center = center

        def set_ligand_from_file(self, path: str) -> None:
            self.ligand = path

        def score(self) -> list[float]:
            return [-6.25, 0.0, 0.0]

    monkeypatch.setitem(sys.modules, "vina", types.SimpleNamespace(Vina=_FakeVina))
    from docking_pro.validation.pose_levers import rescore_arm

    payload = _payload_with_runs(tmp_path, 3)
    checkpoint = tmp_path / "t.json"
    seen: list[str] = []
    rescore_arm(payload, engines=["vinardo"], progress=seen.append,
                checkpoint_path=checkpoint)

    assert [m.split()[0] for m in seen] == ["[1/3]", "[2/3]", "[3/3]"]
    assert json.loads(checkpoint.read_text(encoding="utf-8"))["rescore_n_done"] == 3
    # The pass still does its actual job.
    assert payload["rescored_with"] == ["vinardo"]
    assert all(p["rescores"]["vinardo"] == -6.25
               for run in payload["runs"] for p in run["poses"])


def test_the_prepared_receptor_is_found_where_the_pipeline_writes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression for the 2026-12-28 baseline arm: the helper searched
    ``proteins/``, which holds downloaded PDB input, so it returned ``None`` for
    all 36 complexes and the whole Vinardo leg was skipped in silence."""
    from docking_pro import paths
    from docking_pro.validation import pose_levers

    (tmp_path / "proteins" / "raw").mkdir(parents=True)
    (tmp_path / "proteins" / "raw" / "1ABC.pdb").write_text("ATOM\n", encoding="utf-8")
    (tmp_path / "pdbqt_receptors").mkdir()
    wanted = tmp_path / "pdbqt_receptors" / "lever_baseline_1ABC_allchains_protonated.pdbqt"
    wanted.write_text("ATOM\n", encoding="utf-8")

    monkeypatch.setattr(paths, "rel", lambda *parts: tmp_path.joinpath(*parts))
    assert pose_levers._find_receptor_pdbqt("lever_baseline_1ABC") == str(wanted)
    # Still honestly None when there is genuinely no receptor.
    assert pose_levers._find_receptor_pdbqt("lever_baseline_9ZZZ") is None


def test_a_rescore_that_scored_nothing_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The failure that hid the bug: every complex was skipped for the same
    missing key and the pass still printed "rescored 36 complexes", so two
    selection levers read as "no effect" when they were never measured."""
    import sys
    import types

    monkeypatch.setitem(sys.modules, "vina", types.SimpleNamespace(Vina=object))
    from docking_pro.validation.pose_levers import rescore_arm

    payload = _payload_with_runs(tmp_path, 3)
    for run in payload["runs"]:
        run["receptor_pdbqt"] = None

    rescore_arm(payload, engines=["vinardo"])

    assert payload["rescore_complexes_scored"] == 0
    assert payload["rescore_complexes_skipped"] == ["X000", "X001", "X002"]
    assert all(run["rescore_skipped"] == "missing receptor_pdbqt"
               for run in payload["runs"])
    # And it must not claim the engine ran.
    assert "rescored_with" not in payload


def test_the_protein_count_is_reported_beside_the_complex_count() -> None:
    """A binomial interval over 35 complexes assumes 35 independent trials. The
    tuning subset provides 13 proteins, so the complex count alone overstates
    the evidence and must never be printed without the protein count."""
    from docking_pro.validation.pose_levers import count_protein_systems, load_split

    split = load_split()
    tuning = split["tuning"]
    systems = count_protein_systems(tuning)
    assert systems == 13, systems
    assert systems < len(tuning)
    # Held-out was built one complex per system, so there it is one-to-one.
    held_out = split["held_out"]
    assert count_protein_systems(held_out) == len(held_out)


def test_the_protein_count_declines_rather_than_guesses() -> None:
    from docking_pro.validation.pose_levers import count_protein_systems

    assert count_protein_systems(["10GS"], "no_such_set_at_all") is None
    assert count_protein_systems([]) is None


def test_the_lever_table_prints_the_protein_count() -> None:
    """Printed beside the rate, so a reader cannot take 29/35 as 35 independent
    trials without also seeing that it is 13 proteins."""
    from docking_pro.validation.pose_levers import render_lever_table

    summaries = [_summary("baseline", {"vina_top": 7, "oracle": 9})]
    summaries[0]["policies"]["vina_top"]["n_protein_systems"] = 4
    table = render_lever_table(summaries)
    assert "4 proteins" in table

    # And it is omitted when it would be noise: one protein per complex.
    summaries[0]["policies"]["vina_top"]["n_protein_systems"] = 10
    assert "proteins" not in render_lever_table(summaries)


def test_the_held_out_seal_cannot_be_skipped(split: dict, tmp_path: Path) -> None:
    """GATE DIRECTION: refuses.

    ``skip_split_guard`` exists so a stubbed run can skip tuning-membership
    bookkeeping. It must not open a path to the sealed subset."""
    from docking_pro.validation.pose_levers import run_arm

    with pytest.raises(ValueError, match="HELD-OUT"):
        run_arm([split["held_out"][0]], arm="t", skip_split_guard=True,
                checkpoint_path=tmp_path / "t.json")


def test_a_rate_cannot_be_computed_from_a_held_out_complex(split: dict) -> None:
    """GATE DIRECTION: refuses.

    The last gate before a number: an arm file can arrive from anywhere, and
    the guard at docking time cannot see it."""
    from docking_pro.validation.pose_levers import summarize_arm

    payload = {
        "arm": "smuggled",
        "set": "casf2013_pose_v1",
        "pdb_ids": [split["held_out"][0]],
        "runs": [{
            "pdb_id": split["held_out"][0],
            "status": "pass",
            "poses": [{"mode_index": 1, "vina_affinity": -9.0, "rmsd_angstrom": 0.5}],
        }],
    }
    with pytest.raises(ValueError, match="HELD-OUT"):
        summarize_arm(payload)


def test_the_refusal_names_the_complexes_and_says_why(split: dict) -> None:
    """GATE DIRECTION: accepts and refuses."""
    from docking_pro.validation.pose_levers import refuse_held_out

    first, second = split["held_out"][0], split["held_out"][1]
    with pytest.raises(ValueError) as caught:
        refuse_held_out([first, "10GS", second], split)
    message = str(caught.value)
    assert first in message and second in message
    assert "10GS" not in message          # a tuning id is not accused
    assert "frozen in advance" in message
    # And it passes a pure-tuning list straight through, upper-cased.
    assert refuse_held_out(["10gs"], split) == ["10GS"]


# ---------------------------------------------------------------------------
# The one authorised run, and the gate shutting behind it
# ---------------------------------------------------------------------------

AUTH = "heldout58-2026-12-30"


def _split_measured(split: dict, token: str = AUTH) -> dict:
    """The committed split as it reads after the authorised run."""
    return {**split, "held_out_status":
            f"MEASURED 2026-12-30 by arm {token} at commit deadbee"}


def test_held_out_docking_opens_only_while_the_set_is_unmeasured(split: dict) -> None:
    """GATE DIRECTION: accepts and refuses.

    The benchmark has to be able to run once, or the seal protects a number
    that never gets measured."""
    from docking_pro.validation.pose_levers import refuse_held_out

    first = split["held_out"][0]
    unmeasured = {**split, "held_out_status": "UNMEASURED"}
    assert refuse_held_out([first], unmeasured, authorisation=AUTH,
                           require_unmeasured=True) == [first.upper()]


def test_a_second_authorised_docking_run_is_refused_by_the_same_token(split: dict) -> None:
    """GATE DIRECTION: refuses.

    The mistake a later chat makes in good faith: re-running the benchmark
    with the string that authorised it the first time."""
    from docking_pro.validation.pose_levers import refuse_held_out

    with pytest.raises(ValueError) as caught:
        refuse_held_out([split["held_out"][0]], _split_measured(split),
                        authorisation=AUTH, require_unmeasured=True)
    message = str(caught.value)
    assert "second time" in message
    assert "tuning subset instead" in message


def test_the_rate_gate_stays_open_for_the_arm_the_status_names(split: dict) -> None:
    """GATE DIRECTION: accepts and refuses.

    A published rate nobody can re-derive from the committed file is worse
    than one nobody checked, so summarising the authorised arm must keep
    working after the flip - and only that arm."""
    from docking_pro.validation.pose_levers import refuse_held_out

    first = split["held_out"][0]
    measured = _split_measured(split)
    assert refuse_held_out([first], measured, authorisation=AUTH) == [first.upper()]
    with pytest.raises(ValueError, match="does not name"):
        refuse_held_out([first], measured, authorisation="some-other-arm")


def test_the_rate_gate_is_not_a_bare_substring_test(split: dict) -> None:
    """GATE DIRECTION: accepts and refuses.

    Regression: it was, and almost anything opened it.

    The first version asked ``token in status``. Against a status reading
    "MEASURED 2026-12-30 by arm heldout58-2026-12-30 at commit deadbee", the
    tokens below are all substrings, so a payload claiming any of them got a
    held-out rate out of the harness. The gate now matches the token in its
    delimited context instead.
    """
    from docking_pro.validation.pose_levers import refuse_held_out

    measured = _split_measured(split)
    for loose in ("e", "2026", "MEASURED", "arm", "heldout58"):
        with pytest.raises(ValueError, match="HELD-OUT"):
            refuse_held_out([split["held_out"][0]], measured, authorisation=loose)
    # ... and the real one still passes, so the tightening did not close it
    # against the arm it exists for.
    assert refuse_held_out([split["held_out"][0]], measured, authorisation=AUTH) \
        == [split["held_out"][0].upper()]


def test_the_status_text_and_the_gate_agree(split: dict) -> None:
    """GATE DIRECTION: accepts and refuses.

    The format is load-bearing: a status in any other wording would lock the
    authorised arm out of its own figure."""
    from docking_pro.validation.pose_levers import (
        held_out_status_text, refuse_held_out)

    status = held_out_status_text(AUTH, "2026-12-30", "abc1234")
    measured = {**split, "held_out_status": status}
    assert refuse_held_out([split["held_out"][0]], measured, authorisation=AUTH) \
        == [split["held_out"][0].upper()]
    # A hand-written status that merely mentions the arm does not satisfy it,
    # which is the failure the sealing script exists to make impossible.
    hand = {**split, "held_out_status": f"measured 2026-12-30, arm {AUTH}"}
    with pytest.raises(ValueError, match="HELD-OUT"):
        refuse_held_out([split["held_out"][0]], hand, authorisation=AUTH)


def test_a_drifting_token_is_refused_not_repaired(split: dict) -> None:
    """GATE DIRECTION: accepts and refuses.

    The unrecoverable failure, pinned.

    The gate stripped its token and the sealing script did not, so one trailing
    space - a shell-quoting slip on ``--held-out-authorisation``, which the
    runner passes through unstripped - produced a status with a double space.
    The gate then refused the authorised arm its own figure while the docking
    gate stayed shut: figure unre-derivable, set unmeasurable, exit 0, no
    warning. Rejected at the earliest point now, rather than repaired at one
    of two places.
    """
    from docking_pro.validation.pose_levers import (
        held_out_status_text, refuse_held_out, validate_held_out_token)

    for bad in (f"{AUTH} ", f" {AUTH}", "held out 58", "run at commit zz",
                "x by arm y"):
        with pytest.raises(ValueError, match="Malformed authorisation token"):
            validate_held_out_token(bad)
    assert validate_held_out_token(AUTH) == AUTH

    # The drift is now unreachable through the gate as well.
    drifted = f"{AUTH} "
    status = held_out_status_text(AUTH, "2026-12-30", "abc1234")
    measured = {**split, "held_out_status": status}
    with pytest.raises(ValueError, match="HELD-OUT"):
        refuse_held_out([split["held_out"][0]], measured, authorisation=drifted)


def test_score_policy_is_gated_not_just_summarize_arm(split: dict) -> None:
    """GATE DIRECTION: refuses.

    score_policy is public and is the EARLIER point: render_per_complex_table
    reaches a success rate through it without touching summarize_arm."""
    from docking_pro.validation.pose_levers import score_policy

    payload = {
        "arm": "smuggled", "set": "casf2013_pose_v1",
        "pdb_ids": [split["held_out"][0]],
        "runs": [{"pdb_id": split["held_out"][0], "status": "pass",
                  "poses": [{"mode_index": 1, "vina_affinity": -9.0,
                             "rmsd_angstrom": 0.5}]}],
    }
    with pytest.raises(ValueError, match="HELD-OUT"):
        score_policy(payload, "vina_top")


def test_the_authorised_arm_can_still_be_scored_and_tabulated(split: dict, monkeypatch) -> None:
    """GATE DIRECTION: accepts and refuses.

    The ACCEPTING direction of the gate the write-up depends on.

    Every other test of this gate asks whether something wrong gets through.
    This asks the opposite, which on a set measurable once is the direction
    with no remedy: if ``score_policy`` refuses the authorised arm after the
    seal, the published figure and the per-complex table cannot be produced at
    all, and the run cannot be repeated to fix it.
    """
    import docking_pro.validation.pose_levers as pl

    measured = _split_measured(split)
    monkeypatch.setattr(pl, "load_split", lambda *a, **k: measured)
    ids = [p.upper() for p in split["held_out"][:3]]
    payload = {
        "arm": "heldout58", "set": "casf2013_pose_v1", "subset": "held_out",
        "held_out_authorisation": AUTH, "pdb_ids": ids,
        "runs": [{"pdb_id": i, "status": "pass", "seconds": 50.0,
                  "native_ligand_resname": "LIG",
                  "poses": [{"mode_index": 1, "vina_affinity": -9.0,
                             "rmsd_angstrom": 1.5}]} for i in ids],
    }
    scored = pl.score_policy(payload, "vina_top")
    assert scored["n_evaluated"] == 3 and scored["n_pass"] == 3

    table = pl.render_per_complex_table(payload)
    assert table.startswith("| PDB |")
    for i in ids:
        assert i in table

    # And the same payload claiming a token the status does not name is still
    # refused, so this is not the gate simply being open.
    denied = {**payload, "held_out_authorisation": "heldout58"}
    with pytest.raises(ValueError, match="HELD-OUT"):
        pl.score_policy(denied, "vina_top")


def test_an_empty_authorisation_is_not_an_authorisation(split: dict) -> None:
    """GATE DIRECTION: refuses."""
    from docking_pro.validation.pose_levers import refuse_held_out

    with pytest.raises(ValueError, match="empty authorisation"):
        refuse_held_out([split["held_out"][0]], split, authorisation="   ",
                        require_unmeasured=True)


def test_an_unauthorised_payload_is_still_refused_a_rate(split: dict) -> None:
    """GATE DIRECTION: refuses.

    The existing seal, restated against the new keyword: a payload with no
    authorisation key passes None and must behave exactly as before."""
    from docking_pro.validation.pose_levers import summarize_arm

    payload = {
        "arm": "smuggled", "set": "casf2013_pose_v1",
        "pdb_ids": [split["held_out"][0]],
        "runs": [{"pdb_id": split["held_out"][0], "status": "pass",
                  "poses": [{"mode_index": 1, "vina_affinity": -9.0,
                             "rmsd_angstrom": 0.5}]}],
    }
    with pytest.raises(ValueError, match="HELD-OUT"):
        summarize_arm(payload)


def test_before_the_flip_any_token_opens_the_rate_gate(split: dict, monkeypatch) -> None:
    """GATE DIRECTION: accepts.

    Pinned because it is a real window, not because it is desirable.

    While ``held_out_status`` reads UNMEASURED the rate gate accepts any
    non-empty token: the authorised run has to summarise its own arm before
    the status can record the commit that summary goes into, so the gate
    cannot require the flip it precedes.  What closes the window is the flip
    itself, after which only the named arm is summarizable - and the docking
    gate, which never accepts a token once the status moves, so nothing new
    can reach the subset to be summarised in the first place.  Written down
    here so a later reader finds it as a known shape rather than a hole.
    """
    import docking_pro.validation.pose_levers as pl

    monkeypatch.setattr(pl, "load_split", lambda *a, **k: {
        **split, "held_out_status": "UNMEASURED"})
    assert pl.refuse_held_out([split["held_out"][0]], authorisation="anything") \
        == [split["held_out"][0].upper()]


# ---------------------------------------------------------------------------
# The claims finding, checked rather than asserted in prose
# ---------------------------------------------------------------------------


def test_the_published_19_span_13_protein_systems(pose_set: dict) -> None:
    """The headline's denominator is 19 complexes but 13 independent systems."""
    system_of = {c["pdb_id"]: c["protein_system"] for c in pose_set["complexes"]}
    systems = {system_of[p] for p in PUBLISHED_19}
    assert len(PUBLISHED_19) == 19
    assert len(systems) == 13


def test_the_five_collapsing_groups_are_the_ones_named_in_the_write_up(
    pose_set: dict,
) -> None:
    system_of = {c["pdb_id"]: c["protein_system"] for c in pose_set["complexes"]}
    grouped: dict[str, set[str]] = {}
    for pdb_id in PUBLISHED_19:
        grouped.setdefault(system_of[pdb_id], set()).add(pdb_id)
    collapsing = {frozenset(v) for v in grouped.values() if len(v) > 1}
    assert collapsing == {
        frozenset({"1E66", "1GPK", "1H23"}),   # acetylcholinesterase
        frozenset({"10GS", "2GSS"}),           # glutathione S-transferase P1-1
        frozenset({"1HFS", "1SLN"}),           # stromelysin-1
        frozenset({"1BCU", "1OYT"}),           # alpha-thrombin
        frozenset({"1NVQ", "2BRB"}),           # Chk1
    }


def test_thrombin_pair_needs_connected_components_not_equal_accession_sets(
    pose_set: dict,
) -> None:
    """1OYT carries a hirudin peptide and 1BCU does not, so their sets differ."""
    system_of = {c["pdb_id"]: c["protein_system"] for c in pose_set["complexes"]}
    assert system_of["1BCU"] == system_of["1OYT"]
    assert "+" in system_of["1BCU"]  # the component spans more than one accession


def test_published_misses_match_the_committed_2026_12_06_record() -> None:
    """The write-up cites that run's outcomes; this checks it cites them right."""
    results = (Path(__file__).resolve().parents[1]
               / "docs" / "validation" / "2026-12-06" / "default_results.json")
    assert results.is_file(), f"published record missing at {results}"
    payload = json.loads(results.read_text(encoding="utf-8"))
    summary = payload["summary"]["vina"]
    assert summary["failed_complexes"] == ["10GS", "1H23", "1SLN", "4TMN"]
    assert summary["no_ligand_complexes"] == ["1A30"]
    assert summary["n_evaluated"] == 19 and summary["n_pass"] == 15


def test_per_complex_table_shows_the_mode_each_policy_picked() -> None:
    """A policy that "improved" by picking mode 4 must be visible as such."""
    from docking_pro.validation.pose_levers import render_per_complex_table

    payload = {
        "arm": "baseline", "set": "casf2013_pose_v1", "pdb_ids": ["1O3F"],
        "runs": [{
            "pdb_id": "1O3F", "status": "pass", "detail": "",
            "native_ligand_resname": "696", "seconds": 31.4,
            "poses": [
                {"mode_index": 1, "vina_affinity": -9.0, "rmsd_angstrom": 3.10,
                 "rescores": {"vinardo": -5.0}},
                {"mode_index": 2, "vina_affinity": -8.6, "rmsd_angstrom": 2.40,
                 "rescores": {"vinardo": -6.0}},
                {"mode_index": 3, "vina_affinity": -8.1, "rmsd_angstrom": 0.80,
                 "rescores": {"vinardo": -8.0}},
            ],
        }],
    }
    table = render_per_complex_table(payload)
    assert "`1O3F`" in table and "696" in table
    assert "3.10 (1)" in table      # shipped behaviour picked the worst pose
    assert "0.80 (3)" in table      # consensus and oracle reach mode 3
    assert "2.30" in table          # oracle gap = 3.10 - 0.80


def test_per_complex_table_names_the_status_of_a_complex_with_no_rmsd() -> None:
    from docking_pro.validation.pose_levers import render_per_complex_table

    payload = {
        "arm": "baseline", "set": "casf2013_pose_v1", "pdb_ids": ["XXXX"],
        "runs": [{"pdb_id": "XXXX", "status": "error", "detail": "boom",
                  "native_ligand_resname": None, "seconds": 2.0, "poses": []}],
    }
    table = render_per_complex_table(payload)
    assert "(error)" in table


def test_a_scored_policy_carries_both_intervals_each_named() -> None:
    """An unlabelled interval invites a reader to recompute the other one."""
    from docking_pro.validation.pose_levers import summarize_arm

    payload = {
        "arm": "baseline", "set": "casf2013_pose_v1", "subset": "tuning",
        "pdb_ids": ["A", "B"], "settings": {}, "wall_clock_seconds": 1.0,
        "runs": [
            {"pdb_id": "A", "status": "pass", "detail": "", "seconds": 1.0,
             "poses": [{"mode_index": 1, "rmsd_angstrom": 1.0, "rescores": {}}]},
            {"pdb_id": "B", "status": "pass", "detail": "", "seconds": 1.0,
             "poses": [{"mode_index": 1, "rmsd_angstrom": 3.0, "rescores": {}}]},
        ],
    }
    scored = summarize_arm(payload)["policies"]["vina_top"]
    assert scored["success_rate_ci95_wilson_pct"] == list(wilson_interval(1, 2))
    assert scored["success_rate_ci95_clopper_pearson_pct"] == list(
        clopper_pearson_interval(1, 2)
    )
    # The house estimator is the conservative one, and the printed field says so.
    assert scored["success_rate_ci95_estimator"] == "Clopper-Pearson"
    assert scored["success_rate_ci95_pct"] == scored[
        "success_rate_ci95_clopper_pearson_pct"
    ]


def test_the_lever_table_names_the_estimator_it_prints() -> None:
    from docking_pro.validation.pose_levers import render_lever_table

    summaries = [
        _summary("baseline", {"vina_top": 7, "consensus": 7, "valid_vina_top": 7,
                              "oracle": 9}),
    ]
    summaries[0]["policies"]["vina_top"]["success_rate_ci95_estimator"] = "Clopper-Pearson"
    table = render_lever_table(summaries)
    assert "(Clopper-Pearson)" in table


# ---------------------------------------------------------------------------
# What prepared each receptor, and how many threads Vina got.  Both were
# unrecorded in the 2026-12-06 run and in my own baseline arm, and between them
# they are the whole difference between "the number did not reproduce" and
# "a different pipeline was measured".


def test_the_prep_tool_is_read_from_the_pipelines_own_sidecar(tmp_path: Path) -> None:
    from docking_pro.validation.pose_levers import read_prep_tool

    receptor = tmp_path / "lever_baseline_1H23_allchains_protonated.pdbqt"
    receptor.write_text("ATOM\n", encoding="utf-8")
    assert read_prep_tool(str(receptor)) is None          # no sidecar: say so

    # The sidecar REPLACES the .pdbqt extension. Writing it at the appended
    # path - receptor.pdbqt.prep_tool.json - is the mistake the first version of
    # this function made, and a fixture built the same wrong way agrees with it,
    # so pin the wrong path as NOT read before pinning the right one as read.
    wrong = Path(str(receptor) + ".prep_tool.json")
    wrong.write_text(json.dumps({"tool": "meeko"}), encoding="utf-8")
    assert read_prep_tool(str(receptor)) is None
    wrong.unlink()

    side = receptor.with_suffix(".prep_tool.json")
    side.write_text(json.dumps({"tool": "adfr", "heterogens_stripped": []}), encoding="utf-8")
    assert read_prep_tool(str(receptor)) == "adfr"
    # Never a guess and never a default to the best tier: a silent fallback must
    # not come back looking like Meeko.
    side.write_text("{not json", encoding="utf-8")
    assert read_prep_tool(str(receptor)) is None
    side.write_text(json.dumps({"heterogens_stripped": []}), encoding="utf-8")
    assert read_prep_tool(str(receptor)) is None
    assert read_prep_tool(None) is None


def test_the_tally_counts_unrecorded_receptors_too() -> None:
    from docking_pro.validation.pose_levers import prep_tool_tally

    payload = {"runs": [{"receptor_prep_tool": "meeko"}, {"receptor_prep_tool": "adfr"},
                        {"receptor_prep_tool": "meeko"}, {"pdb_id": "1H23"}]}
    assert prep_tool_tally(payload) == {"adfr": 1, "meeko": 2, "unrecorded": 1}


def test_effective_n_cpu_separates_what_was_asked_from_what_vina_gets() -> None:
    from docking_pro.validation.pose_levers import effective_n_cpu, visible_cpu_count

    pinned = effective_n_cpu(4)
    assert pinned["configured"] == 4 and pinned["effective"] == 4
    assert pinned["source"] == "config"
    # The shipped default is null, and that is the case that cannot be read off
    # the configuration at all.
    shipped = effective_n_cpu(None)
    assert shipped["configured"] is None
    assert shipped["source"] == "cpu_count"
    assert shipped["effective"] == visible_cpu_count()
    assert shipped["effective"] is not None and shipped["effective"] >= 1


def test_the_arm_payload_really_carries_both(monkeypatch, tmp_path: Path) -> None:
    """Exercised through the builder, not read off the source.

    The first version of this recording was a line after ``return {`` - correct
    to read, never executed, and every arm file would have carried
    ``prep_tool_tally: None`` while the tests stayed green.  So the assertion
    that matters is on the dict the builder hands back.
    """
    from datetime import datetime, timezone

    from docking_pro.validation import pose_levers as pl

    receptor = tmp_path / "lever_x_1H23_allchains_protonated.pdbqt"
    receptor.write_text("ATOM\n", encoding="utf-8")
    receptor.with_suffix(".prep_tool.json").write_text(
        json.dumps({"tool": "adfr"}), encoding="utf-8"
    )
    run = pl.ComplexRun(pdb_id="1H23", status="pass")
    run.receptor_pdbqt = str(receptor)
    run.receptor_prep_tool = pl.read_prep_tool(run.receptor_pdbqt)

    payload = pl._arm_payload(
        arm="x", set_name="casf2013_pose_v1", wanted=["1H23"], runs=[run],
        started=datetime.now(timezone.utc), started_monotonic=0.0, padding=4.0,
        box_offset_angstrom=0.0, box_offset_axis="x", force_cubic_size=None,
        dock_overrides=None, prep_overrides=None, workflow=None, complete=True,
    )
    assert payload["prep_tool_tally"] == {"adfr": 1}
    assert payload["runs"][0]["receptor_prep_tool"] == "adfr"
    assert payload["effective_n_cpu"]["source"] == "cpu_count"

    pinned = pl._arm_payload(
        arm="x", set_name="casf2013_pose_v1", wanted=["1H23"], runs=[run],
        started=datetime.now(timezone.utc), started_monotonic=0.0, padding=4.0,
        box_offset_angstrom=0.0, box_offset_axis="x", force_cubic_size=None,
        dock_overrides={"n_cpu": 1}, prep_overrides=None, workflow=None, complete=True,
    )
    assert pinned["effective_n_cpu"] == {
        "configured": 1, "visible_to_process": pl.visible_cpu_count(),
        "effective": 1, "source": "config",
    }


def test_the_prep_toolchain_is_recorded_even_when_absent() -> None:
    """Three keys always, "absent" rather than a missing key.

    A key that disappears when the tool is missing reads, in a diff of two arm
    files, as a field that was never collected - which is how the 2026-12-06
    run's missing ADFR became invisible rather than recorded.
    """
    from docking_pro.validation.pose_levers import prep_path_versions
    from docking_pro.workflow.run_manager import snapshot_environment_versions

    got = prep_path_versions()
    assert set(got) == {"pdbfixer", "openmm", "prepare_receptor"}
    assert all(isinstance(v, str) and v for v in got.values())

    # And every value is the product's own, not a second reading of the same
    # tool. Pinning the key set alone let this function drift into saying
    # "absent" where the snapshot said "not importable" -- one fact, two
    # vocabularies, both in an arm file. The mapping is explicit because the
    # arm keeps its own name for the ADFR binary.
    env = snapshot_environment_versions()
    assert got["pdbfixer"] == env["pdbfixer"]
    assert got["openmm"] == env["openmm"]
    assert got["prepare_receptor"] == env["adfr_prepare_receptor"]


def test_the_arm_payload_records_the_prep_toolchain(tmp_path: Path) -> None:
    from datetime import datetime, timezone

    from docking_pro.validation import pose_levers as pl

    payload = pl._arm_payload(
        arm="x", set_name="casf2013_pose_v1", wanted=["1H23"],
        runs=[pl.ComplexRun(pdb_id="1H23", status="pass")],
        started=datetime.now(timezone.utc), started_monotonic=0.0, padding=4.0,
        box_offset_angstrom=0.0, box_offset_axis="x", force_cubic_size=None,
        dock_overrides=None, prep_overrides=None, workflow=None, complete=True,
    )
    prep = payload["prep_path_versions"]
    env = payload["environment"]
    assert set(prep) == {"pdbfixer", "openmm", "prepare_receptor"}
    # Beside the product's snapshot AND agreeing with it, within one payload.
    # Both keys stay: the arm's provenance keeps its own name. What goes is the
    # assertion that used to stand here -- "pdbfixer" not in environment --
    # which pinned another module's key set from this file and would have been
    # satisfied by the arm and the product disagreeing, which is the state this
    # now forbids.
    assert prep["pdbfixer"] == env["pdbfixer"]
    assert prep["openmm"] == env["openmm"]
    assert prep["prepare_receptor"] == env["adfr_prepare_receptor"]


def test_run_location_identifies_the_place_without_naming_it() -> None:
    """The point of the fingerprint is that it answers "same place?" and
    nothing else. This test is mostly about what must NOT be in the output: an
    arm file goes to a Git remote, and the literal answer would put the owner's
    hostname and home directory there."""
    import socket

    from docking_pro.validation.pose_levers import run_location

    got = run_location()
    assert set(got) == {
        "root_fingerprint", "host_fingerprint", "in_container", "note"
    }
    for key in ("root_fingerprint", "host_fingerprint"):
        assert len(got[key]) == 12
        assert all(c in "0123456789abcdef" for c in got[key]), got[key]
    assert got["in_container"] in {"True", "False"}

    blob = json.dumps(got)
    for secret in (socket.gethostname(), os.getcwd(), str(Path.home())):
        if secret:
            assert secret not in blob, f"{secret!r} leaked into the arm record"
    # And the obvious near-misses: no drive letters, no separators, no user name.
    assert "Users" not in blob and "home/" not in blob
    assert "\\" not in blob


def test_run_location_is_stable_and_discriminating(monkeypatch) -> None:
    """Equal means the same place; unequal means a different one. A fingerprint
    that is stable but not discriminating would answer "same place" always."""
    import socket

    from docking_pro.validation import pose_levers as pl

    first = pl.run_location()
    assert pl.run_location() == first          # stable across calls

    monkeypatch.setattr(socket, "gethostname", lambda: "some-other-box")
    moved = pl.run_location()
    assert moved["host_fingerprint"] != first["host_fingerprint"]
    assert moved["root_fingerprint"] == first["root_fingerprint"]


def test_the_arm_payload_records_where_it_ran() -> None:
    from datetime import datetime, timezone

    from docking_pro.validation import pose_levers as pl

    payload = pl._arm_payload(
        arm="x", set_name="casf2013_pose_v1", wanted=["1H23"],
        runs=[pl.ComplexRun(pdb_id="1H23", status="pass")],
        started=datetime.now(timezone.utc), started_monotonic=0.0, padding=4.0,
        box_offset_angstrom=0.0, box_offset_axis="x", force_cubic_size=None,
        dock_overrides=None, prep_overrides=None, workflow=None, complete=True,
    )
    assert payload["run_location"]["root_fingerprint"]
    # The VALUE must be absent, not the word: `note` says "hostname" on purpose,
    # and an assertion against the word fails on the field's own documentation
    # while catching nothing.
    import socket

    assert socket.gethostname() not in json.dumps(payload["run_location"])


# ---------------------------------------------------------------------------
# Re-measuring an arm under a different RMSD metric
#
# These exist because the 2026-12-28 baseline arm was measured with a metric
# that has since been withdrawn, and its poses - the expensive part - are still
# on disk. Re-measuring them is only honest if the re-measurement can say which
# metric it used, keeps what it replaced, and refuses rather than guesses when
# it cannot identify the reference ligand.
# ---------------------------------------------------------------------------


def _remeasurable_arm(tmp_path: Path, *, rmsds: list[float]) -> dict:
    """An arm payload whose one complex has a real docked PDBQT on disk."""
    docked = tmp_path / "docked.pdbqt"
    docked.write_text(MULTI_MODEL, encoding="utf-8")
    return {
        "arm": "fixture",
        "set": "casf2013_pose_v1",
        "pdb_ids": ["10GS"],
        "runs": [{
            "pdb_id": "10GS",
            "status": "pass",
            "detail": "",
            "raw_pdb": str(tmp_path / "10GS.pdb"),
            "docked_pdbqt": str(docked),
            "receptor_pdbqt": None,
            "native_ligand_resname": "VWW",
            "native_ligand_chain": "A",
            "native_ligand_resnum": 4,
            "native_smiles": "CCO",
            "top_rmsd_angstrom": rmsds[0],
            "poses": [
                {"mode_index": i + 1, "vina_affinity": a, "rmsd_angstrom": v,
                 "rescores": {}}
                for i, (a, v) in enumerate(zip([-9.1, -8.4, -7.2], rmsds))
            ],
        }],
    }


def test_rmsd_metric_identity_names_the_call_the_shipped_function_makes() -> None:
    from docking_pro.pipeline import analysis

    identity = pose_levers.rmsd_metric_identity()
    assert identity["function"].endswith("calculate_docking_rmsd")
    # The claim this probe is used to support: the metric in force is CalcRMS,
    # and GetBestRMS - which superimposes, and produced the withdrawn figure -
    # is not reachable in it.
    assert "CalcRMS" in identity["rdkit_rmsd_calls"]
    assert "GetBestRMS" not in identity["rdkit_rmsd_calls"]
    assert len(identity["source_sha256_12"]) == 12
    assert identity == pose_levers.rmsd_metric_identity_of(analysis.calculate_docking_rmsd)


def test_rmsd_metric_identity_reports_nothing_for_a_function_with_no_rmsd_call() -> None:
    """The control: an empty answer has to be reachable, or a wrong-name probe
    that always returns empty would read exactly like this one returning a true
    'no RMSD call here'."""

    def not_an_rmsd_function(a: int, b: int) -> int:
        return a + b

    identity = pose_levers.rmsd_metric_identity_of(not_an_rmsd_function)
    assert identity["rdkit_rmsd_calls"] == ["none found in source"]
    assert identity["function"].endswith("not_an_rmsd_function")


def test_rmsd_metric_identity_sees_a_superimposing_call_when_there_is_one() -> None:
    """And the other control: it must be able to *find* the withdrawn metric,
    or 'GetBestRMS not in the calls' above would be a fact about the probe."""

    def superimposing(probe, ref):  # pragma: no cover - never executed
        return AllChem.GetBestRMS(probe, ref)  # noqa: F821

    calls = pose_levers.rmsd_metric_identity_of(superimposing)["rdkit_rmsd_calls"]
    assert calls == ["GetBestRMS"]


def test_recover_resnum_prefers_what_the_run_recorded() -> None:
    value, source = pose_levers.recover_native_ligand_resnum(
        {"native_ligand_resnum": 7, "raw_pdb": "/nonexistent.pdb"}
    )
    assert (value, source) == (7, "recorded by the run")


def test_recover_resnum_reports_an_absent_raw_pdb_rather_than_defaulting() -> None:
    value, source = pose_levers.recover_native_ligand_resnum(
        {"raw_pdb": "/nonexistent.pdb"}
    )
    assert value is None
    assert source.startswith("not recoverable")


def test_recover_resnum_refuses_when_the_rederived_ligand_disagrees(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A recovery that quietly accepts a different ligand would re-measure the
    poses against the wrong crystal reference and report it in the same column."""
    raw = tmp_path / "10GS.pdb"
    raw.write_text("END\n", encoding="utf-8")
    import docking_pro.validation.benchmark_redocking as br

    monkeypatch.setattr(
        br, "discover_native_ligand",
        lambda path: {"resname": "OTHER", "chain": "A", "resnum": 9, "n_heavy": 30},
    )
    value, source = pose_levers.recover_native_ligand_resnum(
        {"raw_pdb": str(raw), "native_ligand_resname": "VWW", "native_ligand_chain": "A"}
    )
    assert value is None
    assert "run says 'VWW'" in source and "re-derived 'OTHER'" in source


def test_recover_resnum_accepts_a_rederived_ligand_that_agrees(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control for the test above: the agreement path has to work, or the
    refusal would be unconditional."""
    raw = tmp_path / "10GS.pdb"
    raw.write_text("END\n", encoding="utf-8")
    import docking_pro.validation.benchmark_redocking as br

    monkeypatch.setattr(
        br, "discover_native_ligand",
        lambda path: {"resname": "VWW", "chain": "A", "resnum": 9, "n_heavy": 30},
    )
    value, source = pose_levers.recover_native_ligand_resnum(
        {"raw_pdb": str(raw), "native_ligand_resname": "VWW", "native_ligand_chain": "A"}
    )
    assert value == 9
    assert source.startswith("re-derived")


def test_remeasure_replaces_the_rmsd_column_and_keeps_what_it_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _remeasurable_arm(tmp_path, rmsds=[0.07, 1.20, 3.40])
    monkeypatch.setattr(pose_levers, "per_mode_rmsds",
                        lambda *a, **k: [28.11, 1.20, 3.41])
    out = pose_levers.remeasure_arm(payload, repair_receptors=False)
    poses = out["runs"][0]["poses"]
    assert [p["rmsd_angstrom"] for p in poses] == [28.11, 1.20, 3.41]
    assert [p["rmsd_angstrom_before_remeasure"] for p in poses] == [0.07, 1.20, 3.40]
    assert out["runs"][0]["top_rmsd_angstrom"] == 28.11
    assert out["runs"][0]["top_rmsd_angstrom_before_remeasure"] == 0.07
    # Two of three changed; the one that did not is not counted as if it had.
    assert out["remeasurements"][-1]["poses_whose_value_changed"] == 2
    assert out["rmsd_metric_before_remeasure"] == "unrecorded"


def test_remeasure_twice_does_not_shift_the_original_out_of_reach(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hazard this guards: a second re-measurement overwriting the kept
    column with the first re-measurement's output, after which the arm no longer
    records what it originally measured and nothing says so."""
    payload = _remeasurable_arm(tmp_path, rmsds=[0.07, 1.20, 3.40])
    monkeypatch.setattr(pose_levers, "per_mode_rmsds", lambda *a, **k: [28.11, 1.20, 3.41])
    payload = pose_levers.remeasure_arm(payload, repair_receptors=False)
    monkeypatch.setattr(pose_levers, "per_mode_rmsds", lambda *a, **k: [9.99, 9.99, 9.99])
    payload = pose_levers.remeasure_arm(payload, repair_receptors=False)
    poses = payload["runs"][0]["poses"]
    assert [p["rmsd_angstrom"] for p in poses] == [9.99, 9.99, 9.99]
    assert [p["rmsd_angstrom_before_remeasure"] for p in poses] == [0.07, 1.20, 3.40]
    assert len(payload["remeasurements"]) == 2
    assert payload["remeasurements"][-1]["poses_whose_prior_value_was_kept"] == 0


def test_remeasure_refuses_when_the_file_has_a_different_number_of_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _remeasurable_arm(tmp_path, rmsds=[0.07, 1.20, 3.40])
    monkeypatch.setattr(pose_levers, "per_mode_rmsds", lambda *a, **k: [1.0, 2.0])
    out = pose_levers.remeasure_arm(payload, repair_receptors=False)
    assert out["remeasure_complexes_failed"] == ["10GS"]
    assert "2 models on disk vs 3 recorded" in out["runs"][0]["remeasure_skipped"]
    # And it left the column alone rather than half-writing it.
    assert [p["rmsd_angstrom"] for p in out["runs"][0]["poses"]] == [0.07, 1.20, 3.40]
    assert "rmsd_angstrom_before_remeasure" not in out["runs"][0]["poses"][0]


def test_remeasure_refuses_a_complex_whose_reference_ligand_is_unidentifiable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _remeasurable_arm(tmp_path, rmsds=[0.07, 1.20, 3.40])
    payload["runs"][0].pop("native_ligand_resnum")
    called: list[int] = []
    monkeypatch.setattr(pose_levers, "per_mode_rmsds",
                        lambda *a, **k: called.append(1) or [1.0, 2.0, 3.0])
    out = pose_levers.remeasure_arm(payload, repair_receptors=False)
    assert out["remeasure_complexes_failed"] == ["10GS"]
    assert called == [], "it must not measure against a ligand it could not identify"


def test_remeasure_repairs_a_receptor_path_and_marks_it_as_repaired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _remeasurable_arm(tmp_path, rmsds=[0.07, 1.20, 3.40])
    monkeypatch.setattr(pose_levers, "per_mode_rmsds", lambda *a, **k: [1.0, 2.0, 3.0])
    monkeypatch.setattr(pose_levers, "_find_receptor_pdbqt",
                        lambda name: f"/prepared/{name}.pdbqt")
    monkeypatch.setattr(pose_levers, "read_prep_tool", lambda path: "meeko")
    out = pose_levers.remeasure_arm(payload)
    run = out["runs"][0]
    assert run["receptor_pdbqt"] == "/prepared/lever_fixture_10GS.pdbqt"
    assert run["receptor_pdbqt_repaired"] is True
    assert run["receptor_prep_tool"] == "meeko"
    assert out["remeasurements"][-1]["receptors_repaired"] == 1


def test_remeasure_leaves_a_receptor_the_run_recorded_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control for the repair: a field recorded at docking time must not be
    relabelled as repaired, or the arm loses the distinction the mark exists for."""
    payload = _remeasurable_arm(tmp_path, rmsds=[0.07, 1.20, 3.40])
    payload["runs"][0]["receptor_pdbqt"] = "/recorded/at/dock/time.pdbqt"
    monkeypatch.setattr(pose_levers, "per_mode_rmsds", lambda *a, **k: [1.0, 2.0, 3.0])
    monkeypatch.setattr(pose_levers, "_find_receptor_pdbqt",
                        lambda name: "/should/not/be/used.pdbqt")
    out = pose_levers.remeasure_arm(payload)
    assert out["runs"][0]["receptor_pdbqt"] == "/recorded/at/dock/time.pdbqt"
    assert "receptor_pdbqt_repaired" not in out["runs"][0]
    assert out["remeasurements"][-1]["receptors_repaired"] == 0


def test_run_arm_records_the_resnum_so_later_arms_need_no_recovery() -> None:
    """The recording gap the recovery exists for, closed at the source: a new
    arm stores which copy of the ligand it measured against."""
    from dataclasses import fields

    names = {f.name for f in fields(pose_levers.ComplexRun)}
    assert "native_ligand_resnum" in names
    source = Path(pose_levers.__file__).read_text(encoding="utf-8")
    assert 'native_ligand_resnum=ligand.get("resnum")' in source


def test_the_seal_refuses_when_its_own_gate_check_would_be_vacuous(
    split: dict, tmp_path: Path
) -> None:
    """GATE DIRECTION: accepts and refuses.

    refuse_held_out([]) returns [] without raising -- an empty id list cannot
    leak -- so a verification built on an empty probe reports success having
    checked nothing. seal_held_out.py guarded both of its gate checks with
    ``if probe_ids:``, so an arm file with no ``pdb_ids`` sealed at rc 0 and did
    not even print its own "verified" line. The seal is the irreversible step:
    the docking gate shuts on the flip for every token, so a silent skip there
    is unrecoverable. A probe id outside the held-out half is vacuous for the
    same reason -- nothing leaks, so the gate accepts whatever token it is
    handed.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "seal_held_out", Path(__file__).resolve().parents[1] / "scripts" / "seal_held_out.py"
    )
    seal = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(spec and seal or seal)

    def run(arm: dict) -> tuple[int, str]:
        sp = tmp_path / "split.json"
        # The real split is sealed from 2026-12-30 onwards, and this test is
        # about the gate check the seal runs BEFORE flipping it, so the copy it
        # operates on is forced back to UNMEASURED. Without this the script
        # exits 3 (already sealed) and never reaches the vacuity check, which
        # would read as the vacuity guard passing.
        pre_seal = dict(split, held_out_status="UNMEASURED")
        sp.write_text(json.dumps(pre_seal), encoding="utf-8")
        ap = tmp_path / "arm.json"
        ap.write_text(json.dumps(arm), encoding="utf-8")
        argv = ["seal_held_out.py",
                "--split", str(sp), "--arm-file", str(ap), "--token", AUTH,
                "--date", "2026-12-30", "--commit", "deadbeef"]
        old_argv = sys.argv
        sys.argv = argv
        try:
            rc = seal.main()
        finally:
            sys.argv = old_argv
        return rc, json.loads(sp.read_text(encoding="utf-8"))["held_out_status"]

    base = {"arm": "heldout58", "set": "casf2013_pose_v1", "subset": "held_out",
            "held_out_authorisation": AUTH, "runs": []}

    # No pdb_ids: the check would run on an empty list, which cannot fail.
    rc, status = run(dict(base))
    assert rc == 8 and status == "UNMEASURED"

    # A probe id from the tuning half: nothing leaks, so the gate would accept
    # any token at all and the check would prove nothing.
    rc, status = run({**base, "pdb_ids": ["10GS"]})
    assert rc == 8 and status == "UNMEASURED"

    # CONTROL, the accepting direction: an honest arm still seals, or the two
    # refusals above would be indistinguishable from a script that never works.
    rc, status = run({**base, "pdb_ids": [split["held_out"][0].upper()]})
    assert rc == 0
    assert status == pl_held_out_status_text(AUTH, "2026-12-30", "deadbeef")


def test_every_gate_test_declares_which_direction_it_asserts() -> None:
    """The imbalance has to be countable by someone who did not write these.

    A refusal test and an acceptance test read as one test written from either
    side, and they are not: a refusal test passes when the gate is broken SHUT,
    which on a set measurable once is the unrecoverable state. Before that was
    noticed the direction lived only in the bodies, and no count would have
    surfaced it -- nor could the author's. Asked twice how lopsided it was, I
    answered "six, with one acceptance" once and "nine of thirteen" the other
    time, and the mechanical count below is a third number. Three hand counts
    of one file, none agreeing, is the argument for labelling; no single one of
    those figures is. So every test of the held-out gate declares its direction
    in its first docstring line, and this test fails loudly on one that does
    not.

    It asserts no ratio -- a threshold here would be invented. It asserts that
    the ratio is READABLE without opening the bodies, and prints it.

    SO READ WHAT IT DOES NOT DO. This is a LABELLING test, not a balance test.
    It cannot fail on a bad ratio: fifteen refusals and one acceptance passes it
    exactly as 8/1/7 does, and the two bare assertions below check only that
    each direction is represented at all, not that the balance is defensible. A
    green suite here says "every gate test declares its direction" and says
    nothing whatever about whether the directions are balanced -- which is a
    judgement for a reader, from the printed counts. The name invites the wrong
    reading, so this paragraph is the correction; the counts in the output are
    the finding.
    """
    import ast

    src = Path(__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    # The filter IS the instrument. run_arm earns its place here because
    # test_the_held_out_seal_cannot_be_skipped reaches the gate only through
    # it, and was invisible to this audit until a labelled test turned up
    # missing from the audit's own count.
    gate_calls = ("refuse_held_out", "_authorise_held_out", "validate_held_out_token",
                  "held_out_status_text", "score_policy", "summarize_arm",
                  "assert_tuning_only", "render_per_complex_table", "run_arm")
    missing, directions = [], {"refuses": 0, "accepts": 0, "accepts and refuses": 0}
    for node in tree.body:
        if not (isinstance(node, ast.FunctionDef) and node.name.startswith("test_")):
            continue
        body_src = ast.get_source_segment(src, node) or ""
        if "held_out" not in body_src and "AUTH" not in body_src:
            continue
        if not any(c in body_src for c in gate_calls):
            continue
        if node.name == "test_every_gate_test_declares_which_direction_it_asserts":
            continue  # it names the gate symbols as string literals
        doc = (ast.get_docstring(node) or "").splitlines()
        first = doc[0] if doc else ""
        if not first.startswith("GATE DIRECTION: "):
            missing.append(node.name)
            continue
        directions[first[len("GATE DIRECTION: "):].rstrip(".")] += 1

    assert not missing, (
        "these tests exercise the held-out gate but do not say which direction "
        "they assert; add 'GATE DIRECTION: refuses' / 'accepts' / 'accepts and "
        "refuses' as the first docstring line: " + ", ".join(sorted(missing))
    )
    print("gate test directions:", directions)
    # Floor only: the instrument must be able to SEE both directions, or it is
    # not measuring anything. This is not a balance check -- see the docstring.
    assert directions["refuses"] > 0
    assert directions["accepts"] + directions["accepts and refuses"] > 0


def test_an_error_and_a_miss_are_interchangeable_for_the_fixed_58_headline() -> None:
    """GATE DIRECTION: accepts

    The amendment to the held-out protocol rests on exactly this assertion, so
    it is asserted rather than argued.

    Invocation 1 of the held-out 58 aborted at complex 1 of 58: ``fail_fast``
    trips when ``index == 1`` produces no pose, and 1IGJ -- whose DGX ligand the
    product cannot prepare -- happens to sort first in the registered order.
    Invocation 2 adds ``--no-fail-fast`` so an un-preparable complex is recorded
    as a row instead of halting the set.  The claim that this cannot flatter the
    published figure is the claim here: over the pre-registered denominator of
    **58**, a complex that ERRORS and a complex that docks far from the crystal
    pose contribute identically.  Were that false, re-invoking the arm after
    seeing one error would be a lever on the headline, and the one-shot property
    would be spent rather than preserved.

    The control is the third payload: a complex that actually docks well MUST
    move the interval, or this test cannot fail and proves nothing.
    """
    ids = [f"X{i:03d}" for i in range(58)]

    def payload_with_first(first_row: dict) -> dict:
        runs = [first_row] + [
            {"pdb_id": pid, "status": "pass", "detail": "",
             "poses": [{"mode_index": 1, "rmsd_angstrom": 1.0, "rescores": {}}]}
            for pid in ids[1:]
        ]
        return {"arm": "t", "set": "casf2013_pose_v1", "pdb_ids": ids, "runs": runs}

    errored = payload_with_first(
        {"pdb_id": ids[0], "status": "error", "detail": "CCD chemistry", "poses": []})
    missed = payload_with_first(
        {"pdb_id": ids[0], "status": "pass", "detail": "",
         "poses": [{"mode_index": 1, "rmsd_angstrom": 9.0, "rescores": {}}]})
    hit = payload_with_first(
        {"pdb_id": ids[0], "status": "pass", "detail": "",
         "poses": [{"mode_index": 1, "rmsd_angstrom": 0.9, "rescores": {}}]})

    s_err = score_policy(errored, "vina_top")
    s_miss = score_policy(missed, "vina_top")
    s_hit = score_policy(hit, "vina_top")

    # An error is never counted as a pass, and never silently dropped.
    assert s_err["n_pass"] == 57 and s_err["n_errors"] == 1
    assert s_err["errors"] == [ids[0]]
    assert s_miss["n_pass"] == 57 and s_miss["n_errors"] == 0
    assert s_hit["n_pass"] == 58

    # The load-bearing claim: over the fixed denominator of 58 the errored and
    # the far-docked payloads are the same published figure.
    headline_err = clopper_pearson_interval(s_err["n_pass"], 58)
    headline_miss = clopper_pearson_interval(s_miss["n_pass"], 58)
    assert headline_err == headline_miss

    # Control: a complex that docks well must move it, or nothing above is a test.
    headline_hit = clopper_pearson_interval(s_hit["n_pass"], 58)
    assert headline_hit != headline_err

    # And the two differ for the reason claimed -- the denominator the harness
    # stores is NOT 58 when a complex errors, which is why the README reports
    # the stored field and the headline as two separate quantities.
    assert s_err["n_evaluated"] == 57 and s_miss["n_evaluated"] == 58
