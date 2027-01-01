import json, pathlib, sys, time, urllib.request, urllib.error, uuid
base, label, sid = sys.argv[1:4]
sp = pathlib.Path(__file__).parent
key = next(l.split("=",1)[1].strip() for l in (sp/"secrets"/"ent-override.env").read_text().splitlines() if l.startswith("DOCKING_PRO_API_KEY="))
def req(m, p, body=None, ctype="application/json", timeout=120):
    data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
    r = urllib.request.Request(base+p, data=data, method=m, headers={"X-API-Key": key, "Content-Type": ctype})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as x: return x.status, x.read()
    except urllib.error.HTTPError as e: return e.code, e.read()
b = uuid.uuid4().hex
csvb = (sp/"inputs"/"batch_5.csv").read_bytes()
body = f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="batch_5.csv"\r\nContent-Type: text/csv\r\n\r\n'.encode()+csvb+f"\r\n--{b}--\r\n".encode()
st, raw = req("POST", f"/stations/{sid}/batch/csv/parse", body, f"multipart/form-data; boundary={b}")
d = json.loads(raw); lig = d.get("ligands") or {}
print(f"[{label}] csv/parse HTTP {st}: {len(lig)} ligands, filtered={len(d.get('filtered_ligands') or {})}, keys={list(d)[:8]}")
st, raw = req("POST", f"/stations/{sid}/batch/start", {"receptor_name": "VKORC1_Human", "ligands": lig, "top_n": 0})
print(f"[{label}] batch/start HTTP {st}: {raw[:200].decode()}")
t0 = time.time()
while time.time()-t0 < 900:
    st, raw = req("GET", f"/stations/{sid}/batch/status"); s = json.loads(raw)
    if s.get("done") or (not s.get("running") and s.get("outcome")): break
    time.sleep(5)
print(f"[{label}] batch/status HTTP {st}: running={s.get('running')} done={s.get('done')} outcome={s.get('outcome')} error={s.get('error')} progress={s.get('progress')} after {time.time()-t0:.0f}s")
st, raw = req("GET", f"/stations/{sid}/batch/results"); r = json.loads(raw)
print(f"[{label}] batch/results HTTP {st}: {json.dumps(r)[:300]}")
st, raw = req("GET", f"/stations/{sid}/batch/results/download")
print(f"[{label}] batch/results/download HTTP {st}: {len(raw)} bytes head={raw[:60]!r}")
