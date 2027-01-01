"""regprobe.py <base> <label> <station> [--smiles NAME=SMILES ...]: compound registry + 'already docked here' as a lab sees it."""
import sys
from common import *
base, label, S = sys.argv[1:4]
print(f"== {label} {base} station={S}")
st, m = call(base, "GET", f"/stations/{S}/config")
lig = {k: (v.get("smiles") if isinstance(v, dict) else v) for k, v in ((m.get("master") or {}).get("ligands") or {}).items()}
print(f"station ligand records: {len(lig)}")
st, L = call(base, "GET", f"/stations/{S}/compounds?limit=200")
if isinstance(L, dict):
    cs = L.get("compounds") or L.get("items") or []
    print(f"GET /compounds -> {st} total={L.get('total')} registry_present={L.get('registry_present')} sample={[ (c.get('compound_name') or c.get('name') or c.get('display_name') or list(c)[:3]) for c in cs[:3]]}")
else:
    print(f"GET /compounds -> {st} {short(L)}")
extra = {}
for a in sys.argv[4:]:
    if "=" in a: k, v = a.split("=", 1); extra[k] = v
tests = dict(extra)
tests.update({f"[station] {k}": v for k, v in list(lig.items())[:6] if v})
tests["[undocked] caffeine"] = "Cn1cnc2c1c(=O)n(C)c(=O)n2C"
tests["[bad] not_smiles"] = "not_smiles"
tests["[bad] empty"] = ""
for name, smi in tests.items():
    st, r = call(base, "POST", f"/stations/{S}/compounds/seen-before", {"smiles": smi})
    if isinstance(r, dict) and r.get("checked"):
        c = r["checked"][0]
        print(f"seen-before {name:34s} -> {st} known={c.get('known')} runs={c.get('run_count', c.get('runs'))} | {short({k: c[k] for k in c if k not in ('smiles',)}, 150)}")
    else:
        print(f"seen-before {name:34s} -> {st} {short(r, 160)}")
st, r = call(base, "POST", f"/stations/{S}/compounds/backfill", {})
print(f"POST /compounds/backfill -> {st} {short(r, 420)}")
st, r = call(base, "GET", f"/stations/{S}/compounds/export/csv", raw=True)
print(f"GET /compounds/export/csv -> {st} first lines: {r.decode('utf-8','replace').splitlines()[:3] if st == 200 else short(r.decode('utf-8','replace'))}")
