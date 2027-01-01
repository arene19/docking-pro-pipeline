"""Enterprise-only feature probe (API). usage: python ent_probe.py <base> <label> <station> <run_id>
Run it on the Enterprise stack (expect 200s) and on the Pro stack (expect tier refusals)."""
import base64, json, pathlib, sys, urllib.request, urllib.error

base, label, sid, run = sys.argv[1:5]
sp = pathlib.Path(__file__).parent
key = next(l.split("=", 1)[1].strip() for l in (sp / "secrets" / "ent-override.env").read_text().splitlines() if l.startswith("DOCKING_PRO_API_KEY="))


def req(m, p, body=None, timeout=120):
    data = None if body is None else json.dumps(body).encode()
    r = urllib.request.Request(base + p, data=data, method=m, headers={"X-API-Key": key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as x:
            return x.status, x.read(), x.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers.get("Content-Type", "")
    except Exception as e:  # noqa: BLE001
        return -1, str(e).encode(), ""


def show(feat, m, p, res, n=190):
    st, b, ct = res
    if b[:1] in (b"{", b"["):
        txt = b.decode("utf-8", "replace")[:n]
    else:
        txt = f"{len(b)} bytes {ct.split(';')[0]} head={b[:8]!r}"
    print(f"{feat:24s} | {m:6s} {p[:70]:70s} -> {st} | {txt}")
    return st, b


print(f"== {label} base={base} station={sid} run={run}")
A = "/admin"
show("ADMIN_CAPS", "GET", f"{A}/capabilities", req("GET", f"{A}/capabilities"), 330)
show("TEAM_RUNS", "GET", f"{A}/team-runs", req("GET", f"{A}/team-runs"))
show("RUN_HISTORY(admin)", "GET", f"{A}/runs/history", req("GET", f"{A}/runs/history"))
st, b = show("AUDIT_TRAIL(run)", "GET", f"{A}/audit/runs/{run}?station_id={sid}", req("GET", f"{A}/audit/runs/{run}?station_id={sid}"), 330)
show("AUDIT_CERT(pdf)", "GET", f"{A}/audit/runs/{run}/certificate.pdf", req("GET", f"{A}/audit/runs/{run}/certificate.pdf?station_id={sid}"))
show("AUDIT_CERT(txt)", "GET", f"{A}/audit/runs/{run}/certificate.txt", req("GET", f"{A}/audit/runs/{run}/certificate.txt?station_id={sid}"))
show("AUDIT_EVENTS(prepare)", "POST", f"{A}/audit/events/prepare", req("POST", f"{A}/audit/events/prepare", {"start": "2026-12-01", "end": "2027-01-02", "fmt": "jsonl"}))
show("AUDIT_EVENTS(export)", "GET", f"{A}/audit/events/export", req("GET", f"{A}/audit/events/export?start=2026-12-01&end=2027-01-02&fmt=jsonl"))
show("ESIGN", "POST", f"{A}/audit/esign", req("POST", f"{A}/audit/esign", {"run_id": run, "station_id": sid, "meaning": "reviewed"}), 260)
show("RETENTION(config)", "GET", f"{A}/retention/config", req("GET", f"{A}/retention/config"), 300)
show("RETENTION(preview)", "POST", f"{A}/retention/preview", req("POST", f"{A}/retention/preview", {"retention_days": 30, "station_id": sid}), 260)
show("LEGAL_HOLD(list)", "GET", f"{A}/compliance/legal-holds", req("GET", f"{A}/compliance/legal-holds"))
show("LEGAL_HOLD(create)", "POST", f"{A}/compliance/legal-holds", req("POST", f"{A}/compliance/legal-holds", {"station_id": sid, "run_id": run, "reason": "tier test hold"}), 260)
show("LEGAL_HOLD(list2)", "GET", f"{A}/compliance/legal-holds", req("GET", f"{A}/compliance/legal-holds"), 260)
show("RETENTION(apply on hold)", "POST", f"{A}/retention/apply", req("POST", f"{A}/retention/apply", {"retention_days": 1, "station_id": sid, "run_ids": [run]}), 260)
show("LEGAL_HOLD(release)", "DELETE", f"{A}/compliance/legal-holds", req("DELETE", f"{A}/compliance/legal-holds?station_id={sid}&run_id={run}"), 200)
show("IQ", "POST", f"{A}/compliance/iq", req("POST", f"{A}/compliance/iq", {}), 260)
show("OQ", "POST", f"{A}/compliance/oq", req("POST", f"{A}/compliance/oq", {}), 260)
show("EVIDENCE_ZIP", "GET", f"{A}/compliance/evidence.zip", req("GET", f"{A}/compliance/evidence.zip", timeout=240))
show("USAGE_DASHBOARD", "GET", f"{A}/usage/dashboard", req("GET", f"{A}/usage/dashboard"), 260)
show("CLOUD_REFRESH", "POST", f"{A}/cloud/refresh", req("POST", f"{A}/cloud/refresh", {}), 220)
show("CLOUD_JOBS(list)", "GET", f"/stations/{sid}/cloud/jobs", req("GET", f"/stations/{sid}/cloud/jobs"))
show("CLOUD_BATCH(slurm)", "POST", f"/stations/{sid}/cloud/batch/submit", req("POST", f"/stations/{sid}/cloud/batch/submit", {"receptor_name": "VKORC1_Human", "ligands": {"aspirin": "CC(=O)Oc1ccccc1C(=O)O"}, "backend": "slurm"}), 300)
show("CLOUD_BATCH(aws)", "POST", f"/stations/{sid}/cloud/batch/submit", req("POST", f"/stations/{sid}/cloud/batch/submit", {"receptor_name": "VKORC1_Human", "ligands": {"aspirin": "CC(=O)Oc1ccccc1C(=O)O"}, "backend": "aws"}), 300)
show("IDENTITY(metering)", "GET", f"{A}/identity/metering", req("GET", f"{A}/identity/metering"), 300)
show("IDENTITY(scim)", "GET", f"{A}/identity/scim", req("GET", f"{A}/identity/scim"))
show("IDENTITY(saml)", "GET", f"{A}/identity/saml-readiness", req("GET", f"{A}/identity/saml-readiness"), 300)
show("ELN(connectors)", "GET", f"{A}/eln/connectors", req("GET", f"{A}/eln/connectors"), 300)
show("ELN(test benchling)", "POST", f"{A}/eln/connectors/benchling/test", req("POST", f"{A}/eln/connectors/benchling/test", {}), 260)
show("ELN(dry-run preview)", "GET", f"{A}/eln/benchling/dry-run/preview", req("GET", f"{A}/eln/benchling/dry-run/preview"), 260)
show("ELN(run preview)", "GET", f"/stations/{sid}/runs/{run}/eln/benchling/preview", req("GET", f"/stations/{sid}/runs/{run}/eln/benchling/preview"), 260)
show("ELN(run push)", "POST", f"/stations/{sid}/runs/{run}/eln/benchling/push", req("POST", f"/stations/{sid}/runs/{run}/eln/benchling/push", {}), 260)
show("USERS(list)", "GET", f"{A}/users", req("GET", f"{A}/users"))
show("USERS(grants get)", "GET", f"{A}/users/a@b.test/stations", req("GET", f"{A}/users/a@b.test/stations"))
show("USERS(grants put)", "PUT", f"{A}/users/a@b.test/stations", req("PUT", f"{A}/users/a@b.test/stations", {"station_ids": [sid]}), 260)
show("USERS(role)", "PATCH", f"{A}/users/a@b.test/role", req("PATCH", f"{A}/users/a@b.test/role", {"role": "viewer"}), 260)
st, b, ct = req("POST", f"{A}/users/a@b.test/api-keys", {"label": "tier test", "expires_days": 7})
try:
    j = json.loads(b); desc = "response fields: " + ",".join(sorted(j)) if isinstance(j, dict) and st == 200 else b.decode()[:200]
except Exception:  # noqa: BLE001
    desc = "unparseable"
print(f"{'APIKEY(mint)':24s} | POST   {A}/users/a@b.test/api-keys -> {st} | {desc} (key value not printed)")
show("APIKEY(list)", "GET", f"{A}/users/a@b.test/api-keys", req("GET", f"{A}/users/a@b.test/api-keys"), 260)
