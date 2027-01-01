import json, pathlib, urllib.request, urllib.error
SP = pathlib.Path(__file__).parent
def envfile(name):
    d = {}
    for l in (SP / "secrets" / f"{name}.env").read_text().splitlines():
        if "=" in l:
            k, v = l.split("=", 1); d[k] = v
    return d
API = envfile("common")["DOCKING_PRO_API_KEY"]
def call(base, method, path, body=None, headers=None, timeout=120, raw=False, key=True):
    h = {"Content-Type": "application/json"}
    if key: h["X-API-Key"] = API
    h.update(headers or {})
    data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
    req = urllib.request.Request(base.rstrip("/") + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            b = r.read(); st = r.status
    except urllib.error.HTTPError as e:
        b = e.read(); st = e.code
    except Exception as e:  # noqa: BLE001
        return -1, f"{type(e).__name__}: {e}" if not raw else str(e).encode()
    if raw: return st, b
    try: return st, json.loads(b)
    except Exception: return st, b.decode("utf-8", "replace")
def short(x, n=160):
    s = x if isinstance(x, str) else json.dumps(x)
    return s.replace("\n", " ")[:n]
