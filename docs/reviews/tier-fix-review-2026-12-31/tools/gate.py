"""Gate matrix probe: one representative call per tier-gated feature, against one running stack.

usage: python gate.py <base-url> <label> [station-id]
Reads the test API key from scratchpad/secrets/ent-override.env (my own generated test value,
never printed). Prints: FEATURE | METHOD PATH -> HTTP status | first words of the answer.
Exit code 0 always; the reader decides what the tier should have allowed.
"""
import json, os, sys, urllib.request, urllib.error, uuid, pathlib

base, label = sys.argv[1].rstrip("/"), sys.argv[2]
sp = pathlib.Path(__file__).parent
key = ""
for line in (sp / "secrets" / "ent-override.env").read_text().splitlines():
    if line.startswith("DOCKING_PRO_API_KEY="):
        key = line.split("=", 1)[1].strip()


def call(method, path, body=None, form=None, files=None, timeout=60):
    url = base + path
    headers = {"X-API-Key": key}
    data = None
    if files is not None or form is not None:
        boundary = uuid.uuid4().hex
        parts = []
        for k, v in (form or {}).items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
        for k, (fn, content, ctype) in (files or {}).items():
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\nContent-Type: {ctype}\r\n\r\n'.encode()
                + content + b"\r\n"
            )
        parts.append(f"--{boundary}--\r\n".encode())
        data = b"".join(parts)
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, raw.decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return -1, f"{type(e).__name__}: {e}"


def show(feature, method, path, status, text):
    try:
        j = json.loads(text)
        detail = j.get("detail", j.get("message", j)) if isinstance(j, dict) else j
        text = json.dumps(detail)[:110]
    except Exception:  # noqa: BLE001
        text = text.replace("\n", " ")[:110]
    print(f"{feature:22s} | {method:6s} {path[:70]:70s} -> {status} | {text}")


station = sys.argv[3] if len(sys.argv) > 3 else None
if not station:
    s, t = call("POST", "/stations", {"name": f"gate-{label}", "description": "tier gate probe"})
    if s not in (200, 201):
        s2, t2 = call("GET", "/stations")
        print("create station ->", s, t[:120])
        try:
            lst = json.loads(t2)
            station = (lst.get("stations") or lst)[0]["station_id"]
        except Exception:  # noqa: BLE001
            sys.exit(1)
    else:
        j = json.loads(t)
        station = j.get("station_id") or j.get("id") or j.get("name")
print(f"== {label}  base={base}  station={station}")
S = f"/stations/{station}"

probes = [
    # --- Pro features
    ("REST_API", "GET", "/stations", None),
    ("GNINA(caps)", "GET", f"{S}/results/capabilities", None),
    ("P2RANK(caps)", "GET", f"{S}/setup/capabilities", None),
    ("P2RANK", "POST", f"{S}/receptors/NOPE/pockets/detect", {"method": "p2rank", "top_n": 3, "download_if_missing": False}),
    ("COVALENT(warheads)", "GET", f"{S}/ligands/warheads", None),
    ("TAUTOMER_ENUM", "POST", f"{S}/ligands/chemistry/tautomers/preview", {"base_name": "t1", "smiles": "O=C1NC=CC=C1", "max_tautomers": 3}),
    ("STEREOISOMER_ENUM", "POST", f"{S}/ligands/chemistry/stereoisomers", {"base_name": "s1", "smiles": "CC(N)C(=O)O", "max_isomers": 4, "persist": False}),
    ("ADMET_DASHBOARD", "GET", f"{S}/results/admet", None),
    ("PLIP", "GET", f"{S}/results/plip", None),
    ("LOCAL_BATCH(caps)", "GET", f"{S}/batch/capabilities", None),
    ("RUN_COMPARISON", "GET", f"{S}/runs/compare?run_a=a&run_b=b", None),
    ("LIBRARY_PRESETS", "GET", f"{S}/library-presets", None),
    ("PUBLICATION_FIGURES", "GET", f"{S}/results/publication-figures/plan", None),
    ("MEDCHEM_PACK", "GET", f"{S}/exports/medchem-pack.pdf", None),
    ("DIVERSITY_EXPORT", "GET", f"{S}/exports/report.csv?diversity_mode=scaffold", None),
    ("COMPOUND_REGISTRY", "GET", "/compounds/meta", None),
    ("BENCHMARK_PACK", "POST", f"{S}/results/benchmark", ("form", {"mode": "demo"})),
    ("LOCAL_BATCH(csv)", "POST", f"{S}/batch/csv/parse", ("file", ("b.csv", b"ligand_id,smiles\naspirin,CC(=O)Oc1ccccc1C(=O)O\n"))),
    # --- Enterprise features
    ("TEAM_WORKSPACE", "GET", "/admin/users", None),
    ("AUDIT_TRAIL", "GET", "/admin/team-runs", None),
    ("CLOUD_BATCH", "GET", "/admin/usage/dashboard", None),
    ("ELN_CONNECTORS", "GET", "/admin/eln/connectors", None),
    ("COMPLIANCE_PACK", "GET", "/admin/compliance/legal-holds", None),
    ("IDENTITY(metering)", "GET", "/admin/identity/metering", None),
    ("IDENTITY(scim)", "GET", "/admin/identity/scim", None),
    ("IDENTITY(saml)", "GET", "/admin/identity/saml-readiness", None),
    ("ADMIN(caps)", "GET", "/admin/capabilities", None),
]
for feat, method, path, payload in probes:
    if isinstance(payload, tuple) and payload[0] == "form":
        st, tx = call(method, path, form=payload[1])
    elif isinstance(payload, tuple) and payload[0] == "file":
        fn, content = payload[1]
        st, tx = call(method, path, form={}, files={"file": (fn, content, "text/csv")})
    else:
        st, tx = call(method, path, body=payload)
    show(feat, method, path.replace(station, "<S>"), st, tx)
