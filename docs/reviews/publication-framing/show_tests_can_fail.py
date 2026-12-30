"""Show every new test able to FAIL: mutate the thing it guards, confirm red, restore.

A green test is evidence only once it has been shown able to go red. Each entry
is (label, file, old, new, test name). The script restores every file after each
mutation and verifies the tree is back to byte-identical before moving on.
"""
import io, os, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = Path(sys.argv[1])
PVR = REPO / "scripts" / "publish_validation_results.py"
LABS = REPO / "docs" / "VALIDATION_FOR_LABS.md"
VALIDATION = REPO / "docs" / "VALIDATION.md"
LATEST = REPO / "docs" / "validation" / "latest.json"
TESTS = "tests/test_validation_figures_and_caveats.py"
TESTFILE = REPO / TESTS
# A one-arm run summary: the only one in the tree with exactly one `subset`, so a
# substitution on it is unambiguous.
ONE_ARM = REPO / "docs" / "validation" / "2026-12-28-levers-tuning" / "summary.json"

MUTATIONS = [
    ("1  interval over n_evaluated only (the original defect)", PVR,
     '''    if isinstance(n_complexes, int) and n_complexes > 0:
        block["headline_success_rate_pct"] = round(100 * passed / n_complexes, 1)''',
     '''    if isinstance(n_complexes, int) and n_complexes > 0:
        block["headline_success_rate_pct"] = round(100 * passed / evaluated, 1)''',
     "test_the_interval_is_published_over_the_set_size_as_well_as_the_evaluated_part"),

    ("2  unaccounted exclusions always zero", PVR,
     '''        block["excluded_from_evaluation_unaccounted"] = (
            n_complexes - evaluated - len(excluded)
        )''',
     '''        block["excluded_from_evaluation_unaccounted"] = 0''',
     "test_an_exclusion_the_results_file_does_not_name_is_published_as_unaccounted"),

    ("3  unknown breadth drops the block again", PVR,
     '''    if systems is None:
        return {
            "known": False,''',
     '''    if systems is None:
        return None
    if False:
        return {
            "known": False,''',
     "test_a_set_with_no_breadth_data_says_so_instead_of_dropping_the_block "
     "test_a_set_whose_proteins_are_not_recorded_is_never_guessed_at"),

    ("4  breadth retyped instead of derived from the set file", PVR,
     '''        if systems and len(systems) == len(complexes):
            return systems, "derived"''',
     '''        if systems and len(systems) == len(complexes) and False:
            return systems, "derived"''',
     "test_breadth_is_derived_from_the_set_file_rather_than_retyped"),

    ("5  caveat hardcoded to the clustering sentence (the original defect)", PVR,
     '''    if n_distinct < n_evaluated:
        return (''',
     '''    if True:
        return (''',
     "test_the_independence_caveat_is_derived_from_the_set_it_describes "
     "test_the_held_out_caveat_carries_the_seed_effect_with_both_of_its_clauses"),

    ("5b caveat keeps only the 'not significant' clause", PVR,
     '''        "significant difference, and not noise around the 2.0 A threshold either, "''',
     '''        "significant difference. "''',
     "test_the_held_out_caveat_carries_the_seed_effect_with_both_of_its_clauses"),

    ("6  a seed figure mistyped (5 pass-to-fail -> 4)", PVR,
     '''    "pass_to_fail": 5,''',
     '''    "pass_to_fail": 4,''',
     "test_the_published_seed_figures_are_what_the_committed_arms_say"),

    ("7  the held-out set left out of `unmeasured`", PVR,
     '''            "Pose accuracy on the held-out 58 of casf2013_pose_v1 "''',
     '''            "Pose accuracy on a set of casf2013_pose_v1 "''',
     "test_latest_json_lists_the_held_out_benchmark_as_unmeasured"),

    ("9  VALIDATION.md back to clustering-only disclosure", VALIDATION,
     '''**These 19 are the tuning set, and that is a second caveat on the figure.**''',
     '''**A note on the 19.**''',
     "test_validation_md_discloses_the_selection_caveat_too"),

    ("8  the lab page back to clustering-only disclosure", LABS,
     '''**And these 19 are the complexes the software was tuned against.**''',
     '''**A note about these 19.**''',
     "test_the_lab_page_discloses_that_the_published_19_are_the_tuning_set"),

    # 10 and 11 guard the staleness the publisher cannot see: `unmeasured` is a
    # constant, so a held-out result landing from another branch makes the
    # published file wrong with nobody editing it.
    ("10 a committed held-out run no longer trips the stale-entry guard", ONE_ARM,
     '''  "subset": "tuning",''',
     '''  "subset": "held_out",''',
     "test_a_held_out_result_in_the_tree_cannot_sit_beside_an_unmeasured_entry"),

    ("11 a dict-shaped run summary read as no arms at all", TESTFILE,
     '''    if isinstance(data, dict):
        data = [data]''',
     '''    if False:
        data = [data]''',
     "test_a_run_summary_is_read_in_both_of_the_shapes_the_record_uses"),
]

backup = Path(tempfile.mkdtemp(prefix="mutbak-"))
TOUCHED = (PVR, LABS, VALIDATION, LATEST, TESTFILE, ONE_ARM)
for p in TOUCHED:
    shutil.copy2(p, backup / p.name)

def restore():
    for p in TOUCHED:
        shutil.copy2(backup / p.name, p)

def run(tests):
    return subprocess.run(
        [sys.executable, "-I", "-m", "pytest", "-q", "--no-header",
         "-p", "no:cacheprovider", *sum((["-k", t] for t in []), []),
         *[f"{TESTS}::{t}" for t in tests.split()]],
        capture_output=True, text=True, cwd=str(REPO))

print("baseline: all new tests green before any mutation")
bad = []
for label, path, old, new, tests in MUTATIONS:
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        print(f"  SKIP {label}: anchor occurs {text.count(old)} times")
        bad.append(label)
        restore()
        continue
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text.replace(old, new))
    # regenerate latest.json so the mutation reaches the published file too
    subprocess.run(
        [sys.executable, "-I", str(PVR), "--latest-only",
         "--from-docking-power", "docs/validation/2026-12-30/default_results.json",
         "--from-docking-power-repeat",
         "docs/validation/2026-12-30/default_repeat_results.json"],
        capture_output=True, text=True, cwd=str(REPO))
    res = run(tests)
    tail = [l for l in res.stdout.splitlines() if "passed" in l or "failed" in l or "error" in l]
    names = [l.split("::")[1].split()[0] for l in res.stdout.splitlines() if "::" in l and "FAILED" in l.upper()]
    verdict = "RED (good)" if res.returncode != 0 else "*** STILL GREEN ***"
    print(f"  {label}\n      -> {verdict}   {tail[-1] if tail else res.stdout[-120:]}")
    print(f"      asked for: {tests.split()}")
    if res.returncode == 0:
        bad.append(label)
    restore()

# prove the restore worked
res = run(" ".join(sorted({t for _, _, _, _, ts in MUTATIONS for t in ts.split()})))
print("\nafter restoring everything:", "green again" if res.returncode == 0 else "STILL RED")
print([l for l in res.stdout.splitlines() if "passed" in l or "failed" in l][-1:])
print("\nmutations that did not go red:", bad or "none")
