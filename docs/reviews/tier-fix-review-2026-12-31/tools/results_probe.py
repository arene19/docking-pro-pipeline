"""Result-side feature probe on a station that has two completed runs.
usage: python results_probe.py <base> <label> <station> <runA> <runB>
Prints FEATURE | request -> status | size/first bytes. No key values."""
import json, pathlib, sys, urllib.request, urllib.error, uuid

base, label, sid, run_a, run_b = sys.argv[1:6]
sp = pathlib.Path(__file__).parent
key = next(l.split("=", 1)[1].strip() for l in (sp / "secrets" / "ent-override.env").read_text().splitlines() if l.startswith("DOCKING_PRO_API_KEY="))


def req(method, path, body=None, raw=False, timeout=240, ctype="application/json"):
    data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
    r = urllib.request.Request(base + path, data=data, method=method, headers={"X-API-Key": key, "Content-Type": ctype})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as x:
            return x.status, x.read(), x.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers.get("Content-Type", "")
    except Exception as e:  # noqa: BLE001
        return -1, str(e).encode(), ""


def show(feat, method, path, res, note=""):
    st, b, ct = res
    if "json" in ct or b[:1] in (b"{", b"["):
        try:
            d = json.loads(b); txt = json.dumps(d)[:170]
        except Exception:  # noqa: BLE001
            txt = b[:120].decode("utf-8", "replace")
    else:
        txt = f"{len(b)} bytes {ct.split(';')[0]} head={b[:8]!r}"
    print(f"{feat:22s} | {method:5s} {path[:78]:78s} -> {st} | {note}{txt}")


def mp(fields, fname=None, fbytes=None):
    b = uuid.uuid4().hex; parts = []
    for k, v in fields.items():
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    if fname:
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{fname}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + fbytes + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={b}"


S = f"/stations/{sid}"
print(f"== {label}  base={base}  station={sid}  runs={run_a},{run_b}")
show("RUN_HISTORY", "GET", f"{S}/runs", req("GET", f"{S}/runs"))
show("RUN_COMPARISON", "GET", f"{S}/runs/compare?run_a=..&run_b=..", req("GET", f"{S}/runs/compare?run_a={run_a}&run_b={run_b}"))
show("RESULTS_OVERVIEW", "GET", f"{S}/results/overview", req("GET", f"{S}/results/overview"))
show("ADMET_DASHBOARD", "GET", f"{S}/results/admet", req("GET", f"{S}/results/admet"))
show("PLIP", "GET", f"{S}/results/plip", req("GET", f"{S}/results/plip"))
show("PUB_FIGURES(plan)", "GET", f"{S}/results/publication-figures/plan", req("GET", f"{S}/results/publication-figures/plan"))
show("PUB_FIGURES(make)", "POST", f"{S}/results/publication-figures", req("POST", f"{S}/results/publication-figures", {}))
show("CHIMERAX_EXPORT", "POST", f"{S}/results/chimerax-export", req("POST", f"{S}/results/chimerax-export", {}))
show("MEDCHEM_PACK(pdf)", "GET", f"{S}/exports/medchem-pack.pdf", req("GET", f"{S}/exports/medchem-pack.pdf"))
show("MEDCHEM_PACK(zip)", "GET", f"{S}/exports/medchem-pack.zip", req("GET", f"{S}/exports/medchem-pack.zip"))
show("DIVERSE_EXPORT", "GET", f"{S}/exports/report.csv?diversity_mode=per_scaffold", req("GET", f"{S}/exports/report.csv?diversity_mode=per_scaffold"))
show("MERGED_CSV", "GET", f"{S}/exports/report.csv", req("GET", f"{S}/exports/report.csv"))
show("REPORT_XLSX", "GET", f"{S}/exports/report.xlsx", req("GET", f"{S}/exports/report.xlsx"))
show("REPORT_PDF(embedded figs)", "GET", f"{S}/exports/report.pdf", req("GET", f"{S}/exports/report.pdf"))
show("POSES_SDF", "GET", f"{S}/exports/poses.sdf", req("GET", f"{S}/exports/poses.sdf"))
show("PYMOL_SESSION", "GET", f"{S}/exports/pymol.pml", req("GET", f"{S}/exports/pymol.pml"))
show("METHODS_TEXT", "GET", f"{S}/exports/methods.txt", req("GET", f"{S}/exports/methods.txt"))
show("STATION_BACKUP_ZIP", "GET", f"{S}/export.zip", req("GET", f"{S}/export.zip"))
body, ct = mp({"mode": "demo"})
show("BENCHMARK_PACK", "POST", f"{S}/results/benchmark mode=demo", req("POST", f"{S}/results/benchmark", body, ctype=ct))
show("LIBRARY_PRESETS(list)", "GET", f"{S}/library-presets", req("GET", f"{S}/library-presets"))
st, b, _ = req("GET", f"{S}/library-presets")
try:
    presets = json.loads(b).get("presets") or []
    pid = presets[0].get("id") if presets else None
except Exception:  # noqa: BLE001
    pid = None
if pid:
    show("LIBRARY_PRESETS(apply)", "POST", f"{S}/library-presets/{pid}/apply", req("POST", f"{S}/library-presets/{pid}/apply", {}), note=f"preset={pid} ")
show("COMPOUNDS(list)", "GET", f"{S}/compounds", req("GET", f"{S}/compounds"))
show("COMPOUNDS(backfill)", "POST", f"{S}/compounds/backfill", req("POST", f"{S}/compounds/backfill", {}))
show("COMPOUNDS(seen-before)", "POST", f"{S}/compounds/seen-before", req("POST", f"{S}/compounds/seen-before", {"smiles": ["CC(=O)Oc1ccccc1C(=O)O"]}))
show("COMPOUNDS(export csv)", "GET", f"{S}/compounds/export/csv", req("GET", f"{S}/compounds/export/csv"))
show("BATCH(caps)", "GET", f"{S}/batch/capabilities", req("GET", f"{S}/batch/capabilities"))
