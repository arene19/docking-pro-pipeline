"""Regression tests for summary PR 23 - release and upgrade tooling.

Findings 16#5, 16#6, 16#7, 16#8, 16#9 and 16#10 from
``docs/reviews/16-release-upgrade.md``, plus the R-001 test-infrastructure bug
that had to be fixed to run any of this on Windows.

Symbols the suite needs (``_bash.require_posix_bash``) are imported inside the tests that
need them, so the module still imports on the pre-fix tree and each test fails
with its own symptom instead of one collection error.
"""

from __future__ import annotations

import io
import os
import re
import subprocess
import sys
import tarfile
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
START_SH = ROOT / "start.sh"
ASSERT_SCRIPT = ROOT / "scripts" / "assert-customer-pack.sh"
PUBLISH_SCRIPT = ROOT / "scripts" / "publish-image.sh"
CI_YML = ROOT / ".github" / "workflows" / "ci.yml"
RESOLVER = ROOT / "scripts" / "resolve-compose-file.py"


def _shell() -> str:
    """The POSIX shell, skipping when there is not one. See R-001."""
    try:
        from _bash import require_posix_bash
    except ImportError:  # pre-fix tree
        pytest.skip("tests/_bash.py not available")
    return require_posix_bash()


# ── 16#5 — a pinned rollback must survive `--gpu` ────────────────────────────

def _gpu_case_body() -> str:
    text = START_SH.read_text(encoding="utf-8")
    match = re.search(r"^    --gpu\)\n(.*?)^      ;;", text, re.S | re.M)
    assert match, "could not find the --gpu case in start.sh"
    return textwrap.dedent(match.group(1))


def _run_gpu_case(tmp_path: Path, env: dict[str, str], app_version: str = "1.0.9") -> str:
    """Run start.sh's --gpu branch alone and report the image it settles on."""
    script = tmp_path / "gpu_case.sh"
    script.write_text(
        "set -euo pipefail\n"
        'info() { :; }\n'
        f'APP_VERSION="{app_version}"\n'
        'DEFAULT_GPU_IMAGE="docking-pro-gpu:${APP_VERSION}"\n'
        "COMPOSE_GPU=0\n"
        + _gpu_case_body()
        + '\necho "IMAGE=${DOCKING_PRO_IMAGE:-<unset>}"\n',
        encoding="utf-8",
    )
    proc = subprocess.run(
        [_shell(), str(script)],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, **env},
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    line = [ln for ln in proc.stdout.splitlines() if ln.startswith("IMAGE=")]
    assert line, proc.stdout + proc.stderr
    return line[-1].split("=", 1)[1]


def test_gpu_launch_honours_an_explicit_image_pin(tmp_path: Path) -> None:
    """16#5: the documented rollback pins an old image; --gpu overrode it."""
    got = _run_gpu_case(
        tmp_path,
        {"DOCKING_PRO_IMAGE": "docking-pro:1.0.3", "DOCKING_PRO_IMAGE_PIN": "1"},
    )
    assert got == "docking-pro:1.0.3", (
        "a pinned rollback image was replaced by the new GPU image, which is the "
        "version the customer rolled back from"
    )


def test_gpu_launch_maps_a_cpu_tag_to_the_same_gpu_version(tmp_path: Path) -> None:
    """16#5: unpinned, a CPU tag should become the GPU tag of that same version."""
    got = _run_gpu_case(tmp_path, {"DOCKING_PRO_IMAGE": "docking-pro:1.0.3"})
    assert got == "docking-pro-gpu:1.0.3", (
        "the CPU tag jumped to APP_VERSION instead of mapping to its own version"
    )


def test_gpu_launch_still_defaults_when_no_image_is_set(tmp_path: Path) -> None:
    """Control: with nothing set, --gpu still picks the default GPU image."""
    got = _run_gpu_case(tmp_path, {"DOCKING_PRO_IMAGE": ""})
    assert got == "docking-pro-gpu:1.0.9"


def test_gpu_launch_leaves_an_explicit_gpu_image_alone(tmp_path: Path) -> None:
    """Control: an image that is already a GPU tag is never rewritten."""
    got = _run_gpu_case(tmp_path, {"DOCKING_PRO_IMAGE": "docking-pro-gpu:1.0.2"})
    assert got == "docking-pro-gpu:1.0.2"


# ── 16#8 — .env is data, not shell ───────────────────────────────────────────

def _read_env_key(tmp_path: Path, env_text: str, key: str) -> tuple[int, str]:
    text = START_SH.read_text(encoding="utf-8")
    match = re.search(r"^read_env_key\(\) \{.*?^\}", text, re.S | re.M)
    if not match:
        pytest.fail("start.sh has no read_env_key(): it still sources .env as shell code")
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    (work / ".env").write_bytes(env_text.encode("utf-8"))
    script = work / "probe.sh"
    script.write_text(
        "set -euo pipefail\n"
        + match.group(0)
        + f'\nif v="$(read_env_key "{key}")"; then printf "VALUE=[%s]\\n" "$v";'
        ' else printf "ABSENT\\n"; fi\n',
        encoding="utf-8",
    )
    proc = subprocess.run(
        [_shell(), str(script)], cwd=work, capture_output=True, text=True, check=False
    )
    return proc.returncode, proc.stdout + proc.stderr


def test_env_reader_keeps_a_dollar_sign_in_a_secret(tmp_path: Path) -> None:
    """16#8: `abc$Xy1` used to abort the launcher under `set -u`."""
    code, out = _read_env_key(tmp_path, "DOCKING_PRO_API_KEY=abc$Xy1\n", "DOCKING_PRO_API_KEY")
    assert code == 0, out
    assert "VALUE=[abc$Xy1]" in out, out


def test_env_reader_keeps_a_space_separated_value_whole(tmp_path: Path) -> None:
    """16#8: a space-separated list ran its tail as a command."""
    code, out = _read_env_key(
        tmp_path,
        "DOCKING_PRO_SSO_BOOTSTRAP_ADMINS=a@x.org b@y.org\n",
        "DOCKING_PRO_SSO_BOOTSTRAP_ADMINS",
    )
    assert code == 0, out
    assert "VALUE=[a@x.org b@y.org]" in out, out


def test_env_reader_does_not_execute_a_substitution(tmp_path: Path) -> None:
    """16#8: backticks in a value were executed by `source`."""
    marker = tmp_path / "pwned.txt"
    body = f"DOCKING_PRO_API_KEY=`touch {marker.as_posix()}`\n"
    code, out = _read_env_key(tmp_path, body, "DOCKING_PRO_API_KEY")
    assert code == 0, out
    assert not marker.exists(), "a command substitution in .env was executed"


def test_env_reader_strips_crlf_and_quotes(tmp_path: Path) -> None:
    code, out = _read_env_key(tmp_path, 'DOCKING_PRO_IMAGE="docking-pro:1.0.3"\r\n', "DOCKING_PRO_IMAGE")
    assert code == 0, out
    assert "VALUE=[docking-pro:1.0.3]" in out, out


def test_env_reader_reports_an_absent_key(tmp_path: Path) -> None:
    code, out = _read_env_key(tmp_path, "OTHER=1\n", "DOCKING_PRO_API_KEY")
    assert code == 0, out
    assert "ABSENT" in out, out


def test_start_sh_no_longer_sources_env_as_shell_code() -> None:
    """16#8: the `set -a; source <(sed ...)` block is the bug itself."""
    text = START_SH.read_text(encoding="utf-8")
    assert "source <(sed" not in text, (
        "start.sh still sources .env as shell code, so values containing $, spaces "
        "or backticks are executed or abort the launcher"
    )


# ── 16#6 — the React SPA check must not match app source ─────────────────────

def _spa_checker() -> str:
    text = ASSERT_SCRIPT.read_text(encoding="utf-8")
    match = re.search(
        r"python3 - \"\$\{PACK\}/docking-pro-gpu-image\.tar\"[^\n]*<<'PY'[^\n]*\n(.*?)\nPY\n",
        text,
        re.S,
    )
    assert match, "could not find the GPU SPA check in assert-customer-pack.sh"
    return match.group(1)


def _layered_tar(path: Path, inner_files: dict[str, bytes]) -> None:
    """Write a docker-save-shaped tar: an outer tar whose member is a layer tar."""
    inner = io.BytesIO()
    with tarfile.open(fileobj=inner, mode="w") as layer:
        for name, data in inner_files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            layer.addfile(info, io.BytesIO(data))
    payload = inner.getvalue()
    with tarfile.open(path, "w") as outer:
        info = tarfile.TarInfo("abc123/layer.tar")
        info.size = len(payload)
        outer.addfile(info, io.BytesIO(payload))


def _run_spa_check(tmp_path: Path, tar_path: Path) -> int:
    script = tmp_path / "spa_check.py"
    script.write_text(_spa_checker(), encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(script), str(tar_path)], capture_output=True, text=True, check=False
    ).returncode


def test_spa_check_tells_cannot_read_apart_from_not_present(tmp_path: Path) -> None:
    """Exit 4 is "could not determine"; 1 stays "no web/dist in this image".

    Run against the probe this file extracts from the script, so the two verdicts
    are pinned where they are produced rather than where they are interpreted.
    """
    broken = tmp_path / "broken.tar"
    broken.write_bytes(b"not a tar archive")
    assert _run_spa_check(tmp_path, broken) == 4, (
        "an unreadable archive must not read as 'no React SPA'"
    )


def test_pack_check_rejects_a_gpu_image_without_web_dist(tmp_path: Path) -> None:
    """16#6: react_static.py names web/dist/index.html in an error string, and
    /app/src ships in the image, so the raw byte fallback passed a GPU image
    that has no React build at all."""
    tar_path = tmp_path / "docking-pro-gpu-image.tar"
    _layered_tar(
        tar_path,
        {
            "app/src/docking_pro/api/react_static.py": (
                b'raise RuntimeError("React UI build not found: web/dist/index.html '
                b'is missing. Run npm run build in web/.")\n'
            ),
            "app/src/docking_pro/__init__.py": b"\n",
        },
    )
    assert _run_spa_check(tmp_path, tar_path) == 1, (
        "an image with no web/dist passed because the check found the path "
        "inside react_static.py's error message"
    )


def test_pack_check_accepts_a_gpu_image_with_web_dist(tmp_path: Path) -> None:
    """Control: a real web/dist member still passes."""
    tar_path = tmp_path / "docking-pro-gpu-image.tar"
    _layered_tar(
        tar_path,
        {
            "app/web/dist/index.html": b"<!doctype html><title>Arene</title>",
            "app/web/dist/assets/index-abc.js": b"console.log(1)",
        },
    )
    assert _run_spa_check(tmp_path, tar_path) == 0


def test_pack_check_accepts_assets_only(tmp_path: Path) -> None:
    """Control: the assets/ half of the member test still counts."""
    tar_path = tmp_path / "docking-pro-gpu-image.tar"
    _layered_tar(tmp_path / "docking-pro-gpu-image.tar", {"app/web/dist/assets/x.js": b"1"})
    assert _run_spa_check(tmp_path, tar_path) == 0


# ── 16#7 — a tag must not ship artifacts before tests pass ───────────────────

def _ci_jobs() -> dict:
    yaml = pytest.importorskip("yaml")
    return yaml.safe_load(CI_YML.read_text(encoding="utf-8"))["jobs"]


def test_desktop_build_waits_for_the_test_jobs() -> None:
    """16#7: desktop-build had no `needs:`, so a tag on a failing commit still
    built and uploaded the .deb, AppImage and binary."""
    needs = _ci_jobs()["desktop-build"].get("needs")
    assert needs, "desktop-build has no needs: a failing test does not stop the upload"
    if isinstance(needs, str):
        needs = [needs]
    assert "test" in needs


def test_desktop_build_does_not_depend_on_a_branch_only_job() -> None:
    """A needs: on a job that is skipped for tags would skip desktop-build on
    every release. desktop-cargo-check's `if:` matches refs/heads only."""
    jobs = _ci_jobs()
    needs = jobs["desktop-build"].get("needs") or []
    if isinstance(needs, str):
        needs = [needs]
    for name in needs:
        condition = str(jobs[name].get("if", ""))
        assert "refs/heads/" not in condition, (
            f"desktop-build needs {name}, which does not run on a tag push, so the "
            "release job would be skipped"
        )


# ── 16#9 — publish must not retag under .env's image ─────────────────────────

def test_publish_image_builds_compose_under_the_published_tag() -> None:
    """16#9: compose reads .env itself, so a stale DOCKING_PRO_IMAGE there
    tagged the new customer build with the old version's name."""
    text = PUBLISH_SCRIPT.read_text(encoding="utf-8")
    compose_lines = [
        ln.strip() for ln in text.splitlines()
        if "docker compose build" in ln and not ln.strip().startswith("#")
    ]
    assert compose_lines, "no `docker compose build` line found"
    for line in compose_lines:
        assert 'DOCKING_PRO_IMAGE="${IMAGE}"' in line, (
            f"`{line}` lets .env decide the tag of the image being published"
        )


# ── 16#10 — the dev tree keeps the dev GPU compose file ──────────────────────

def _resolve(root: Path, *, gpu: bool, env: dict[str, str]) -> str:
    cmd = [sys.executable, str(RESOLVER), "--root", str(root)]
    if gpu:
        cmd.append("--gpu")
    proc = subprocess.run(
        cmd, capture_output=True, text=True, check=False, env={**os.environ, **env}
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc.stdout.strip()


def _tree(root: Path, names: list[str]) -> None:
    for name in names:
        (root / name).write_text("services: {}\n", encoding="utf-8")


def test_dev_tree_gpu_launch_keeps_the_dev_compose_file(tmp_path: Path) -> None:
    """16#10: the customer GPU bundle won before is_dev_mode was consulted, so a
    dev `--gpu` launch silently got the customer stack."""
    _tree(tmp_path, ["docker-compose.yml", "docker-compose.gpu.yml", "docker-compose.customer.gpu.yml"])
    got = _resolve(tmp_path, gpu=True, env={"DOCKING_PRO_DEV": "1", "DOCKING_PRO_GPU": ""})
    assert got == "docker-compose.gpu.yml", (
        "a dev GPU launch got the customer stack: pinned image, "
        "DOCKING_PRO_DEPLOY=customer and no source mounts"
    )


def test_customer_pack_gpu_launch_still_uses_the_customer_file(tmp_path: Path) -> None:
    """Control: outside a dev tree the customer GPU bundle still wins."""
    _tree(tmp_path, ["docker-compose.customer.gpu.yml", "docker-compose.gpu.yml"])
    got = _resolve(tmp_path, gpu=True, env={"DOCKING_PRO_DEV": "0", "DOCKING_PRO_GPU": ""})
    assert got == "docker-compose.customer.gpu.yml"


def test_dev_tree_cpu_launch_is_unchanged(tmp_path: Path) -> None:
    """Control: the CPU branch already preferred the dev file; it still does."""
    _tree(tmp_path, ["docker-compose.yml", "docker-compose.customer.yml"])
    got = _resolve(tmp_path, gpu=False, env={"DOCKING_PRO_DEV": "1", "DOCKING_PRO_GPU": ""})
    assert got == "docker-compose.yml"


# ── R-001 — tests must never invoke a bare `bash` on Windows ─────────────────

def test_posix_shell_never_returns_the_system32_wsl_launcher() -> None:
    """R-001: `shutil.which("bash")` finds Git Bash, but CreateProcess runs
    System32's WSL launcher for a bare "bash". Resolving the path avoids it.

    The resolver lives in ``tests/_bash.py`` (added by #29, merged into main);
    this PR's own ``conftest.posix_shell`` was dropped at that merge in favour
    of it, so the guard is asserted here against the surviving one.
    """
    try:
        from _bash import resolve_posix_bash
    except ImportError:
        pytest.fail("tests/_bash.py is gone: a bare bash can still hang the suite")
    found = resolve_posix_bash()
    if found is None:
        pytest.skip("no POSIX shell on this machine")
    assert Path(found).is_absolute(), "a relative shell name is subject to the search order"
    if sys.platform == "win32":
        system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        assert system_root.resolve() not in Path(found).resolve().parents, (
            f"{found} is the WSL launcher, which blocks forever when WSL is not ready"
        )


# Every module that may hold the literal, and why it is safe there.
_BARE_BASH_ALLOWED = {
    "_bash.py": 'the resolver itself: shutil.which("bash", path=entry)',
    "test_release_tooling_pr23.py": "this guard quotes the literal it forbids",
    "test_release_gates.py": "every test that reaches it is posix_only",
    "test_update_from_pack.py": "every test that reaches it is posix_only",
}


def _modules_holding_a_bare_bash() -> set[str]:
    """Module names in ``tests/`` containing the literal this guard forbids."""
    held = set()
    for path in sorted((ROOT / "tests").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if '["bash"' in text or '"bash",' in text:
            held.add(path.name)
    return held


def test_no_test_module_invokes_a_bare_bash() -> None:
    """R-001: a bare "bash" is the WSL launcher on Windows, not a shell.

    An exact set over every module. This used to name three files, so
    ``test_release_tooling.py`` kept a bare ``bash`` in its own skip gate.
    """
    held = _modules_holding_a_bare_bash()
    assert held == set(_BARE_BASH_ALLOWED), (
        "modules invoking a bare \"bash\" (resolves to the WSL launcher on Windows "
        f"and hangs the session): {sorted(held - set(_BARE_BASH_ALLOWED))}; "
        f"allowlist entries that no longer hold it: {sorted(set(_BARE_BASH_ALLOWED) - held)}"
    )


def test_the_old_env_mechanism_really_did_execute_values(tmp_path: Path) -> None:
    """16#8, the vulnerability itself, so the fix is not taken on trust.

    This runs the mechanism start.sh *used* to use -- ``set -a`` plus
    ``source <(sed 's/\\r$//' .env)`` -- against a hostile .env and shows that
    it executes the value. It is self-contained, so it demonstrates the same
    thing whichever tree it runs on; the tests above assert that start.sh no
    longer uses it and that the reader which replaced it does not execute.
    """
    shell = _shell()
    work = tmp_path / "old"
    work.mkdir()
    marker = tmp_path / "pwned.txt"
    (work / ".env").write_text(
        f"DOCKING_PRO_API_KEY=`touch {marker.as_posix()}`\n", encoding="utf-8"
    )
    (work / "old.sh").write_text(
        "set -a\n"
        "# shellcheck disable=SC1091\n"
        "source <(sed 's/\\r$//' .env)\n"
        "set +a\n",
        encoding="utf-8",
    )
    subprocess.run(
        [shell, str(work / "old.sh")],
        cwd=work,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert marker.exists(), (
        "the pre-fix mechanism did not execute the value here, so this test no "
        "longer demonstrates what 16#8 is about and should be re-examined"
    )
    assert "source <(sed" not in START_SH.read_text(encoding="utf-8"), (
        "start.sh still uses the mechanism just shown to execute .env values"
    )
