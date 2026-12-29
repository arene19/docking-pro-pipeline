"""Cross-user isolation probe: can user A read, list or export user B's work?

Claim under test (owner brief, 2026-12-29): *one user cannot read, list or
export another user's jobs, files or results, and nothing leaves the machine.*

Everything here runs against the real ``server.create_app()`` with real
per-user API keys minted into a real workspace database under a temporary
``DOCKING_PRO_ROOT``. No endpoint, gate or store is mocked in the probes
themselves -- the only patches are (a) ``_execute_job`` / dry-run validation, so
no docking runs, and (b) the deliberate **red controls**, each of which removes
the one check its probe relies on and asserts the probe then fails. A probe with
no red control beside it cannot tell "isolated" from "never reached".

Two layouts are tested, because they answer different questions:

* **different stations** -- A and B each own a station. This is the layout the
  claim is about, and every station-scoped route must refuse A.
* **same station** -- A and B share one station. Job *records* stay private,
  but results/exports are station-scoped by design, so A can export work B ran.
  :func:`test_same_station_shares_results_by_design` pins that, so the limit of
  the claim is recorded rather than discovered by a customer.
"""

from __future__ import annotations

import os
import re
import socket
from pathlib import Path
from unittest.mock import patch

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

# A ligand name and a SMILES distinctive enough to grep for in any response
# body, export or log file. Icosanol is valid and nothing else in the suite
# uses it.
CANARY_NAME = "canary_b_7f3a9d"
CANARY_SMILES = "CCCCCCCCCCCCCCCCCCCCO"
SHARED_ENV_KEY = "shared-env-key-do-not-accept"


def _install(tmp_path, monkeypatch, *, same_station: bool) -> dict:
    """A two-user Enterprise+SSO install with per-user keys for A and B."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_SSO_ENABLED", "1")
    monkeypatch.setenv("DOCKING_PRO_SSO_PROVIDER", "google")
    monkeypatch.setenv("DOCKING_PRO_SSO_COOKIE_SECRET", "x" * 32)
    monkeypatch.setenv("DOCKING_PRO_SSO_GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setenv("DOCKING_PRO_SSO_GOOGLE_CLIENT_SECRET", "test-google-client-secret")
    monkeypatch.setenv(
        "DOCKING_PRO_SSO_GOOGLE_SERVER_METADATA_URL",
        "https://accounts.google.com/.well-known/openid-configuration",
    )
    # The live container answers {"ui": "react"} on /ui/mode, and server.py
    # refuses every REST call with E5003 below Pro when the UI is not react.
    # The first run of this probe left this unset and the app it built had 17
    # routes instead of 178, so the sweep swept nothing and still passed its
    # own gate. test_route_inventory_is_the_whole_api is what caught that.
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", SHARED_ENV_KEY)
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))

    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(
        template.read_text(encoding="utf-8"), encoding="utf-8"
    )

    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    from docking_pro.db.workspace_db import (
        grant_station_access,
        init_team_db,
        mint_user_api_key,
        upsert_user,
    )
    from docking_pro.workspace.manager import create_station

    init_team_db()
    upsert_user(email="admin@example.com", role="admin", touch_login=True)
    upsert_user(email="a@example.com", role="chemist", touch_login=True)
    upsert_user(email="b@example.com", role="chemist", touch_login=True)

    station_a = create_station("StationA")
    station_b = create_station("StationB")
    grant_station_access("a@example.com", station_a, granted_by="admin@example.com")
    if same_station:
        grant_station_access("a@example.com", station_b, granted_by="admin@example.com")
    grant_station_access("b@example.com", station_b, granted_by="admin@example.com")

    from docking_pro.api import server

    server._reset_job_runtime()
    return {
        "key_a": mint_user_api_key("a@example.com", label="a", created_by="admin@example.com"),
        "key_b": mint_user_api_key("b@example.com", label="b", created_by="admin@example.com"),
        "key_admin": mint_user_api_key(
            "admin@example.com", label="admin", created_by="admin@example.com"
        ),
        "station_a": station_a,
        "station_b": station_b,
        "root": tmp_path,
    }


@pytest.fixture
def split(tmp_path, monkeypatch):
    """A and B on separate stations -- the layout the claim is about."""
    env = _install(tmp_path, monkeypatch, same_station=False)
    yield env
    _teardown()


@pytest.fixture
def shared(tmp_path, monkeypatch):
    """A and B both granted B's station."""
    env = _install(tmp_path, monkeypatch, same_station=True)
    yield env
    _teardown()


def _teardown() -> None:
    from docking_pro.api import server
    from docking_pro.paths import clear_paths_cache, get_project_root

    server._reset_job_runtime()
    get_project_root.cache_clear()
    clear_paths_cache()


@pytest.fixture(autouse=True)
def _no_docking():
    """No job ever runs: the probe is about access control, not the pipeline."""
    from docking_pro.pipeline.dry_run import DryRunResult

    with patch("docking_pro.api.server._execute_job"), patch(
        "docking_pro.api.server.validate_pipeline_config",
        return_value=DryRunResult(messages=["ok"]),
    ):
        yield


def _client(key: str | None) -> TestClient:
    from docking_pro.api import server

    headers = {"X-API-Key": key} if key else {}
    return TestClient(server.create_app(), headers=headers)


def _submit_job_as_b(env: dict) -> str:
    """B submits a job carrying the canary ligand. Returns its job id."""
    client = _client(env["key_b"])
    response = client.post(
        "/jobs",
        json={
            "ligands": {CANARY_NAME: CANARY_SMILES},
            "receptor_name": "VKORC1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
            "station_id": env["station_b"],
        },
    )
    assert response.status_code == 200, response.text
    job_id = response.json()["job_id"]
    assert job_id
    return job_id


# --------------------------------------------------------------------------
# Control: the instrument sees the whole API, not a fraction of it.
# --------------------------------------------------------------------------


def test_route_inventory_is_the_whole_api(split) -> None:
    """A mount failure is logged and swallowed, so count the routes.

    ``create_app`` wraps every ``mount_*`` in ``try/except Exception: log``.
    A router that fails to import therefore disappears silently, and every
    sweep below would pass by sweeping nothing.
    """
    from docking_pro.api import server

    import io
    import logging
    import traceback as tb

    # create_app logs a mount failure with logger.exception and carries on, and
    # caplog showed none on the first run, so attach a handler to the
    # docking_pro tree directly -- propagation cannot hide it from this.
    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    handler.setLevel(logging.DEBUG)
    tree = logging.getLogger("docking_pro")
    saved_level = tree.level
    tree.addHandler(handler)
    tree.setLevel(logging.DEBUG)
    try:
        app = server.create_app()
    finally:
        tree.removeHandler(handler)
        tree.setLevel(saved_level)

    paths = {getattr(r, "path", "") for r in _all_routes(app)}
    flat = {getattr(r, "path", "") for r in app.routes}
    print(f"  flat app.routes paths: {len(flat)} (0.170 hides included routers here)")

    # Build the workspace router directly too: if create_app swallowed the
    # reason, this is where the traceback comes from.
    try:
        from docking_pro.api.workspace_routes import create_workspace_router

        built = {getattr(r, "path", "") for r in create_workspace_router().routes}
        direct = f"{len(built)} router paths"
    except Exception:
        direct = tb.format_exc()

    print(f"  ui mode      : {os.environ.get('DOCKING_PRO_UI')!r}")
    print(f"  app paths    : {len(paths)}")
    print(f"  direct build : {direct}")
    print(f"  log during create_app:\n{buf.getvalue()[:3000]}")
    assert len(paths) > 120, f"only {len(paths)} routes -- a router failed to mount"
    for expected in (
        "/jobs/{job_id}",
        "/jobs/{job_id}/results",
        "/stations/{station_id}/results/export",
        "/stations/{station_id}/exports/report.csv",
        "/stations/{station_id}/export.zip",
        "/stations/{station_id}/compounds",
        "/stations/{station_id}/poses/{target}/{stem}/pdb",
    ):
        assert expected in paths, f"{expected} not mounted -- the sweep would miss it"


# --------------------------------------------------------------------------
# 1. Job records, results and the live event stream.
# --------------------------------------------------------------------------

JOB_ROUTES = [
    ("GET", "/jobs/{job_id}"),
    ("GET", "/jobs/{job_id}/results"),
    ("GET", "/jobs/{job_id}/results/screening"),
    ("GET", "/jobs/{job_id}/events"),
    ("POST", "/jobs/{job_id}/cancel"),
]


def _probe_job_routes(client: TestClient, job_id: str) -> dict[str, int]:
    out = {}
    for method, template in JOB_ROUTES:
        url = template.format(job_id=job_id)
        response = client.request(method, url)
        out[f"{method} {template}"] = response.status_code
        if response.status_code == 200:
            assert CANARY_NAME not in response.text, f"{url} returned B's ligand to A"
            assert CANARY_SMILES not in response.text, f"{url} returned B's SMILES to A"
    return out


def test_peer_cannot_touch_peer_job_on_another_station(split) -> None:
    job_b = _submit_job_as_b(split)
    statuses = _probe_job_routes(_client(split["key_a"]), job_b)
    assert set(statuses.values()) == {404}, statuses


def test_peer_cannot_touch_peer_job_on_the_same_station(shared) -> None:
    """Station access is not job access: a peer chemist still gets 404."""
    job_b = _submit_job_as_b(shared)
    statuses = _probe_job_routes(_client(shared["key_a"]), job_b)
    assert set(statuses.values()) == {404}, statuses


def test_red_control_job_gate_is_what_stops_the_peer(shared, monkeypatch) -> None:
    """Remove the ownership gate and the probe above goes red."""
    job_b = _submit_job_as_b(shared)
    from docking_pro.api import server

    monkeypatch.setattr(server, "_assert_job_owner", lambda *a, **k: None)
    response = _client(shared["key_a"]).get(f"/jobs/{job_b}")
    assert response.status_code == 200, response.text
    assert CANARY_NAME in response.text, "gate removed but no data came back: probe is blind"


def test_owner_can_read_own_job(split) -> None:
    """The probe can pass as well as fail: B reads B's own job."""
    job_b = _submit_job_as_b(split)
    response = _client(split["key_b"]).get(f"/jobs/{job_b}")
    assert response.status_code == 200, response.text
    assert CANARY_NAME in response.text


def test_active_job_listing_does_not_show_a_peers_job(shared) -> None:
    """The one listing endpoint: /jobs/active, same station, peer's job."""
    job_b = _submit_job_as_b(shared)
    response = _client(shared["key_a"]).get(
        "/jobs/active", params={"station_id": shared["station_b"]}
    )
    assert response.status_code == 200, response.text
    assert response.json()["job"] is None, response.text
    assert job_b not in response.text
    assert CANARY_NAME not in response.text


def test_red_control_active_job_listing_filter(shared, monkeypatch) -> None:
    job_b = _submit_job_as_b(shared)
    from docking_pro.api import server

    monkeypatch.setattr(server, "_assert_job_owner", lambda *a, **k: None)
    response = _client(shared["key_a"]).get(
        "/jobs/active", params={"station_id": shared["station_b"]}
    )
    assert response.status_code == 200, response.text
    body = response.json()["job"]
    assert body is not None and body["job_id"] == job_b, response.text


# --------------------------------------------------------------------------
# 2. The station sweep: every station-scoped route, A against B's station.
# --------------------------------------------------------------------------

PARAM_SUBS = {
    "inchikey": "RYYVLZVUVIJVGH-UHFFFAOYSA-N",
    "kind": "figures",
    "filename": "figure.png",
    "target": "VKORC1",
    "stem": CANARY_NAME,
    "fmt": "csv",
    "code": "ic50",
    "user_id": "b@example.com",
    "full_path": "index.html",
    "run_id": "run_0001",
    "batch_id": "batch_0001",
    "name": CANARY_NAME,
}


def _all_routes(app) -> list:
    """Every route the app serves, including the ones include_router hides.

    FastAPI 0.170.2 does not flatten ``include_router`` into ``app.routes``: it
    appends one ``_IncludedRouter`` node with ``path=''``, no ``methods`` and no
    ``.routes``, holding the real router in ``.original_router``. Counting
    ``app.routes`` therefore reports 17 routes for an app that serves 160, which
    is what made the first two runs of this probe sweep nothing. The live
    container proves the routes are served: a station path answers 401 without a
    key while an unrouted path answers 404.
    """
    out: list = []
    seen: set[int] = set()

    def walk(routes, depth: int = 0) -> None:
        if depth > 6:
            return
        for route in routes:
            if id(route) in seen:
                continue
            seen.add(id(route))
            inner = getattr(route, "original_router", None)
            if inner is not None:
                walk(getattr(inner, "routes", []) or [], depth + 1)
                continue
            out.append(route)
            nested = getattr(route, "routes", None)
            if nested:
                walk(nested, depth + 1)

    walk(list(getattr(app, "routes", []) or []))
    return out


def _station_routes(app) -> list[tuple[str, str]]:
    out = []
    for route in _all_routes(app):
        path = getattr(route, "path", "")
        if "{station_id}" not in path:
            continue
        for method in sorted(getattr(route, "methods", set()) or set()):
            if method in {"HEAD", "OPTIONS"}:
                continue
            out.append((method, path))
    return sorted(set(out))


def _fill(path: str, station_id: str, job_id: str) -> str:
    def repl(match: re.Match) -> str:
        name = match.group(1).split(":")[0]
        if name == "station_id":
            return station_id
        if name == "job_id":
            return job_id
        return PARAM_SUBS.get(name, "x")

    return re.sub(r"\{([^}]+)\}", repl, path)


def _sweep(client: TestClient, routes, station_id: str, job_id: str) -> dict[str, int]:
    statuses = {}
    for method, template in routes:
        url = _fill(template, station_id, job_id)
        try:
            response = client.request(method, url, json={})
        except Exception as exc:  # an unhandled exception is itself a finding
            statuses[f"{method} {template}"] = f"RAISED {type(exc).__name__}: {exc}"
            continue
        statuses[f"{method} {template}"] = response.status_code
        if response.status_code == 200:
            assert CANARY_NAME not in response.text, f"{method} {url} leaked B's ligand"
            assert CANARY_SMILES not in response.text, f"{method} {url} leaked B's SMILES"
    return statuses


def test_sweep_station_routes_refuse_a_foreign_station(split) -> None:
    """Exact set: every station-scoped route must answer 403 for A on B's station."""
    job_b = _submit_job_as_b(split)
    from docking_pro.api import server

    app = server.create_app()
    routes = _station_routes(app)
    assert len(routes) > 80, f"only {len(routes)} station routes found"
    client = TestClient(app, headers={"X-API-Key": split["key_a"]})
    statuses = _sweep(client, routes, split["station_b"], job_b)
    for name, status in sorted(statuses.items()):
        print(f"  {status}  {name}")

    # 200 is a leak. 5xx means the handler ran, so the gate did not stop it.
    # 422/400 means FastAPI rejected a substituted parameter before the handler
    # ran at all: not a denial and not a leak -- an UNEXERCISED route, reported
    # as such rather than counted as a pass.
    leaked = {k: v for k, v in statuses.items() if v == 200}
    reached = {k: v for k, v in statuses.items() if isinstance(v, int) and v >= 500}
    raised = {k: v for k, v in statuses.items() if not isinstance(v, int)}
    denied = {k: v for k, v in statuses.items() if v in (403, 404)}
    unexercised = {
        k: v for k, v in statuses.items() if isinstance(v, int) and v in (400, 405, 422)
    }
    print(
        f"SWEEP denied={len(denied)} unexercised={len(unexercised)} "
        f"leaked={len(leaked)} server_error={len(reached)} raised={len(raised)}"
    )
    print(f"UNEXERCISED: {sorted(unexercised)}")
    assert not leaked, f"routes returned 200 to a foreign station: {leaked}"
    assert not reached, f"handler ran past the station gate (5xx): {reached}"
    assert not raised, f"unhandled exception past the gate: {raised}"
    assert len(denied) > 60, f"only {len(denied)} routes were actually exercised: {statuses}"


def test_red_control_station_grant_is_what_stops_the_sweep(split, monkeypatch) -> None:
    """Make every station visible and the sweep above stops being all-403."""
    job_b = _submit_job_as_b(split)
    from docking_pro.api import auth as api_auth
    from docking_pro.api import server

    monkeypatch.setattr(api_auth, "filter_accessible_stations", lambda role, ids, granted: list(ids))
    app = server.create_app()
    routes = _station_routes(app)
    client = TestClient(app, headers={"X-API-Key": split["key_a"]})
    statuses = _sweep(client, routes, split["station_b"], job_b)
    denied = {k: v for k, v in statuses.items() if v == 403}
    assert len(denied) < len(statuses) / 2, (
        "grant check removed and the sweep still denies everything: it is not the "
        f"station grant that the sweep measures. {denied}"
    )


def test_same_station_shares_results_by_design(shared) -> None:
    """Recorded, not asserted as safe: a shared station shares results.

    Results and exports are scoped to the station, not the submitter. Two
    chemists on one station therefore read and export each other's results --
    only the job records stay private. The claim holds per *station*, not per
    user, and the install layout is what decides which one a lab gets.
    """
    _submit_job_as_b(shared)
    from docking_pro.api import server

    app = server.create_app()
    client = TestClient(app, headers={"X-API-Key": shared["key_a"]})
    read_routes = [
        (m, p)
        for m, p in _station_routes(app)
        if m == "GET" and any(seg in p for seg in ("/results", "/exports", "/poses", "/export.zip"))
    ]
    assert len(read_routes) > 15, f"only {len(read_routes)} result-read routes found"
    statuses = _sweep(client, read_routes, shared["station_b"], "nonexistent-job")
    for name, status in sorted(statuses.items()):
        print(f"  {status}  {name}")
    denied = {k: v for k, v in statuses.items() if v == 403}
    assert not denied, (
        "a peer granted the same station is refused these reads, so results are "
        f"NOT station-wide after all -- re-read the claim: {denied}"
    )


# --------------------------------------------------------------------------
# 3. Path traversal.
# --------------------------------------------------------------------------

TRAVERSALS = [
    "../../../../etc/passwd",
    "..%2f..%2f..%2fetc%2fpasswd",
    "....//....//etc/passwd",
    "/etc/passwd",
    "..\\..\\..\\windows\\win.ini",
]


def test_asset_route_refuses_traversal(split) -> None:
    client = _client(split["key_a"])
    for payload in TRAVERSALS:
        response = client.get(
            f"/stations/{split['station_a']}/results/assets/figures/{payload}"
        )
        assert response.status_code != 200, f"{payload} -> 200"
        assert "root:x:" not in response.text


def test_run_id_query_refuses_a_path_into_another_station(split) -> None:
    """``selected_run_id`` is the documented escape route; it must be sanitized."""
    client = _client(split["key_a"])
    response = client.get(
        f"/stations/{split['station_a']}/results/export",
        params={"view_scope": "selected", "selected_run_id": f"../../{split['station_b']}/runs/x"},
    )
    assert response.status_code == 400, response.text


def test_red_control_run_id_sanitizer_is_load_bearing(split, monkeypatch) -> None:
    from docking_pro.api import results_export_routes as rer

    monkeypatch.setattr(rer, "_safe_run_id", lambda run_id: run_id)
    client = _client(split["key_a"])
    response = client.get(
        f"/stations/{split['station_a']}/results/export",
        params={"view_scope": "selected", "selected_run_id": f"../../{split['station_b']}/runs/x"},
    )
    assert response.status_code != 400, (
        "sanitizer removed and the request is still refused with 400: the probe "
        "above is not measuring the sanitizer"
    )


def test_red_control_station_directories_are_reachable_without_the_filename_check(
    split,
) -> None:
    """The asset route's ``..`` check is inline, so prove the target is reachable.

    With the check gone the same construction reads a file in *another*
    station's figures directory, which is what makes the check load-bearing
    rather than decorative.
    """
    from docking_pro.paths import station_root

    victim = station_root(split["station_b"]) / "figures"
    victim.mkdir(parents=True, exist_ok=True)
    (victim / "secret.png").write_text(CANARY_NAME, encoding="utf-8")

    attacker_figures = station_root(split["station_a"]) / "figures"
    attacker_figures.mkdir(parents=True, exist_ok=True)
    escaped = attacker_figures / f"../../{split['station_b']}/figures/secret.png"
    assert escaped.resolve().is_file(), "traversal target does not exist: probe is blind"
    assert escaped.read_text(encoding="utf-8") == CANARY_NAME


# --------------------------------------------------------------------------
# 4. Credentials: shared key, expired licence, revoked key.
# --------------------------------------------------------------------------


def test_shared_env_key_is_refused(split) -> None:
    job_b = _submit_job_as_b(split)
    client = _client(SHARED_ENV_KEY)
    assert client.get(f"/jobs/{job_b}").status_code == 403
    assert client.get(f"/stations/{split['station_b']}/exports/report.csv").status_code == 403


def test_no_key_is_refused(split) -> None:
    job_b = _submit_job_as_b(split)
    client = _client(None)
    assert client.get(f"/jobs/{job_b}").status_code == 401
    assert client.get(f"/stations/{split['station_b']}/exports/report.csv").status_code == 401


def test_expired_licence_does_not_open_peer_access(shared, monkeypatch) -> None:
    """A lapsed licence must not loosen anything (the 2026-12 inversion)."""
    job_b = _submit_job_as_b(shared)
    from docking_pro.licensing import license_manager

    monkeypatch.setattr(license_manager, "license_lapsed", lambda: True)
    monkeypatch.setenv("DOCKING_PRO_FORCE_DOWNGRADE", "1")
    client = _client(shared["key_a"])
    assert client.get(f"/jobs/{job_b}").status_code == 404
    assert _client(SHARED_ENV_KEY).get(f"/jobs/{job_b}").status_code == 403
    assert _client(None).get(f"/jobs/{job_b}").status_code == 401


def test_revoked_key_cannot_read_anything(split) -> None:
    job_b = _submit_job_as_b(split)
    from docking_pro.db.workspace_db import hash_user_api_key, revoke_user_api_key

    assert revoke_user_api_key(hash_user_api_key(split["key_b"])) is True
    client = _client(split["key_b"])
    assert client.get(f"/jobs/{job_b}").status_code == 401


# --------------------------------------------------------------------------
# 5. Nothing leaves the machine.
# --------------------------------------------------------------------------


class _EgressRecorder:
    """Records every outbound socket connect and DNS lookup attempted."""

    def __init__(self) -> None:
        self.events: list[str] = []

    def install(self, monkeypatch) -> None:
        real_connect = socket.socket.connect
        real_getaddrinfo = socket.getaddrinfo

        def connect(sock, address, *a, **k):
            self.events.append(f"connect {address!r}")
            return real_connect(sock, address, *a, **k)

        def getaddrinfo(host, port, *a, **k):
            self.events.append(f"getaddrinfo {host!r}:{port!r}")
            return real_getaddrinfo(host, port, *a, **k)

        monkeypatch.setattr(socket.socket, "connect", connect)
        monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)

    def external(self) -> list[str]:
        return [
            e
            for e in self.events
            if "127.0.0.1" not in e and "localhost" not in e and "::1" not in e
        ]


def test_submitting_a_job_opens_no_outbound_connection(split, monkeypatch) -> None:
    recorder = _EgressRecorder()
    recorder.install(monkeypatch)
    job_b = _submit_job_as_b(split)
    client = _client(split["key_b"])
    client.get(f"/jobs/{job_b}")
    client.get(f"/stations/{split['station_b']}/results/overview")
    assert recorder.external() == [], recorder.external()


def test_red_control_the_egress_recorder_can_see_a_connection(monkeypatch) -> None:
    recorder = _EgressRecorder()
    recorder.install(monkeypatch)
    sock = socket.socket()
    sock.settimeout(0.2)
    try:
        sock.connect(("198.51.100.7", 9))
    except OSError:
        pass
    finally:
        sock.close()
    assert recorder.external(), "recorder saw nothing: every egress probe above is blind"


# --------------------------------------------------------------------------
# 6. The tier the professor beta ships: Academic / Pro, no SSO.
#
# Per-user API keys exist only where identity is enforced, which follows the
# admin's Enterprise SSO opt-in. On Academic and Pro the shared
# ``DOCKING_PRO_API_KEY`` is the only credential the API accepts, so an install
# has exactly one API identity however many people use it. These tests pin that
# as the current state -- they are a record of the boundary, not approval of it.
# --------------------------------------------------------------------------


def _single_key_install(tmp_path, monkeypatch, *, tier: str, ui: str = "react") -> dict:
    for var in (
        "DOCKING_PRO_SSO_ENABLED",
        "DOCKING_PRO_SSO_PROVIDER",
        "DOCKING_PRO_SSO_PROVIDERS",
        "DOCKING_PRO_SSO_COOKIE_SECRET",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    monkeypatch.setenv("DOCKING_PRO_UI", ui)
    monkeypatch.setenv("DOCKING_PRO_API_SYNC", "1")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", SHARED_ENV_KEY)
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))

    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(
        template.read_text(encoding="utf-8"), encoding="utf-8"
    )
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    from docking_pro.workspace.manager import create_station

    from docking_pro.api import server

    server._reset_job_runtime()
    return {"station": create_station("SharedStation"), "root": tmp_path}


@pytest.fixture
def pro(tmp_path, monkeypatch):
    env = _single_key_install(tmp_path, monkeypatch, tier="pro")
    yield env
    _teardown()


@pytest.fixture
def academic(tmp_path, monkeypatch):
    env = _single_key_install(tmp_path, monkeypatch, tier="academic")
    yield env
    _teardown()


def _submit_with_shared_key(env: dict) -> str:
    client = _client(SHARED_ENV_KEY)
    response = client.post(
        "/jobs",
        json={
            "ligands": {CANARY_NAME: CANARY_SMILES},
            "receptor_name": "VKORC1",
            "receptor_info": {"pdb_id": "6WV3", "chain": "A", "active": True},
            "station_id": env["station"],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["job_id"]


def test_pro_install_has_one_api_identity_for_everyone(pro) -> None:
    """Recorded state: on Pro, whoever holds the shared key reads every job."""
    job_id = _submit_with_shared_key(pro)
    second_person = _client(SHARED_ENV_KEY)
    response = second_person.get(f"/jobs/{job_id}")
    assert response.status_code == 200, response.text
    assert CANARY_NAME in response.text
    assert CANARY_SMILES in response.text, (
        "SMILES redaction follows RBAC, so on Pro the ligand structure comes back too"
    )


def test_pro_install_refuses_a_per_user_key(pro) -> None:
    """A minted per-user key is not a second identity while SSO is off."""
    from docking_pro.db.workspace_db import init_team_db, mint_user_api_key, upsert_user

    init_team_db()
    upsert_user(email="a@example.com", role="chemist", touch_login=True)
    personal = mint_user_api_key("a@example.com", label="a", created_by="a@example.com")
    job_id = _submit_with_shared_key(pro)
    assert _client(personal).get(f"/jobs/{job_id}").status_code == 401


def test_client_config_hands_the_shared_key_to_an_unauthenticated_caller(pro) -> None:
    """``GET /ui/client-config`` needs no credential. Does it return the key?"""
    response = _client(None).get("/ui/client-config")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body.get("local_api_key") == SHARED_ENV_KEY, (
        "expected the documented loopback behaviour; got "
        f"local_api_key={body.get('local_api_key')!r}"
    )


def test_academic_install_has_one_api_identity_for_everyone(academic) -> None:
    job_id = _submit_with_shared_key(academic)
    assert _client(SHARED_ENV_KEY).get(f"/jobs/{job_id}").status_code == 200


# --------------------------------------------------------------------------
# 7. The one bundle a user can send off the machine: the problem report.
#
# ``report_routes`` posts a log tail to the configured report URL. The log lines
# the pipeline writes carry ligand names (``Docking <name> -> <target>``), and a
# shared install's log is shared, so what the redactor does to those names
# decides whether one user's compounds can leave inside another user's report.
# --------------------------------------------------------------------------

# The first six shapes are not invented: they are the distinct message shapes
# that carry a ligand name in the live Pro install's own station log
# (C:/Users/Admin/AreneDocking/Pro/workspaces/Coumarin_CA_FXI/logs/docking_pro.log,
# 575 KB, 572 such lines, all 13 of that station's ligand names present), with
# the names replaced by the canary. Two of them come from PLIP's logger, not the
# app's, and carry the name inside a /tmp path.
LOG_SHAPES = [
    f"2026-08-29 16:02:58 | INFO     | docking_pro.pipeline.analysis | [-] PLIP profile saved for {CANARY_NAME}_prot_2 (score=-8.4)",
    f"2026-08-29 16:02:58 | INFO     | plip.structure.preparation | [-] protonated structure written to /tmp/temp_{CANARY_NAME}_prot_2_FXIa_FXIa_complex_protonated.pdb",
    f"2026-08-29 16:02:58 | WARNING  | docking_pro.chemistry.protonation | [-] Physiological protonation skipped for {CANARY_NAME}: dimorphite-dl is not installed. Rebuild the Docker image with ./start.sh --build",
    f"2026-08-29 14:13:43 | INFO     | docking_pro.pipeline.gnina_engine | [run_20260829_141343] GNINA docking {CANARY_NAME}_prot_2 -> FXIa (cnn_scoring=rescore)",
    f"2026-08-29 14:13:43 | INFO     | docking_pro.pipeline.ligand_prep | [-] Prepared {CANARY_NAME} for docking",
    f"2026-08-29 14:13:43 | INFO     | docking_pro.pipeline.protein_prep | [-] Downloading PDB 6WV3 from RCSB",
    f"2026-12-29 15:00:00 | DEBUG    | docking_pro.pipeline.docking_engine | [-] Docking {CANARY_NAME} -> VKORC1",
    f"2026-12-29 15:00:01 | ERROR    | docking_pro.pipeline.docking_engine | [-] Docking failed for {CANARY_NAME}: Vina returned 1",
    f"2026-12-29 15:00:02 | INFO     | docking_pro.pipeline.covalent_engine | [-] Covalent docking {CANARY_NAME} -> VKORC1 (CYS43)",
    f"2026-12-29 15:00:03 | INFO     | docking_pro.pipeline.covalent_prep | [-] Using cached covalent PDBQT for {CANARY_NAME}",
    f"2026-12-29 15:00:04 | WARNING  | docking_pro.chemistry.scaffolds | [-] Scaffold assignment failed for a SMILES: {CANARY_SMILES}",
]


def _name_map_for(station_id: str, ligand_stems: list[str]) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Build the report's name map the way the product does, for one station."""
    from docking_pro.api.report_routes import build_name_map, local_names
    from docking_pro.paths import rel, set_active_station

    set_active_station(station_id)
    try:
        for directory, suffix in ((rel("pdbqt_ligands"), ".pdbqt"), (rel("ligands"), ".sdf")):
            directory.mkdir(parents=True, exist_ok=True)
            for stem in ligand_stems:
                (directory / f"{stem}{suffix}").write_text("x", encoding="utf-8")
        discovered = local_names()
        return build_name_map(discovered), discovered
    finally:
        set_active_station(None)


def _bundle_chain(line: str, name_map: dict[str, str]) -> str:
    """The three steps ``log_tail`` applies, in its order, to one line."""
    from docking_pro.api.product_routes import scrub
    from docking_pro.api.report_routes import pseudonymise
    from docking_pro.shared.diagnostics import redact_log_text

    return pseudonymise(scrub(redact_log_text(line), 2000), name_map)


def test_local_names_discovers_a_stations_ligand_files(split) -> None:
    """Control: the discovery step can find a ligand file that is there."""
    _name_map, discovered = _name_map_for(split["station_b"], [CANARY_NAME])
    assert CANARY_NAME in discovered["ligand"], discovered["ligand"]


def test_report_bundle_hides_a_compound_name_it_knows(split) -> None:
    """The product's promise, over the shapes this install's log really holds."""
    name_map, _ = _name_map_for(split["station_b"], [CANARY_NAME, f"{CANARY_NAME}_prot_2"])
    survived = []
    for line in LOG_SHAPES:
        out = _bundle_chain(line, name_map)
        print(f"  IN : {line}")
        print(f"  OUT: {out}")
        if CANARY_NAME.lower() in out.lower() or CANARY_SMILES in out:
            survived.append(out)
    assert not survived, f"a known compound name left the bundle in the clear: {survived}"


@pytest.mark.xfail(
    strict=True,
    reason=(
        "FINDING F1 (2026-12-29): the report bundle pseudonymises by globbing the "
        "station's ligand artefacts, so a name whose file is gone is never mapped and "
        "leaves verbatim. NARROWED, NOT CLOSED (2026-12-29): local_names() now also "
        "reads results/docked_poses and runs/<id>/docked_poses, so a ligand whose "
        "input was deleted after it docked IS recovered -- the common real case. This "
        "fixture deletes the input AND writes no pose output, so nothing on disk "
        "records the name and no discovery-based scheme can recover it. Closing it "
        "fully means not relying on disk discovery at all, which is a different "
        "mechanism and the owner's call. strict=True: when this starts passing the "
        "finding is fixed and the marker must go. "
        "docs/reviews/sec-isolation-2026-12-29/FINDINGS.md"
    ),
)
def test_report_bundle_and_a_compound_whose_file_is_gone(split) -> None:
    """The boundary of the promise: discovery reads the disk, the log is a tail.

    ``local_names`` lists ligands by globbing ``pdbqt_ligands/`` and
    ``ligands/``; the log tail can name a compound from an earlier run whose
    files have since been archived or cleaned up. Recorded either way -- this
    test asserts what happens, it does not assume a leak.
    """
    name_map, discovered = _name_map_for(split["station_b"], [])
    assert CANARY_NAME not in discovered["ligand"]
    leaked = []
    for line in LOG_SHAPES:
        out = _bundle_chain(line, name_map)
        print(f"  OUT: {out}")
        if CANARY_NAME.lower() in out.lower():
            leaked.append(out)
    print(f"GONE-FILE LEAK COUNT: {len(leaked)} of {len(LOG_SHAPES)}")
    assert not leaked, (
        "a compound named in the log but no longer on disk leaves the machine "
        f"in the clear ({len(leaked)} of {len(LOG_SHAPES)} shapes): {leaked}"
    )


@pytest.mark.xfail(
    strict=True,
    reason=(
        "FINDING F2 (2026-12-29): names shorter than three characters are dropped "
        "by the len(n) >= 3 floor in local_names(), so a compound named J8 is "
        "never mapped and leaves the bundle verbatim. STILL OPEN BY DECISION "
        "(owner, 2026-12-29): a boundary-matched fix was written and dropped "
        "because it breaks test_local_names_ignores_names_too_short_to_be_"
        "identifying and would rewrite two-letter words in the user's own prose. "
        "No live name reaches the floor (shortest stem on the install is four), "
        "so there is no field trigger. strict=True: when this starts passing the "
        "finding is fixed and the marker must go. "
        "docs/reviews/sec-isolation-2026-12-29/FINDINGS.md"
    ),
)
def test_report_bundle_and_a_two_character_compound_name(split) -> None:
    """``local_names`` drops any name shorter than three characters.

    The floor applies to ligands, receptors and stations alike. CORRECTED
    2026-12-29: the earlier wording here said the live Pro install has artefacts
    named ``J8_*`` so short names "are not hypothetical", which is false. The
    live names are ``J8_R`` and ``J8_S`` -- four characters -- and the shortest
    ligand stem in any live station is four, so NO live name reaches the floor.
    A two-character name is untested here, not observed in the field.
    """
    short = "J8"
    name_map, discovered = _name_map_for(split["station_b"], [short])
    # This line used to assert `short not in discovered["ligand"]` with the message
    # "expected the <3 char filter to drop it", which pinned the defect rather than
    # the promise. It is not asserted the other way either: that would pin
    # DISCOVERY as the mechanism, and F1's eventual fix may well not use discovery
    # at all -- at which point a correct fix would fail a test whose promise still
    # holds. The promise is the next assertion. (local_6fc37577, 2026-12-29.)
    print(f"  discovered as a ligand: {short in discovered['ligand']}")
    line = f"2026-08-29 14:13:43 | INFO     | docking_pro.pipeline.gnina_engine | [-] GNINA docking {short} -> FXIa"
    out = _bundle_chain(line, name_map)
    print(f"  OUT: {out}")
    assert short not in out, f"a two-character compound name survives the bundle: {out!r}"


def test_red_control_bundle_chain_leaves_ordinary_text(split) -> None:
    """The assertions above mean nothing if the chain empties every line."""
    name_map, _ = _name_map_for(split["station_b"], [CANARY_NAME])
    ordinary = "2026-12-29 15:00:05 | INFO     | docking_pro.api.server | [-] API server started"
    out = _bundle_chain(ordinary, name_map)
    assert "API server started" in out, (
        f"the chain dropped an ordinary line, so the tests above prove nothing: {out!r}"
    )


def test_redact_log_text_alone_does_not_hide_a_compound_name(split) -> None:
    """Which of the three steps is load-bearing, so a fix lands in the right one.

    ``redact_log_text`` handles paths and labelled SMILES; the compound *name*
    is pseudonymisation's job. Pinning that here keeps a later fix from being
    aimed at the wrong function.
    """
    from docking_pro.shared.diagnostics import redact_log_text

    line = f"2026-08-29 16:02:58 | INFO     | docking_pro.pipeline.analysis | [-] PLIP profile saved for {CANARY_NAME}_prot_2 (score=-8.4)"
    assert CANARY_NAME in redact_log_text(line)


def test_path_redaction_covers_the_third_party_logger_shape(split) -> None:
    """PLIP writes the compound name inside a /tmp path; step 2 should take it."""
    from docking_pro.shared.diagnostics import redact_log_text

    line = f"2026-08-29 16:02:58 | INFO     | plip.structure.preparation | [-] protonated structure written to /tmp/temp_{CANARY_NAME}_prot_2_FXIa_FXIa_complex_protonated.pdb"
    out = redact_log_text(line)
    print(f"  OUT: {out}")
    assert CANARY_NAME not in out, f"the /tmp path survived path redaction: {out!r}"


def test_station_route_surface_does_not_depend_on_ui_mode(split, monkeypatch) -> None:
    """Does the station-scoped attack surface change with DOCKING_PRO_UI?

    The first run of this probe built a 17-route app with the UI left unset and
    a 178-route one is what the live container serves, so the two modes are
    worth comparing rather than assuming. If they differ, every static audit of
    "which routes exist" has to name the mode it was taken in.
    """
    from docking_pro.api import server

    counts = {}
    for mode in ("streamlit", "react"):
        monkeypatch.setenv("DOCKING_PRO_UI", mode)
        app = server.create_app()
        counts[mode] = {
            "all": len({getattr(r, "path", "") for r in _all_routes(app)}),
            "station": len(_station_routes(app)),
        }
    print(f"  route counts by ui mode: {counts}")
    assert counts["streamlit"] == counts["react"], (
        f"the route surface depends on the UI mode: {counts}"
    )


# --------------------------------------------------------------------------
# 7. Cross-station containment inside one route's helper.
#
# The sweep in section 3 asks whether A is refused on B's station. It cannot
# see the other half: whether a handler A is legitimately authorised for
# composes a path that reaches B's data. ``local_names()`` goes through
# ``rel()``, which is station-scoped and raises ``UnsafePathError`` rather than
# resolving into a neighbour -- but nothing asserted that, and a draft fix for
# F1 that looped over every station directory went around ``rel()`` entirely.
# Caught by a NameError rather than by a test, which is why this exists.
# --------------------------------------------------------------------------

A_CANARY = "canary_a_station_4c1d"
B_CANARY = "canary_b_station_9e2f"


def _all_station_ligand_stems(station_id: str) -> list[str]:
    """Every ligand stem under every station, the way a draft fix collected them.

    Deliberately bypasses ``rel()`` the way the draft did, so the red control
    below can show this probe is able to see a cross-station name at all.
    """
    from docking_pro.paths import rel, set_active_station

    set_active_station(station_id)
    try:
        workspaces = rel("pdbqt_ligands").parents[1]
    finally:
        set_active_station(None)
    return sorted({p.stem for p in workspaces.glob("*/pdbqt_ligands/*.pdbqt")})


def test_report_name_map_for_one_station_holds_no_other_stations_compounds(split) -> None:
    """A bundle built for A must not learn B's compound names."""
    map_a, found_a = _name_map_for(split["station_a"], [A_CANARY])
    map_b, found_b = _name_map_for(split["station_b"], [B_CANARY])

    # Positive arm first: discovery has to work, or "no foreign name" is empty.
    assert A_CANARY in found_a["ligand"], "A's own compound was not discovered"
    assert B_CANARY in found_b["ligand"], "B's own compound was not discovered"

    print(f"  A ligand names   : {found_a['ligand']}")
    print(f"  A station names  : {found_a['station']}")

    assert B_CANARY not in found_a["ligand"], "station A's name map learned B's compound"
    assert A_CANARY not in found_b["ligand"], "station B's name map learned A's compound"
    assert not any(B_CANARY in key for key in map_a), (
        "B's compound is a key in A's name map, which the preview shows to A's user"
    )


def test_red_control_a_cross_station_scan_is_visible_to_this_probe(split) -> None:
    """Without this, "no foreign name" could mean the probe cannot see one.

    Collects stems the way the draft fix did. B's canary must appear, proving
    the test above is asserting containment rather than an empty directory.
    """
    _name_map_for(split["station_a"], [A_CANARY])
    _name_map_for(split["station_b"], [B_CANARY])
    stems = _all_station_ligand_stems(split["station_a"])
    print(f"  stems visible to an all-station scan: {stems}")
    assert A_CANARY in stems
    assert B_CANARY in stems, (
        "the all-station scan cannot see B's compound, so the containment test "
        "above proves nothing -- fix this probe before trusting it"
    )


@pytest.mark.xfail(
    strict=True,
    reason=(
        "FINDING F3 (2026-12-29): POST /ui/product/report/preview is not "
        "station-scoped and returns the name map in its body, so any "
        "authenticated caller gets every station's name regardless of grants. "
        "Observed: name_map keys ['StationA', 'StationB'] for a caller granted "
        "StationA alone. strict=True: when this starts passing the finding is "
        "fixed and the marker must go. "
        "docs/reviews/sec-isolation-2026-12-29/FINDINGS.md"
    ),
)
def test_report_preview_does_not_name_every_station_to_any_caller(split) -> None:
    """``POST /ui/product/report/preview`` returns the name map in its body.

    Verified on ``origin/main`` rather than assumed:

    * ``_auth(x_api_key)`` takes no station and does no station authorisation --
      it resolves the caller and checks RUN_JOBS. ``ReportIn`` has no
      ``station_id`` field either, so the route is not station-scoped at all.
    * ``_station_names()`` reads ``get_project_root() / "workspaces"``, not
      ``rel()``, so it lists every station whatever the active one is.
    * ``preview_report`` returns ``"name_map": name_map`` in the response body.
      ``send_report`` discards it (``payload, _ = build_report_payload(body)``),
      so this is a local, in-product disclosure and not egress.

    A chemist granted StationA alone therefore learns that StationB exists and
    what it is called, and on the live install a station name carries a chemical
    series and a target apiece (``Coumarin_2OMe_VKOR``, ``WJ_Gnina``).
    """
    client = _client(split["key_a"])
    response = client.post("/ui/product/report/preview", json={"user_text": "probe"})
    assert response.status_code == 200, response.text
    name_map = response.json()["name_map"]
    print(f"  preview name_map keys: {sorted(name_map)}")

    # Positive arm: the map has to carry the caller's own station, or "B is
    # absent" would just mean the map is empty for an unrelated reason.
    assert split["station_a"] in name_map, (
        "the caller's own station is not in the map, so this test cannot tell "
        "containment from an empty map -- fix the probe before trusting it"
    )
    assert split["station_b"] not in name_map, (
        "the preview response names a station this caller holds no grant for"
    )
