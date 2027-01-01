import json, sys, threading, time
from common import *
B, S = sys.argv[1], sys.argv[2]
st, m = call(B, "GET", f"/stations/{S}/config"); master = m.get("master") or {}
ligs = {k: (v.get("smiles") if isinstance(v, dict) else v) for k, v in (master.get("ligands") or {}).items()}
target = "VKORC1_Human"; rec = {**(master["receptors"][target]), "active": True}
chosen = dict(list(ligs.items())[:3])
docking = {**(master.get("docking_params") or {}), "exhaustiveness": 4, "num_modes": 5, "num_conformers": 5, "dock_timeout_s": 600, "scoring_engine": "vina"}
payload = {"station_id": S, "ligands": chosen, "receptor_name": target, "receptor_info": rec, "receptors": {target: rec}, "docking_params": docking,
           "workflow": {**(master.get("workflow") or {}), "run_enable_flexible": True, "run_enable_plip": False, "tautomer_enum": False}, "project_name": "stale probe",
           "enable_plip": False, "enable_flexible": True, "force_reprotonation": False, "report_current_only": True}
st, job = call(B, "POST", "/jobs", {**payload, "run_validation": True}); jid = job.get("job_id"); print("job", st, jid)
t0 = time.time(); done = None; first_true = None; log = []
while time.time() - t0 < 600:
    _, js = call(B, "GET", f"/jobs/{jid}")
    s = str(js.get("status") or "").lower()
    if s in ("completed", "failed", "error") and done is None: done = time.time()
    _, r = call(B, "POST", f"/stations/{S}/compounds/seen-before", {"smiles": ligs["ibuprofen"]})
    k = r["checked"][0]["known"]
    log.append((round(time.time() - t0, 1), s, k))
    if done and k and first_true is None: first_true = time.time()
    if first_true: break
    time.sleep(1)
print("completed at +%.1fs; first known:true at +%.1fs (staleness after completion: %.1fs)" % (done - t0, first_true - t0, first_true - done))
print("last 8 samples (t, status, known):", log[-8:])
