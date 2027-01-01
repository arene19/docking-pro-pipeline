"""state_probe.py <base> <label> : tier as reported + gate summary + persistence of old data. No key values printed."""
import json, pathlib, subprocess, sys, urllib.request, urllib.error
base, label = sys.argv[1:3]
sp = pathlib.Path(__file__).parent
key = next(l.split("=",1)[1].strip() for l in (sp/"secrets"/"ent-override.env").read_text().splitlines() if l.startswith("DOCKING_PRO_API_KEY="))
def get(p, body=None, m="GET"):
    r = urllib.request.Request(base+p, method=m, headers={"X-API-Key": key}, data=body)
    try:
        with urllib.request.urlopen(r, timeout=60) as x: return x.status, x.read()
    except urllib.error.HTTPError as e: return e.code, e.read()
    except Exception as e: return -1, str(e).encode()
st, b = get("/ui/client-config"); d = json.loads(b); lic = d.get("license") or {}
print(f"[{label}] client-config: tier={d.get('tier')} license.state={lic.get('state')} effective_tier={lic.get('effective_tier')} licensed_tier={lic.get('licensed_tier')} expiry={lic.get('expiry')} provenance={lic.get('provenance')} reason={lic.get('reason')} maint_expired={lic.get('maintenance_expired')} sso_enabled={d.get('sso_enabled')} rbac_active={d.get('rbac_active')}")
extra = {k: lic[k] for k in lic if k not in ("state","effective_tier","licensed_tier","expiry","provenance","reason","maintenance_expired") and not isinstance(lic[k], (dict, list)) and "key" not in k.lower()}
print(f"[{label}] other licence fields: {json.dumps(extra)[:400]}")
