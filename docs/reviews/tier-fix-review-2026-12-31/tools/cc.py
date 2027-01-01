"""cc.py <base> : what the app says about its tier and licence (full message, no key values)."""
import sys
from common import *
base = sys.argv[1]
st, d = call(base, "GET", "/ui/client-config", key=False)
if st != 200:
    print(f"client-config HTTP {st}: {short(d)}"); sys.exit()
lic = d.get("license") or {}
print(f"HTTP {st} tier={d.get('tier')} state={lic.get('state')} severity={lic.get('severity')} effective_tier={lic.get('effective_tier')} licensed_tier={lic.get('licensed_tier')} production={lic.get('production')} provenance={lic.get('provenance')}")
print("message:", lic.get("message"))
st, h = call(base, "GET", "/health", key=False); print("health:", st, short(h, 200))
