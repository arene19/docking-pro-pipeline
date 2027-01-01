"""The manifest's record of how a run was executed.

Q8 is a timing baseline. A wall-clock number that cannot say how many CPU
threads produced it is hard to compare against a later one, so the manifest
records the thread count alongside every docking parameter it already kept.
"""

from __future__ import annotations

import multiprocessing

from docking_pro.workflow.run_manager import build_run_manifest


def _manifest(tmp_path, config):
    return build_run_manifest(tmp_path / "run_x", config, {})


def test_an_unpinned_run_reports_every_core_it_had(tmp_path):
    execution = _manifest(tmp_path, {"docking_params": {"n_cpu": None}})["execution"]
    assert execution["cpu_cores"] == multiprocessing.cpu_count()
    assert execution["cpu_threads"] == multiprocessing.cpu_count()
    assert execution["cpu_source"] == "all_cores"


def test_a_pinned_run_reports_the_pin_and_says_it_was_pinned(tmp_path):
    execution = _manifest(tmp_path, {"docking_params": {"n_cpu": 2}})["execution"]
    assert execution["cpu_threads"] == 2
    assert execution["cpu_source"] == "docking_params.n_cpu"


def test_a_pin_above_the_machine_reports_what_vina_actually_got(tmp_path):
    """Not what was asked for: resolve_cpu_count clamps to the real cores, and
    the manifest has to agree with the engine, not with the config."""
    execution = _manifest(tmp_path, {"docking_params": {"n_cpu": 4096}})["execution"]
    assert execution["cpu_threads"] == multiprocessing.cpu_count()


def test_one_docking_at_a_time_is_recorded_not_assumed(tmp_path):
    """So a run made under some other arrangement cannot be mistaken for one
    of these by a later reader."""
    assert _manifest(tmp_path, {})["execution"]["concurrent_dockings"] == 1


def test_the_block_is_present_even_for_a_failed_run(tmp_path):
    manifest = build_run_manifest(
        tmp_path / "run_y", {}, {}, status="failed", error="boom"
    )
    assert manifest["execution"]["cpu_cores"] >= 1


def test_a_missing_docking_params_block_does_not_break_the_manifest(tmp_path):
    assert _manifest(tmp_path, {})["execution"]["cpu_source"] == "all_cores"


def test_an_unusable_n_cpu_does_not_fail_the_run(tmp_path):
    """A manifest field must never be the reason a finished run reports nothing."""
    execution = _manifest(tmp_path, {"docking_params": {"n_cpu": "nonsense"}})["execution"]
    assert execution["cpu_threads"] == multiprocessing.cpu_count()


def test_a_nonsense_pin_is_reported_as_all_cores(tmp_path):
    """KNOWN-PROBLEMS #126: -1 / 'nonsense' fall back to every core; say so."""
    for bad in (-1, "nonsense", 0):
        execution = _manifest(tmp_path, {"docking_params": {"n_cpu": bad}})["execution"]
        assert execution["cpu_threads"] == multiprocessing.cpu_count()
        assert execution["cpu_source"] == "all_cores", bad
