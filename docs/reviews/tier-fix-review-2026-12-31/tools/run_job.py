"""Drive one docking job through the same API calls the guided wizard makes (see
scripts/first_hour_check.py on origin/main). Tier-test variant: options choose the feature under test.

usage: python run_job.py <base> <station-name> <label> [--engine vina|vinardo] [--consensus] [--plip]
                         [--pocket fpocket|p2rank] [--tautomer] [--max-ligands N] [--timeout S]
Prints one RESULT line: label | status | seconds | n rows | first row summary | error text.
"""
import argparse, json, pathlib, sys, time, urllib.request, urllib.error

ap = argparse.ArgumentParser()
ap.add_argument("base"); ap.add_argument("station"); ap.add_argument("label")
ap.add_argument("--engine", default="vina"); ap.add_argument("--consensus", action="store_true")
ap.add_argument("--plip", action="store_true"); ap.add_argument("--pocket", default="fpocket")
ap.add_argument("--tautomer", action="store_true"); ap.add_argument("--max-ligands", type=int, default=2)
ap.add_argument("--timeout", type=int, default=900)
ap.add_argument("--reuse-station", action="store_true"); ap.add_argument("--ensemble-zip"); ap.add_argument("--covalent", action="store_true")
a = ap.parse_args()
sp = pathlib.Path(__file__).parent
key = next(l.split("=", 1)[1].strip() for l in (sp / "secrets" / "ent-override.env").read_text().splitlines() if l.startswith("DOCKING_PRO_API_KEY="))
base = a.base.rstrip("/")


def call(method, path, body=None, timeout=300):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"X-API-Key": key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:  # noqa: BLE001
            return e.code, {"_raw": raw[:400]}


t0 = time.time()
if a.reuse_station:
    sid = a.station
    master = call("GET", f"/stations/{sid}/config")[1].get("master") or {}
else:
    st, station = call("POST", "/stations", {"name": a.station, "description": f"tier test {a.label}"})
    sid = str(station.get("id") or a.station)
    if st not in (200, 201):  # already exists -> reuse
        sid = a.station
    st, resolved = call("POST", f"/stations/{sid}/onboarding/resolve", {"mode": "demo"}, timeout=300)
    if st != 200:
        print(f"RESULT {a.label} | FAILED onboarding {st} {json.dumps(resolved)[:200]}"); sys.exit(1)
    sid = str(resolved.get("station_id") or sid)
    master = resolved.get("master") or call("GET", f"/stations/{sid}/config")[1].get("master") or {}
receptors = {k: v for k, v in (master.get("receptors") or {}).items() if v.get("active", True)}
target = "VKORC1_Human" if "VKORC1_Human" in receptors else sorted(receptors)[0]
st, pk = call("POST", f"/stations/{sid}/receptors/{target}/pockets/detect",
              {"method": a.pocket, "download_if_missing": True, "top_n": 5}, timeout=900)
print(f"[{a.label}] station {sid} target {target}; pocket detect ({a.pocket}) -> HTTP {st}; "
      f"{len((pk or {}).get('pockets') or [])} pocket(s); {json.dumps(pk)[:160] if st != 200 else ''}")
import uuid
def upload(path, fields, fname, content):
    b = uuid.uuid4().hex; parts = []
    for k, v in fields.items(): parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{fname}"\r\nContent-Type: application/zip\r\n\r\n'.encode() + content + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    req = urllib.request.Request(base + path, data=b"".join(parts), method="POST", headers={"X-API-Key": key, "Content-Type": f"multipart/form-data; boundary={b}"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r: return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e: return e.code, {"_raw": e.read().decode("utf-8", "replace")[:300]}
if a.ensemble_zip:
    z = pathlib.Path(a.ensemble_zip)
    st, up = upload(f"/stations/{sid}/receptors/{target}/upload", {"kind": "ensemble"}, z.name, z.read_bytes())
    print(f"[{a.label}] ensemble upload HTTP {st}: members={ (up.get('receptor') or {}).get('ensemble_members') or up.get('ensemble_members') or json.dumps(up)[:200]}")
    members = (up.get("receptor") or {}).get("ensemble_members") or up.get("ensemble_members") or []
    st, pg = call("PATCH", f"/stations/{sid}/receptors/{target}/grid", {"ensemble_enabled": True, "ensemble_members": members})
    print(f"[{a.label}] ensemble enable PATCH HTTP {st} {json.dumps(pg)[:160] if st != 200 else ''}")
if a.covalent:
    st, pg = call("PATCH", f"/stations/{sid}/receptors/{target}/grid", {"covalent_residue": "A:277"})
    print(f"[{a.label}] covalent residue PATCH HTTP {st} {json.dumps(pg)[:200] if st != 200 else ''}")
    lig = {n: ({**(v if isinstance(v, dict) else {"smiles": v}), "active": False}) for n, v in (master.get("ligands") or {}).items()}
    lig["acrylamide_probe"] = {"smiles": "C=CC(=O)Nc1ccccc1", "active": True, "warhead": "acrylamide"}
    st, pc = call("PUT", f"/stations/{sid}/config", {"ligands": lig})
    print(f"[{a.label}] ligand/warhead PUT config HTTP {st} {json.dumps(pc)[:200] if st != 200 else ''}")
if a.ensemble_zip or a.covalent:
    master = call("GET", f"/stations/{sid}/config")[1].get("master") or master
    receptors = {k: v for k, v in (master.get("receptors") or {}).items() if v.get("active", True)}
chosen = {}
for name, info in (master.get("ligands") or {}).items():
    if len(chosen) >= a.max_ligands: break
    smiles = info.strip() if isinstance(info, str) else (str(info.get("smiles") or "").strip() if isinstance(info, dict) and info.get("active") is not False else "")
    if smiles: chosen[name] = smiles
receptor_info = {**receptors[target], "active": True}
docking = {**(master.get("docking_params") or {}), "exhaustiveness": 4, "num_modes": 5, "num_conformers": 5,
           "dock_timeout_s": 600, "scoring_engine": a.engine}
if a.covalent: docking["docking_mode"] = "covalent"
if a.consensus: docking["consensus_scoring"] = True
workflow = {**(master.get("workflow") or {}), "run_enable_flexible": True, "run_enable_plip": a.plip, "tautomer_enum": a.tautomer}
payload = {"station_id": sid, "ligands": chosen, "receptor_name": target, "receptor_info": receptor_info,
           "receptors": {target: receptor_info}, "docking_params": docking, "workflow": workflow,
           "project_name": f"tier test {a.label}", "enable_plip": a.plip, "enable_flexible": True,
           "force_reprotonation": False, "report_current_only": True}
st, dry = call("POST", "/jobs/dry-run", payload, timeout=300)
print(f"[{a.label}] dry-run HTTP {st}: ok={dry.get('ok', dry.get('dry_run_passed'))} {json.dumps(dry.get('errors') or dry.get('detail') or '')[:300]}")
if st != 200 or not dry.get("ok", dry.get("dry_run_passed")):
    print(f"RESULT {a.label} | DRY-RUN-REFUSED | {time.time()-t0:.0f}s | - | - | {json.dumps(dry)[:300]}"); sys.exit(0)
st, job = call("POST", "/jobs", {**payload, "run_validation": True})
jid = str(job.get("job_id") or "")
if not jid:
    print(f"RESULT {a.label} | JOB-NOT-STARTED | HTTP {st} | {json.dumps(job)[:300]}"); sys.exit(0)
deadline = time.time() + a.timeout; state = {}
while time.time() < deadline:
    _, state = call("GET", f"/jobs/{jid}")
    s = str(state.get("status") or "").lower()
    if s in ("completed", "succeeded", "finished", "failed", "error", "cancelled", "canceled"): break
    time.sleep(5)
s = str(state.get("status") or "")
rows = call("GET", f"/stations/{sid}/results/screening?limit=50")[1].get("rows") or []
first = {k: rows[0].get(k) for k in list(rows[0])[:0]} if rows else {}
summ = "; ".join(f"{r.get('ligand_name')}={r.get('best_affinity', r.get('Best_Affinity', r.get('score', '?')))}" for r in rows[:3])
print(f"RESULT {a.label} | station={sid} job={jid} | {s} | {time.time()-t0:.0f}s | rows={len(rows)} | {summ} | err={json.dumps(state.get('error') or state.get('message') or '')[:200]}")
