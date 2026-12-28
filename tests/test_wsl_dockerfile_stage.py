"""The `wsl` stage (Dockerfile.wsl) and the guard that ties it to the customer image.

Two things are held here.

1. **The stage must never become the Dockerfile's default target.** ``runtime``
   is the Dockerfile's last stage, and nothing that builds it names a target:
   publish-image.sh, the CI build action, compose and apply-ui-everywhere.ps1
   all build the default. A ``FROM runtime AS wsl`` appended to the Dockerfile
   -- the obvious way to write the stage, and the way the plan first described
   it -- would turn every Docker customer image into the WSL one, with
   ``/app/workspaces`` and the rest replaced by symlinks that break the Docker
   route's volume mounts. So the stage is a file of its own, and these tests
   fail if a ``wsl`` stage ever appears in either Dockerfile.

2. **The rootfs must sit on the exact image that ships.** ``export-rootfs.sh
   --apply-setup`` pins the customer image by id, builds the stage on it, and
   refuses to export unless the stage's layers begin with exactly the pinned
   image's layers. These tests drive the real script against a fake ``docker``
   and prove the refusals, not just the pass: a guard that has only ever been
   seen to accept is a guard nobody has seen work.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

from _bash import require_posix_bash

REPO = Path(__file__).resolve().parents[1]
EXPORT = REPO / "scripts" / "wsl" / "export-rootfs.sh"


def _from_lines(dockerfile: Path) -> list[str]:
    return [
        line.strip()
        for line in dockerfile.read_text(encoding="utf-8").splitlines()
        if re.match(r"\s*FROM\s", line, re.IGNORECASE)
    ]


# --- 1. the Dockerfiles' default targets stay the customer images -----------


def test_the_dockerfile_still_ends_on_the_runtime_stage() -> None:
    froms = _from_lines(REPO / "Dockerfile")
    assert froms, "Dockerfile has no FROM lines"
    assert re.search(r"\bAS\s+runtime\s*$", froms[-1], re.IGNORECASE), (
        f"the Dockerfile's last stage is now {froms[-1]!r}. Every build that names no "
        "target -- publish-image.sh, the CI action, compose -- builds the LAST stage, "
        "so the customer Docker image is now whatever that stage makes."
    )


@pytest.mark.parametrize("name", ["Dockerfile", "Dockerfile.gpu"])
def test_no_wsl_stage_in_the_docker_route_dockerfiles(name: str) -> None:
    for line in _from_lines(REPO / name):
        assert not re.search(r"\bwsl\b", line, re.IGNORECASE), (
            f"{name} has {line!r}. The wsl stage belongs in Dockerfile.wsl: appended "
            "here it becomes the default build target and replaces the Docker "
            "customer image with the WSL one."
        )


# --- the stage file itself ----------------------------------------------------


def _stage_text() -> str:
    return (REPO / "Dockerfile.wsl").read_text(encoding="utf-8")


def test_the_stage_has_no_default_base_image() -> None:
    """A default tag is a stale image waiting to be exported."""
    text = _stage_text()
    args = re.findall(r"^\s*ARG\s+BASE_IMAGE(\S*)", text, re.MULTILINE)
    assert args == [""], f"want exactly one bare `ARG BASE_IMAGE`, found {args!r}"
    froms = _from_lines(REPO / "Dockerfile.wsl")
    assert froms == ["FROM ${BASE_IMAGE}"], froms
    assert text.index("ARG BASE_IMAGE") < text.index("FROM ${BASE_IMAGE}")


def test_the_stage_runs_distro_setup_from_files_that_exist() -> None:
    text = _stage_text()
    mount = re.search(r"--mount=type=bind,source=(\S+?),target=(\S+)", text)
    assert mount, "the stage should bind-mount the scripts, not copy them into a layer"
    source, target = mount.group(1), mount.group(2).rstrip("\\").strip()
    assert (REPO / source).is_dir(), source
    named = re.findall(re.escape(target) + r"/([\w.-]+)", text)
    assert {"serve.sh", "init-data.sh", "distro-setup.sh"} <= set(named), named
    for script in named:
        assert (REPO / source / script).is_file(), f"{source}/{script} is missing"
    assert "COPY" not in re.sub(r"#.*", "", text), "nothing should be copied into a layer"


# --- 2. export-rootfs.sh refuses a stage that does not sit on the image ------

BASE_ID = "sha256:" + "ba" * 32
OTHER_ID = "sha256:" + "0e" * 32
BASE_LAYERS = ["sha256:" + c * 64 for c in "123"]
STAGE_LAYER = "sha256:" + "f" * 64

FAKE_DOCKER = r'''#!/usr/bin/env bash
# A stand-in for docker: answers exactly the calls export-rootfs.sh and
# write-image-env.sh make, from FAKE_* variables, and logs every call.
state="${FAKE_STATE}"
printf '%s\n' "$*" >> "${state}/calls"
fmt=""; prev=""
for a in "$@"; do [ "${prev}" = "--format" ] && fmt="${a}"; prev="${a}"; done
case "$1 $2" in
  "image inspect")
    ref="$3"
    case "${fmt}" in
      *.Config.Env*) printf 'PATH=/usr/bin\nBABEL_LIBDIR=/x\nBABEL_DATADIR=/y\nP2RANK_HOME=/opt/p2rank\n' ;;
      *RootFS.Layers*)
        if [ "${ref}" = "${FAKE_IMAGE}" ]; then tr ';' '\n' <<< "${FAKE_BASE_LAYERS}"
        else tr ';' '\n' <<< "${FAKE_STAGE_LAYERS}"; fi ;;
      *.Id*)
        n=$(cat "${state}/id-calls" 2>/dev/null || echo 0); n=$((n + 1)); echo "${n}" > "${state}/id-calls"
        if [ "${n}" -eq 1 ]; then echo "${FAKE_ID_FIRST}"; else echo "${FAKE_ID_LATER}"; fi ;;
    esac
    exit 0 ;;
  "image rm") exit 0 ;;
esac
case "$1" in
  build|create|cp|rm) exit 0 ;;
  run) case "$*" in *VERSION*) echo 1.0.4 ;; *build_mode*) echo customer ;; esac; exit 0 ;;
  export) printf 'not really a filesystem\n'; exit 0 ;;
esac
echo "fake docker: unexpected call: $*" >&2
exit 99
'''


def _export(tmp_path: Path, *, stage_layers: list[str], id_later: str = BASE_ID):
    bash = require_posix_bash()
    shim_dir = tmp_path / "bin"
    shim_dir.mkdir()
    shim = shim_dir / "docker"
    shim.write_bytes(FAKE_DOCKER.encode("utf-8"))  # bytes: LF on every platform
    shim.chmod(shim.stat().st_mode | stat.S_IEXEC)
    state = tmp_path / "state"
    state.mkdir()
    out = tmp_path / "arene-rootfs-1.0.4.tar.gz"
    env = dict(os.environ)
    env.update(
        PATH=str(shim_dir) + os.pathsep + env.get("PATH", ""),
        FAKE_STATE=state.as_posix(),
        FAKE_IMAGE="docking-pro:1.0.4",
        FAKE_BASE_LAYERS=";".join(BASE_LAYERS),
        FAKE_STAGE_LAYERS=";".join(stage_layers),
        FAKE_ID_FIRST=BASE_ID,
        FAKE_ID_LATER=id_later,
    )
    result = subprocess.run(
        [bash, EXPORT.as_posix(), "docking-pro:1.0.4", out.as_posix(), "--apply-setup"],
        capture_output=True, text=True, env=env, timeout=120,
    )
    calls = (state / "calls").read_text(encoding="utf-8") if (state / "calls").exists() else ""
    return result, out, calls


def test_a_stage_on_the_pinned_image_is_exported(tmp_path: Path) -> None:
    result, out, calls = _export(tmp_path, stage_layers=BASE_LAYERS + [STAGE_LAYER])
    assert result.returncode == 0, result.stdout + result.stderr
    assert out.is_file() and out.stat().st_size > 0
    assert "first 3 layers are the image's own" in result.stdout
    build = next(c for c in calls.splitlines() if c.startswith("build"))
    assert "BASE_IMAGE=docking-pro:1.0.4" in build and "Dockerfile.wsl" in build, build
    assert "create --name" in calls and "arene-rootfs-stage:" in calls.split("create --name", 1)[1]


@pytest.mark.parametrize(
    "case, stage_layers, id_later",
    [
        ("stage built on another image", ["sha256:" + "9" * 64, STAGE_LAYER], BASE_ID),
        ("stage shares only part of the base", BASE_LAYERS[:2] + [STAGE_LAYER], BASE_ID),
        ("stage added nothing to the base", BASE_LAYERS, BASE_ID),
        ("the tag moved to another image during the build", BASE_LAYERS + [STAGE_LAYER], OTHER_ID),
    ],
)
def test_a_stage_that_does_not_sit_on_the_pinned_image_is_refused(
    tmp_path: Path, case: str, stage_layers: list[str], id_later: str
) -> None:
    result, out, calls = _export(tmp_path, stage_layers=stage_layers, id_later=id_later)
    assert result.returncode != 0, f"{case}: exported anyway\n{result.stdout}{result.stderr}"
    assert "does not sit on" in result.stderr, f"{case}: refused for another reason\n{result.stderr}"
    assert not out.exists(), f"{case}: a rootfs was written"
    assert "export" not in [c.split()[0] for c in calls.splitlines()], f"{case}: docker export ran"
