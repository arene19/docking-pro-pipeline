"""A real dock, start to finish, under a socket recorder.

The earlier probe never got past validation: it asked for 6WV3 by id, so the
only egress it could ever show was the receptor download itself, and both runs
died before Vina. This one pre-stages the receptor from the repo's own beta
smoke-test data (``test_data/smoke_test``: 1HSG + aspirin, native ligand MK1,
documented ~3-5 min on Vina), so the question becomes the one the claim is
about: with nothing left to fetch, does a complete docking run touch the
network at all?

Run it twice -- once with ``--network none``, once with the network up. The
offline leg is the control for the online one: if the offline leg completes a
dock and the online leg shows no external connection, then nothing in the run
wanted the network. If the offline leg cannot complete, the online leg's quiet
result means nothing, and this script says so rather than exiting 0.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import sys
import traceback
import uuid
from pathlib import Path

EVENTS: list[dict] = []
LIGAND_ID = "aspirin_probe_7f3a9d"
LIGAND_SMILES = "CC(=O)OC1=CC=CC=C1C(=O)O"


def _note(kind: str, target: str) -> None:
    EVENTS.append({"kind": kind, "target": target})
    print(f"[egress] {kind} {target}", file=sys.stderr, flush=True)


_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex
_real_getaddrinfo = socket.getaddrinfo


def _connect(self, address, *a, **k):
    _note("connect", repr(address))
    return _real_connect(self, address, *a, **k)


def _connect_ex(self, address, *a, **k):
    _note("connect_ex", repr(address))
    return _real_connect_ex(self, address, *a, **k)


def _getaddrinfo(host, port, *a, **k):
    _note("getaddrinfo", f"{host}:{port}")
    return _real_getaddrinfo(host, port, *a, **k)


socket.socket.connect = _connect
socket.socket.connect_ex = _connect_ex
socket.getaddrinfo = _getaddrinfo

sys.path.insert(0, "/app/src")
sys.path.insert(0, "/app/tests")

os.environ["DOCKING_PRO_UI"] = "react"
os.environ.setdefault("DOCKING_PRO_TIER", "enterprise")
os.environ.setdefault("DOCKING_PRO_API_SYNC", "1")
PROBE_KEY = "egress-probe-key"
os.environ.setdefault("DOCKING_PRO_API_KEY", PROBE_KEY)

from license_test_keys import arm_development_issuer  # noqa: E402

arm_development_issuer()

status: dict = {"staged": None, "submitted": False, "docked": False, "score": None, "error": None}
try:
    from fastapi.testclient import TestClient

    from docking_pro.api import server
    from docking_pro.workspace.manager import create_station

    station = create_station(f"DockProbe_{uuid.uuid4().hex[:8]}")
    print(f"[probe] station {station}", flush=True)

    # Find the station directory without guessing a layout: walk the root for a
    # directory whose name is exactly the station id.
    root = Path(os.environ.get("DOCKING_PRO_ROOT", "/app"))
    station_dir = None
    for guess in (root / "workspaces" / station, root / station):
        if guess.is_dir():
            station_dir = guess
            break
    for parent, dirs, _files in [] if station_dir else os.walk(root):
        if Path(parent).name == station:
            station_dir = Path(parent)
            break
        if station in dirs:
            station_dir = Path(parent) / station
            break
    print(f"[probe] station dir {station_dir}", flush=True)

    src_pdb = Path("/app/test_data/smoke_test/1HSG.pdb")
    if station_dir is None:
        raise RuntimeError(f"could not locate the station directory for {station} under {root}")
    raw = station_dir / "proteins" / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_pdb, raw / "1HSG.pdb")
    status["staged"] = str(raw / "1HSG.pdb")
    print(f"[probe] staged {status['staged']} ({(raw / '1HSG.pdb').stat().st_size} bytes)", flush=True)

    client = TestClient(server.create_app())
    body = {
        "ligands": {LIGAND_ID: LIGAND_SMILES},
        "receptor_name": "HIV_Protease",
        "receptor_info": {
            "pdb_id": "1HSG",
            "chain": "A",
            "active": True,
            "native_ligand_resname": "MK1",
        },
        "station_id": station,
        "enable_plip": True,
        "project_name": "egress probe",
    }
    response = client.post("/jobs", headers={"X-API-Key": PROBE_KEY}, json=body)
    print(f"[probe] POST /jobs -> {response.status_code} {response.text[:600]}", flush=True)
    status["submitted"] = response.status_code == 200
    if status["submitted"]:
        job_id = response.json()["job_id"]
        detail = client.get(f"/jobs/{job_id}", headers={"X-API-Key": PROBE_KEY})
        print(f"[probe] GET /jobs/{job_id} -> {detail.status_code}", flush=True)
        payload = detail.json() if detail.status_code == 200 else {}
        print(f"[probe] job state {json.dumps(payload)[:1200]}", flush=True)
        res = client.get(f"/jobs/{job_id}/results", headers={"X-API-Key": PROBE_KEY})
        print(f"[probe] GET results -> {res.status_code} {res.text[:900]}", flush=True)
        if res.status_code == 200:
            text = res.text
            status["docked"] = LIGAND_ID in text and ("score" in text.lower())
            status["score"] = text[:200]
except Exception as exc:
    status["error"] = f"{type(exc).__name__}: {exc}"
    traceback.print_exc()

before = len(EVENTS)
probe_sock = socket.socket()
probe_sock.settimeout(0.3)
try:
    probe_sock.connect(("198.51.100.7", 9))
except OSError:
    pass
finally:
    probe_sock.close()
control_seen = len(EVENTS) > before

external = [
    e
    for e in EVENTS
    if not any(local in e["target"] for local in ("127.0.0.1", "localhost", "::1", "198.51.100.7"))
]
print(
    json.dumps(
        {
            "status": status,
            "control_recorder_can_see_a_connection": control_seen,
            "events_total": len(EVENTS),
            "external_events": external,
        },
        indent=2,
    ),
    flush=True,
)
raise SystemExit(0 if status["docked"] else 3)
