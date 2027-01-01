"""keyprobe.py <base> <label> <station>: the key-refusal check. Calls the 27 gated routes (gate.py), the 38 Enterprise calls (ent_probe.py),
extra paid routes, SCIM and SSO routes; prints every route that answered 200 and is NOT in the Academic baseline's 200 list."""
import subprocess, sys, re, pathlib
from common import *
base, label, station = sys.argv[1], sys.argv[2], (sys.argv[3] if len(sys.argv) > 3 else "")
here = pathlib.Path(__file__).parent
# routes (feature names in gate.py's output) that answer 200 on a genuine Academic install (from evidence/gate-academic.txt)
ACADEMIC_200 = {"REST_API", "GNINA(caps)", "P2RANK(caps)", "COVALENT(warheads)", "PLIP", "LOCAL_BATCH(caps)", "LIBRARY_PRESETS", "COMPOUND_REGISTRY", "ADMIN(caps)"}
args = [sys.executable, "-X", "utf8", str(here / "gate.py"), base, label] + ([station] if station else [])
out = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=600).stdout
m = re.search(r"station=(\S+)", out)
station = station or (m.group(1) if m else "")
(here.parent / "out" / f"gate-{label}.txt").write_text(out)
bad = []
for line in out.splitlines():
    m = re.match(r"(\S+)\s+\|\s+(\w+)\s+(\S+).*?->\s+(-?\d+)\s+\|", line)
    if not m: continue
    feat, st = m.group(1), int(m.group(4))
    if st == 200 and feat not in ACADEMIC_200: bad.append(f"{feat} {m.group(2)} {m.group(3)} -> 200")
print(f"[{label}] gate.py: {len([l for l in out.splitlines() if '->' in l])} routes; 200 on a route Academic refuses: {bad or 'none'}")
S = f"/stations/{station}"
extra = [("GET", f"{S}/compounds", None), ("POST", f"{S}/compounds/backfill", {}), ("GET", f"{S}/compounds/export/csv", None),
         ("GET", "/admin/users", None), ("GET", "/admin/audit/events/export?start=2026-12-01&end=2027-01-02&fmt=jsonl", None),
         ("POST", "/admin/audit/esign", {"run_id": "r", "station_id": station, "meaning": "reviewed"}),
         ("GET", "/admin/retention/config", None), ("GET", "/admin/eln/connectors", None), ("GET", "/admin/compliance/legal-holds", None),
         ("GET", "/admin/identity/metering", None), ("GET", "/admin/usage/dashboard", None), ("GET", f"{S}/cloud/jobs", None)]
xb = []
for m, p, b in extra:
    st, r = call(base, m, p, b)
    print(f"  {m:5s} {p[:78]:78s} -> {st} | {short(r, 90)}")
    if st == 200: xb.append(f"{m} {p}")
print(f"[{label}] extra paid routes answering 200: {xb or 'none'}")
for name, hdr in (("SCIM v2 Users (a bearer token)", {"Authorization": "Bearer x"}),):
    st, r = call(base, "GET", "/scim/v2/Users", headers=hdr, key=False); print(f"  GET /scim/v2/Users -> {st} | {short(r, 90)}")
for p in ("/auth/sso/login", "/auth/sso/providers", "/auth/login"):
    st, r = call(base, "GET", p, key=False); print(f"  GET {p} -> {st} | {short(r, 90)}")
st, d = call(base, "GET", "/ui/client-config", key=False); lic = d.get("license") or {}
print(f"[{label}] app says: tier={d.get('tier')} state={lic.get('state')} severity={lic.get('severity')} effective={lic.get('effective_tier')}")
