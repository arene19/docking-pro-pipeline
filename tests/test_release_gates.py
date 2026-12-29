"""Release gates test what ships (review 16#3, 16#4).

- 16#3: scripts/publish-image.sh runs scripts/smoke-test-image.sh on the image
  it built (its own code, no source mounts, customer-env boot) before docker
  save / push, and CI runs the same gate on a customer-mode build.
- 16#4: scripts/verify-release.sh runs the full suite through the
  docking-pro-api service (not the profile-gated Streamlit service), checks a
  running customer stack's image, and no longer passes on the 4-file offline
  subset unless --allow-subset is given.

Behavioural tests run the real scripts with a fake ``docker`` on PATH (POSIX).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
PYTHON3 = shutil.which("python3")
POSIX = sys.platform != "win32" and shutil.which("bash") is not None and PYTHON3 is not None
posix_only = pytest.mark.skipif(not POSIX, reason="needs bash and python3 (Linux/macOS)")

# Records every call; answers what the release scripts ask.
FAKE_DOCKER = r"""#!/bin/sh
printf '%s\n' "$*" >> "${FAKE_DOCKER_LOG}"
case "$1" in
  info) [ "${FAKE_DOCKER_DOWN:-0}" = "1" ] && exit 1; exit 0 ;;
  image) exit 0 ;;
  build|save|tag|push) exit 0 ;;
  run)
    [ "$2" = "-d" ] && { echo "c0ffee000001"; exit 0; }
    case "$*" in
      *pytest*) [ "${FAKE_SMOKE_PYTEST_FAIL:-0}" = "1" ] && { echo "fake: 1 failed" >&2; exit 1; }; exit 0 ;;
      *docking_pro_build_mode*) [ "${FAKE_NOT_CUSTOMER_BUILD:-0}" = "1" ] && { echo "build mode is dev"; exit 1; }; exit 0 ;;
    esac
    exit 0 ;;
  inspect)
    case "$*" in
      *State.Running*) echo true ;;
      *Config.Image*) echo "${FAKE_CUSTOMER_IMAGE:-docking-pro:9.9.9}" ;;
    esac
    exit 0 ;;
  exec)
    case "$*" in *printenv*) echo customer ;; esac
    exit 0 ;;
  rm|logs) exit 0 ;;
  compose)
    case "$*" in
      *"docker-compose.customer.yml ps -q docking-pro-api"*)
        [ -n "${FAKE_CUSTOMER_API:-}" ] && echo "${FAKE_CUSTOMER_API}" ;;
    esac
    exit 0 ;;
esac
exit 0
"""


def _exe(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def _fake_bin(tmp_path: Path) -> Path:
    fake = tmp_path / "fakebin"
    _exe(fake / "docker", FAKE_DOCKER)
    # python3 without RDKit, so verify-release cannot fall back to a local run.
    _exe(
        fake / "python3",
        f'#!/bin/sh\ncase "$*" in *rdkit*) exit 1 ;; esac\nexec "{PYTHON3}" "$@"\n',
    )
    _exe(fake / "sleep", "#!/bin/sh\nexit 0\n")
    return fake


def _env(tmp_path: Path, fake: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("DOCKING_PRO")}
    env["PATH"] = f"{fake}:/usr/bin:/bin"
    env["HOME"] = str(tmp_path)
    env["FAKE_DOCKER_LOG"] = str(tmp_path / "docker.log")
    env["DOCKING_PRO_DEV"] = "1"
    env["SKIP_WEB_BUILD"] = "1"
    env.update(extra)
    return env


def _calls(tmp_path: Path) -> list[str]:
    log = tmp_path / "docker.log"
    return log.read_text(encoding="utf-8").splitlines() if log.is_file() else []


def _tree(tmp_path: Path) -> Path:
    """A minimal vendor checkout: the real release scripts plus the files they look for."""
    tree = tmp_path / "repo"
    (tree / "scripts" / "lib").mkdir(parents=True)
    (tree / "tests").mkdir()
    (tree / "tests" / "test_placeholder.py").write_text("def test_ok():\n    pass\n", encoding="utf-8")
    (tree / "VERSION").write_text("9.9.9\n", encoding="utf-8")
    # The Dockerfiles COPY web/dist, so publish-image.sh now gates on it. These
    # tests are about the smoke gate, not the web build, so they ship a bundle
    # and set SKIP_WEB_BUILD=1; the web-build gate has its own tests below.
    (tree / "web" / "dist").mkdir(parents=True)
    (tree / "web" / "dist" / "index.html").write_text("<html>stub</html>\n", encoding="utf-8")
    (tree / "web" / "package.json").write_text('{"name":"web"}\n', encoding="utf-8")
    for rel in (
        "scripts/publish-image.sh",
        "scripts/smoke-test-image.sh",
        "scripts/verify-release.sh",
        "scripts/resolve-compose-file.py",
        "docker-compose.yml",
        "docker-compose.customer.yml",
    ):
        shutil.copy2(ROOT / rel, tree / rel)
    for rel in (
        "start.sh", "start.bat", ".env.example", "CUSTOMER_INSTALL.md",
        "desktop/src-tauri/src/lib.rs", "scripts/link-desktop-to-wsl.ps1",
        "start-desktop-dev.vbs", "scripts/lib/compose-file.sh",
    ):
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text("resolve-compose-file.py\n", encoding="utf-8")
    _exe(tree / "scripts" / "check_release_secrets.py", "import sys\nsys.exit(0)\n")
    _exe(
        tree / "scripts" / "verify-release-offline.sh",
        '#!/bin/sh\necho "OFFLINE SUBSET RAN" >> "${FAKE_DOCKER_LOG}"\n',
    )
    for rel in ("scripts/publish-image.sh", "scripts/smoke-test-image.sh", "scripts/verify-release.sh"):
        (tree / rel).chmod(0o755)
    return tree


def _run(tree: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", *args], cwd=tree, env=env, capture_output=True, text=True, check=False, timeout=120
    )


# ── The image's UI: web/dist is gitignored, so the build must make it ───────

FAKE_NODE = '#!/bin/sh\n[ "$1" = "--version" ] && echo "v%s"\nexit 0\n'
# Runs with cwd=<tree>/web, where `cd web && npm ci && npm run build` leaves it.
FAKE_NPM_BUILDS = (
    '#!/bin/sh\nprintf "npm %s\\n" "$*" >> "${FAKE_DOCKER_LOG}"\n'
    'if [ "$1" = "run" ]; then mkdir -p dist && echo "<html>built</html>" > dist/index.html; fi\nexit 0\n'
)
FAKE_NPM_BUILDS_NOTHING = '#!/bin/sh\nprintf "npm %s\\n" "$*" >> "${FAKE_DOCKER_LOG}"\nexit 0\n'


def _web_bin(tmp_path: Path, *, node: str = "22.22.1", npm: str = FAKE_NPM_BUILDS) -> Path:
    fake = _fake_bin(tmp_path)
    _exe(fake / "node", FAKE_NODE % node)
    _exe(fake / "npm", npm)
    return fake


@posix_only
def test_publish_image_builds_the_web_bundle_before_the_image(tmp_path: Path) -> None:
    """A fresh clone has no web/dist (it is gitignored), so the build must make one."""
    tree = _tree(tmp_path)
    shutil.rmtree(tree / "web" / "dist")
    env = _env(tmp_path, _web_bin(tmp_path), SKIP_WEB_BUILD="")
    result = _run(tree, env, "scripts/publish-image.sh")
    assert result.returncode == 0, result.stdout + result.stderr
    calls = _calls(tmp_path)
    install = next(i for i, c in enumerate(calls) if c == "npm ci")
    built = next(i for i, c in enumerate(calls) if c.startswith("npm run build"))
    image = next(i for i, c in enumerate(calls) if c.startswith(("build", "compose build")))
    assert install < built < image, calls
    assert (tree / "web" / "dist" / "index.html").is_file()


@posix_only
def test_publish_image_refuses_a_node_too_old_for_the_web_build(tmp_path: Path) -> None:
    """undici needs Node >= 22.19.0; on Node 20 the web build fails like a network fault."""
    tree = _tree(tmp_path)
    env = _env(tmp_path, _web_bin(tmp_path, node="20.11.0"), SKIP_WEB_BUILD="")
    result = _run(tree, env, "scripts/publish-image.sh")
    assert result.returncode != 0
    assert "22.19.0" in result.stderr, result.stderr
    assert not any(c.startswith(("build", "compose build", "save", "push")) for c in _calls(tmp_path))


@posix_only
def test_publish_image_refuses_to_skip_the_web_build_with_no_bundle(tmp_path: Path) -> None:
    """SKIP_WEB_BUILD must not ship an image with no UI in it at all."""
    tree = _tree(tmp_path)
    shutil.rmtree(tree / "web" / "dist")
    env = _env(tmp_path, _web_bin(tmp_path), SKIP_WEB_BUILD="1")
    result = _run(tree, env, "scripts/publish-image.sh")
    assert result.returncode != 0
    assert "web/dist/index.html" in result.stderr, result.stderr
    assert not any(c.startswith(("build", "compose build", "save")) for c in _calls(tmp_path))


@posix_only
def test_publish_image_refuses_a_web_build_that_produced_nothing(tmp_path: Path) -> None:
    """A build that exits 0 having written no bundle would ship an image serving no UI."""
    tree = _tree(tmp_path)
    shutil.rmtree(tree / "web" / "dist")
    env = _env(tmp_path, _web_bin(tmp_path, npm=FAKE_NPM_BUILDS_NOTHING), SKIP_WEB_BUILD="")
    result = _run(tree, env, "scripts/publish-image.sh")
    assert result.returncode != 0
    assert "index.html is missing" in result.stderr, result.stderr
    assert not any(c.startswith(("build", "compose build", "save")) for c in _calls(tmp_path))


# ── 16#3: publish-image.sh tests the image it ships ─────────────────────────


@posix_only
def test_publish_image_smoke_tests_the_built_image_before_save(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    env = _env(tmp_path, _fake_bin(tmp_path), DOCKING_PRO_IMAGE="docking-pro:9.9.9")
    result = _run(tree, env, "scripts/publish-image.sh")
    assert result.returncode == 0, result.stdout + result.stderr
    calls = _calls(tmp_path)
    pytest_run = next(i for i, c in enumerate(calls) if c.startswith("run") and "pytest" in c)
    boot = next(i for i, c in enumerate(calls) if c.startswith("run -d"))
    save = next(i for i, c in enumerate(calls) if c.startswith("save"))
    assert pytest_run < boot < save, calls
    run = calls[pytest_run]
    # The image's own code: only tests/ is mounted, read-only; never src/.
    assert "/repo/tests:/app/tests:ro " in run, run
    assert "/app/src" not in run and ":/app " not in f"{run} "
    assert "docking-pro:9.9.9" in run
    assert "DOCKING_PRO_DEPLOY=customer" in calls[boot]


@posix_only
@pytest.mark.parametrize("failure", ["FAKE_SMOKE_PYTEST_FAIL", "FAKE_NOT_CUSTOMER_BUILD"])
def test_publish_image_refuses_to_save_or_push_a_failing_image(tmp_path: Path, failure: str) -> None:
    tree = _tree(tmp_path)
    env = _env(
        tmp_path, _fake_bin(tmp_path),
        DOCKING_PRO_IMAGE="docking-pro:9.9.9", DOCKER_REGISTRY="registry.example", **{failure: "1"},
    )
    result = _run(tree, env, "scripts/publish-image.sh", "--push")
    assert result.returncode != 0, result.stdout + result.stderr
    assert "smoke-test-image" in result.stderr
    calls = _calls(tmp_path)
    assert not any(c.startswith(("save", "push", "tag")) for c in calls), calls


def test_publish_image_gates_save_on_smoke_test_for_cpu_and_gpu() -> None:
    text = (ROOT / "scripts" / "publish-image.sh").read_text(encoding="utf-8")
    gate = text.index('bash scripts/smoke-test-image.sh "${IMAGE}"')
    assert text.index('-f Dockerfile.gpu --build-arg DOCKING_PRO_BUILD_MODE=customer') < gate
    assert gate < text.index('docker save "${IMAGE}"') < text.index('docker push "${REMOTE}"')


def test_smoke_test_image_runs_tests_without_source_mounts() -> None:
    text = (ROOT / "scripts" / "smoke-test-image.sh").read_text(encoding="utf-8")
    # The mount is pinned by its PROPERTIES, not by one literal. It used to be
    # spelled `-v "$(pwd)/tests:/app/tests:ro"`, which from Git Bash produced no
    # mount at all -- no /app/tests, no line in /proc/self/mounts, no error,
    # docker run exit 0 -- so the gate failed looking like an image shipped
    # without its tests (2026-12-29, probed in a container). The host side now
    # goes through `cygpath -w`, with a `$(pwd)` fallback for Linux and WSL
    # where cygpath does not exist. What must stay true is what this test now
    # asserts: tests mounted read-only at /app/tests, from a host path the
    # platform understands, and still no source mount.
    assert ':/app/tests:ro"' in text
    assert 'cygpath -w "$(pwd)/tests"' in text and 'echo "$(pwd)/tests"' in text
    assert "/app/src" not in text.replace("puts /app/src", "")
    assert "-e DOCKING_PRO_DEPLOY=customer" in text
    assert "/app/.docking_pro_build_mode" in text and "/app/web/dist/index.html" in text
    for node in ("test_license_manager.py", "test_tier_manager.py", "test_customer_deploy_boot.py::"):
        assert node in text
    # Every node the gate names exists, so a rename cannot silently drop it.
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("tests/test_"):
            file_part, _, func = line.partition("::")
            assert (ROOT / file_part).is_file(), line
            if func:
                assert f"def {func}(" in (ROOT / file_part).read_text(encoding="utf-8"), line


def _smoke_nodes() -> list[str]:
    text = (ROOT / "scripts" / "smoke-test-image.sh").read_text(encoding="utf-8")
    return [line.strip() for line in text.splitlines() if line.strip().startswith("tests/test_")]


def _image_shaped_tree(dest: Path) -> Path:
    """Only what the Dockerfile's runtime stage copies, plus tests/ as the gate mounts it."""
    runtime = (ROOT / "Dockerfile").read_text(encoding="utf-8").split(" AS runtime", 1)[1]
    copied = [
        src
        for line in runtime.splitlines()
        if line.startswith("COPY ") and "--from=" not in line
        for src in line.split()[1:-1]
    ]
    assert "src" in copied and "VERSION" in copied, copied
    for rel in [*copied, "tests"]:
        source = ROOT / rel
        if source.is_dir():
            shutil.copytree(source, dest / rel, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        elif source.is_file():
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest / rel)
    return dest


def test_smoke_list_passes_without_a_checkout(tmp_path: Path) -> None:
    """The gate runs its list inside the shipped image, which has no launchers,
    Dockerfiles, scripts/ or .env.example. #172 and #187 added tests that read
    those to a listed module: the suite stayed green in every checkout, and the
    gate then refused every image, so no customer pack could be built. Nothing
    said so until somebody next cut a pack. Run the list where it has to pass.

    Why a guard and not just the move: SMOKE_TESTS pins node ids for
    test_customer_deploy_boot.py but names tests/test_license_manager.py and
    tests/test_tier_manager.py as whole files, so every test later added to
    either one joins the release gate silently. The invariant meant to prevent
    that -- "read nothing from the repo root (no launchers, docs or
    Dockerfiles)" -- is a comment above the list, written 2026-12-14, and a
    comment enforces nothing: three tests added on 2026-12-28 and 2026-12-29
    broke it. This is the enforcement; moving those three out was the cleanup."""
    pytest.importorskip("fcntl", reason="the boot tests import the API, which needs fcntl (Linux/macOS)")
    app = _image_shaped_tree(tmp_path / "app")
    assert not (app / "scripts").exists() and not (app / ".env.example").exists()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DOCKING_PRO_", "PYTEST_"))}
    env.update(HOME=str(tmp_path), DOCKING_PRO_ROOT=str(tmp_path / "root"), PYTHONDONTWRITEBYTECODE="1")
    (tmp_path / "root").mkdir()
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=line", "-p", "no:cacheprovider", *_smoke_nodes()],
        cwd=app, env=env, capture_output=True, text=True, timeout=300,
    )
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]


def test_ci_runs_the_release_gate_on_customer_mode_images() -> None:
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    jobs = ci["jobs"]
    job = jobs["customer-image-smoke"]
    build = next(s for s in job["steps"] if s.get("uses") == "./.github/actions/build-image")
    assert build["with"]["dockerfile"] == "Dockerfile"
    assert "DOCKING_PRO_BUILD_MODE=customer" in build["with"]["build-args"]
    tag = build["with"]["tag"]
    runs = [s.get("run", "") for s in job["steps"]]
    assert any(f"scripts/smoke-test-image.sh {tag}" in r for r in runs), runs
    gpu_runs = [s.get("run", "") for s in jobs["gpu-image-smoke"]["steps"]]
    assert any("scripts/smoke-test-image.sh docking-pro-gpu:ci-smoke" in r for r in gpu_runs)
    assert "customer-image-smoke" in jobs["ci-summary"]["needs"]


# ── 16#4: verify-release.sh runs the full suite, or fails ───────────────────


@posix_only
def test_verify_release_runs_full_suite_via_api_service_without_a_running_stack(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    result = _run(tree, _env(tmp_path, _fake_bin(tmp_path)), "scripts/verify-release.sh")
    assert result.returncode == 0, result.stdout + result.stderr
    calls = _calls(tmp_path)
    full = [c for c in calls if c.startswith("compose -f docker-compose.yml run") and "pytest tests/" in c]
    assert len(full) == 1, calls
    assert " docking-pro-api python -m pytest" in full[0]
    assert "/repo:/app -e" in full[0], full[0]
    assert "OFFLINE SUBSET RAN" not in calls
    assert "full pytest suite (docker dev image)" in result.stdout


@posix_only
def test_verify_release_fails_when_only_the_subset_could_run(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    env = _env(tmp_path, _fake_bin(tmp_path), FAKE_DOCKER_DOWN="1")
    result = _run(tree, env, "scripts/verify-release.sh")
    assert result.returncode != 0, result.stdout + result.stderr
    assert "--allow-subset" in result.stderr
    assert "OFFLINE SUBSET RAN" not in _calls(tmp_path)
    assert "Release verification complete" not in result.stdout


@posix_only
def test_verify_release_allow_subset_runs_it_and_says_incomplete(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    env = _env(tmp_path, _fake_bin(tmp_path), FAKE_DOCKER_DOWN="1")
    result = _run(tree, env, "scripts/verify-release.sh", "--allow-subset")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OFFLINE SUBSET RAN" in _calls(tmp_path)
    assert "INCOMPLETE" in result.stdout
    assert "Release verification complete" not in result.stdout


@posix_only
def test_verify_release_smoke_tests_a_running_customer_stack_image(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    env = _env(
        tmp_path, _fake_bin(tmp_path),
        FAKE_CUSTOMER_API="cust0000api1", FAKE_CUSTOMER_IMAGE="docking-pro:9.9.9",
    )
    result = _run(tree, env, "scripts/verify-release.sh")
    assert result.returncode == 0, result.stdout + result.stderr
    calls = _calls(tmp_path)
    assert "compose -f docker-compose.customer.yml ps -q docking-pro-api" in calls
    assert "exec cust0000api1 printenv DOCKING_PRO_DEPLOY" in calls
    # smoke-test-image.sh ran against the stack's image (its boot step).
    assert any(c.startswith("run -d") and c.endswith("docking-pro:9.9.9") for c in calls), calls
    assert "customer stack verified" in result.stdout


def test_verify_release_targets_the_api_service_not_the_streamlit_profile() -> None:
    text = (ROOT / "scripts" / "verify-release.sh").read_text(encoding="utf-8")
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    assert compose["services"]["docking-pro"].get("profiles") == ["streamlit"]
    assert "profiles" not in compose["services"]["docking-pro-api"]
    assert 'API_SERVICE="docking-pro-api"' in text
    assert '"docking-pro")' not in text and 'service="${2:-docking-pro}"' not in text
    # The subset is never a silent pass.
    assert 'pass "offline unit subset"' not in text
    assert "--allow-subset" in text
