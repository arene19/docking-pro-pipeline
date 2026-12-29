"""F10 reproduction: the guided wizard cannot pass step 2 on the shipped demo.

See this directory's README.md for the command. Run it against `origin/main`
and against the fix: the difference is section 5's `has_binding_site`.
Everything printed here is measured in the run, not read off the source.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

PDB = os.environ.get("F10_PDB", "/pdb/6WV3.pdb")
SEP = "=" * 78


def head(title: str) -> None:
    print(f"\n{SEP}\n{title}\n{SEP}")


def edges(size) -> str:
    return " x ".join(f"{float(v):.1f}" for v in size) + f"   (max {max(float(v) for v in size):.1f})"


# --------------------------------------------------------------------------
head("0. Environment")
import docking_pro  # noqa: E402

print("docking_pro from:", docking_pro.__file__)
print("fpocket:", shutil.which("fpocket"))
print("tier env:", os.environ.get("DOCKING_PRO_TIER"), "root:", os.environ.get("DOCKING_PRO_ROOT"))

from docking_pro.pipeline.grid_box import (  # noqa: E402
    MAX_SAFE_BOX_EDGE_A,
    auto_box_from_native_ligand,
    oversized_grid_error,
    resolve_docking_box,
)

print("MAX_SAFE_BOX_EDGE_A =", MAX_SAFE_BOX_EDGE_A)

DEMO_ENTRY = {
    "active": True,
    "pdb_id": "6WV3",
    "chain": "A",
    "native_ligand_resname": "SWF",
    "padding": 6.0,
}

# --------------------------------------------------------------------------
head("1. What the pipeline itself resolves for the demo receptor (no pocket at all)")
record: dict = {}
box = resolve_docking_box(PDB, dict(DEMO_ENTRY), record=record, target_name="VKORC1_Human")
print("source   :", record.get("source"), " guessed:", record.get("guessed"))
print("detail   :", record.get("detail"))
print("center   :", [round(v, 2) for v in box["center"]])
print("size     :", edges(box["size"]))
print("oversized_grid_error ->", oversized_grid_error("VKORC1_Human", box["size"], DEMO_ENTRY))

# --------------------------------------------------------------------------
head("2. How big the protein actually is (what 'protein-sized' means here)")
from Bio.PDB import PDBParser  # noqa: E402

structure = PDBParser(QUIET=True).get_structure("p", PDB)
all_atoms = np.array([a.get_coord() for a in structure.get_atoms()])
model0 = next(iter(structure))
chain_a = np.array(
    [a.get_coord() for r in model0["A"] for a in r if r.id[0] == " "]
) if "A" in model0 else np.empty((0, 3))
for label, arr in (("whole file", all_atoms), ("chain A protein", chain_a)):
    if arr.size:
        ext = arr.max(axis=0) - arr.min(axis=0)
        print(f"{label:16s} extent {edges(ext)}   n_atoms={len(arr)}")
swf = np.array(
    [a.get_coord() for r in model0["A"] for a in r if r.get_resname() == "SWF"]
)
print(f"{'SWF ligand':16s} extent {edges(swf.max(axis=0) - swf.min(axis=0))}   n_atoms={len(swf)}")

# --------------------------------------------------------------------------
head("3. fpocket, run exactly as the API runs it (padding 6.0, top_n 3)")
from docking_pro.pipeline.pocket_detection import (  # noqa: E402
    _box_from_coords,
    _coords_from_pdb,
    detect_pockets_fpocket,
    parse_fpocket_output,
    rank_pockets_for_config,
)

pockets = detect_pockets_fpocket(PDB, padding=6.0, top_n=3)
ranked, selection_required = rank_pockets_for_config(pockets, DEMO_ENTRY, pdb_path=PDB)
print("selection_required:", selection_required)
for p in ranked:
    err = oversized_grid_error("VKORC1_Human", p["size"], DEMO_ENTRY)
    print(
        f"\npocket #{p['pocket_id']}  score {float(p['score']):.2f}  "
        f"recommended={p['recommended']}  contains_native={p['contains_native_ligand']}"
    )
    print("   center :", [round(v, 2) for v in p["center"]])
    print("   size   :", edges(p["size"]))
    print("   refused:", "YES" if err else "no")
    if err:
        print("   detail :", err)

# --------------------------------------------------------------------------
head("4. Where the pocket box size comes from: lining atoms + 2*padding")
# Re-run fpocket keeping its output so the raw inputs can be measured.
with tempfile.TemporaryDirectory(prefix="fp_") as tmp:
    work = Path(tmp)
    work_pdb = work / "6WV3.pdb"
    shutil.copy2(PDB, work_pdb)
    subprocess.run(["fpocket", "-f", str(work_pdb)], cwd=str(work), capture_output=True, check=True)
    pocket_dir = work / "6WV3_out" / "pockets"
    print("fpocket output files (first 8):", sorted(p.name for p in pocket_dir.iterdir())[:8])
    keep = {int(p["pocket_id"]) for p in ranked}
    for pid in sorted(keep):
        atm = pocket_dir / f"pocket{pid}_atm.pdb"
        vert = pocket_dir / f"pocket{pid}_vert.pqr"
        lining = _coords_from_pdb(atm)
        lin_ext = lining.max(axis=0) - lining.min(axis=0)
        print(f"\npocket #{pid}")
        print(f"   lining atoms          n={len(lining):4d}  extent      {edges(lin_ext)}")
        print(f"   shipped box (pad 6.0)                     {edges(_box_from_coords(lining, 6.0)[1])}")
        if vert.is_file():
            rows = [
                ln for ln in vert.read_text().splitlines() if ln.startswith(("ATOM", "HETATM"))
            ]
            centres = np.array(
                [[float(ln[30:38]), float(ln[38:46]), float(ln[46:54])] for ln in rows]
            )
            if centres.size:
                a_ext = centres.max(axis=0) - centres.min(axis=0)
                print(f"   alpha-sphere centres  n={len(centres):4d}  extent      {edges(a_ext)}")
                print(f"   alpha box (pad 6.0)                       {edges(a_ext + 12.0)}")
        else:
            print("   (no _vert.pqr written by this fpocket build)")

# --------------------------------------------------------------------------
head("5. The guided wizard, driven through the real API")
os.environ["DOCKING_PRO_API_REQUIRE_KEY"] = "0"
os.environ["DOCKING_PRO_API_KEY"] = "repro-key"
root = Path(tempfile.mkdtemp(prefix="station_root_"))
(root / "config").mkdir(parents=True, exist_ok=True)
shutil.copy2("/app/config/default.yaml", root / "config" / "default.yaml")
os.environ["DOCKING_PRO_ROOT"] = str(root)

from docking_pro.paths import clear_paths_cache, get_project_root  # noqa: E402

get_project_root.cache_clear()
clear_paths_cache()
print("project root now:", get_project_root())

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from docking_pro.api.setup_ligands_routes import register_setup_ligands_routes  # noqa: E402
from docking_pro.api.workspace_routes import create_workspace_router  # noqa: E402

from fastapi import APIRouter  # noqa: E402

app = FastAPI()
app.include_router(create_workspace_router())
setup_router = APIRouter()
register_setup_ligands_routes(setup_router, auth_fn=lambda _key: "repro")
app.include_router(setup_router)
client = TestClient(app, headers={"X-API-Key": "repro-key"})

from docking_pro.workspace.demo_loader import create_demo_station  # noqa: E402

station_id = create_demo_station(include_sample_results=False)
clear_paths_cache()
print("demo station:", station_id)

# Stage the structure where the station expects it, offline.
from docking_pro.paths import station_root  # noqa: E402

raw_dir = station_root(station_id) / "proteins" / "raw"
raw_dir.mkdir(parents=True, exist_ok=True)
shutil.copy2(PDB, raw_dir / "6WV3.pdb")
print("staged:", raw_dir / "6WV3.pdb")

st = client.get(f"/stations/{station_id}/first-run/status").json()
print("\nfirst-run status on a fresh demo station:")
for key in (
    "suggested_step",
    "has_targets",
    "has_binding_site",
    "has_ligands",
    "can_redock",
    "primary_target",
):
    print(f"   {key:18s} {st.get(key)}")
print("   binding_site_targets", st.get("binding_site_targets", "<absent>"))

cfg = client.get(f"/stations/{station_id}/config").json()
master_cfg = cfg.get("master") or cfg.get("config") or cfg
entry = (master_cfg.get("receptors") or {}).get("VKORC1_Human", {})
print("\nreceptor entry keys:", sorted(entry))

det = client.post(
    f"/stations/{station_id}/receptors/VKORC1_Human/pockets/detect",
    json={"method": "fpocket", "top_n": 3, "download_if_missing": False},
)
print("\nPOST pockets/detect ->", det.status_code)
if det.status_code == 200:
    body = det.json()
    print("   recommended_pocket_id:", body.get("recommended_pocket_id"))
    for p in body["pockets"]:
        print(f"   #{p['pocket_id']}  size {edges(p['size'])}")
    for p in body["pockets"]:
        r = client.patch(
            f"/stations/{station_id}/receptors/VKORC1_Human/grid",
            json={
                "selected_pocket": p["pocket_id"],
                "pocket_method": p.get("method") or "fpocket",
                "detected_pockets": body["pockets"],
            },
        )
        detail = r.json().get("detail") if r.status_code != 200 else "applied"
        print(f"\n   PATCH grid selected_pocket={p['pocket_id']} -> {r.status_code}")
        print(f"      {detail}")
else:
    print("   detail:", det.text[:400])

st2 = client.get(f"/stations/{station_id}/first-run/status").json()
print("\nfirst-run status after trying every pocket:")
print("   has_binding_site:", st2.get("has_binding_site"), " suggested_step:", st2.get("suggested_step"))
print("   binding_site_targets", st2.get("binding_site_targets", "<absent>"))

# ---
head("6. What the run path says about the same station")
from docking_pro.pipeline.dry_run import validate_pipeline_config  # noqa: E402

with __import__("docking_pro.api.workspace_routes", fromlist=["x"]).active_station_context(station_id):
    clear_paths_cache()
    fresh = client.get(f"/stations/{station_id}/config").json()
    fresh_master = fresh.get("master") or fresh.get("config") or fresh
    res = validate_pipeline_config(fresh_master, download_missing_pdb=False)
    print("dry run ok:", res.ok, " errors:", len(res.errors))
    for e in res.errors[:8]:
        print("   ERROR", e)
    for m in res.messages:
        if "grid" in m.lower():
            print("   msg:", m)

print("\nDONE")
