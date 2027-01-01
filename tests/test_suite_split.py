"""The suite runs in parts. These tests are about the one way that can lie: a test nobody ran.

Every refusal starts from real logs of a real split run that the judge accepts, then breaks
one thing, so each refusal is shown to come from that thing.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPLIT = ROOT / "scripts" / "suite_split.py"
PARTS = 3

SUITE = {
    "test_a.py": "def test_1(): pass\ndef test_2(): pass\n",
    "test_b.py": "import pytest\n@pytest.mark.parametrize('n', range(5))\ndef test_n(n): pass\n",
    "test_c.py": "import pytest\ndef test_skips(): pytest.skip('no')\n"
                 "@pytest.mark.xfail\ndef test_x(): assert 0\n",
    "test_d.py": "import pytest\npytest.importorskip('no_such_module_here')\n",
    "test_e.py": "def test_e(): pass\n",
}


def run_parts(folder: Path, parts: int = PARTS, by: str = "file") -> list[str]:
    logs = []
    for number in range(1, parts + 1):
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
        env.update(SUITE_SHARD=f"{number}/{parts}", SUITE_SPLIT_BY=by, PYTHONPATH=str(SPLIT.parent))
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "suite_split",
             "--rootdir", str(folder), str(folder)],
            cwd=folder, env=env, capture_output=True, text=True, timeout=120)
        logs.append(f"{done.stdout}{done.stderr}\nSUITE-EXIT {number} {done.returncode}\n")
    return logs


def judge(log: str, parts: int = PARTS) -> tuple[int, str]:
    done = subprocess.run([sys.executable, "-I", str(SPLIT), "judge", str(parts)],
                          input=log, capture_output=True, text=True, timeout=60)
    return done.returncode, done.stdout + done.stderr


def write_suite(folder: Path, **extra: str) -> Path:
    for name, body in {**SUITE, **{f"{k}.py": v for k, v in extra.items()}}.items():
        (folder / name).write_text(body, encoding="utf-8")
    return folder


@pytest.fixture(scope="module")
def green(tmp_path_factory) -> list[str]:
    return run_parts(write_suite(tmp_path_factory.mktemp("green")))


def edited(log: str, change) -> str:
    lines = log.splitlines()
    at = next(i for i, line in enumerate(lines) if line.startswith("SUITE-PART "))
    record = json.loads(lines[at].removeprefix("SUITE-PART "))
    change(record)
    lines[at] = "SUITE-PART " + json.dumps(record)
    return "\n".join(lines) + "\n"


def test_a_split_green_suite_passes_and_is_counted_once(green) -> None:
    rc, out = judge("".join(green))
    assert rc == 0, out
    assert "whole suite: 10 collected, 0 failed" in out
    assert "8 passed" in out and "1 skipped" in out and "1 xfailed" in out
    assert "1 modules skipped" in out, "a module skipped in every part is still one module"


def test_every_part_gets_work_and_no_file_is_shared(green) -> None:
    owners: dict[str, set[int]] = {}
    for number, log in enumerate(green, 1):
        edited(log, lambda r: [owners.setdefault(t.split("::")[0], set()).add(number)
                               for t in r["mine"]])
    assert all(len(v) == 1 for v in owners.values()), owners
    assert set().union(*owners.values()) == {1, 2, 3}


def test_splitting_by_test_shares_one_long_file_out_and_still_adds_up(tmp_path) -> None:
    (tmp_path / "test_long.py").write_text(SUITE["test_b.py"], encoding="utf-8")
    logs = run_parts(tmp_path, by="test")
    sizes: list[int] = []
    for log in logs:
        edited(log, lambda r: sizes.append(len(r["mine"])))
    assert sorted(sizes) == [1, 2, 2]
    rc, out = judge("".join(logs))
    assert rc == 0 and "whole suite: 5 collected, 0 failed, 5 passed" in out, out


def test_a_failure_or_a_broken_module_in_any_part_fails_the_suite(tmp_path) -> None:
    write_suite(tmp_path, test_bad="def test_bad(): assert 0\n")
    rc, out = judge("".join(run_parts(tmp_path)))
    assert rc == 1 and "FAILED test_bad.py::test_bad" in out, out
    (tmp_path / "test_bad.py").write_text("import no_such_module_here\n", encoding="utf-8")
    rc, out = judge("".join(run_parts(tmp_path)))
    assert rc == 1 and "FAILED collecting test_bad.py" in out, out


def test_a_part_that_dies_half_way_is_not_a_pass(tmp_path) -> None:
    write_suite(tmp_path, test_dies="import os\ndef test_dies(): os._exit(0)\n")
    rc, out = judge("".join(run_parts(tmp_path)))
    assert rc == 1 and "expected one report from each of 3 parts" in out, out


def lose_a_test(record: dict) -> None:
    record["mine"].pop()


@pytest.mark.parametrize("break_it, why", [
    (lambda logs: logs[:2], "expected one report from each of 3 parts, got [1, 2]"),
    (lambda logs: [logs[0], logs[1], logs[1]], "got [1, 2, 2]"),
    (lambda logs: [*logs[:2], logs[2].replace("SUITE-EXIT 3 0", "SUITE-EXIT 3 137")],
     "part 3 exited 137"),
    (lambda logs: [*logs[:2], logs[2].replace("SUITE-EXIT 3 0", "")], "expected an exit status"),
    (lambda logs: [*logs[:2], edited(logs[2], lose_a_test)], "the parts add up to 9"),
    (lambda logs: [*logs[:2], edited(logs[2], lambda r: r.update(unfinished=["t::x"]))],
     "left 1 tests unfinished"),
    (lambda logs: [*logs[:2], edited(logs[2], lambda r: r.update(collected_sha="0"))],
     "did not collect the same tests"),
    (lambda logs: [], "nothing was collected"),
])
def test_anything_short_of_the_whole_suite_is_refused(green, break_it, why: str) -> None:
    rc, out = judge("".join(break_it(list(green))))
    assert rc == 1 and why in out, out


def test_a_part_that_is_not_one_is_refused() -> None:
    sys.path.insert(0, str(SPLIT.parent))
    try:
        import suite_split
    finally:
        sys.path.remove(str(SPLIT.parent))
    for spec in ("0/4", "5/4", "", "x/4"):
        with pytest.raises(ValueError):
            suite_split.Part(spec)
