"""Watch every outbound connection a real docking run attempts.

Runs inside the container image, mounted at /app. Submits one job through the
app's own HTTP surface with ``DOCKING_PRO_API_SYNC=1``, so the pipeline runs
inline, under hooks on ``socket.socket.connect`` and ``socket.getaddrinfo``.
Every address asked for is printed as it happens, so a run that is killed on a
timeout still leaves its evidence.

Red control at the end: a deliberate connection to TEST-NET-3 must appear in
the recorder's own list. Without that line a quiet run is indistinguishable
from a blind recorder.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import traceback
import uuid

EVENTS: list[dict] = []
CANARY_NAME = "canary_b_7f3a9d"
CANARY_SMILES = "CCCCCCCCCCCCCCCCCCCCO"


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

# The REST API refuses every request with 403 E5003 ("REST API requires Pro tier
# or DOCKING_PRO_UI=react") unless the UI is react or a real licence is held.
# The first run of this probe set streamlit and no licence, so POST /jobs was
# refused and the process still exited 0 -- a run that never ran. The shipped
# deployment answers {"ui":"react"} on /ui/mode, so react is also the faithful
# setting. ``arm_development_issuer`` is what tests/conftest.py uses to turn
# DOCKING_PRO_TIER into a real Ed25519 licence; a plain script gets no conftest.
os.environ["DOCKING_PRO_UI"] = "react"
os.environ.setdefault("DOCKING_PRO_TIER", "enterprise")
os.environ.setdefault("DOCKING_PRO_API_SYNC", "1")
# Window 2 got 503 "API key required but DOCKING_PRO_API_KEY is not
# configured": with SSO off the shared env key is the only credential.
PROBE_KEY = "egress-probe-key"
os.environ.setdefault("DOCKING_PRO_API_KEY", PROBE_KEY)

from license_test_keys import arm_development_issuer  # noqa: E402

arm_development_issuer()

status = {"submitted": False, "job": None, "error": None}
try:
    from fastapi.testclient import TestClient

    from docking_pro.api import server
    from docking_pro.workspace.manager import create_station

    # A fixed name collides on the second leg: create_station refuses a name that
    # already exists, which is how leg 3 of the first run died before docking.
    station = create_station(f"EgressProbe_{uuid.uuid4().hex[:8]}")
    print(f"[probe] station {station}", flush=True)
    client = TestClient(server.create_app())
    response = client.post(
        "/jobs",
        headers={"X-API-Key": PROBE_KEY},
        json={
            "ligands": {CANARY_NAME: CANARY_SMILES},
            "receptor_name": "VKORC1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
            "station_id": station,
        },
    )
    print(f"[probe] POST /jobs -> {response.status_code} {response.text[:400]}", flush=True)
    status["submitted"] = response.status_code == 200
    if status["submitted"]:
        job_id = response.json()["job_id"]
        detail = client.get(f"/jobs/{job_id}", headers={"X-API-Key": PROBE_KEY})
        print(f"[probe] GET /jobs/{job_id} -> {detail.status_code} {detail.text[:800]}", flush=True)
        status["job"] = detail.json() if detail.status_code == 200 else detail.text
except Exception as exc:  # the run failing is itself a result
    status["error"] = f"{type(exc).__name__}: {exc}"
    traceback.print_exc()

# ---- red control: the recorder must be able to see a connection -------------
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

# A probe that did not run must not exit 0: the first run returned rc=0 twice
# while submitting nothing, and rc alone read as a pass in the leg log.
raise SystemExit(0 if status["submitted"] else 3)
