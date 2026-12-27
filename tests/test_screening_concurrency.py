"""Worker/thread resolution for screening throughput.

The point of the split is that it is a *throughput* setting: it changes how
many compounds dock at once and how many CPU threads each docking gets, and it
changes nothing Vina computes. These tests pin both halves of that -- the
arithmetic of the split, and the places it must not leak into.
"""

from __future__ import annotations

import pytest

from docking_pro.pipeline.docking_engine import _order_rows_like_jobs, _shard_ligand_jobs
from docking_pro.pipeline.pipeline_utils import (
    DEFAULT_SCREENING_WORKERS,
    MAX_SCREENING_WORKERS,
    SCREENING_WORKERS_ENV,
    resolve_screening_concurrency,
)
from docking_pro.pipeline.run_defaults import DEFAULT_DOCKING_PARAMS, DEFAULT_WORKFLOW


@pytest.fixture(autouse=True)
def _no_env_override(monkeypatch):
    """Every test states its own override; none inherits the machine's."""
    monkeypatch.delenv(SCREENING_WORKERS_ENV, raising=False)


# --- the automatic split ---------------------------------------------------


@pytest.mark.parametrize("cores", [1, 2, 3, 4, 8, 16, 64])
def test_the_default_is_main_s_behaviour_on_every_machine(cores):
    """Fan-out was measured on 2026-12-27 and it lost: 0.92x on a 2x4 split,
    0.81x on 4x2, in the 8-core container. Until a measurement earns it, auto
    means what main did -- one docking at a time, every core."""
    got = resolve_screening_concurrency(cpu_cores=cores)
    assert got.workers == 1
    assert got.threads_per_worker == cores
    assert got.source == "auto"
    assert got.cpu_cores == cores


def test_the_shipped_default_is_one_worker():
    """A guard on the constant itself: raising it without re-running the arms
    would ship a 19% regression."""
    assert DEFAULT_SCREENING_WORKERS == 1


@pytest.mark.parametrize(
    "cores,workers,expected_threads",
    [(16, 4, 4), (16, 2, 8), (8, 2, 4), (16, 8, 2), (64, 8, 8)],
)
def test_an_override_fills_the_machine_without_oversubscribing(
    cores, workers, expected_threads
):
    """The mechanism stays reachable for the 16-core host the defect was
    measured on, where the idle capacity an 8-core container cannot reproduce
    may still be there."""
    got = resolve_screening_concurrency(workers, cpu_cores=cores)
    assert (got.workers, got.threads_per_worker) == (workers, expected_threads)
    assert got.workers * got.threads_per_worker <= cores


@pytest.mark.parametrize("asked", [1024, MAX_SCREENING_WORKERS + 1])
def test_the_cap_binds_an_override_too_not_only_the_automatic_path(asked, monkeypatch):
    """Each worker is a whole interpreter with its own copy of the grid, so an
    operator asking for a thousand must not get a thousand."""
    assert resolve_screening_concurrency(asked, cpu_cores=1024).workers == MAX_SCREENING_WORKERS
    monkeypatch.setenv(SCREENING_WORKERS_ENV, str(asked))
    assert resolve_screening_concurrency(cpu_cores=1024).workers == MAX_SCREENING_WORKERS


# --- overrides -------------------------------------------------------------


def test_config_setting_pins_the_worker_count():
    got = resolve_screening_concurrency(3, cpu_cores=16)
    assert (got.workers, got.threads_per_worker) == (3, 5)
    assert got.source == "config:screening_workers"


def test_env_override_beats_the_config_setting(monkeypatch):
    monkeypatch.setenv(SCREENING_WORKERS_ENV, "2")
    got = resolve_screening_concurrency(8, cpu_cores=16)
    assert got.workers == 2
    assert got.source == f"env:{SCREENING_WORKERS_ENV}"


@pytest.mark.parametrize("bad", ["", "   ", "nonsense", "0", "-4", "2.5", None])
def test_an_unusable_override_falls_back_to_auto_rather_than_failing(bad, monkeypatch):
    """A bad setting must never be the reason a run dies."""
    if bad is None:
        monkeypatch.delenv(SCREENING_WORKERS_ENV, raising=False)
    else:
        monkeypatch.setenv(SCREENING_WORKERS_ENV, bad)
    got = resolve_screening_concurrency(bad, cpu_cores=16)
    assert got.workers == 1
    assert got.source == "auto"


def test_override_above_the_core_count_is_clamped_to_it():
    got = resolve_screening_concurrency(99, cpu_cores=4)
    assert got.workers == 4
    assert got.threads_per_worker == 1


# --- n_cpu keeps meaning what it meant -------------------------------------


def test_pinned_n_cpu_still_sets_the_thread_count():
    got = resolve_screening_concurrency(cpu_cores=16, n_cpu=8)
    assert got.threads_per_worker == 8
    assert got.source == "auto:n_cpu"


@pytest.mark.parametrize("pinned", [1, 2, 8, 16])
def test_pinned_n_cpu_keeps_the_single_worker_behaviour_it_always_had(pinned):
    """``n_cpu`` is a cap on what the run may take of the machine. Fanning
    ``n_cpu=1`` out over eight workers would hand it eight times the CPU it
    asked for, which is the opposite of what it said."""
    got = resolve_screening_concurrency(cpu_cores=16, n_cpu=pinned)
    assert got.workers == 1
    assert got.threads_per_worker == pinned


def test_pinned_n_cpu_is_clamped_to_the_machine():
    got = resolve_screening_concurrency(cpu_cores=4, n_cpu=64)
    assert got.threads_per_worker == 4
    assert got.workers == 1


def test_an_explicit_worker_count_wins_the_split_but_not_the_threads():
    got = resolve_screening_concurrency(4, cpu_cores=16, n_cpu=2)
    assert (got.workers, got.threads_per_worker) == (4, 2)


# --- batch size ------------------------------------------------------------


def test_workers_never_exceed_the_compounds_there_are_to_dock():
    """Eight workers over three ligands is eight map computations for five idle
    workers."""
    got = resolve_screening_concurrency(8, cpu_cores=64, job_count=3)
    assert got.workers == 3


def test_a_single_ligand_batch_runs_exactly_as_it_did_before():
    got = resolve_screening_concurrency(8, cpu_cores=16, job_count=1)
    assert (got.workers, got.threads_per_worker) == (1, 16)


def test_an_empty_batch_still_resolves_to_a_usable_split():
    got = resolve_screening_concurrency(8, cpu_cores=16, job_count=0)
    assert got.workers == 1


def test_manifest_entry_reports_the_whole_split():
    entry = resolve_screening_concurrency(cpu_cores=16).as_manifest_entry()
    assert entry == {
        "screening_workers": 1,
        "threads_per_worker": 16,
        "cpu_cores": 16,
        "source": "auto",
    }


# --- sharding --------------------------------------------------------------


def _jobs(n: int) -> list[dict]:
    return [{"ligand_name": f"L{i}"} for i in range(n)]


def test_sharding_loses_no_compound_and_duplicates_none():
    jobs = _jobs(10)
    shards = _shard_ligand_jobs(jobs, 4)
    assert len(shards) == 4
    flat = [job for shard in shards for job in shard]
    assert sorted(j["ligand_name"] for j in flat) == sorted(j["ligand_name"] for j in jobs)
    assert len(flat) == len(jobs)


def test_sharding_interleaves_so_no_worker_gets_every_heavy_compound():
    shards = _shard_ligand_jobs(_jobs(8), 4)
    assert [[j["ligand_name"] for j in shard] for shard in shards] == [
        ["L0", "L4"],
        ["L1", "L5"],
        ["L2", "L6"],
        ["L3", "L7"],
    ]


def test_sharding_never_returns_an_empty_shard():
    shards = _shard_ligand_jobs(_jobs(2), 8)
    assert shards == [[{"ligand_name": "L0"}], [{"ligand_name": "L1"}]]


def test_one_shard_is_the_whole_batch_in_its_original_order():
    jobs = _jobs(5)
    assert _shard_ligand_jobs(jobs, 1) == [jobs]


def test_rows_come_back_in_batch_order_whatever_order_the_shards_finished_in():
    jobs = _jobs(4)
    rows = [{"ligand_name": "L3"}, {"ligand_name": "L0"}, {"ligand_name": "L2"}, {"ligand_name": "L1"}]
    assert [r["ligand_name"] for r in _order_rows_like_jobs(rows, jobs)] == [
        "L0",
        "L1",
        "L2",
        "L3",
    ]


def test_a_partial_shard_drops_no_row_it_did_produce():
    """A recovered shard yields fewer rows than jobs; the rest must still line up."""
    jobs = _jobs(4)
    rows = [{"ligand_name": "L2"}, {"ligand_name": "L0"}]
    assert [r["ligand_name"] for r in _order_rows_like_jobs(rows, jobs)] == ["L0", "L2"]


def test_a_row_for_no_known_job_is_kept_rather_than_silently_dropped():
    ordered = _order_rows_like_jobs(
        [{"ligand_name": "stranger"}, {"ligand_name": "L0"}], _jobs(1)
    )
    assert [r["ligand_name"] for r in ordered] == ["L0", "stranger"]


# --- where the setting must not leak ---------------------------------------


def test_the_setting_is_workflow_not_a_docking_parameter():
    """A throughput knob in docking_params would enter the protocol identity the
    cache fingerprint and the release floors compare runs on."""
    assert "screening_workers" in DEFAULT_WORKFLOW
    assert DEFAULT_WORKFLOW["screening_workers"] is None
    assert "screening_workers" not in DEFAULT_DOCKING_PARAMS


def test_the_manifest_records_how_the_run_was_executed(tmp_path):
    """A manifest that records every docking parameter and nothing about the
    execution cannot tell a four-hour run from the same science in one hour."""
    from docking_pro.workflow.run_manager import build_run_manifest

    manifest = build_run_manifest(
        tmp_path / "run_x",
        {"workflow": {"screening_workers": 3}, "docking_params": {"n_cpu": 2}},
        {},
    )
    execution = manifest["execution"]
    assert execution["screening_workers"] == 3
    assert execution["threads_per_worker"] == 2
    assert execution["source"] == "config:screening_workers"
    assert execution["cpu_cores"] >= 1
