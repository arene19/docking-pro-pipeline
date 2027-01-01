"""oaprobe.py <base> <label>: /openapi.json, /docs, /redoc, and the SPA shell the fix touched."""
import json, sys
from common import *
base, label = sys.argv[1:3]
print(f"== {label} {base}")
for key in (True, False):
    st, b = call(base, "GET", "/openapi.json", raw=True, key=key)
    print(f"GET /openapi.json (X-API-Key {'sent' if key else 'not sent'}) -> {st} {len(b)} bytes")
    if st == 200 and key:
        doc = json.loads(b)
        paths = doc.get("paths", {})
        print(f"  openapi={doc.get('openapi')} title={doc.get('info', {}).get('title')!r} version={doc.get('info', {}).get('version')} paths={len(paths)} operations={sum(len(v) for v in paths.values())}")
        # every $ref must resolve
        refs = set(); stack = [doc]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                for k, v in x.items():
                    if k == "$ref" and isinstance(v, str): refs.add(v)
                    else: stack.append(v)
            elif isinstance(x, list): stack.extend(x)
        def resolve(r):
            cur = doc
            for part in r.lstrip("#/").split("/"):
                if not isinstance(cur, dict) or part not in cur: return False
                cur = cur[part]
            return True
        unresolved = sorted(r for r in refs if not resolve(r))
        print(f"  $ref count={len(refs)} unresolved={unresolved[:5] or 'none'}")
        have = lambda p: p in paths
        for p in ("/stations", "/jobs", "/stations/{station_id}/compounds", "/stations/{station_id}/compounds/seen-before", "/admin/audit/esign", "/admin/identity/scim", "/app", "/app/{full_path}"):
            print(f"  path {p:55s} {'in schema' if have(p) else 'absent'}")
        spa = [p for p in paths if p.startswith("/app")]
        print(f"  /app* paths in schema: {spa or 'none'}")
for p in ("/docs", "/redoc"):
    st, b = call(base, "GET", p, raw=True, key=False)
    print(f"GET {p} -> {st} {len(b)} bytes")
for p in ("/app", "/app/", "/app/results", "/app/compounds", "/app/no-such-page"):
    st, b = call(base, "GET", p, raw=True, key=False)
    print(f"GET {p} -> {st} {len(b)} bytes {b[:15]!r}")
