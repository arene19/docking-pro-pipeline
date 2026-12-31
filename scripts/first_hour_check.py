#!/usr/bin/env python
"""The professor's first hour, as a pass/fail check. Runs INSIDE the shipped image.

``scripts/first-hour-check.sh`` boots the customer image and runs this against
the API the user gets. It makes the same calls the guided wizard makes, in the
same order, and then reads the verdict the user reads.

Why it exists: on 2026-12-29 a walk through this path found two defects that
250+ merged pull requests, a green suite and fourteen review sweeps had all
missed -- the guide could not pass its own step 2, and every pose on the Run
tab's own defaults was reported physically implausible. Both are user-visible
on the first screen a professor sees. Neither is reachable from a unit test
that mocks the layer below it.

What it asserts, each tied to the thing a user would notice:

1. The demo project loads.
2. ``first-run/status`` reports a binding site for the demo structure, which is
   what the wizard's step 2 reads (F10).
3. The dry run passes.
4. The job completes.
5. The top poses are not reported physically implausible, with flexible
   side-chain docking ON, which is the Run tab's default (F11).
6. A CSV export exists and carries the pose-validity columns.

DELIBERATE DEVIATIONS from the Run tab's defaults, printed at run time so they
are never silent: exhaustiveness, poses and conformers are lowered for speed,
and the ligand list is trimmed. Every setting that decides whether the output
is CORRECT -- flexible docking, protonation, filters, scoring engine, the
validity checks -- is left exactly as the product ships it. A check that
quietly turned the failing setting off would be the false green this project
has been bitten by repeatedly.

Exit 0 = pass. Exit 1 = a user-visible failure, named. Exit 2 = the check could
not run (which is a failure too: say why, never report a skip as a pass).
"""

from __future__ import annotations

import csv
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("FIRST_HOUR_BASE", "http://127.0.0.1:8000")
KEY = os.environ.get("DOCKING_PRO_API_KEY", "")
JOB_TIMEOUT_S = int(os.environ.get("FIRST_HOUR_JOB_TIMEOUT_S", "900"))
MAX_LIGANDS = int(os.environ.get("FIRST_HOUR_MAX_LIGANDS", "2"))

# Speed only. Nothing here changes whether a pose is judged valid.
FAST = {"exhaustiveness": 4, "num_modes": 5, "num_conformers": 5, "dock_timeout_s": 600}


class Fail(Exception):
    """A user-visible failure: the thing a professor would hit."""


class CannotRun(Exception):
    """The check could not be performed. Not a pass."""


def call(method: str, path: str, body: object = None, timeout: int = 120,
         raw: bool = False) -> object:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if KEY:
        req.add_header("X-API-Key", KEY)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = resp.read()
    except urllib.error.HTTPError as exc:  # the body carries the product's own words
        detail = exc.read()[:600].decode("utf-8", "replace")
        raise Fail(f"{method} {path} -> HTTP {exc.code}: {detail}") from None
    except Exception as exc:  # noqa: BLE001 - a dead API is "cannot run", not a defect
        raise CannotRun(f"{method} {path} -> {type(exc).__name__}: {exc}") from None
    if raw:  # a file download, e.g. the screening CSV: hand back its text
        return payload.decode("utf-8", "replace")
    if not payload:
        return {}
    try:
        return json.loads(payload)
    except ValueError:
        return {"_raw": payload[:400].decode("utf-8", "replace")}


NAME_KEYS = ("ligand_name", "Ligand", "Compound", "compound", "name")


def row_name(row: dict, columns: list) -> str:
    """The compound's name, or a diagnosis instead of a bare '?'.

    The export's rows did not carry `ligand_name` where the raw table does, so
    run 5 printed "?: Pose_Valid=True" twice -- a passing verdict nobody could
    attribute to a compound. A report that cannot name its subject is a report
    worth distrusting, so when no known key matches this says which keys the
    row does have.
    """
    for key in NAME_KEYS:
        value = str(row.get(key) or "").strip()
        if value and value.lower() != "nan":
            return value
    for key in columns:
        if any(word in str(key).lower() for word in ("ligand", "compound", "name")):
            value = str(row.get(key) or "").strip()
            if value and value.lower() != "nan":
                return value
    return f"(unnamed row; its keys are {sorted(row)[:8]})"


def cell_text(value: object) -> str:
    """A cell as the user sees it: JSON null / NaN is BLANK, not the text "None".

    The export serves a pose that was never validity-checked as JSON ``null``
    (``_compute_pose_valid`` returns None; ``_df_to_records`` keeps it). A bare
    ``str(None)`` is the truthy text "None", which slipped past both "Blank is
    not pass" and the False test, so an unchecked pose read as a passing one.
    A real ``False`` must stay "False": ``str(x or "")`` would blank it.
    """
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.lower() in ("none", "nan", "null") else text


def step(n: int, what: str) -> None:
    print(f"\n[{n}] {what}", flush=True)


def main() -> int:
    print(f"first-hour-check against {BASE}")
    print(f"speed-only deviations from the Run tab's defaults: {FAST}, "
          f"at most {MAX_LIGANDS} compounds. Flexible docking stays ON.")

    step(1, "create a station and load the demo project")
    station = call("POST", "/stations", {"name": "First hour check", "description": "merge-check"})
    sid = str(station.get("id") or "")
    if not sid:
        raise Fail(f"POST /stations returned no id: {station}")
    resolved = call("POST", f"/stations/{sid}/onboarding/resolve", {"mode": "demo"}, timeout=300)
    sid = str(resolved.get("station_id") or sid)
    master = resolved.get("master") or call("GET", f"/stations/{sid}/config").get("master") or {}
    receptors = {k: v for k, v in (master.get("receptors") or {}).items() if v.get("active", True)}
    if not receptors:
        raise Fail("the demo project loaded no active protein -- the wizard's step 1 is dead")
    target = "VKORC1_Human" if "VKORC1_Human" in receptors else sorted(receptors)[0]
    print(f"    station {sid}, target {target}")

    step(2, "the wizard's step 2: press the button that looks for the site")
    # A fresh demo station is CONFIG ONLY -- verified 2026-12-29 in the shipped
    # image: proteins/raw is empty and _receptor_structure_path is None right
    # after onboarding/resolve, in any clean install, because nothing ships a
    # structure file. The user's next action is this button, which downloads
    # the PDB the demo names. So the site question cannot be asked before it.
    # Whatever the detector then says about pockets is NOT this step's business:
    # the co-crystal ligand is a site in its own right, which is the whole point
    # of the F10 fix, so a detector that finds nothing must not fail the walk.
    try:
        pockets = call("POST", f"/stations/{sid}/receptors/{target}/pockets/detect",
                       {"download_if_missing": True, "top_n": 5}, timeout=900)
        print(f"    pocket detection: {len(pockets.get('pockets') or [])} pocket(s)")
    except Fail as exc:
        print(f"    pocket detection refused, which this step tolerates: {exc}")

    step(3, "with the structure in hand, does the product say it has a binding site?")
    status = call("GET", f"/stations/{sid}/first-run/status")
    if not status.get("has_targets"):
        raise Fail("first-run/status says the demo has no targets")
    if not status.get("has_binding_site"):
        raise Fail(
            "first-run/status says the shipped demo structure has NO binding site, so the "
            "guided wizard cannot leave step 2 -- the one screen built for a new user (F10). "
            f"status={json.dumps(status)[:300]}"
        )
    named = status.get("binding_site_targets")
    if isinstance(named, list) and target not in named:
        raise Fail(f"a binding site is reported, but not for {target}: {named}")

    step(4, "compounds the demo ships")
    # A job wants `ligands` as name -> SMILES, while the master config holds
    # either a plain SMILES string or {"active": ..., "smiles": ...} per name.
    # Passing the config's own shape through earned a 422 from the dry run:
    # "Input should be a valid string" (2026-12-29). The product's own web
    # helper, activeLigandNames in web/src/runConfig.ts, makes the same
    # distinction, which is why this mirrors it rather than inventing one.
    chosen: dict[str, str] = {}
    for name, info in (master.get("ligands") or {}).items():
        if len(chosen) >= MAX_LIGANDS:
            break
        if isinstance(info, str):
            smiles = info.strip()
        elif isinstance(info, dict):
            if info.get("active") is False:
                continue
            smiles = str(info.get("smiles") or "").strip()
        else:
            continue
        if smiles:
            chosen[name] = smiles
    if not chosen:
        raise Fail("the demo project loaded no usable compounds -- the wizard's step 3 is dead")
    print(f"    {len(chosen)} compound(s): {', '.join(chosen)}")

    step(5, "dry run, then dock on the Run tab's defaults (flexible side-chain docking ON)")
    receptor_info = {**receptors[target], "active": True}
    docking = {**(master.get("docking_params") or {}), **FAST}
    workflow = {**(master.get("workflow") or {}), "run_enable_flexible": True,
                "run_enable_plip": False, "tautomer_enum": False}
    payload = {
        "station_id": sid,
        "ligands": chosen,
        "receptor_name": target,
        "receptor_info": receptor_info,
        "receptors": {target: receptor_info},
        "docking_params": docking,
        "workflow": workflow,
        "project_name": "First hour check",
        "enable_plip": False,
        "enable_flexible": True,
        "force_reprotonation": False,
        "report_current_only": True,
    }
    dry = call("POST", "/jobs/dry-run", payload, timeout=300)
    if not dry.get("ok", dry.get("dry_run_passed")):
        raise Fail(f"the dry run refused this run: {dry.get('errors') or dry.get('messages') or dry}")
    job = call("POST", "/jobs", {**payload, "run_validation": True})
    job_id = str(job.get("job_id") or "")
    if not job_id:
        raise Fail(f"POST /jobs returned no job id: {job}")

    step(6, f"wait for job {job_id} (up to {JOB_TIMEOUT_S}s)")
    deadline = time.time() + JOB_TIMEOUT_S
    state = {}
    while time.time() < deadline:
        state = call("GET", f"/jobs/{job_id}")
        status_s = str(state.get("status") or "").lower()
        if status_s in ("completed", "succeeded", "finished"):
            break
        if status_s in ("failed", "error", "cancelled", "canceled"):
            raise Fail(f"the docking job ended {status_s}: {json.dumps(state)[:500]}")
        time.sleep(5)
    else:
        raise Fail(f"the docking job did not finish within {JOB_TIMEOUT_S}s: {json.dumps(state)[:300]}")
    print(f"    {state.get('status')}")

    step(7, "read the verdict the user reads")
    screening = call("GET", f"/stations/{sid}/results/screening?limit=50")
    raw_rows = screening.get("rows") or []
    if not raw_rows:
        raise Fail("the run completed but the results table is empty")
    print(f"    {len(raw_rows)} row(s) docked: "
          f"{', '.join(str(r.get('ligand_name') or '?') for r in raw_rows[:MAX_LIGANDS])}")

    # Pose_Valid is a DERIVED column: the screening CSV stores the encoded
    # Pose_Validity_Checks, and docking_pro.export.derived_columns decodes it
    # (pose_validity.py:60). So the raw table carries no verdict -- reading it
    # there reported "blank is not pass" against a product that had run the
    # checks (2026-12-29). The export is where a lab reads it, so that is where
    # this asks.
    export = call("GET", f"/stations/{sid}/results/export?limit=50")
    rows = export.get("rows") or []
    columns = export.get("columns") or []
    if not rows:
        raise Fail(f"the export is empty though {len(raw_rows)} pose(s) docked; columns={columns}")
    if "Pose_Valid" not in columns:
        raise Fail(
            "the export has no Pose_Valid column, so a lab cannot tell a plausible pose "
            f"from an implausible one. columns={columns}"
        )
    verdicts = [(row_name(r, columns),
                 cell_text(r.get("Pose_Valid")),
                 cell_text(r.get("Pose_Validity_Failures"))) for r in rows[:MAX_LIGANDS]]
    for name, valid, failures in verdicts:
        print(f"    {name}: Pose_Valid={valid or '(blank)'} {failures}")
    if not any(v for _n, v, _f in verdicts):
        raise Fail(
            "no row carries a Pose_Valid verdict at all. Blank is not pass: either the column "
            "stopped being written or validity never ran."
        )
    bad = [(n, f) for n, v, f in verdicts if v.lower() in ("false", "0", "no")]
    if bad:
        raise Fail(
            "the product reports its own demo poses as PHYSICALLY IMPLAUSIBLE on the Run tab's "
            f"default settings -- this is what a professor shows colleagues (F11): {bad}"
        )

    step(8, "the merged CSV a lab downloads carries the same verdict")
    # exports/report.csv is the file the Export ("Download merged CSV"), Results and
    # first-run screens download, built from the same frame step 7 read. The other
    # route, exports/screening.csv, is the button labelled "Raw screening CSV": the
    # pipeline's rows as stored, where Pose_Valid cannot exist (it is derived in
    # export/derived_columns.py); asking it passed only because Pose_Valid is a
    # prefix of Pose_Validity_Checks. The merged CSV opens with `#` limitation/caption
    # lines, so its header is the first line that does not start with `#`; a
    # download with no such line has an empty header and fails below.
    csv_text = call("GET", f"/stations/{sid}/exports/report.csv", raw=True)
    header = next((ln for ln in str(csv_text or "").splitlines() if not ln.startswith("#")), "")
    # Compare column NAMES, never substrings: Pose_Valid is a prefix of
    # Pose_Validity_Checks, so `column in header` passed a CSV with no
    # Pose_Valid at all. Exact and case-sensitive; only a leading BOM and the
    # whitespace around each name are forgiven. An empty header yields no row.
    header_names = [n.strip() for n in next(csv.reader([header.lstrip("\ufeff")]), [])]
    for column in ("Pose_Valid", "Pose_Validity_Checks"):
        if column not in header_names:
            raise Fail(f"the downloaded CSV's header has no {column}: {header[:200]}")
    print("    downloaded CSV header carries the pose-validity columns")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Fail as exc:
        print(f"\nFIRST-HOUR CHECK FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
    except CannotRun as exc:
        print(f"\nFIRST-HOUR CHECK COULD NOT RUN (this is not a pass): {exc}", file=sys.stderr)
        sys.exit(2)
