"""The WSL `serve` script and docker-compose must pass the same environment.

Route B (docs/INSTALL_ROUTE_B_PLAN.md, step 3) gives the product a second way
to start: `scripts/wsl/serve.sh` inside an imported WSL distro, with no Docker.
Two ways to start one product is two chances to disagree, and the disagreement
that matters is *which environment variables reach the API*: a lab on WSL with
`DOCKING_PRO_API_REQUIRE_KEY` quietly unset, or with the tier variable
reaching the app when Docker never passed it, behaves differently from every
other install and nobody finds out until support does.

So these tests hold the two in step, and they are written to fail loudly when
either side gains or loses a name:

  * the name sets must be equal, and the failure names what each side has
    that the other does not;
  * `${NAME:-default}` defaults must be equal;
  * compose's literal values must be equal, except the one documented
    difference (the listen address, see ``DOCUMENTED_VALUE_DIFFERENCES``);
  * the memory cap and the run user must match compose's;
  * and `serve --print-env` is actually *run*, so the comparison is against
    what the script does, not against what it says in a comment.

Not covered on purpose: the `docking-pro` Streamlit rollback service. The WSL
route does not ship it (the plan's runtime is the FastAPI ship path only).
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from _bash import require_posix_bash

ROOT = Path(__file__).resolve().parents[1]
SERVE = ROOT / "scripts" / "wsl" / "serve.sh"
COMPOSE = {
    "cpu": ROOT / "docker-compose.customer.yml",
    "gpu": ROOT / "docker-compose.customer.gpu.yml",
}
SERVICE = "docking-pro-api"
EDITIONS = ("cpu", "gpu")

# The listen address is the only value the two sides are allowed to disagree
# on: compose needs 0.0.0.0 because Docker publishes the port from outside the
# container (the host mapping is 127.0.0.1-only), while in WSL Windows reaches
# the loopback listener directly, so 0.0.0.0 would only widen the socket.
DOCUMENTED_VALUE_DIFFERENCES = {"DOCKING_PRO_API_BIND": ("0.0.0.0", "127.0.0.1")}

# Names serve adds that compose has no need of. Under Docker the NVIDIA
# Container Toolkit injects the driver libraries; under WSL the Windows driver
# puts libcuda in /usr/lib/wsl/lib and nothing else adds it to the loader path.
EDITION_ADDITIONS = {"cpu": {}, "gpu": {"LD_LIBRARY_PATH": "/usr/lib/wsl/lib"}}

SUBSTITUTION = re.compile(r"^\$\{(?P<ref>[A-Za-z_][A-Za-z0-9_]*):-(?P<default>.*)\}$")


# --------------------------------------------------------------- parsing ----
def _compose_service(edition: str) -> dict:
    data = yaml.safe_load(COMPOSE[edition].read_text(encoding="utf-8"))
    return data["services"][SERVICE]


def compose_env(edition: str) -> tuple[dict[str, str], dict[str, str]]:
    """(literal values, ``${NAME:-default}`` defaults) for the API service."""
    literal: dict[str, str] = {}
    defaults: dict[str, str] = {}
    for entry in _compose_service(edition)["environment"]:
        name, _, raw = str(entry).partition("=")
        match = SUBSTITUTION.match(raw)
        if match is None:
            literal[name] = raw
        else:
            assert match.group("ref") == name, (
                f"{COMPOSE[edition].name}: {name} is taken from ${{{match.group('ref')}}}; "
                "serve.sh assumes the .env name and the container name are the same"
            )
            defaults[name] = match.group("default")
    return literal, defaults


def _block(name: str, text: str) -> dict[str, str]:
    match = re.search(rf"^{name}='\n(?P<body>.*?)^'$", text, re.MULTILINE | re.DOTALL)
    assert match is not None, f"{SERVE.name} has no {name}=' ... ' block"
    out: dict[str, str] = {}
    for line in match.group("body").splitlines():
        if not line.strip():
            continue
        key, _, value = line.partition("=")
        out[key.strip()] = value
    return out


def _scalar(name: str, text: str) -> str:
    match = re.search(rf"^{name}=(?P<value>\S+)$", text, re.MULTILINE)
    assert match is not None, f"{SERVE.name} has no {name}= line"
    return match.group("value")


def serve_source() -> str:
    return SERVE.read_text(encoding="utf-8")


def serve_env(edition: str) -> tuple[dict[str, str], dict[str, str]]:
    """(fixed values, allowlist defaults) as serve.sh would apply them."""
    text = serve_source()
    fixed = _block("ARENE_FIXED_ENV", text)
    allow = _block("ARENE_ALLOWLIST", text)
    if edition == "gpu":
        allow.update(_block("ARENE_GPU_ALLOWLIST_OVERRIDES", text))
    return fixed, allow


def serve_memory_max(edition: str) -> str:
    return _scalar(f"ARENE_MEMORY_MAX_{edition.upper()}", serve_source())


def _named(names) -> str:
    return ", ".join(sorted(names)) or "(none)"


# ------------------------------------------------- guards against vacuity ----
# A parity test that parses nothing passes everything. These two run first.
@pytest.mark.parametrize("edition", EDITIONS)
def test_compose_environment_parses(edition: str) -> None:
    literal, defaults = compose_env(edition)
    assert len(literal) + len(defaults) >= 20, "compose environment list did not parse"
    assert "DOCKING_PRO_API_BIND" in literal
    assert "DOCKING_PRO_TIER" in defaults


def test_serve_parity_blocks_parse() -> None:
    fixed, allow = serve_env("cpu")
    assert len(fixed) >= 5, "ARENE_FIXED_ENV did not parse"
    assert len(allow) >= 20, "ARENE_ALLOWLIST did not parse"
    assert _block("ARENE_GPU_ALLOWLIST_OVERRIDES", serve_source())


# ------------------------------------------------------------- the lists ----
@pytest.mark.parametrize("edition", EDITIONS)
def test_env_names_match_compose(edition: str) -> None:
    literal, defaults = compose_env(edition)
    fixed, allow = serve_env(edition)
    compose_names = set(literal) | set(defaults)
    serve_names = set(fixed) | set(allow)
    only_compose = compose_names - serve_names
    only_serve = serve_names - compose_names
    assert not (only_compose or only_serve), (
        f"{COMPOSE[edition].name} and {SERVE.name} disagree on which variables reach "
        f"the API.\n  only in compose: {_named(only_compose)}"
        f"\n  only in serve.sh: {_named(only_serve)}\n"
        "Add it to the other side (ARENE_ALLOWLIST for a .env variable, "
        "ARENE_FIXED_ENV for one compose writes literally), or remove it from both."
    )


@pytest.mark.parametrize("edition", EDITIONS)
def test_allowlist_defaults_match_compose(edition: str) -> None:
    _, defaults = compose_env(edition)
    _, allow = serve_env(edition)
    differing = {
        name: (defaults[name], allow[name])
        for name in sorted(set(defaults) & set(allow))
        if defaults[name] != allow[name]
    }
    assert not differing, (
        f"default values differ between {COMPOSE[edition].name} and {SERVE.name} "
        f"(compose, serve): {differing}"
    )


@pytest.mark.parametrize("edition", EDITIONS)
def test_fixed_values_match_compose_except_documented(edition: str) -> None:
    literal, _ = compose_env(edition)
    fixed, _ = serve_env(edition)
    for name in sorted(set(literal) & set(fixed)):
        expected = DOCUMENTED_VALUE_DIFFERENCES.get(name)
        if expected is not None:
            assert (literal[name], fixed[name]) == expected, (
                f"{name} differs, but not the way the difference is documented: "
                f"compose={literal[name]!r} serve={fixed[name]!r}, documented {expected}"
            )
            continue
        assert literal[name] == fixed[name], (
            f"{name}: compose writes {literal[name]!r}, serve.sh writes {fixed[name]!r}. "
            "Either make them equal or add the difference, with its reason, to "
            "DOCUMENTED_VALUE_DIFFERENCES and to the header of serve.sh."
        )


def test_the_one_documented_difference_is_explained_in_serve() -> None:
    assert set(DOCUMENTED_VALUE_DIFFERENCES) == {"DOCKING_PRO_API_BIND"}
    text = serve_source()
    assert "DOCKING_PRO_API_BIND is 127.0.0.1 here, 0.0.0.0 in compose" in text, (
        "serve.sh must explain the one difference where a reader will meet it"
    )


def test_allowlist_and_fixed_do_not_overlap() -> None:
    for edition in EDITIONS:
        fixed, allow = serve_env(edition)
        overlap = set(fixed) & set(allow)
        assert not overlap, (
            f"{_named(overlap)} is both fixed and read from .env; a customer's .env "
            "would appear to change a value that serve.sh then overrides"
        )


@pytest.mark.parametrize("edition", EDITIONS)
def test_memory_cap_matches_compose_limit(edition: str) -> None:
    limit = _compose_service(edition)["deploy"]["resources"]["limits"]["memory"]
    assert serve_memory_max(edition) == limit, (
        f"{COMPOSE[edition].name} caps the API at {limit}; serve.sh caps it at "
        f"{serve_memory_max(edition)}. The WSL route has no compose to read the "
        "limit from, so the number is copied and has to be kept equal."
    )


@pytest.mark.parametrize("edition", EDITIONS)
def test_run_user_matches_compose_user_default(edition: str) -> None:
    user = str(_compose_service(edition)["user"])
    # user: "${DOCKING_PRO_UID:-1000}:${DOCKING_PRO_GID:-1000}" -- the separating
    # colon is not the only colon, so match the substitutions themselves.
    found = re.findall(r"\$\{[A-Za-z_][A-Za-z0-9_]*:-([^}]*)\}", user)
    assert len(found) == 2, f"cannot read the run user out of {user!r}"
    uid, gid = found
    text = serve_source()
    assert _scalar("ARENE_RUN_UID_DEFAULT", text) == uid
    assert _scalar("ARENE_RUN_GID_DEFAULT", text) == gid


# ------------------------------------------------------------- behaviour ----
def _run_serve(tmp_path: Path, *, edition: str = "cpu", env_file: str | None = None,
               image_env: str | None = None, extra_env: dict[str, str] | None = None,
               args: tuple[str, ...] = ("--print-env",),
               data_dirs: bool = False) -> subprocess.CompletedProcess[str]:
    bash = require_posix_bash()
    image_env_path = tmp_path / "image-env"
    image_env_path.write_text(
        "PATH=/opt/p2rank:/opt/venv/bin:/usr/bin\n"
        "BABEL_LIBDIR=/usr/lib/x86_64-linux-gnu/openbabel/3.1.1\n"
        # The image sets the wide bind itself; serve must still win.
        "DOCKING_PRO_API_BIND=0.0.0.0\n"
        if image_env is None
        else image_env,
        encoding="utf-8",
    )
    data_root = tmp_path / "data"
    data_root.mkdir(exist_ok=True)
    if data_dirs:
        for name in ("workspaces", "runs", "results", "config", "data", "backups"):
            (data_root / name).mkdir(exist_ok=True)
    env_path = tmp_path / ".env"
    if env_file is not None:
        env_path.write_bytes(env_file.encode("utf-8"))
    env = {
        **os.environ,
        "ARENE_EDITION": edition,
        "ARENE_IMAGE_ENV_FILE": image_env_path.as_posix(),
        "ARENE_ENV_FILE": env_path.as_posix(),
        "ARENE_DATA_ROOT": data_root.as_posix(),
        "ARENE_APP_ROOT": tmp_path.as_posix(),
        **(extra_env or {}),
    }
    return subprocess.run(
        [bash, SERVE.as_posix(), *args],
        capture_output=True, text=True, timeout=120, env=env,
    )


def _printed(result: subprocess.CompletedProcess[str]) -> dict[str, str]:
    assert result.returncode == 0, f"serve failed: {result.stderr}"
    out: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if "=" in line:
            name, _, value = line.partition("=")
            out[name] = value
    return out


@pytest.mark.parametrize("edition", EDITIONS)
def test_print_env_is_exactly_what_compose_would_pass(tmp_path: Path, edition: str) -> None:
    """The real check: run the script and compare against compose's own values.

    With no .env, compose's effective environment for the API is its literal
    values plus every ``${NAME:-default}`` default. serve, started the same
    way, must produce exactly that -- minus the documented bind difference and
    plus the edition's WSL-only additions.
    """
    literal, defaults = compose_env(edition)
    expected = {**defaults, **literal}
    for name, (_compose_value, serve_value) in DOCUMENTED_VALUE_DIFFERENCES.items():
        if name in expected:
            expected[name] = serve_value
    expected.update(EDITION_ADDITIONS[edition])

    printed = _printed(_run_serve(tmp_path, edition=edition))
    assert printed == expected, (
        "serve --print-env does not match the environment compose passes.\n"
        f"  missing: {_named(set(expected) - set(printed))}\n"
        f"  extra:   {_named(set(printed) - set(expected))}\n"
        f"  differing values: "
        f"{ {k: (expected[k], printed[k]) for k in set(expected) & set(printed) if expected[k] != printed[k]} }"
    )


def test_env_file_sets_allowlisted_names(tmp_path: Path) -> None:
    printed = _printed(_run_serve(
        tmp_path,
        env_file="DOCKING_PRO_TIER=pro\nDOCKING_PRO_API_REQUIRE_KEY=0\n",
    ))
    assert printed["DOCKING_PRO_TIER"] == "pro"
    assert printed["DOCKING_PRO_API_REQUIRE_KEY"] == "0"


def test_empty_value_in_env_file_takes_the_compose_default(tmp_path: Path) -> None:
    """``${NAME:-default}`` is unset *or empty*, which is what compose does."""
    printed = _printed(_run_serve(tmp_path, env_file="DOCKING_PRO_TIER=\n"))
    assert printed["DOCKING_PRO_TIER"] == "academic"


def test_env_file_cannot_change_a_fixed_value(tmp_path: Path) -> None:
    result = _run_serve(tmp_path, env_file=(
        "DOCKING_PRO_API_BIND=0.0.0.0\n"
        "DOCKING_PRO_DEPLOY=dev\n"
        "DOCKING_PRO_ROOT=/elsewhere\n"
    ))
    printed = _printed(result)
    assert printed["DOCKING_PRO_API_BIND"] == "127.0.0.1"
    assert printed["DOCKING_PRO_DEPLOY"] == "customer"
    assert printed["DOCKING_PRO_ROOT"] == "/app"
    assert "ignored" in result.stderr, "serve should say what it ignored"


def test_image_env_cannot_change_a_fixed_value(tmp_path: Path) -> None:
    """The image's own ENV has DOCKING_PRO_API_BIND=0.0.0.0 in it."""
    printed = _printed(_run_serve(tmp_path))
    assert printed["DOCKING_PRO_API_BIND"] == "127.0.0.1"


def test_inherited_environment_is_ignored(tmp_path: Path) -> None:
    """Only .env decides, so how the desktop was launched cannot change a tier."""
    printed = _printed(_run_serve(
        tmp_path, extra_env={"DOCKING_PRO_TIER": "enterprise", "DOCKING_PRO_API_KEY": "leaked"}
    ))
    assert printed["DOCKING_PRO_TIER"] == "academic"
    assert printed["DOCKING_PRO_API_KEY"] == ""


def test_crlf_and_quoted_values_are_read(tmp_path: Path) -> None:
    """A .env edited in Notepad has CRLF endings (spike finding 4)."""
    printed = _printed(_run_serve(
        tmp_path,
        env_file='DOCKING_PRO_TIER=pro\r\nDOCKING_PRO_API_KEY="k e y"\r\n',
    ))
    assert printed["DOCKING_PRO_TIER"] == "pro"
    assert printed["DOCKING_PRO_API_KEY"] == "k e y"


def test_a_notepad_byte_order_mark_does_not_hide_the_first_variable(tmp_path: Path) -> None:
    """Notepad writes a UTF-8 BOM; without stripping it the first line is lost."""
    printed = _printed(_run_serve(
        tmp_path,
        env_file="\ufeffDOCKING_PRO_LICENSE_KEY=AREN-TEST\r\nDOCKING_PRO_TIER=pro\r\n",
    ))
    assert printed["DOCKING_PRO_LICENSE_KEY"] == "AREN-TEST"
    assert printed["DOCKING_PRO_TIER"] == "pro"


def test_missing_image_env_file_is_E1022(tmp_path: Path) -> None:
    bash = require_posix_bash()
    result = subprocess.run(
        [bash, SERVE.as_posix(), "--print-env"],
        capture_output=True, text=True, timeout=120,
        env={**os.environ, "ARENE_IMAGE_ENV_FILE": (tmp_path / "nope").as_posix()},
    )
    assert result.returncode == 1
    assert "E1022" in result.stderr


def test_missing_data_directory_is_E1024(tmp_path: Path) -> None:
    result = _run_serve(tmp_path, args=(), data_dirs=False)
    assert result.returncode == 1
    assert "E1024" in result.stderr
    assert "workspaces" in result.stderr


def test_error_titles_match_the_catalogue() -> None:
    import json

    catalogue = json.loads(
        (ROOT / "src" / "docking_pro" / "errors" / "catalogue.json").read_text(encoding="utf-8")
    )["codes"]
    found = dict(re.findall(r"^ARENE_CODE_(E\d{4})='([^']*)'$", serve_source(), re.MULTILINE))
    assert found, "serve.sh declares no error codes"
    for code, title in found.items():
        assert code in catalogue, f"serve.sh raises {code}, which is not in the catalogue"
        assert title == catalogue[code]["title"], (
            f"{code}: serve.sh says {title!r}, the catalogue says "
            f"{catalogue[code]['title']!r}"
        )


# ------------------------------------------------- the data it writes to ----
# The second way the two routes can drift apart: compose gains a bind mount and
# the WSL route keeps writing that directory inside the distro, where the next
# upgrade deletes it (FOLLOWUP-02). The extra one is deliberate.
SETUP = ROOT / "scripts" / "wsl" / "distro-setup.sh"
INIT_DATA = ROOT / "scripts" / "wsl" / "init-data.sh"
DIRS_ONLY_ON_THE_WSL_ROUTE = {"backups"}


def _data_dirs(path: Path) -> set[str]:
    text = path.read_text(encoding="utf-8")
    match = re.search(
        r'^ARENE_DATA_DIRS="(?:\$\{ARENE_DATA_DIRS:-)?(?P<dirs>[a-z ]+)\}?"$',
        text, re.MULTILINE,
    )
    assert match is not None, f"{path.name} has no ARENE_DATA_DIRS line"
    return set(match.group("dirs").split())


def _compose_mounts(edition: str) -> set[str]:
    mounts = set()
    for volume in _compose_service(edition)["volumes"]:
        host, _, container = str(volume).partition(":")
        assert container.startswith("/app/"), f"unexpected mount {volume}"
        assert host == f".{container[len('/app'):]}", f"unexpected mount {volume}"
        mounts.add(container[len("/app/"):])
    return mounts


@pytest.mark.parametrize("edition", EDITIONS)
def test_data_directories_match_compose_volumes(edition: str) -> None:
    mounts = _compose_mounts(edition)
    assert len(mounts) >= 5, "compose volumes did not parse"
    dirs = _data_dirs(SERVE)
    missing = mounts - dirs
    extra = dirs - mounts
    assert not missing, (
        f"{_named(missing)} is bind-mounted by {COMPOSE[edition].name} but not kept "
        f"outside the distro by {SERVE.name}; an upgrade swaps the distro and would "
        "delete it"
    )
    assert extra == DIRS_ONLY_ON_THE_WSL_ROUTE, (
        f"{SERVE.name} keeps {_named(extra)} outside the distro, but compose does not "
        f"mount it. Only {_named(DIRS_ONLY_ON_THE_WSL_ROUTE)} is meant to differ "
        "(FOLLOWUP-02: API backups written inside the container are lost on upgrade)."
    )


def test_serve_and_distro_setup_agree_on_the_data_directories() -> None:
    assert _data_dirs(SERVE) == _data_dirs(SETUP) == _data_dirs(INIT_DATA), (
        "serve.sh checks one set of directories, distro-setup.sh links another and "
        "init-data.sh creates a third"
    )


def test_wsl_conf_keeps_the_windows_path_out() -> None:
    """With Windows PATH appended, a lab's own vina.exe can win shutil.which."""
    text = SETUP.read_text(encoding="utf-8")
    assert "appendWindowsPath=false" in text
    assert "systemd=false" in text
    assert "default=arene" in text


def test_the_wsl_scripts_have_unix_line_endings() -> None:
    """A CRLF serve.sh does not run inside the distro at all.

    It fails with ``$'\r': command not found`` and ``set: pipefail: invalid
    option name`` -- seen for real while this was being written, after a
    Windows editor rewrote the file. .gitattributes pins *.sh to LF, but not
    the Python checker beside them, and not a file someone adds later.
    """
    # Only the shell scripts: they are what runs inside the distro, and
    # .gitattributes pins *.sh to LF. check_rootfs.py runs on the build host,
    # where git checks .py out with CRLF on Windows, so it is left out.
    scripts = [p for p in sorted((ROOT / "scripts" / "wsl").iterdir())
               if p.is_file() and p.suffix in {"", ".sh"}]
    assert scripts, "scripts/wsl holds no shell scripts"
    for path in scripts:
        assert b"\r\n" not in path.read_bytes(), (
            f"{path.name} has CRLF line endings; it runs inside a Linux distro"
        )


# ------------------------------------------------------- status and stop ----
# What the desktop calls before it starts or terminates a distro. Linux only:
# they read /proc, which is where serve runs.
needs_proc = pytest.mark.skipif(not Path("/proc/self/cmdline").exists(), reason="needs /proc")


def _control(tmp_path: Path, action: str, grace: str = "10") -> subprocess.CompletedProcess:
    return subprocess.run(
        [require_posix_bash(), SERVE.as_posix(), action],
        capture_output=True, text=True, timeout=60,
        env={**os.environ, "ARENE_PID_FILE": (tmp_path / "pid").as_posix(), "ARENE_STOP_GRACE": grace},
    )


def _pretend_api(tmp_path: Path, body: str, name: str = "docking_pro.api.server") -> subprocess.Popen:
    """A process whose command line looks like the API's, and its pid file."""
    ready = tmp_path / "ready"
    child = subprocess.Popen(
        [require_posix_bash(), "-c", f"{body}; : > {ready.as_posix()}; while :; do sleep 0.1; done", name]
    )
    for _ in range(100):
        if ready.exists():
            break
        __import__("time").sleep(0.05)
    (tmp_path / "pid").write_text(f"{child.pid}\n", encoding="utf-8")
    return child


@needs_proc
def test_status_and_stop_with_nothing_running(tmp_path: Path) -> None:
    assert _control(tmp_path, "--status").returncode == 3
    assert _control(tmp_path, "--stop").returncode == 0


@needs_proc
@pytest.mark.parametrize("body,killed", [(":", False), ("trap '' TERM", True)])
def test_stop_asks_first_and_kills_only_when_ignored(tmp_path: Path, body: str, killed: bool) -> None:
    import threading

    child = _pretend_api(tmp_path, body)
    try:
        assert _control(tmp_path, "--status").returncode == 0
        # Reap it as it dies, or it stays in /proc as a zombie of this test.
        threading.Thread(target=child.wait, daemon=True).start()
        result = _control(tmp_path, "--stop", grace="1")
        assert result.returncode == 0
        assert ("killing it" in result.stderr) is killed, result.stderr
        child.wait(timeout=10)
        assert _control(tmp_path, "--status").returncode == 3
    finally:
        child.kill()


@needs_proc
def test_a_reused_pid_is_neither_reported_nor_killed(tmp_path: Path) -> None:
    child = _pretend_api(tmp_path, ":", name="somebody-elses-program")
    try:
        assert _control(tmp_path, "--status").returncode == 3
        assert _control(tmp_path, "--stop").returncode == 0
        assert child.poll() is None, "stopped a process that is not the API"
    finally:
        child.kill()
        child.wait()
