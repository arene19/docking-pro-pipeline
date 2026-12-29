"""Tests for the merge check itself, because a gate nobody tested is a rumour.

``scripts/merge-check.sh`` is the one command in front of a merge, and
``scripts/first_hour_check.py`` is the step that walks the product. A check is
only evidence once it has been shown able to go BOTH ways: these tests prove
each can pass and can fail, and that neither reports a partial or skipped run
as a pass.

The heavy steps are not run here -- they need the shared machine. What is run
here is the gate's own control surface: the stub mode, the exit codes, and the
driver's assertions against a scripted API.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts" / "merge-check.sh"
DRIVER = ROOT / "scripts" / "first_hour_check.py"
STEPS = ["rules", "suite", "web", "image", "first-hour"]

bash = shutil.which("bash")
needs_bash = pytest.mark.skipif(bash is None, reason="no bash on PATH")


def run_gate(*args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [bash, str(GATE), *args],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
        env={**dict(__import__("os").environ), **env},
    )


@needs_bash
def test_the_gate_lists_every_step_it_claims_to_run() -> None:
    out = run_gate("--list")
    assert out.returncode == 0, out.stderr
    listed = [line.split()[0] for line in out.stdout.splitlines() if line.strip()]
    assert listed == STEPS, f"--list says {listed}"


@needs_bash
def test_a_stub_run_with_every_step_passing_is_still_not_a_pass() -> None:
    """The stub mode exists to test this file. It must never look like a green run."""
    out = run_gate(MERGE_CHECK_FAKE="1")
    assert out.returncode == 3, out.stdout
    assert "FAKE RUN" in out.stdout
    assert "Safe to merge" not in out.stdout


@needs_bash
@pytest.mark.parametrize("step", STEPS)
def test_one_failing_step_fails_the_whole_run_and_is_named(step: str) -> None:
    """The control: the gate must be able to go red, for each step separately."""
    out = run_gate(MERGE_CHECK_FAKE="1", MERGE_CHECK_FAKE_FAIL=step)
    assert out.returncode != 0
    assert f"FAIL {step}" in out.stdout, out.stdout


@needs_bash
def test_a_partial_run_is_never_reported_as_a_pass() -> None:
    """--quick and --only are useful mid-work and must not be mistaken for the gate."""
    for args in (("--quick",), ("--only", "rules")):
        out = run_gate(*args, MERGE_CHECK_FAKE="1")
        assert out.returncode != 0, args
        assert "Safe to merge" not in out.stdout, args


@needs_bash
def test_an_unknown_step_is_a_failure_rather_than_a_silent_skip() -> None:
    out = run_gate("--only", "no-such-step", MERGE_CHECK_FAKE="0", MERGE_CHECK_LOCK=str(
        ROOT / ".claude" / "worktrees" / "_merge_check_test_lock_never_created"))
    assert out.returncode != 0
    assert "no such step" in (out.stdout + out.stderr)


@needs_bash
def test_the_gate_refuses_to_run_heavy_steps_while_another_chat_holds_the_lock(
    tmp_path: Path,
) -> None:
    """One heavy run at a time. A held lock means NOT RUN, which is not a pass."""
    lock = tmp_path / "suite.lock"
    lock.mkdir()
    (lock / "owner").write_text("somebody else's leg\n", encoding="utf-8")
    out = run_gate("--only", "suite", MERGE_CHECK_LOCK=str(lock))
    assert out.returncode == 75, out.stdout + out.stderr
    assert "NOT RUN" in out.stderr
    assert (lock / "owner").read_text(encoding="utf-8") == "somebody else's leg\n"


# --------------------------------------------------------------------------
# The first-hour driver, against a scripted API. No container, no machine.
# --------------------------------------------------------------------------

def load_driver():
    spec = importlib.util.spec_from_file_location("first_hour_check", DRIVER)
    module = importlib.util.module_from_spec(spec)
    sys.modules["first_hour_check"] = module
    spec.loader.exec_module(module)
    return module


GOOD_MASTER = {
    "receptors": {"VKORC1_Human": {"active": True, "pdb_id": "6WV3",
                                   "native_ligand_resname": "SWF"}},
    "ligands": {"aspirin": {"smiles": "CC(=O)Oc1ccccc1C(=O)O", "active": True}},
    "docking_params": {},
    "workflow": {},
}


def fake_api(*, has_site: bool = True, pose_valid: str = "True", job: str = "completed",
             rows: list | None = None, export_columns: tuple = ("ligand_name", "Pose_Valid"),
             csv_header: str = "ligand_name,Pose_Valid,Pose_Validity_Checks",
             export_rows: list | None = None, detect: str = "ok"):
    """A scripted product. Each knob is one thing a real user could hit."""
    def call(method: str, path: str, body: object = None, timeout: int = 120,
             raw: bool = False):
        if method == "POST" and path == "/stations":
            return {"id": "st1"}
        if path.endswith("/onboarding/resolve"):
            return {"ok": True, "station_id": "st1", "master": GOOD_MASTER}
        if path.endswith("/first-run/status"):
            return {"has_targets": True, "has_binding_site": has_site,
                    "binding_site_targets": ["VKORC1_Human"] if has_site else []}
        if "/pockets/detect" in path:
            if detect == "refused":
                raise AssertionError("the walk must tolerate a refused detector")
            return {"pockets": [{"id": 1}], "method": "fpocket"}
        if path in ("/jobs/dry-run", "/jobs") and isinstance(body, dict):
            # The real API answers 422 unless every ligand value is a SMILES
            # string; the first scripted version of this fake accepted the
            # config's own {"active":..., "smiles":...} shape and so could not
            # catch that. A fake that is more permissive than the product tests
            # nothing about the product.
            for name, value in (body.get("ligands") or {}).items():
                if not isinstance(value, str):
                    raise AssertionError(
                        f"ligands[{name!r}] is {type(value).__name__}, not a SMILES string"
                    )
        if path == "/jobs/dry-run":
            return {"ok": True}
        if path == "/jobs":
            return {"job_id": "j1", "status": "queued"}
        if path.startswith("/jobs/"):
            return {"status": job}
        if "/results/screening" in path:
            # The RAW table: ligand_name, and no Pose_Valid -- that column is
            # derived by the export layer, not stored here.
            return {"rows": rows if rows is not None else
                    [{"ligand_name": "aspirin", "Pose_Validity_Checks": "e30="}]}
        if "/results/export" in path:
            default = [{"ligand_name": "aspirin", "Pose_Valid": pose_valid,
                        "Pose_Validity_Failures": ""}]
            return {"columns": list(export_columns),
                    "rows": default if export_rows is None else export_rows}
        if "/exports/screening.csv" in path:
            assert raw, "a CSV download must be read as text, not parsed as JSON"
            return csv_header + "\naspirin,True,e30=\n"
        raise AssertionError(f"the driver called something unscripted: {method} {path}")
    return call


def drive(monkeypatch, **kwargs) -> int:
    module = load_driver()
    monkeypatch.setattr(module, "call", fake_api(**kwargs))
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)
    return module.main()


def drive_expecting_failure(monkeypatch, **kwargs) -> str:
    module = load_driver()
    monkeypatch.setattr(module, "call", fake_api(**kwargs))
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)
    with pytest.raises(module.Fail) as excinfo:
        module.main()
    return str(excinfo.value)


def test_the_walk_passes_when_the_product_behaves(monkeypatch) -> None:
    """Without this, every failure below could be the driver being broken."""
    assert drive(monkeypatch) == 0


def test_it_fails_when_the_wizard_cannot_leave_step_two(monkeypatch) -> None:
    """F10, 2026-12-29: the shipped demo reported no binding site."""
    assert "F10" in drive_expecting_failure(monkeypatch, has_site=False)


def test_it_fails_when_poses_are_called_implausible_on_the_defaults(monkeypatch) -> None:
    """F11, 2026-12-29: flexible side-chains were read as part of the ligand."""
    assert "F11" in drive_expecting_failure(monkeypatch, pose_valid="False")


def test_a_blank_verdict_is_not_a_pass(monkeypatch) -> None:
    """Unchecked is not valid: a blank column means nobody measured."""
    message = drive_expecting_failure(
        monkeypatch,
        export_rows=[{"ligand_name": "aspirin", "Pose_Valid": "", "Pose_Validity_Failures": ""}],
    )
    assert "Blank is not pass" in message


def test_it_fails_when_the_job_does(monkeypatch) -> None:
    assert "failed" in drive_expecting_failure(monkeypatch, job="failed")


def test_it_fails_when_the_results_table_is_empty(monkeypatch) -> None:
    assert "empty" in drive_expecting_failure(monkeypatch, rows=[])


def test_it_fails_when_the_export_loses_the_validity_column(monkeypatch) -> None:
    """A lab that cannot see Pose_Valid cannot tell a good pose from a bad one."""
    message = drive_expecting_failure(monkeypatch, export_columns=("ligand_name", "Score"))
    assert "no Pose_Valid column" in message


def test_it_fails_when_the_downloaded_csv_drops_the_columns(monkeypatch) -> None:
    """The table and the download are two artefacts; this one is what a lab keeps."""
    message = drive_expecting_failure(monkeypatch, csv_header="ligand_name,Score")
    assert "downloaded CSV" in message


def test_it_fails_when_poses_docked_but_the_export_is_empty(monkeypatch) -> None:
    """Rows docked and nothing exportable is a user-visible dead end."""
    message = drive_expecting_failure(monkeypatch, export_rows=[])
    assert "export is empty" in message


def test_a_dead_api_is_cannot_run_and_never_a_pass(monkeypatch) -> None:
    module = load_driver()

    def refuse(*_args, **_kwargs):
        raise module.CannotRun("connection refused")

    monkeypatch.setattr(module, "call", refuse)
    with pytest.raises(module.CannotRun):
        module.main()


def test_the_speed_deviations_do_not_touch_correctness_settings() -> None:
    """The one way this check could lie: quietly turning the failing setting off."""
    module = load_driver()
    assert set(module.FAST) <= {"exhaustiveness", "num_modes", "num_conformers", "dock_timeout_s"}
    source = DRIVER.read_text(encoding="utf-8")
    assert '"run_enable_flexible": True' in source
    assert '"enable_flexible": True' in source


def test_the_driver_sends_the_defaults_it_claims_to(monkeypatch) -> None:
    """Read the payload the product would receive, not the sentence above it."""
    module = load_driver()
    seen: list[dict] = []
    inner = fake_api()

    def recording(method: str, path: str, body: object = None, timeout: int = 120,
                  raw: bool = False):
        if path in ("/jobs", "/jobs/dry-run") and isinstance(body, dict):
            seen.append(body)
        return inner(method, path, body, timeout, raw)

    monkeypatch.setattr(module, "call", recording)
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)
    assert module.main() == 0
    assert seen, "no job payload was sent"
    for payload in seen:
        assert payload["enable_flexible"] is True, json.dumps(payload)[:300]
        assert payload["workflow"]["run_enable_flexible"] is True


def test_every_host_mount_is_built_from_a_path_the_platform_understands() -> None:
    """A POSIX host path makes Docker DROP the bind in silence on Windows.

    2026-12-29: `-v "$(pwd)/tests:/app/tests:ro"` from Git Bash produced no
    mount, no host directory and no error -- docker run exited 0 and pytest
    reported `file or directory not found: tests/test_license_manager.py`,
    which reads exactly like an image shipped without its tests. This pins the
    conversion; it says nothing about whether the mount works, which only a
    container run can answer.
    """
    smoke = (ROOT / "scripts" / "smoke-test-image.sh").read_text(encoding="utf-8")
    assert '-v "$(pwd)/tests:/app/tests:ro"' not in smoke
    assert 'cygpath -w "$(pwd)/tests"' in smoke
    gate = GATE.read_text(encoding="utf-8")
    assert 'cygpath -w "$REPO"' in gate


def test_the_walk_downloads_the_structure_before_asking_about_the_site(monkeypatch) -> None:
    """A fresh demo station is config only: no structure, so no site, correctly.

    Verified in the shipped image on 2026-12-29 -- proteins/raw empty,
    _receptor_structure_path None. Asking the site question first made the walk
    report F10 against a product that was behaving properly.
    """
    module = load_driver()
    seen: list[tuple[str, object]] = []
    inner = fake_api()

    def recording(method: str, path: str, body: object = None, timeout: int = 120,
                  raw: bool = False):
        seen.append((path, body))
        return inner(method, path, body, timeout, raw)

    monkeypatch.setattr(module, "call", recording)
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)
    assert module.main() == 0
    detect = [(p, b) for p, b in seen if "/pockets/detect" in p]
    assert detect, "the walk never asked for the structure"
    assert detect[0][1] == {"download_if_missing": True, "top_n": 5}
    status_at = next(i for i, (p, _b) in enumerate(seen) if "/first-run/status" in p)
    detect_at = next(i for i, (p, _b) in enumerate(seen) if "/pockets/detect" in p)
    assert detect_at < status_at, "the site question was asked before the structure arrived"


def test_a_detector_that_finds_nothing_does_not_fail_the_walk(monkeypatch) -> None:
    """The co-crystal ligand is a site in its own right -- that is the F10 fix.

    A pocket detector refusing is this product's normal behaviour on a solved
    complex, and failing the walk on it would make the gate demand the very
    thing F10 was about.
    """
    module = load_driver()
    inner = fake_api()

    def refusing_detector(method: str, path: str, body: object = None, timeout: int = 120,
                          raw: bool = False):
        if "/pockets/detect" in path:
            raise module.Fail("No pockets found")
        return inner(method, path, body, timeout, raw)

    monkeypatch.setattr(module, "call", refusing_detector)
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)
    assert module.main() == 0


def test_a_verdict_row_that_cannot_be_named_says_so(monkeypatch) -> None:
    """Run 5 printed "?: Pose_Valid=True" twice: a pass nobody could attribute.

    The export's rows did not carry the raw table's `ligand_name`. A report
    that cannot name its subject should say which keys it does have, so the
    next person debugs instead of guessing.
    """
    module = load_driver()
    monkeypatch.setattr(module, "call", fake_api(
        export_columns=("Score", "Pose_Valid"),
        export_rows=[{"Score": -7.1, "Pose_Valid": "True"}],
    ))
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)
    assert module.main() == 0
    assert module.row_name({"Score": -7.1}, ["Score"]).startswith("(unnamed row")
    assert module.row_name({"ligand_name": "aspirin"}, []) == "aspirin"
    assert module.row_name({"Compound_ID": "aspirin"}, ["Compound_ID"]) == "aspirin"
    assert module.row_name({"ligand_name": "nan"}, ["ligand_name"]).startswith("(unnamed row")
