"""Split the pytest suite across containers, and prove that the parts add up to the whole.

Inside each container it is a pytest plugin (``-p suite_split``, ``SUITE_SHARD=2/4``): every
part collects the WHOLE suite, then keeps its own files (its own tests with
``SUITE_SPLIT_BY=test``, for a few files that are long and share nothing). On the host it is
the judge:

    cat part-*.log | python -I scripts/suite_split.py judge 4

Four green parts are not a green suite: a part that died early, never started, or collected
something else would hide tests. So the judge passes only if every part reported, all of them
collected the same tests, each test belongs to exactly one part and finished there, and every
part exited 0. Standard library only: the image has no pytest-xdist.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from collections import Counter

MARK = "SUITE-PART "

# Seconds a file took inside its part, for files that take long for their number of tests.
# It only balances the parts: a wrong or missing entry makes a run slower, never incomplete.
# Measured 2027-01-01, four parts at once.
SLOW_FILES: dict[str, int] = {
    "tests/test_orchestrator_run_records.py": 88,
    "tests/test_tier_downgrade_disclosure_real_callers.py": 78,
    "tests/test_orchestrator_post_dock_hbond.py": 65,
    "tests/test_redocking_validation.py": 50,
    "tests/test_user_isolation_probe.py": 33,
    "tests/test_coverage_claims_are_true.py": 32,
    "tests/test_plip_enable_tier_gate.py": 27,
    "tests/test_run_lifecycle.py": 24,
    "tests/test_jobs_route_honours_workflow_plip.py": 17,
    "tests/test_app_import_smoke.py": 17,
    "tests/test_api_server.py": 17,
    "tests/test_product_routes.py": 15,
    "tests/test_pose_validity_glue.py": 14,
    "tests/test_api_station_access.py": 13,
    "tests/test_stereo_tier_gate.py": 12,
    "tests/test_customer_pack_asserts.py": 12,
    "tests/test_validation_interactions_pr18.py": 12,
    "tests/test_api_route_gates_survive_downgrade.py": 11,
}
SECONDS_PER_TEST = 0.05


def assign(tests_per_file: dict[str, int], parts: int) -> dict[str, int]:
    """File (or test) -> part (1-based): heaviest file first, each to the lightest part so far."""
    def weight(name: str) -> float:
        return max(SLOW_FILES.get(name, 0), tests_per_file[name] * SECONDS_PER_TEST)

    load = [0.0] * parts
    home: dict[str, int] = {}
    for name in sorted(tests_per_file, key=lambda n: (-weight(n), n)):
        lightest = load.index(min(load))
        load[lightest] += weight(name)
        home[name] = lightest + 1
    return home


def file_of(nodeid: str) -> str:
    return nodeid.split("::", 1)[0]


def digest(nodeids: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(nodeids)).encode()).hexdigest()


class Part:
    """One container's share of the suite, and the record the judge reads."""

    def __init__(self, spec: str) -> None:
        number, _, parts = spec.partition("/")
        self.number, self.parts = int(number), int(parts)
        by = os.environ.get("SUITE_SPLIT_BY", "file")
        self.unit = {"file": file_of, "test": str}[by]
        if not 1 <= self.number <= self.parts:
            raise ValueError(f"SUITE_SHARD={spec!r} is not a part of anything")
        self.collected: list[str] = []
        self.mine: list[str] = []
        self.finished: set[str] = set()
        self.outcomes: Counter[str] = Counter()
        self.bad: set[str] = set()
        self.seconds: Counter[str] = Counter()

    def pytest_collection_modifyitems(self, config, items) -> None:
        self.collected = [i.nodeid for i in items]
        home = assign(Counter(map(self.unit, self.collected)), self.parts)
        keep = [i for i in items if home[self.unit(i.nodeid)] == self.number]
        drop = [i for i in items if home[self.unit(i.nodeid)] != self.number]
        config.hook.pytest_deselected(items=drop)
        items[:] = keep
        self.mine = [i.nodeid for i in keep]

    def pytest_collectreport(self, report) -> None:
        if report.failed:
            self.bad.add(f"collecting {report.nodeid}")
        elif report.skipped:
            self.outcomes["modules skipped"] += 1

    def pytest_runtest_logreport(self, report) -> None:
        self.seconds[file_of(report.nodeid)] += report.duration
        if report.failed:
            self.bad.add(report.nodeid)
        elif report.when == "call" or report.skipped:
            kind = report.outcome
            if hasattr(report, "wasxfail"):
                kind = "xfailed" if report.skipped else "xpassed"
            self.outcomes[kind] += 1
        if report.when == "teardown":
            self.finished.add(report.nodeid)

    def pytest_unconfigure(self, config) -> None:
        print("\n" + MARK + json.dumps({
            "part": self.number, "parts": self.parts,
            "collected": len(self.collected), "collected_sha": digest(self.collected),
            "mine": self.mine, "unfinished": sorted(set(self.mine) - self.finished),
            "outcomes": self.outcomes, "bad": sorted(self.bad),
            "slowest": [[n, round(s, 1)] for n, s in self.seconds.most_common(12)],
            "seconds": round(sum(self.seconds.values())),
        }), flush=True)


def pytest_configure(config) -> None:
    config.pluginmanager.register(Part(os.environ["SUITE_SHARD"]), "suite-part")


def judge(log: str, parts: int) -> tuple[list[str], list[str]]:
    """(problems, summary) for the joined logs. No problems means the whole suite passed."""
    records, exits = [], []
    for line in log.splitlines():
        if line.startswith(MARK):
            records.append(json.loads(line[len(MARK):]))
        elif line.startswith("SUITE-EXIT "):
            exits.append(line.split()[1:])
    problems = []
    numbers = sorted(r["part"] for r in records)
    if numbers != list(range(1, parts + 1)) or any(r["parts"] != parts for r in records):
        problems.append(f"expected one report from each of {parts} parts, got {numbers}")
    if sorted(e[0] for e in exits) != sorted(map(str, range(1, parts + 1))):
        problems.append(f"expected an exit status from each of {parts} parts, got {exits}")
    problems += [f"part {n} exited {rc}" for n, rc in exits if rc != "0"]
    if len({r["collected_sha"] for r in records}) > 1:
        problems.append("the parts did not collect the same tests: "
                        + str({r["part"]: r["collected"] for r in records}))
    ran = [t for r in records for t in r["mine"]]
    total = max((r["collected"] for r in records), default=0)
    if not total:
        problems.append("nothing was collected")
    elif len(ran) != total or any(digest(ran) != r["collected_sha"] for r in records):
        problems.append(f"{total} tests were collected but the parts add up to {len(ran)}")
    for r in records:
        if r["unfinished"]:
            problems.append(f"part {r['part']} left {len(r['unfinished'])} tests unfinished, "
                            f"first {r['unfinished'][0]}")
    bad = sorted({b for r in records for b in r["bad"]})
    problems += [f"FAILED {b}" for b in bad]
    outcomes: Counter[str] = Counter()
    for r in records:
        for kind, n in r["outcomes"].items():
            # Every part imports every module, so each one sees every skipped module.
            outcomes[kind] = max(outcomes[kind], n) if kind == "modules skipped" \
                else outcomes[kind] + n
    summary = [f"part {r['part']}: {len(r['mine'])} tests, {r['seconds']}s in tests; slowest "
               + ", ".join(f"{n} {s}s" for n, s in r["slowest"][:4]) for r in records]
    summary.append(f"whole suite: {total} collected, {len(bad)} failed, "
                   + ", ".join(f"{n} {k}" for k, n in sorted(outcomes.items())))
    return problems, summary


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "judge" or not argv[1].isdigit() or int(argv[1]) < 1:
        print("usage: suite_split.py judge <parts>  (the joined logs on stdin)", file=sys.stderr)
        return 64
    problems, summary = judge(sys.stdin.buffer.read().decode("utf-8", "replace"), int(argv[1]))
    print("\n".join(summary + [f"SUITE PROBLEM: {p}" for p in problems]))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
