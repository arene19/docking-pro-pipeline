"""Emit the markdown tables of section 4.6 from the measured JSON.

Hand-copying 36 rows is where a wrong number enters a document, so the rows are
generated and pasted, never typed.
"""
import json, sys

sc = json.load(open(sys.argv[1], encoding="utf-8"))
sep = {r["pdb_id"]: r for r in json.load(open(sys.argv[2], encoding="utf-8"))["rows"]}

def n(v, p=2):
    return "n/a" if v is None else f"{v:.{p}f}"

print("| PDB | Ligand | Heavy | Poses | top-1 RMSD (centroid gap) | best pose RMSD, at mode (centroid gap) | oracle gap | top-1 under B | best under B | verdict |")
print("|---|---|---|---:|---|---|---:|---:|---:|---|")
for e in sc["per_complex"]:
    if e.get("top1_rmsd") is None:
        print(f"| `{e['pdb_id']}` | {e['ligand']} | {e['heavy']} | {e['n_poses']} | n/a | n/a | n/a | n/a | n/a | "
              f"no RMSD on any pose |")
        continue
    print(
        f"| `{e['pdb_id']}` | {e['ligand']} | {e['heavy']} | {e['n_poses']} | "
        f"{n(e['top1_rmsd'])} ({n(e['top1_centroid_gap'])}) | "
        f"{n(e['best_rmsd'])} at **{e['best_mode']}** ({n(e['best_centroid_gap'])}) | "
        f"{n(e['oracle_gap'])} | {n(e['top1_rmsd_B'])} | {n(e['best_rmsd_B'])} | "
        f"{e['class']} |"
    )

print()
for k in ("B", "C", "D"):
    g = sc["columns"][k]
    v, o = g["vina_top"], g["oracle"]
    print(f"{k}: top1 {v['passed']}/{v['evaluated']} = {v['success_rate_pct']}% CI {v['ci95_clopper_pearson_pct']} "
          f"median {v['median']} best {v['best']} worst {v['worst']} || "
          f"oracle {o['passed']}/{o['evaluated']} = {o['success_rate_pct']}% CI {o['ci95_clopper_pearson_pct']} "
          f"median {o['median']} best {o['best']} worst {o['worst']} || gap {o['passed']-v['passed']} complexes "
          f"= {g.get('headroom_points')} pts")
