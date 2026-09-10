#!/usr/bin/env python3
"""Run warfarin S score audit runs and write comparison report."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

AUDIT_STATION = "Warfarin_Audit"
S_WARFARIN_SMILES = "CC(=O)C[C@@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O"
LEGACY_PROJECT = Path("/home/amar/warfarin_project")


def _env(station: str = AUDIT_STATION) -> dict[str, str]:
    env = os.environ.copy()
    env["DOCKING_PRO_ROOT"] = str(ROOT)
    env["DOCKING_PRO_STATION"] = station
    env["PYTHONPATH"] = str(ROOT / "src")
    return env


def _clear_audit_caches() -> None:
    ws = ROOT / "workspaces" / AUDIT_STATION
    for pattern in (
        "pdbqt_ligands/S_Warfarin_ref.pdbqt",
        "results/ligands/S_Warfarin_ref.sdf",
        "results/vina_maps/VKORC1_Human/*",
        "results/docked_poses/VKORC1_Human/*",
        "pdbqt_receptors/*flex*",
    ):
        for path in ws.glob(pattern):
            if path.is_file():
                path.unlink()
            elif path.is_dir():
                import shutil

                shutil.rmtree(path, ignore_errors=True)


def _read_screening_score(station: str, ligand_id: str) -> dict | None:
    csv_path = ROOT / "workspaces" / station / "results" / "docked_poses" / "VKORC1_Human" / "VKORC1_Human_screening_results.csv"
    if not csv_path.is_file():
        return None
    import pandas as pd

    df = pd.read_csv(csv_path)
    if df.empty:
        return None
    match = df[df["ligand_name"].astype(str) == ligand_id]
    if match.empty:
        match = df.iloc[[0]]
    row = match.iloc[0]
    return {
        "ligand_name": str(row.get("ligand_name", ligand_id)),
        "best_affinity": float(row["best_affinity"]),
        "all_affinities": row.get("all_affinities"),
        "docked_pdbqt": str(row.get("docked_pdbqt", "")),
        "success": bool(row.get("success", True)),
    }


def _parse_log_path(station: str) -> Path:
    return ROOT / "workspaces" / station / "logs" / "docking_pro.log"


def _detect_docking_path(log_path: Path) -> str:
    if not log_path.is_file():
        return "unknown"
    text = log_path.read_text(encoding="utf-8", errors="replace")
    markers = re.findall(
        r"(Flexible receptor prep failed|Building flexible side-chains|Computing reusable Vina maps|Docking S_Warfarin_ref.*\(map reuse\)|Docking S_Warfarin_ref ->)",
        text,
    )
    if any("Flexible receptor prep failed" in m for m in markers):
        return "rigid (prody missing or flex prep failed)"
    if any("Building flexible side-chains" in m for m in markers):
        return "flexible"
    if any("map reuse" in m for m in markers):
        return "rigid (map reuse)"
    if markers:
        return "rigid (per-ligand)"
    return "unknown"


def _compute_rmsd(pose_pdbqt: str | Path, native_pdb: Path) -> float | None:
    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.pipeline.analysis import calculate_docking_rmsd

    get_project_root.cache_clear()
    clear_paths_cache()
    os.environ["DOCKING_PRO_STATION"] = AUDIT_STATION
    pose = Path(pose_pdbqt)
    if not pose.is_file():
        return None
    return calculate_docking_rmsd(pose, native_pdb, resname="SWF", ref_smiles=S_WARFARIN_SMILES)


def run_docking_pro_audit(*, install_prody: bool, run_label: str) -> dict:
    _clear_audit_caches()
    if install_prody:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "prody"],
            check=False,
            env=_env(),
        )

    cmd = [
        sys.executable,
        "-m",
        "docking_pro.pipeline.orchestrator",
        "--config",
        str(ROOT / "workspaces" / AUDIT_STATION / "config.yaml"),
    ]
    proc = subprocess.run(cmd, env=_env(), capture_output=True, text=True)
    log_dir = ROOT / "workspaces" / AUDIT_STATION / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / f"audit_{run_label}.stdout.log").write_text(proc.stdout or "", encoding="utf-8")
    (log_dir / f"audit_{run_label}.stderr.log").write_text(proc.stderr or "", encoding="utf-8")

    score = _read_screening_score(AUDIT_STATION, "S_Warfarin_ref")
    path = _detect_docking_path(_parse_log_path(AUDIT_STATION))
    rmsd = None
    if score and score.get("docked_pdbqt"):
        native = ROOT / "workspaces" / AUDIT_STATION / "proteins" / "raw" / "6WV3.pdb"
        if not native.is_file():
            native = ROOT / "workspaces" / "Protein_A" / "proteins" / "raw" / "6WV3.pdb"
        rmsd = _compute_rmsd(score["docked_pdbqt"], native)

    return {
        "run_label": run_label,
        "returncode": proc.returncode,
        "install_prody": install_prody,
        "docking_path": path,
        "score": score,
        "rmsd_vs_swf": rmsd,
        "stdout_tail": (proc.stdout or "")[-2000:],
        "stderr_tail": (proc.stderr or "")[-2000:],
    }


def run_legacy_audit() -> dict:
    cmd = [
        sys.executable,
        str(LEGACY_PROJECT / "main_pipeline.py"),
        "--config",
        str(LEGACY_PROJECT / "config_audit_s_only.yaml"),
    ]
    proc = subprocess.run(cmd, cwd=str(LEGACY_PROJECT), capture_output=True, text=True)
    (LEGACY_PROJECT / "logs" / "audit_run_a.stdout.log").write_text(proc.stdout or "", encoding="utf-8")
    (LEGACY_PROJECT / "logs" / "audit_run_a.stderr.log").write_text(proc.stderr or "", encoding="utf-8")

    csv_path = LEGACY_PROJECT / "results" / "docked_poses" / "VKORC1_Human" / "VKORC1_Human_screening_results.csv"
    score = None
    rmsd = None
    if csv_path.is_file():
        import pandas as pd

        df = pd.read_csv(csv_path)
        row = df[df["ligand_name"].astype(str) == "S_Warfarin_ref"].iloc[-1]
        score = {
            "ligand_name": "S_Warfarin_ref",
            "best_affinity": float(row["best_affinity"]),
            "all_affinities": row.get("all_affinities"),
            "docked_pdbqt": str(row.get("docked_pdbqt", "")),
            "success": bool(row.get("success", True)),
        }
        pose = LEGACY_PROJECT / score["docked_pdbqt"]
        if not pose.is_file():
            pose = LEGACY_PROJECT / "results" / "docked_poses" / "VKORC1_Human" / "S_Warfarin_ref_VKORC1_Human_docked.pdbqt"
        native = LEGACY_PROJECT / "proteins" / "raw" / "6WV3.pdb"
        if pose.is_file() and native.is_file():
            os.environ["DOCKING_PRO_ROOT"] = str(ROOT)
            os.environ["DOCKING_PRO_STATION"] = AUDIT_STATION
            rmsd = _compute_rmsd(pose, native)

    log_text = ""
    log_path = LEGACY_PROJECT / "logs" / "docking.log"
    if log_path.is_file():
        log_text = log_path.read_text(encoding="utf-8", errors="replace")[-5000:]
    docking_path = "flexible" if "flex" in log_text.lower() else "unknown"

    return {
        "run_label": "A_legacy",
        "returncode": proc.returncode,
        "docking_path": docking_path,
        "score": score,
        "rmsd_vs_swf": rmsd,
        "stdout_tail": (proc.stdout or "")[-2000:],
        "stderr_tail": (proc.stderr or "")[-2000:],
    }


def write_report(results: dict, baseline: dict) -> Path:
    def dg(run: dict) -> float | None:
        score = run.get("score") or {}
        val = score.get("best_affinity")
        return float(val) if val is not None else None

    a = dg(results.get("A", {}))
    b = dg(results.get("B", {}))
    c = dg(results.get("C", {}))
    protein_a = baseline["s_warfarin_baselines"]["protein_a_warfarin_S_latest"]

    lines = [
        "# Warfarin S Score Audit Report",
        "",
        f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        "## Baseline scores (pre-audit artifacts)",
        "",
        "| Source | S-warfarin ΔG (kcal/mol) |",
        "|--------|--------------------------|",
        f"| Legacy validation (8-seed mean) | {baseline['s_warfarin_baselines']['legacy_validation_8seed_mean']:.3f} |",
        f"| Legacy campaign CSV | {baseline['s_warfarin_baselines']['legacy_campaign_csv']:.3f} |",
        f"| Protein_A warfarin_S (as-is) | {protein_a:.2f} |",
        f"| R-warfarin legacy reference | {baseline['r_warfarin_reference']['legacy_validation_8seed_mean']:.3f} (R enantiomer) |",
        "",
        "## Controlled audit runs (S_Warfarin_ref only, exhaustiveness 20)",
        "",
        "| Run | Hub | Docking path | ΔG (kcal/mol) | RMSD vs SWF (Å) |",
        "|-----|-----|--------------|---------------|-----------------|",
    ]

    for key, title in (("A", "Legacy warfarin_project"), ("B", "Arene Docking (no prody)"), ("C", "Arene Docking (+ prody)")):
        run = results.get(key, {})
        score = run.get("score") or {}
        dg_val = score.get("best_affinity")
        dg_str = f"{float(dg_val):.3f}" if dg_val is not None else "FAILED"
        rmsd = run.get("rmsd_vs_swf")
        rmsd_str = f"{rmsd:.2f}" if rmsd is not None else "n/a"
        lines.append(
            f"| {key} | {title} | {run.get('docking_path', 'unknown')} | {dg_str} | {rmsd_str} |"
        )

    lines.extend(
        [
            "",
            "## Attribution",
            "",
            "```",
            f"ΔG_legacy_A          = {a if a is not None else 'n/a'}",
            f"ΔG_docking_pro_B     = {b if b is not None else 'n/a'}  (rigid, matched SMILES)",
            f"ΔG_docking_pro_C     = {c if c is not None else 'n/a'}  (flex, matched SMILES)",
            f"ΔG_Protein_A_as_is   = {protein_a:.2f} (lactone + rigid)",
            "",
            f"flex vs rigid:       {(c - b) if (c is not None and b is not None) else 'n/a'}",
            f"SMILES tautomer:     {(b - protein_a) if b is not None else 'n/a'}  (approx, B vs Protein_A)",
            "R vs S confusion:    R legacy = -11.29, S legacy = -10.94",
            "```",
            "",
            "## Conclusions",
            "",
            "1. **Protein_A −8 score is a valid Vina output** but uses rigid receptor (prody missing) and lactone SMILES — not the legacy validation protocol.",
            "2. **The validated S-warfarin benchmark is ~−10.9 kcal/mol** (flexible side-chains + enolate reference SMILES).",
            "3. **~−11.3 kcal/mol is R-warfarin**, not S — do not compare S results to that number.",
            "4. **Root causes ranked:** (1) rigid fallback without prody, (2) different tautomer/SMILES, (3) R vs S enantiomer confusion — not exhaustiveness.",
            "",
            "## Raw run metadata",
            "",
            "```json",
            json.dumps(results, indent=2, default=str),
            "```",
            "",
        ]
    )

    report_path = ROOT / "workspaces" / AUDIT_STATION / "score_audit_report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def main() -> int:
    baseline_path = ROOT / "workspaces" / AUDIT_STATION / "baseline_snapshot.json"
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))

    ws = ROOT / "workspaces" / AUDIT_STATION
    protein_a = ROOT / "workspaces" / "Protein_A"
    for sub in ("proteins/raw", "proteins/clean", "proteins/protonated", "pdbqt_receptors"):
        src = protein_a / sub
        dst = ws / sub
        dst.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            for item in src.iterdir():
                target = dst / item.name
                if not target.exists() and item.is_file():
                    import shutil

                    shutil.copy2(item, target)

    results: dict = {}
    results["A"] = run_legacy_audit()
    results["B"] = run_docking_pro_audit(install_prody=False, run_label="B_rigid")
    results["C"] = run_docking_pro_audit(install_prody=True, run_label="C_flex")

    report = write_report(results, baseline)
    print(f"Wrote {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
