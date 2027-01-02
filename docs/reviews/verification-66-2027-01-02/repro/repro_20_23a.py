"""Reproductions for KNOWN-PROBLEMS rows #20 and #23(a) on origin/main.

Run from a detached worktree of origin/main with its src/ on sys.path.
Each case prints OBSERVED so a reader can see it fail AND see the control pass.
"""
import sys, os, tempfile, traceback
from pathlib import Path

ROOT = Path(__file__).resolve()
TREE = Path(sys.argv[1])
sys.path.insert(0, str(TREE / "src"))

print("=== ROW #20: export_chimerax_visualizations with a receptor that has no pdb_id ===")
import yaml
from docking_pro.viz.chimerax_export import export_chimerax_visualizations

def run_20(receptors, label):
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        cfg = td / "config.yaml"
        yaml.safe_dump({"receptors": receptors}, cfg.open("w", encoding="utf-8"), sort_keys=False)
        clean = td / "clean"; clean.mkdir()
        raw = td / "raw"; raw.mkdir()
        dock = td / "dock"; dock.mkdir()
        for name in receptors:
            (clean / f"{name}.pdb").write_text("ATOM\n", encoding="utf-8")
        try:
            out = export_chimerax_visualizations(
                config_path=cfg, output_dir=td / "out", clean_dir=clean,
                raw_dir=raw, dock_dir=dock, render_headless=False,
            )
            print(f"  {label}: returned {out}  -> NO ERROR")
        except KeyError as exc:
            print(f"  {label}: KeyError({exc!r})  -> the chimerax-export route wraps this as HTTP 400 detail {str(exc)!r}")
        except Exception as exc:
            print(f"  {label}: {type(exc).__name__}: {exc}")

# Uploaded receptor: exactly the keys the upload route leaves behind (no pdb_id).
run_20({"Uploaded": {"active": True, "custom_pdb_path": "x.pdb", "chain": "A"}}, "no pdb_id (the defect)")
# CONTROL: the same call with pdb_id present must NOT raise.
run_20({"Fetched": {"active": True, "pdb_id": "1ABC", "chain": "A"}}, "CONTROL pdb_id present")

print()
print("=== ROW #23(a): _default_receptor_pdb('T1') picks T10's file ===")
import docking_pro.pipeline.plip_backfill as pb

def run_23(files, target, label):
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        prot = td / "proteins" / "protonated"
        prot.mkdir(parents=True)
        for f in files:
            (prot / f).write_text("ATOM\n", encoding="utf-8")
        orig = pb.rel
        pb.rel = lambda *parts: td.joinpath(*parts)
        try:
            got = pb._default_receptor_pdb(target)
            print(f"  {label}: _default_receptor_pdb({target!r}) -> {Path(got).name if got else '(empty)'}")
        finally:
            pb.rel = orig

# The defect: T1 has no file of its own, T10 does -> T10's file is returned as T1's receptor.
run_23(["T10_A_protonated.pdb"], "T1", "T1 absent, T10 present (the defect)")
# Worse than the row says: T1's own file exists and T10 still wins ("0" sorts before "_").
run_23(["T1_A_protonated.pdb", "T10_A_protonated.pdb"], "T1", "both present (ordering)")
# CONTROL 1: the probe can return empty when nothing matches.
run_23(["ZZZ_A_protonated.pdb"], "T1", "CONTROL no match")
# CONTROL 2: the probe can find the right file when it is the only one.
run_23(["T1_A_protonated.pdb"], "T1", "CONTROL only T1")
