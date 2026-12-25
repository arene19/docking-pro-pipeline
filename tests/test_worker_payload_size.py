"""A screening batch's payload must not be capped by the argv limit.

Found while building the screening-power benchmark: one ``run_pipeline`` call
with 484 ligands died at Phase 2/3 with

    Target cdk2_6GUK failed: [Errno 7] Argument list too long: '/opt/venv/bin/python'

after receptor prep and all 484 ligand preparations had completed, so the user
paid about five minutes and got nothing back.

The cause is not the total argv size. Linux caps *one* argv entry at
``MAX_ARG_STRLEN``, a fixed 32 * PAGE_SIZE = 128 KiB, however large ``ARG_MAX``
is, and the whole batch payload — one job per ligand, roughly 270 bytes each —
went into a single entry. The ceiling therefore landed near 480 ligands.

The batch queue never hit it because ``batch/queue_runner.py`` chunks at
``BATCH_CHUNK_SIZE = 50``; the Setup tab and the REST API call ``run_pipeline``
unchunked and did.

The tests here are sized past 128 KiB on purpose. A ten-ligand payload proves
nothing: it fits in an argv entry and passes against the very implementation
these tests exist to reject.
"""

from __future__ import annotations

import json
import sys

import pytest

from docking_pro.pipeline import covalent_engine, docking_engine

#: Linux's per-argument ceiling: 32 pages of 4 KiB. Not configurable, and not
#: the same thing as ARG_MAX.
MAX_ARG_STRLEN = 32 * 4096

#: Comfortably past the ceiling, and past the ~480 ligands where real runs died.
LIGAND_COUNT = 800


def _ligand_jobs(count: int) -> list[dict]:
    """Jobs shaped like the real ones: the paths are what make them big."""
    return [
        {
            "ligand_name": f"ZINC{i:08d}",
            "ligand_pdbqt": f"/app/stations/Bench/work/ligands/prepared/ZINC{i:08d}.pdbqt",
            "output_pdbqt": f"/app/stations/Bench/results/poses/cdk2_6GUK/ZINC{i:08d}_docked.pdbqt",
            "exhaustiveness": 8,
            "seed": 42,
            "num_modes": 9,
        }
        for i in range(count)
    ]


def _payload(count: int = LIGAND_COUNT) -> dict:
    return {
        "target_name": "cdk2_6GUK",
        "receptor_pdbqt": "/app/stations/Bench/work/receptors/cdk2_6GUK.pdbqt",
        "box_params": {"center_x": 1.0, "center_y": 2.0, "center_z": 3.0, "size_x": 20, "size_y": 20, "size_z": 20},
        "ligand_jobs": _ligand_jobs(count),
    }


def test_the_fixture_is_actually_over_the_limit() -> None:
    """Guard the guard: if this payload ever shrinks, the tests below go quiet.

    800 jobs at roughly 270 bytes each is about 215 KiB, so it cannot be passed
    as one argv entry on Linux no matter how much total argv space is free.
    """
    payload_json = json.dumps(_payload())
    assert len(payload_json.encode("utf-8")) > MAX_ARG_STRLEN
    # And one ligand's worth is nowhere near it, which is why small runs worked.
    assert len(json.dumps(_payload(10)).encode("utf-8")) < MAX_ARG_STRLEN


def test_worker_payload_is_not_passed_as_an_argv_entry() -> None:
    """argv[1] is a path to the payload, never the payload itself."""
    seen: dict = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = list(cmd)
        seen["payload_on_disk"] = open(cmd[-1], encoding="utf-8").read()

        class Done:
            returncode = 0
            stdout = "{}"
            stderr = ""

        return Done()

    import docking_pro.pipeline.cancel as cancel

    original = cancel.run_cancellable_subprocess
    cancel.run_cancellable_subprocess = fake_run
    try:
        docking_engine._run_python_worker("print(1)", json.dumps(_payload()), timeout=10)
    finally:
        cancel.run_cancellable_subprocess = original

    cmd = seen["cmd"]
    assert cmd[0] == sys.executable
    # Every argv entry stays far below the ceiling, the payload path included.
    for entry in cmd:
        assert len(entry.encode("utf-8")) < MAX_ARG_STRLEN, entry[:80]
    # The payload did arrive, whole, by the other route.
    assert len(json.loads(seen["payload_on_disk"])["ligand_jobs"]) == LIGAND_COUNT


def test_worker_payload_file_is_removed_afterwards() -> None:
    """The parent cleans up, so a killed worker cannot leak the file."""
    import os

    seen: dict = {}

    def fake_run(cmd, **kwargs):
        seen["path"] = cmd[-1]
        assert os.path.exists(seen["path"]), "the worker must be able to read it while it runs"

        class Done:
            returncode = 0
            stdout = "{}"
            stderr = ""

        return Done()

    import docking_pro.pipeline.cancel as cancel

    original = cancel.run_cancellable_subprocess
    cancel.run_cancellable_subprocess = fake_run
    try:
        docking_engine._run_python_worker("print(1)", json.dumps(_payload()), timeout=10)
    finally:
        cancel.run_cancellable_subprocess = original
    assert not os.path.exists(seen["path"])


def test_worker_payload_file_is_removed_when_the_worker_raises() -> None:
    """Timeout and cancellation both leave through an exception."""
    import os

    seen: dict = {}

    def boom(cmd, **kwargs):
        seen["path"] = cmd[-1]
        raise TimeoutError("worker deadline")

    import docking_pro.pipeline.cancel as cancel

    original = cancel.run_cancellable_subprocess
    cancel.run_cancellable_subprocess = boom
    try:
        with pytest.raises(TimeoutError):
            docking_engine._run_python_worker("print(1)", json.dumps(_payload()), timeout=10)
    finally:
        cancel.run_cancellable_subprocess = original
    assert not os.path.exists(seen["path"])


def test_a_real_worker_receives_an_oversized_payload() -> None:
    """End to end against a real subprocess: this is the test that bit.

    Spawning this worker with the payload in argv raises OSError (Errno 7) on
    Linux before the process starts. It must now run and report every job.
    """
    worker = docking_engine.WORKER_PAYLOAD_PREAMBLE + (
        "\nprint(json.dumps({'jobs': len(payload['ligand_jobs']),"
        " 'last': payload['ligand_jobs'][-1]['ligand_name']}))\n"
    )
    proc = docking_engine._run_python_worker(worker, json.dumps(_payload()), timeout=120)

    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result["jobs"] == LIGAND_COUNT
    assert result["last"] == f"ZINC{LIGAND_COUNT - 1:08d}"


def test_every_worker_preamble_reads_the_payload_from_a_file() -> None:
    """A new worker cannot quietly reintroduce the limit.

    The three workers share one preamble; this fails if any of them goes back
    to ``json.loads(sys.argv[1])``.
    """
    preamble = docking_engine.WORKER_PAYLOAD_PREAMBLE
    assert "json.loads(sys.argv[1])" not in preamble
    assert "open(sys.argv[1]" in preamble

    import inspect

    sources = [
        inspect.getsource(docking_engine.run_vina_docking),
        inspect.getsource(docking_engine._run_vina_screening_batch),
        covalent_engine._COVALENT_WORKER_CODE,
    ]
    for source in sources:
        assert "json.loads(sys.argv[1])" not in source
    assert covalent_engine._COVALENT_WORKER_CODE.startswith(preamble)
