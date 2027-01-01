"""fixprobe.py <base> <label> <settings-env-name>: the Enterprise settings rows (4.07 7.01-7.07). No secret value is printed."""
import sys
from common import *
base, label, envname = sys.argv[1:4]
e = envfile(envname)
def row(name, st, body, n=230): print(f"{name:34s} -> {st} | {short(body, n)}")
print(f"== {label} {base}")
st, d = call(base, "GET", "/ui/client-config", key=False); lic = d.get("license") or {}
print(f"tier={d.get('tier')} state={lic.get('state')}")
st, b = call(base, "GET", "/admin/identity/scim"); row("GET /admin/identity/scim", st, b)
tok = e.get("DOCKING_PRO_SCIM_TOKEN", "")
st, b = call(base, "GET", "/scim/v2/Users", headers={"Authorization": f"Bearer {tok}"}, key=False); row("GET /scim/v2/Users (right token)", st, b)
st, b = call(base, "GET", "/scim/v2/Users", headers={"Authorization": "Bearer wrong-token"}, key=False); row("GET /scim/v2/Users (wrong token)", st, b)
st, b = call(base, "GET", "/admin/retention/config"); row("GET /admin/retention/config", st, b)
st, b = call(base, "GET", "/admin/eln/connectors"); row("GET /admin/eln/connectors", st, b, 400)
st, b = call(base, "POST", "/admin/audit/esign", {"run_id": "run_x", "station_id": "nope", "meaning": "reviewed"}); row("POST /admin/audit/esign (no token)", st, b, 260)
