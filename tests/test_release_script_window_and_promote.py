"""release.sh: --pull/--promote need no window, --promote moves manifest_url,
and +12m resolves from any working directory.

KNOWN-PROBLEMS #72, #76, #219. Run through a fake ``gh`` so nothing is published.
Skipped on a host whose bash has no python3 with cryptography (Git Bash on the
vendor box); the Linux container and WSL run it.
"""

from __future__ import annotations

import base64
import json
import os
import stat
import subprocess
from pathlib import Path

import pytest

from tests.test_maintenance_window_relative_form import BASH

ROOT = Path(__file__).resolve().parents[1]


def _bash_has_python() -> bool:
    if BASH is None:
        return False
    probe = subprocess.run(
        [BASH, "-c", "python3 -c 'import cryptography'"], capture_output=True, timeout=60
    )
    return probe.returncode == 0


pytestmark = pytest.mark.skipif(
    not _bash_has_python(), reason="bash here has no python3 with cryptography"
)

FAKE_GH = """#!/usr/bin/env bash
case "$1 $2" in
  "auth status"|"repo view") exit 0 ;;
  "release download")
    # gh release download TAG --repo R --pattern latest.json --dir D
    while [ $# -gt 0 ]; do [ "$1" = "--dir" ] && dir="$2"; shift; done
    mkdir -p "$dir"; cp "$FAKE_MANIFEST" "$dir/latest.json"; exit 0 ;;
esac
exit 0
"""


def _env(tmp_path: Path) -> dict[str, str]:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    key = ed25519.Ed25519PrivateKey.generate()
    priv = base64.b64encode(
        key.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
    ).decode()
    bindir = tmp_path / "bin"
    bindir.mkdir()
    gh = bindir / "gh"
    gh.write_text(FAKE_GH, encoding="utf-8", newline="\n")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    manifest = tmp_path / "beta.json"
    manifest.write_text(
        json.dumps(
            {
                "latest_version": "1.0.6",
                "channel": "beta",
                "manifest_url": "https://github.com/x/y/releases/download/beta/latest.json",
            }
        ),
        encoding="utf-8",
    )
    env = dict(os.environ)
    env.update(
        PATH=f"{bindir.as_posix()}{os.pathsep}{env['PATH']}",
        FAKE_MANIFEST=manifest.as_posix(),
        DOCKING_PRO_UPDATE_PRIVATE_KEY=priv,
    )
    return env


def _release(args: list[str], env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [BASH, (ROOT / "scripts" / "release.sh").as_posix(), *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=cwd,
        timeout=120,
    )


def test_pull_needs_no_maintenance_window(tmp_path):
    out = _release(["--pull", "1.0.5", "--dry-run"], _env(tmp_path), ROOT)
    assert "maintenance-end" not in (out.stdout + out.stderr), out.stdout + out.stderr
    assert out.returncode == 0, out.stdout + out.stderr


def test_promote_needs_no_window_and_points_stable_installs_at_the_stable_manifest(tmp_path):
    out = _release(["--promote", "1.0.6", "--dry-run"], _env(tmp_path), ROOT)
    assert out.returncode == 0, out.stdout + out.stderr
    body = out.stdout[out.stdout.index("{") :]
    manifest = json.loads(body[: body.rindex("}") + 1])
    assert manifest["channel"] == "stable"
    assert manifest["manifest_url"].endswith("/releases/download/stable/latest.json")


def test_a_relative_window_resolves_when_run_from_another_directory(tmp_path):
    """Run as ``bash ../scripts/release.sh`` from inside scripts/: $0 is relative."""
    env = _env(tmp_path)
    out = subprocess.run(
        [BASH, "../scripts/release.sh", "9.9.9", "--channel", "beta", "--maintenance-end", "+12m", "--dry-run"],
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT / "scripts",
        timeout=120,
    )
    assert "is a relative window" not in (out.stdout + out.stderr), out.stdout + out.stderr
