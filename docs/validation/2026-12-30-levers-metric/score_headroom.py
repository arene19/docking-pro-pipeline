"""Score top-1 and oracle headroom under each RMSD path, from one arm's poses.

Reads a levers arm file plus the metric_separation.json written beside it, and
reports, for each of B / C / D, the top-1 and oracle success rates with exact
Clopper-Pearson intervals, plus the per-complex table.

B = GetBestRMS, perceived bond orders   (the withdrawn, superimposing metric)
C = CalcRMS,    perceived bond orders
D = CalcRMS,    template bond orders    (what the product reports today)

Everything here is arithmetic over stored numbers: no RDKit, no machine.
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

# The interval is the house estimator itself, not a second implementation of it:
# pose_levers.clopper_pearson_interval is the function tests/test_pose_levers.py
# pins and the one every published rate on this project already uses.
sys.path.insert(0, str(Path(sys.argv[4] if len(sys.argv) > 4 else "src").resolve()))
from docking_pro.validation.pose_levers import clopper_pearson_interval  # noqa: E402

SUCCESS = 2.0
COLS = {
    "B": "B_getbestrms_perceived",
    "C": "C_calcrms_perceived",
    "D": "D_calcrms_template",
}


def clopper_pearson(passed, total):
    if total <= 0:
        return (None, None)
    lo, hi = clopper_pearson_interval(passed, total)
    return (round(lo, 1), round(hi, 1))


def summarize(values):
    """values: list of (pdb_id, rmsd or None) for one policy under one column."""
    scored = [(p, v) for p, v in values if v is not None]
    errors = [p for p, v in values if v is None]
    rmsds = [v for _, v in scored]
    passed = sum(1 for v in rmsds if v < SUCCESS)
    total = len(scored)
    lo, hi = clopper_pearson(passed, total)
    return {
        "passed": passed,
        "evaluated": total,
        "success_rate_pct": round(100.0 * passed / total, 1) if total else None,
        "ci95_clopper_pearson_pct": [lo, hi],
        "median": round(statistics.median(rmsds), 2) if rmsds else None,
        "best": round(min(rmsds), 2) if rmsds else None,
        "worst": round(max(rmsds), 2) if rmsds else None,
        "errors": errors,
    }


def main():
    arm = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    sep = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    rows = {r["pdb_id"]: r for r in sep["rows"]}
    meta = {r["pdb_id"]: r for r in arm["runs"]}

    out = {"arm": arm.get("arm"), "columns": {}, "per_complex": [], "control": {}}

    # Control: the arm predates PR 281, so the RMSD it stored IS column B.
    # Recomputing B from the pose files must reproduce it pose for pose; if it
    # does not, these are not the pose files the published figures came from.
    mismatches = []
    n_checked = 0
    for pdb, row in rows.items():
        if "note" in row:
            continue
        for i, (stored, b) in enumerate(zip(row["stored_rmsd"], row["B_getbestrms_perceived"])):
            n_checked += 1
            if stored is None and b is None:
                continue
            if stored is None or b is None or abs(stored - b) > 0.001:
                mismatches.append({"pdb_id": pdb, "mode": i + 1, "stored": stored, "recomputed_B": b})
    out["control"]["poses_checked"] = n_checked
    out["control"]["stored_vs_recomputed_B_mismatches"] = mismatches

    # Control: B <= C must hold on every pose (identical molecules).
    violations = []
    for pdb, row in rows.items():
        if "note" in row:
            continue
        for i, (b, c) in enumerate(zip(row["B_getbestrms_perceived"], row["C_calcrms_perceived"])):
            if b is None or c is None:
                continue
            if b > c + 0.001:
                violations.append({"pdb_id": pdb, "mode": i + 1, "B": b, "C": c})
    out["control"]["B_gt_C_violations"] = violations

    for key, field in COLS.items():
        top1, oracle = [], []
        for pdb in sorted(rows):
            row = rows[pdb]
            if "note" in row:
                top1.append((pdb, None))
                oracle.append((pdb, None))
                continue
            vals = row[field]
            scored = [v for v in vals if v is not None]
            top1.append((pdb, vals[0] if vals else None))
            oracle.append((pdb, min(scored) if scored else None))
        out["columns"][key] = {
            "field": field,
            "vina_top": summarize(top1),
            "oracle": summarize(oracle),
        }
        g = out["columns"][key]
        if g["vina_top"]["success_rate_pct"] is not None:
            g["headroom_points"] = round(
                g["oracle"]["success_rate_pct"] - g["vina_top"]["success_rate_pct"], 1
            )

    # Per-complex, under D (the shipped metric).
    sel_miss, search_fail, passes = [], [], []
    for pdb in sorted(rows):
        row = rows[pdb]
        rec = meta.get(pdb, {})
        entry = {
            "pdb_id": pdb,
            "ligand": rec.get("native_ligand_resname"),
            "heavy": rec.get("ligand_heavy_atoms"),
            "n_poses": row.get("n_modes"),
            "seconds": rec.get("seconds"),
        }
        if "note" in row:
            entry["note"] = row["note"]
            out["per_complex"].append(entry)
            continue
        vals = row["D_calcrms_template"]
        gaps = row.get("centroid_gap") or []
        scored = [(i, v) for i, v in enumerate(vals) if v is not None]
        top = vals[0] if vals else None
        entry["top1_rmsd"] = top
        entry["top1_centroid_gap"] = gaps[0] if gaps else None
        if scored:
            bi, bv = min(scored, key=lambda iv: iv[1])
            entry["best_rmsd"] = bv
            entry["best_mode"] = bi + 1
            entry["best_centroid_gap"] = gaps[bi] if bi < len(gaps) else None
            entry["oracle_gap"] = round(top - bv, 2) if top is not None else None
            # B column, same poses, for the withdrawn-metric comparison
            bvals = row["B_getbestrms_perceived"]
            bscored = [v for v in bvals if v is not None]
            entry["top1_rmsd_B"] = bvals[0] if bvals else None
            entry["best_rmsd_B"] = min(bscored) if bscored else None
            if top is not None:
                if top < SUCCESS:
                    entry["class"] = "pass"
                    passes.append(pdb)
                elif bv < SUCCESS:
                    entry["class"] = "selection miss"
                    sel_miss.append(pdb)
                else:
                    entry["class"] = "search failure"
                    search_fail.append(pdb)
        out["per_complex"].append(entry)

    out["classification_under_D"] = {
        "pass": passes,
        "selection_miss": sel_miss,
        "search_failure": search_fail,
        "n_pass": len(passes),
        "n_selection_miss": len(sel_miss),
        "n_search_failure": len(search_fail),
    }

    # Same classification under B, for the like-for-like comparison.
    b_sel, b_fail, b_pass = [], [], []
    for pdb in sorted(rows):
        row = rows[pdb]
        if "note" in row:
            continue
        vals = row["B_getbestrms_perceived"]
        scored = [v for v in vals if v is not None]
        if not vals or vals[0] is None or not scored:
            continue
        if vals[0] < SUCCESS:
            b_pass.append(pdb)
        elif min(scored) < SUCCESS:
            b_sel.append(pdb)
        else:
            b_fail.append(pdb)
    out["classification_under_B"] = {
        "pass": b_pass, "selection_miss": b_sel, "search_failure": b_fail,
        "n_pass": len(b_pass), "n_selection_miss": len(b_sel), "n_search_failure": len(b_fail),
    }

    Path(sys.argv[3]).write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("columns", "classification_under_D",
                                          "classification_under_B", "control")}, indent=1))
    print(f"\nwrote {sys.argv[3]}")


if __name__ == "__main__":
    main()
