"""Regression tests for PR 4: docking hangs and stale conjugates.

Findings from docs/reviews/07-engines-prep.md:

- 07#1  a worker that prints more than the pipe buffer blocks until the deadline
- 07#3  Meeko's write_string success flag was ignored, caching an empty PDBQT
- 07#4  stale Meeko flex output was promoted into a different cache key
- 07#7  covalent docking had no timeout and no cancel check
- 07#11 covalent prep passed -o without .pdbqt, then re-blessed an old conjugate
- 07#12 tether overrides were not part of the covalent cache key
"""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
import threading
import types
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import MagicMock, patch

import pytest

from docking_pro.pipeline import cancel as cancel_mod
from docking_pro.pipeline import docking_engine

# Comfortably above the 64 KiB Linux pipe buffer (and Windows' smaller one).
BIG = 1024 * 1024


def _run_with_deadline(fn, seconds: float):
    """Call ``fn`` on a daemon thread; fail instead of hanging the suite."""
    box: dict = {}

    def target() -> None:
        try:
            box["value"] = fn()
        except BaseException as exc:  # noqa: BLE001 - re-raised below
            box["error"] = exc

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(seconds)
    assert not thread.is_alive(), f"call still blocked after {seconds}s (pipe not drained)"
    if "error" in box:
        raise box["error"]
    return box["value"]


@pytest.fixture(autouse=True)
def _reset_cancel_state():
    cancel_mod.clear_cancel()
    yield
    cancel_mod.clear_cancel()


# ---------------------------------------------------------------------------
# 07#1 — output larger than the pipe buffer
# ---------------------------------------------------------------------------


def test_python_worker_returns_result_larger_than_pipe_buffer() -> None:
    """A batch worker's single JSON result can exceed the pipe buffer."""
    worker = (
        "import json, sys\n"
        "sys.stderr.write('log line\\n' * 40000)\n"
        f"print(json.dumps([{{'ligand_name': 'L%d' % i, 'pad': 'x' * 200}} for i in range({BIG // 200})]))\n"
    )
    proc = _run_with_deadline(lambda: docking_engine._run_python_worker(worker, "{}", 120), 60)

    assert proc.returncode == 0
    rows = json.loads(proc.stdout.strip().splitlines()[-1])
    assert len(rows) == BIG // 200
    assert len(proc.stderr) >= 40000 * len("log line\n")


def test_gnina_subprocess_returns_large_log() -> None:
    from docking_pro.pipeline import gnina_engine

    cmd = [sys.executable, "-c", f"import sys; sys.stdout.write('m' * {BIG}); sys.stderr.write('e' * {BIG})"]
    returncode, log = _run_with_deadline(lambda: gnina_engine._run_gnina_subprocess(cmd, 120), 60)

    assert returncode == 0
    assert log.count("m") == BIG
    assert log.count("e") == BIG


@pytest.mark.skipif(sys.platform == "win32", reason="process-group termination is POSIX-only")
def test_timeout_still_raises_and_keeps_partial_output() -> None:
    cmd = [sys.executable, "-c", "import sys, time; print('started', flush=True); time.sleep(60)"]
    with pytest.raises(subprocess.TimeoutExpired) as info:
        cancel_mod.run_cancellable_subprocess(cmd, timeout=1)
    assert "started" in (info.value.output or "")


def test_cancel_that_kills_the_worker_raises_cancelled(monkeypatch) -> None:
    """request_cancel() kills the worker itself; the runner must report a cancel.

    Portable version of the test below: process-tree termination is replaced
    by a plain kill, so this also runs on Windows.
    """

    def kill(proc, **_kwargs):
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)

    monkeypatch.setattr(cancel_mod, "terminate_subprocess_tree", kill)
    cmd = [sys.executable, "-c", "import time; time.sleep(60)"]
    timer = threading.Timer(0.5, cancel_mod.request_cancel)
    timer.start()
    try:
        with pytest.raises(cancel_mod.PipelineCancelledError):
            _run_with_deadline(lambda: cancel_mod.run_cancellable_subprocess(cmd, timeout=60), 30)
    finally:
        timer.cancel()


@pytest.mark.skipif(sys.platform == "win32", reason="process-group termination is POSIX-only")
def test_cancel_still_stops_a_running_worker() -> None:
    cmd = [sys.executable, "-c", "import time; time.sleep(60)"]
    timer = threading.Timer(0.5, cancel_mod.request_cancel)
    timer.start()
    try:
        with pytest.raises(cancel_mod.PipelineCancelledError):
            _run_with_deadline(lambda: cancel_mod.run_cancellable_subprocess(cmd, timeout=60), 30)
    finally:
        timer.cancel()


# ---------------------------------------------------------------------------
# 07#3 — Meeko success flag
# ---------------------------------------------------------------------------


@pytest.fixture
def ethanol_sdf(tmp_path) -> Path:
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles("CCO"))
    AllChem.EmbedMolecule(mol, randomSeed=1)
    path = tmp_path / "sdf" / "ethanol.sdf"
    path.parent.mkdir()
    writer = Chem.SDWriter(str(path))
    writer.write(mol)
    writer.close()
    return path


def _fake_meeko(write_result):
    module = types.ModuleType("meeko")

    class MoleculePreparation:
        def __init__(self, **_kwargs):
            pass

        def prepare(self, _mol):
            return [object()]

    class PDBQTWriterLegacy:
        @staticmethod
        def write_string(_setup):
            return write_result

    module.MoleculePreparation = MoleculePreparation
    module.PDBQTWriterLegacy = PDBQTWriterLegacy
    return module


def test_meeko_failure_flag_falls_back_to_openbabel(ethanol_sdf, tmp_path, monkeypatch) -> None:
    from docking_pro.pipeline import ligand_prep

    monkeypatch.setitem(sys.modules, "meeko", _fake_meeko(("", False, "atom type None for B")))
    out_dir = tmp_path / "pdbqt"
    obabel_calls: list[list[str]] = []

    def fake_obabel(cmd, **_kwargs):
        obabel_calls.append(cmd)
        Path(cmd[cmd.index("-O") + 1]).write_text(
            "ATOM      1  C   UNL     1       0.000   0.000   0.000  0.00  0.00     0.000 C\n",
            encoding="utf-8",
        )
        return CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(ligand_prep, "run_external_command", fake_obabel)
    docking_engine.clear_run_warnings()

    path, tool = ligand_prep.sdf_to_pdbqt_with_tool(ethanol_sdf, out_dir)

    assert tool == "openbabel"
    assert obabel_calls, "OpenBabel fallback never ran"
    assert Path(path).read_text(encoding="utf-8").startswith("ATOM")
    warnings = docking_engine.consume_run_warnings()
    assert any("atom type None for B" in w for w in warnings)


def test_meeko_empty_output_is_not_a_success(ethanol_sdf, tmp_path, monkeypatch) -> None:
    """Even with is_ok True, an empty string must not be cached as a Meeko prep."""
    from docking_pro.pipeline import ligand_prep

    monkeypatch.setitem(sys.modules, "meeko", _fake_meeko(("   \n", True, "")))
    monkeypatch.setattr(
        ligand_prep,
        "run_external_command",
        lambda cmd, **_k: CompletedProcess(cmd, 1, "", "obabel missing"),
    )
    with pytest.raises(RuntimeError, match="All conversion pipelines failed"):
        ligand_prep.sdf_to_pdbqt_with_tool(ethanol_sdf, tmp_path / "pdbqt")


def test_batch_convert_rebuilds_an_empty_cached_pdbqt(ethanol_sdf, tmp_path, monkeypatch) -> None:
    """An empty PDBQT cached by an earlier build is rebuilt, not reused forever."""
    from docking_pro.pipeline import ligand_prep

    pdbqt_dir = tmp_path / "pdbqt"
    pdbqt_dir.mkdir()
    (pdbqt_dir / "ethanol.pdbqt").write_text("", encoding="utf-8")
    calls: list[Path] = []

    def fake_convert(sdf_path, output_dir):
        calls.append(Path(sdf_path))
        out = Path(output_dir) / f"{Path(sdf_path).stem}.pdbqt"
        out.write_text("ATOM      1  C\n", encoding="utf-8")
        return str(out), "meeko"

    monkeypatch.setattr(ligand_prep, "sdf_to_pdbqt_with_tool", fake_convert)
    result = ligand_prep.batch_convert_ligands(ethanol_sdf.parent, pdbqt_dir)

    assert calls == [ethanol_sdf]
    assert Path(result["ethanol"]).read_text(encoding="utf-8").startswith("ATOM")


def test_batch_convert_reuses_a_real_cached_pdbqt(ethanol_sdf, tmp_path, monkeypatch) -> None:
    from docking_pro.pipeline import ligand_prep

    pdbqt_dir = tmp_path / "pdbqt"
    pdbqt_dir.mkdir()
    (pdbqt_dir / "ethanol.pdbqt").write_text("REMARK\nHETATM    1  C\n", encoding="utf-8")
    convert = MagicMock()
    monkeypatch.setattr(ligand_prep, "sdf_to_pdbqt_with_tool", convert)

    result = ligand_prep.batch_convert_ligands(ethanol_sdf.parent, pdbqt_dir)

    convert.assert_not_called()
    assert result["ethanol"] == str(pdbqt_dir / "ethanol.pdbqt")


# ---------------------------------------------------------------------------
# 07#4 — stale Meeko flex output
# ---------------------------------------------------------------------------


@pytest.fixture
def flex_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    receptor_pdb = tmp_path / "proteins" / "TargetA.pdb"
    receptor_pdb.parent.mkdir(parents=True)
    receptor_pdb.write_text("ATOM", encoding="utf-8")
    receptor_pdbqt = tmp_path / "TargetA.pdbqt"
    receptor_pdbqt.write_text("REMARK receptor", encoding="utf-8")
    cache_dir = tmp_path / "results" / "pdbqt_receptors"
    cache_dir.mkdir(parents=True)
    # Leftovers from an earlier run with a different residue list, at the
    # unhashed basename Meeko writes to.
    (cache_dir / "TargetA_rigid.pdbqt").write_text("RIGID from A:217", encoding="utf-8")
    (cache_dir / "TargetA_flex.pdbqt").write_text("FLEX A:217", encoding="utf-8")
    yield str(receptor_pdb), str(receptor_pdbqt), cache_dir
    get_project_root.cache_clear()
    clear_paths_cache()


def _hashed_outputs(receptor_pdb: str, flex_res: list[str], cache_dir: Path) -> tuple[Path, Path]:
    key = docking_engine._flex_cache_key(receptor_pdb, flex_res)
    return cache_dir / f"TargetA_{key}_rigid.pdbqt", cache_dir / f"TargetA_{key}_flex.pdbqt"


@pytest.mark.parametrize(
    "returncode, stderr",
    [
        (127, "[Errno 2] No such file or directory: 'mk_prepare_receptor.py'"),
        (1, "bad residue spec B:330"),
        (0, ""),  # exited cleanly but wrote nothing
    ],
)
def test_failed_flex_prep_never_promotes_an_earlier_runs_files(flex_env, returncode, stderr) -> None:
    receptor_pdb, receptor_pdbqt, cache_dir = flex_env
    flex_res = ["B:330"]
    result = CompletedProcess(args=[], returncode=returncode, stdout="", stderr=stderr)

    with patch("docking_pro.pipeline.docking_engine.subprocess.run", return_value=result):
        with pytest.raises(ValueError, match="Flexible receptor prep failed"):
            docking_engine.prepare_flexible_receptor(
                receptor_pdb, receptor_pdbqt, "TargetA", flex_res_list=flex_res
            )

    rigid, flex = _hashed_outputs(receptor_pdb, flex_res, cache_dir)
    assert not rigid.exists() and not flex.exists()


def test_nonzero_exit_output_is_not_cached(flex_env) -> None:
    receptor_pdb, receptor_pdbqt, cache_dir = flex_env
    flex_res = ["B:330"]

    def fake_run(cmd, **_kwargs):
        out = Path(cmd[cmd.index("-o") + 1])
        Path(f"{out}_rigid.pdbqt").write_text("RIGID partial", encoding="utf-8")
        Path(f"{out}_flex.pdbqt").write_text("FLEX partial", encoding="utf-8")
        return CompletedProcess(cmd, 1, "", "crashed after writing")

    with patch("docking_pro.pipeline.docking_engine.subprocess.run", side_effect=fake_run):
        with pytest.raises(ValueError, match="crashed after writing"):
            docking_engine.prepare_flexible_receptor(
                receptor_pdb, receptor_pdbqt, "TargetA", flex_res_list=flex_res
            )

    rigid, flex = _hashed_outputs(receptor_pdb, flex_res, cache_dir)
    assert not rigid.exists() and not flex.exists()


def test_successful_flex_prep_caches_this_runs_files(flex_env) -> None:
    receptor_pdb, receptor_pdbqt, cache_dir = flex_env
    flex_res = ["B:330"]

    def fake_run(cmd, **_kwargs):
        out = Path(cmd[cmd.index("-o") + 1])
        Path(f"{out}_rigid.pdbqt").write_text("RIGID for B:330", encoding="utf-8")
        Path(f"{out}_flex.pdbqt").write_text("FLEX B:330", encoding="utf-8")
        return CompletedProcess(cmd, 0, "", "")

    with patch("docking_pro.pipeline.docking_engine.subprocess.run", side_effect=fake_run):
        rigid, flex = docking_engine.prepare_flexible_receptor(
            receptor_pdb, receptor_pdbqt, "TargetA", flex_res_list=flex_res
        )

    assert Path(flex).read_text(encoding="utf-8") == "FLEX B:330"
    assert Path(rigid).read_text(encoding="utf-8") == "RIGID for B:330"
    # No per-call work directory is left behind.
    assert sorted(p.name for p in cache_dir.iterdir() if p.is_dir()) == []


# ---------------------------------------------------------------------------
# 07#7 — covalent docking timeout and cancel
# ---------------------------------------------------------------------------


@pytest.fixture
def covalent_engine(monkeypatch):
    """Import covalent_engine, with a stub ``vina`` where Vina isn't installed."""
    module_name = "docking_pro.pipeline.covalent_engine"
    stubbed = False
    try:
        import vina  # noqa: F401
    except ImportError:
        stub = types.ModuleType("vina")
        stub.Vina = MagicMock(name="Vina")
        monkeypatch.setitem(sys.modules, "vina", stub)
        stubbed = True
    had_module = module_name in sys.modules
    module = importlib.import_module(module_name)
    yield module
    if stubbed and not had_module:
        sys.modules.pop(module_name, None)


def _write_conjugate(path: Path) -> None:
    path.write_text(
        "REMARK conjugate\nBEGIN_RES CYS A 797\nROOT\n"
        "ATOM      1  CA  CYS A 797       1.000   1.000   1.000  1.00  0.00     0.000 C\n"
        "ENDROOT\nEND_RES CYS A 797\n",
        encoding="utf-8",
    )


def _covalent_kwargs(tmp_path: Path) -> dict:
    receptor = tmp_path / "rec.pdbqt"
    receptor.write_text("REMARK rec\n", encoding="utf-8")
    conjugate = tmp_path / "conj.pdbqt"
    _write_conjugate(conjugate)
    return {
        "receptor_pdbqt": str(receptor),
        "conjugate_pdbqt": str(conjugate),
        "output_pdbqt": str(tmp_path / "out.pdbqt"),
        "box_params": {"center": [0, 0, 0], "size": [20, 20, 20]},
        "ligand_name": "lig1",
        "target_name": "TargetA",
        "covalent_residue": "A:797",
    }


def test_covalent_dock_runs_in_a_timed_worker(covalent_engine, tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("_DOCKING_PRO_VINA_WORKER", raising=False)
    seen: dict = {}

    def fake_worker(code, payload_json, timeout):
        seen["timeout"] = timeout
        seen["payload"] = json.loads(payload_json)
        row = {
            "ligand_name": "lig1",
            "target_name": "TargetA",
            "best_affinity": -8.5,
            "all_affinities": [-8.5],
            "success": True,
            "runtime_seconds": 1.0,
            "scoring_engine": "vina_covalent",
        }
        return CompletedProcess([], 0, json.dumps(row) + "\n", "")

    monkeypatch.setattr(covalent_engine, "_run_python_worker", fake_worker)
    monkeypatch.setattr(
        covalent_engine, "Vina", MagicMock(side_effect=AssertionError("Vina ran in the server process"))
    )

    result = covalent_engine.run_covalent_vina_docking(**_covalent_kwargs(tmp_path), dock_timeout_s=300)

    assert result.success and result.best_affinity == -8.5
    assert seen["timeout"] == 300
    assert seen["payload"]["conjugate_pdbqt"].endswith("conj.pdbqt")


def test_covalent_dock_timeout_is_a_failed_row(covalent_engine, tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("_DOCKING_PRO_VINA_WORKER", raising=False)

    def timed_out(code, payload_json, timeout):
        raise subprocess.TimeoutExpired(["python"], timeout)

    monkeypatch.setattr(covalent_engine, "_run_python_worker", timed_out)

    result = covalent_engine.run_covalent_vina_docking(**_covalent_kwargs(tmp_path), dock_timeout_s=200)

    assert not result.success
    assert "timed out after 200s" in result.error


def test_covalent_screening_checks_cancel_before_each_ligand(covalent_engine, tmp_path) -> None:
    conj = tmp_path / "lig1_covalent.pdbqt"
    _write_conjugate(conj)
    cancel_mod.request_cancel()

    with patch.object(covalent_engine, "run_covalent_vina_docking") as dock:
        with pytest.raises(cancel_mod.PipelineCancelledError):
            covalent_engine.virtual_screening_covalent(
                conjugate_paths={"lig1": conj, "lig2": conj},
                receptor_pdbqt="/rec.pdbqt",
                target_name="TargetA",
                box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
                output_dir=tmp_path / "out",
                covalent_residue="A:797",
            )
    dock.assert_not_called()


def test_dock_timeout_reaches_covalent_docking(covalent_engine, tmp_path) -> None:
    conj = tmp_path / "lig1_covalent.pdbqt"
    _write_conjugate(conj)
    fake = docking_engine.DockingResult(
        ligand_name="lig1", target_name="TargetA", best_affinity=-7.0, success=True, runtime_seconds=1.0
    )

    with patch.object(covalent_engine, "run_covalent_vina_docking", return_value=fake) as dock:
        docking_engine.virtual_screening(
            ligand_pdbqt_dir=tmp_path,
            receptor_pdbqt="/rec.pdbqt",
            target_name="TargetA",
            box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
            output_dir=tmp_path / "out",
            dock_timeout=77,
            docking_mode="covalent",
            conjugate_paths={"lig1": conj},
            covalent_residue="A:797",
        )

    assert dock.call_args.kwargs["dock_timeout_s"] == 77


# ---------------------------------------------------------------------------
# 07#11 — covalent -o path and stale conjugates
# ---------------------------------------------------------------------------


def _meeko_writes_o_literally(cmd, **_kwargs):
    """Mimic mk_prepare_ligand.py 0.7.1: write exactly the -o path given."""
    Path(cmd[cmd.index("-o") + 1]).write_text("REMARK fresh conjugate\n", encoding="utf-8")
    return CompletedProcess(cmd, 0, "", "")


def test_covalent_prep_finds_the_file_meeko_writes(tmp_path) -> None:
    from docking_pro.pipeline.covalent_prep import prepare_covalent_ligand_pdbqt

    output = tmp_path / "lig_covalent.pdbqt"
    with patch(
        "docking_pro.pipeline.covalent_prep.subprocess.run", side_effect=_meeko_writes_o_literally
    ) as run:
        result = prepare_covalent_ligand_pdbqt(
            tmp_path / "lig.sdf", tmp_path / "rec.pdb", "A:CYS:797", "SCC", (3, 2), output
        )

    cmd = run.call_args.args[0]
    assert cmd[cmd.index("-o") + 1] == str(output)
    assert result == output
    assert output.read_text(encoding="utf-8") == "REMARK fresh conjugate\n"


def test_covalent_prep_never_returns_the_previous_conjugate(tmp_path) -> None:
    from docking_pro.pipeline.covalent_prep import prepare_covalent_ligand_pdbqt

    output = tmp_path / "lig_covalent.pdbqt"
    output.write_text("REMARK conjugate of the PREVIOUS ligand\n", encoding="utf-8")
    exited_clean_wrote_nothing = CompletedProcess([], 0, "", "")

    with patch(
        "docking_pro.pipeline.covalent_prep.subprocess.run", return_value=exited_clean_wrote_nothing
    ):
        with pytest.raises(RuntimeError, match="wrote no output"):
            prepare_covalent_ligand_pdbqt(
                tmp_path / "lig.sdf", tmp_path / "rec.pdb", "A:CYS:797", "SCC", (3, 2), output
            )
    assert not output.exists()


# ---------------------------------------------------------------------------
# 07#12 — tether overrides in the cache key (and 07#11's stale stamp)
# ---------------------------------------------------------------------------


@pytest.fixture
def covalent_prep_mocks(tmp_path):
    from docking_pro.pipeline import covalent_prep

    receptor = tmp_path / "rec.pdb"
    receptor.write_text("ATOM\n", encoding="utf-8")
    calls: list[dict] = []

    def fake_prepare(conjugate_sdf, receptor_pdb, rec_residue, tether_smarts, tether_indices, output_pdbqt):
        calls.append({"tether_smarts": tether_smarts, "tether_indices": tuple(tether_indices)})
        output_pdbqt.write_text(f"REMARK tether {tether_smarts} {tether_indices}\n", encoding="utf-8")
        return output_pdbqt

    with patch.object(covalent_prep, "validate_covalent_residue", return_value="CYS"), patch.object(
        covalent_prep, "build_conjugate_sdf", return_value=tmp_path / "conj.sdf"
    ), patch.object(covalent_prep, "prepare_covalent_ligand_pdbqt", side_effect=fake_prepare) as prep:
        yield covalent_prep, receptor, calls, prep


def _prep_for_target(covalent_prep, receptor, tmp_path, ligand_info):
    return covalent_prep.prepare_covalent_ligand_for_target(
        "lig",
        "C=CC(=O)NC",
        ligand_info,
        receptor_pdb=receptor,
        covalent_residue="A:797",
        work_dir=tmp_path / "work",
    )


def test_corrected_tether_override_rebuilds_the_conjugate(covalent_prep_mocks, tmp_path) -> None:
    covalent_prep, receptor, calls, _prep = covalent_prep_mocks
    info = {"warhead": "acrylamide", "tether_smarts": "C=CC(=O)N", "tether_smarts_indices": [1, 2]}

    _prep_for_target(covalent_prep, receptor, tmp_path, info)
    corrected = dict(info, tether_smarts_indices=[2, 3])
    out = _prep_for_target(covalent_prep, receptor, tmp_path, corrected)

    assert [c["tether_indices"] for c in calls] == [(1, 2), (2, 3)]
    assert "(2, 3)" in out.read_text(encoding="utf-8")


def test_unchanged_tether_still_uses_the_cache(covalent_prep_mocks, tmp_path) -> None:
    covalent_prep, receptor, calls, _prep = covalent_prep_mocks
    info = {"warhead": "acrylamide", "tether_smarts": "C=CC(=O)N", "tether_smarts_indices": [1, 2]}

    _prep_for_target(covalent_prep, receptor, tmp_path, info)
    _prep_for_target(covalent_prep, receptor, tmp_path, dict(info))

    assert len(calls) == 1


def test_failed_rebuild_does_not_leave_the_old_conjugate_marked_current(
    covalent_prep_mocks, tmp_path
) -> None:
    covalent_prep, receptor, calls, prep = covalent_prep_mocks
    info = {"warhead": "acrylamide"}
    _prep_for_target(covalent_prep, receptor, tmp_path, info)
    meta = tmp_path / "work" / "lig_covalent.meta"
    assert meta.is_file()

    prep.side_effect = RuntimeError("Meeko covalent prep failed: boom")
    with pytest.raises(RuntimeError, match="boom"):
        _prep_for_target(covalent_prep, receptor, tmp_path, dict(info, tether_smarts="C=CC(=O)N",
                                                                 tether_smarts_indices=[1, 2]))
    assert not meta.exists()
