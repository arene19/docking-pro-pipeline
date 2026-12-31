"""The WSL release gate: scripts/wsl/check_rootfs.py and the pack mode.

A WSL pack ships a whole Linux filesystem instead of an image tar, so the
release gate has more to check, not less (docs/INSTALL_ROUTE_B_PLAN.md, step 2,
"Release gate"). These tests build small synthetic rootfs tars -- the real one
is 3.35 GB -- and prove the checker rejects each way a rootfs can be wrong, not
only that it accepts a good one. An accepting-only test on a release gate is
worth very little: the gate's whole job is the rejection.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from _bash import require_posix_bash

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "wsl" / "check_rootfs.py"
GATE = ROOT / "scripts" / "assert-customer-pack.sh"

IMAGE_ID = "sha256:" + "ab" * 32
VERSION = "1.0.4"
DATA_DIRS = ("workspaces", "runs", "results", "config", "data", "backups")

GOOD_WSL_CONF = """[user]
default=arene

[boot]
systemd=false

[interop]
appendWindowsPath=false
"""

GOOD_IMAGE_ENV = """PATH=/opt/p2rank:/opt/venv/bin:/usr/bin
BABEL_LIBDIR=/usr/lib/x86_64-linux-gnu/openbabel/3.1.1
BABEL_DATADIR=/usr/share/openbabel/3.1.1
P2RANK_HOME=/opt/p2rank
DOCKING_PRO_API_BIND=0.0.0.0
"""


def _add(tf: tarfile.TarFile, name: str, body: str = "", *, mode: int = 0o644) -> None:
    info = tarfile.TarInfo(name)
    data = body.encode("utf-8")
    info.size = len(data)
    info.mode = mode
    tf.addfile(info, io.BytesIO(data))


def _add_symlink(tf: tarfile.TarFile, name: str, target: str) -> None:
    info = tarfile.TarInfo(name)
    info.type = tarfile.SYMTYPE
    info.linkname = target
    tf.addfile(info)


def _add_dir(tf: tarfile.TarFile, name: str) -> None:
    info = tarfile.TarInfo(name)
    info.type = tarfile.DIRTYPE
    info.mode = 0o755
    tf.addfile(info)


def make_rootfs(path: Path, **changes) -> Path:
    """A synthetic rootfs that passes, unless a keyword says otherwise."""
    opts = {
        "build_mode": "customer",
        "version": VERSION,
        "image_id": IMAGE_ID,
        "rootfs_json": True,
        "serve": True,
        "serve_mode": 0o755,
        "init_data": True,
        "image_env": GOOD_IMAGE_ENV,
        "wsl_conf": GOOD_WSL_CONF,
        "symlink_dirs": DATA_DIRS,
        "real_dirs": (),
        "copyright_files": 60,
        "secret": None,
        "mint_script": False,
        "filler": 1200,
        **changes,
    }
    with tarfile.open(path, "w:gz") as tf:
        if opts["rootfs_json"]:
            _add(tf, "etc/arene/rootfs.json", json.dumps({
                "image": f"docking-pro:{VERSION}",
                "image_id": opts["image_id"],
                "version": opts["version"],
                "build_mode": opts["build_mode"],
            }))
        _add(tf, "app/.docking_pro_build_mode", f"{opts['build_mode']}\n")
        _add(tf, "app/VERSION", f"{opts['version']}\n")
        if opts["serve"]:
            _add(tf, "opt/arene/bin/serve", "#!/bin/bash\n", mode=opts["serve_mode"])
        if opts["init_data"]:
            _add(tf, "opt/arene/bin/init-data", "#!/bin/bash\n", mode=0o755)
        if opts["image_env"] is not None:
            _add(tf, "etc/arene/env", opts["image_env"])
        if opts["wsl_conf"] is not None:
            _add(tf, "etc/wsl.conf", opts["wsl_conf"])
        for name in opts["symlink_dirs"]:
            _add_symlink(tf, f"app/{name}", f"/var/lib/arene/{name}")
        for name in opts["real_dirs"]:
            _add_dir(tf, f"app/{name}")
        for i in range(opts["copyright_files"]):
            _add(tf, f"usr/share/doc/pkg{i}/copyright", "Apache-2.0\n")
        if opts["secret"]:
            _add(tf, opts["secret"], "DOCKING_PRO_LICENSE_SECRET=deadbeef\n")
        if opts["mint_script"]:
            _add(tf, "app/scripts/generate-customer-license.sh", "#!/bin/sh\n")
        # A rootfs is thousands of files; the checker refuses anything that is
        # obviously not one.
        for i in range(opts["filler"]):
            _add(tf, f"usr/lib/filler/f{i}", "x")
    return path


def make_image_tar(path: Path, image_id: str = IMAGE_ID, *, index_id: str | None = None) -> Path:
    """A ``docker save`` tar. ``image_id`` is the config digest.

    With ``index_id`` it is laid out the way the containerd image store writes
    one -- the shape this machine produced: ``oci-layout``, an ``index.json``
    naming the image by its OCI index digest, and a ``manifest.json`` whose
    ``Config`` is a ``blobs/sha256/`` path. Without it, the classic layout.
    """
    config_hex = image_id.split(":", 1)[1]
    with tarfile.open(path, "w:") as tf:
        if index_id is None:
            config_ref = f"{config_hex}.json"
        else:
            config_ref = f"blobs/sha256/{config_hex}"
            _add(tf, "oci-layout", json.dumps({"imageLayoutVersion": "1.0.0"}))
            _add(tf, "index.json", json.dumps({"schemaVersion": 2, "manifests": [{
                "mediaType": "application/vnd.oci.image.index.v1+json",
                "digest": index_id,
                "annotations": {"io.containerd.image.name": f"docker.io/library/docking-pro:{VERSION}"},
            }]}))
        _add(tf, "manifest.json", json.dumps(
            [{"Config": config_ref, "RepoTags": [f"docking-pro:{VERSION}"]}]
        ))
    return path


def run_checker(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(CHECKER), *args],
        capture_output=True, text=True, timeout=300,
    )


# ------------------------------------------------------------- acceptance ---
def test_a_good_rootfs_passes(tmp_path: Path) -> None:
    rootfs = make_rootfs(tmp_path / "arene-rootfs-1.0.4.tar.gz")
    image_tar = make_image_tar(tmp_path / "docking-pro-image.tar")
    result = run_checker(str(rootfs), "--image-tar", str(image_tar), "--version", VERSION)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS" in result.stdout


# -------------------------------------------------------------- rejection ---
@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"build_mode": "dev"}, "not 'customer'"),
        ({"image_env": None}, "/etc/arene/env is missing"),
        ({"image_env": "PATH=/usr/bin\n"}, "has no BABEL_LIBDIR"),
        ({"wsl_conf": "[user]\ndefault=arene\n"}, "appendWindowsPath=false"),
        ({"serve": False}, "serve is missing"),
        ({"init_data": False}, "init-data is missing"),
        ({"serve_mode": 0o644}, "not executable"),
        ({"symlink_dirs": ("workspaces", "runs", "results", "config", "data"),
          "real_dirs": ("backups",)}, "not a symlink"),
        ({"symlink_dirs": ("runs", "results", "config", "data", "backups")},
         "/app/workspaces is not in the rootfs"),
        ({"secret": "app/vendor.env"}, "secret-bearing file"),
        ({"secret": "app/keys/update.pem"}, "secret-bearing file"),
        ({"mint_script": True}, "must not ship"),
        ({"copyright_files": 3}, "copyright files"),
        ({"rootfs_json": False}, "rootfs.json is missing"),
        ({"version": "9.9.9"}, "expected '1.0.4'"),
        ({"filler": 10}, "that is not a rootfs"),
    ],
)
def test_a_bad_rootfs_is_refused(tmp_path: Path, changes: dict, expected: str) -> None:
    rootfs = make_rootfs(tmp_path / "arene-rootfs-1.0.4.tar.gz", **changes)
    result = run_checker(str(rootfs), "--version", VERSION)
    assert result.returncode == 1, f"expected a refusal, got:\n{result.stdout}"
    assert expected in result.stdout + result.stderr, (
        f"refused, but not for {expected!r}:\n{result.stdout}{result.stderr}"
    )


def test_a_rootfs_from_another_image_is_refused(tmp_path: Path) -> None:
    """The one check that no amount of reading the rootfs can replace."""
    rootfs = make_rootfs(tmp_path / "arene-rootfs-1.0.4.tar.gz")
    other = make_image_tar(tmp_path / "docking-pro-image.tar", "sha256:" + "cd" * 32)
    result = run_checker(str(rootfs), "--image-tar", str(other), "--version", VERSION)
    assert result.returncode == 1
    assert "different binaries" in result.stderr


INDEX_ID = "sha256:" + "6f" * 32


def test_a_containerd_store_export_matches_its_own_image_tar(tmp_path: Path) -> None:
    """The first real export was refused here, with a message claiming two builds.

    On the containerd image store ``docker image inspect .Id`` -- which
    export-rootfs.sh records -- is the OCI index digest, while the tar's
    ``manifest.json`` names the config digest. Same image, two identifiers.
    """
    rootfs = make_rootfs(tmp_path / "arene-rootfs-1.0.4.tar.gz", image_id=INDEX_ID)
    tar = make_image_tar(tmp_path / "docking-pro-image.tar", IMAGE_ID, index_id=INDEX_ID)
    result = run_checker(str(rootfs), "--image-tar", str(tar), "--version", VERSION)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "matched its index digest" in result.stdout


def test_a_classic_store_export_matches_an_oci_image_tar(tmp_path: Path) -> None:
    rootfs = make_rootfs(tmp_path / "arene-rootfs-1.0.4.tar.gz")  # records the config digest
    tar = make_image_tar(tmp_path / "docking-pro-image.tar", IMAGE_ID, index_id=INDEX_ID)
    result = run_checker(str(rootfs), "--image-tar", str(tar), "--version", VERSION)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "matched its config digest" in result.stdout


def test_another_image_is_still_refused_against_an_oci_tar(tmp_path: Path) -> None:
    """Accepting a second kind of identifier must not make the gate accept anything."""
    rootfs = make_rootfs(tmp_path / "arene-rootfs-1.0.4.tar.gz", image_id="sha256:" + "cd" * 32)
    tar = make_image_tar(tmp_path / "docking-pro-image.tar", IMAGE_ID, index_id=INDEX_ID)
    result = run_checker(str(rootfs), "--image-tar", str(tar), "--version", VERSION)
    assert result.returncode == 1
    assert "different binaries" in result.stderr
    assert f"{INDEX_ID} (index)" in result.stderr and f"{IMAGE_ID} (config)" in result.stderr


def test_certifi_style_pem_outside_app_is_not_a_secret(tmp_path: Path) -> None:
    """A Debian rootfs carries *.pem legitimately; only /app is scanned."""
    rootfs = make_rootfs(tmp_path / "arene-rootfs-1.0.4.tar.gz",
                         secret="opt/venv/lib/python3.11/site-packages/certifi/cacert.pem")
    result = run_checker(str(rootfs), "--version", VERSION)
    assert result.returncode == 0, result.stdout + result.stderr


# ------------------------------------------------------- the gate's mode ----
def _pack(tmp_path: Path, *, image_tar: bool = True, notices: bool = True,
          rootfs_name: str = "arene-rootfs-1.0.4.tar.gz") -> Path:
    pack = tmp_path / "docking-pro-pro-v1.0.4"
    pack.mkdir()
    make_rootfs(pack / rootfs_name)
    (pack / "VERSION").write_text(f"{VERSION}\n", encoding="utf-8")
    # Every pack, WSL included, gets CUSTOMER_INSTALL.md
    # (scripts/update-customer.sh copies it unconditionally), so a fixture
    # without it models no real pack -- and the gate's reference check
    # refuses a pack holding no page at all rather than pass it vacuously.
    (pack / "CUSTOMER_INSTALL.md").write_text(
        "# Install\n\nSee `VERSION` for the build.\n", encoding="utf-8")
    if notices:
        (pack / "THIRD_PARTY_NOTICES.txt").write_text("notices\n", encoding="utf-8")
    if image_tar:
        make_image_tar(pack / "docking-pro-image.tar")
    return pack


def run_gate(pack: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [require_posix_bash(), GATE.as_posix(), pack.as_posix(), *args],
        capture_output=True, text=True, timeout=600, cwd=ROOT.as_posix(),
    )


def test_gate_detects_a_wsl_pack_and_passes_it(tmp_path: Path) -> None:
    result = run_gate(_pack(tmp_path))
    assert "(wsl pack)" in result.stdout, result.stdout + result.stderr
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS" in result.stdout
    # A WSL pack must not be judged by the Docker route's plumbing.
    assert "open.bat" not in result.stderr


def test_gate_refuses_a_wsl_pack_with_no_image_to_compare(tmp_path: Path) -> None:
    result = run_gate(_pack(tmp_path, image_tar=False))
    assert result.returncode == 1
    assert "--image-tar" in result.stderr


def test_gate_refuses_a_wsl_pack_without_the_notices(tmp_path: Path) -> None:
    result = run_gate(_pack(tmp_path, notices=False))
    assert result.returncode == 1
    assert "THIRD_PARTY_NOTICES.txt" in result.stderr


def test_gate_refuses_a_rootfs_that_is_not_the_packs_version(tmp_path: Path) -> None:
    result = run_gate(_pack(tmp_path, rootfs_name="arene-rootfs-1.0.3.tar.gz"))
    assert result.returncode == 1
    assert "arene-rootfs-1.0.4.tar.gz" in result.stderr


def test_gate_still_runs_the_docker_checks_on_a_docker_pack(tmp_path: Path) -> None:
    """--docker on a pack with no launchers must fail, not silently pass."""
    pack = _pack(tmp_path)
    result = run_gate(pack, "--docker")
    assert result.returncode == 1
    assert "(docker pack)" in result.stdout
