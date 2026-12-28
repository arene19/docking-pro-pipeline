#!/usr/bin/env python3
"""Check an exported WSL rootfs the way assert-customer-pack.sh checks an image tar.

    scripts/wsl/check_rootfs.py <rootfs.tar[.gz]> [--image-tar docking-pro-image.tar]
                                [--version 1.0.4] [--quiet]

The WSL route ships a whole Linux filesystem instead of an image tar, so the
release gate has more to look at, not less (plan step 2, "Release gate"):

  * it is the *customer* build, and the same build as the Docker route's image
    (``/etc/arene/rootfs.json`` records the image id ``docker export`` throws
    away; ``--image-tar`` compares it with the config digest inside the saved
    image);
  * the launcher, the image's own ENV and ``/etc/wsl.conf`` survived the export
    -- without the ENV file Open Babel and P2Rank fail at run time, and without
    ``appendWindowsPath=false`` a lab's own ``vina.exe`` can win ``shutil.which``;
  * the data directories are symlinks out of the distro, so an upgrade that
    swaps the distro cannot delete a customer's runs;
  * the Debian copyright files are still there, because we now distribute the
    packages themselves rather than a container image of them;
  * and the Dockerfile's secret-file scan still holds over ``/app``.

One streaming pass over the tar; it never extracts anything.
"""

from __future__ import annotations

import argparse
import fnmatch
import io
import json
import posixpath
import sys
import tarfile
from pathlib import Path

# Same patterns as the Dockerfile's release-safety scan, and like it they apply
# to /app only: a Debian rootfs legitimately carries *.pem (ca-certificates,
# certifi) all over /etc and /opt/venv.
SECRET_PATTERNS = (".env", ".env.backup*", ".env.pre-upgrade*", "vendor.env*", "*.pem")
MUST_NOT_SHIP = ("app/scripts/generate-customer-license.sh",)
DATA_DIRS = ("workspaces", "runs", "results", "config", "data", "backups")
IMAGE_ENV_REQUIRED = ("PATH", "BABEL_LIBDIR", "BABEL_DATADIR", "P2RANK_HOME")
MIN_COPYRIGHT_FILES = 50


class Findings:
    def __init__(self, quiet: bool = False) -> None:
        self.failures: list[str] = []
        self.quiet = quiet

    def ok(self, message: str) -> None:
        if not self.quiet:
            print(f"[check-rootfs] OK: {message}")

    def fail(self, message: str) -> None:
        self.failures.append(message)
        print(f"[check-rootfs] FAIL: {message}", file=sys.stderr)


def _read(tf: tarfile.TarFile, member: tarfile.TarInfo) -> bytes:
    handle = tf.extractfile(member)
    return b"" if handle is None else handle.read()


def scan(path: Path) -> dict:
    """One pass over the rootfs tar, collecting everything the checks need."""
    found: dict = {
        "rootfs_json": None,
        "build_mode": None,
        "version": None,
        "serve_mode": None,
        "init_data_mode": None,
        "wsl_conf": None,
        "image_env": None,
        "symlinks": {},
        "copyright_files": 0,
        "secrets": [],
        "forbidden": [],
        "members": 0,
    }
    mode = "r:gz" if path.suffix == ".gz" else "r:"
    with tarfile.open(path, mode) as tf:
        for member in tf:
            found["members"] += 1
            name = member.name.lstrip("./")
            if name == "etc/arene/rootfs.json":
                found["rootfs_json"] = _read(tf, member).decode("utf-8", "replace")
            elif name == "app/.docking_pro_build_mode":
                found["build_mode"] = _read(tf, member).decode("utf-8", "replace").strip()
            elif name == "app/VERSION":
                found["version"] = _read(tf, member).decode("utf-8", "replace").strip()
            elif name == "opt/arene/bin/serve":
                found["serve_mode"] = member.mode
            elif name == "opt/arene/bin/init-data":
                found["init_data_mode"] = member.mode
            elif name == "etc/wsl.conf":
                found["wsl_conf"] = _read(tf, member).decode("utf-8", "replace")
            elif name == "etc/arene/env":
                found["image_env"] = _read(tf, member).decode("utf-8", "replace")
            elif name in {f"app/{d}" for d in DATA_DIRS}:
                found["symlinks"][name[len("app/"):]] = (
                    member.linkname if member.issym() else None
                )
            elif fnmatch.fnmatch(name, "usr/share/doc/*/copyright"):
                found["copyright_files"] += 1
            if name in MUST_NOT_SHIP:
                found["forbidden"].append(name)
            if name.startswith("app/"):
                base = posixpath.basename(name)
                if any(fnmatch.fnmatch(base, pat) for pat in SECRET_PATTERNS):
                    found["secrets"].append(name)
    return found


def _as_digest(ref: str) -> str:
    """``blobs/sha256/<hex>``, ``<hex>.json`` or ``sha256:<hex>`` -> ``sha256:<hex>``."""
    name = posixpath.basename(ref)
    if name.endswith(".json"):
        name = name[: -len(".json")]
    return name if name.startswith("sha256:") else f"sha256:{name}"


def image_tar_identities(path: Path) -> dict[str, str] | None:
    """Every digest that names the image in a ``docker save`` tar.

    Which one ``docker image inspect --format '{{.Id}}'`` reports -- and so
    which one ``export-rootfs.sh`` records -- depends on the image store. The
    classic store reports the CONFIG digest, which ``manifest.json`` names. The
    containerd store reports the OCI INDEX digest, which ``index.json`` names,
    and its ``manifest.json`` still names the config. Both identify the same
    image; an index digest commits to the manifests, which commit to the config
    and every layer, so it is if anything the stronger of the two.

    Comparing one kind against the other refused an honest pack on the first
    real export, with a message claiming two different builds. Returns
    ``{digest: kind}``, or None for a tar with no ``manifest.json``.
    """
    manifest = index = None
    with tarfile.open(path, "r:") as tf:
        for member in tf:
            name = member.name[2:] if member.name.startswith("./") else member.name
            if name == "manifest.json":
                manifest = json.loads(_read(tf, member).decode("utf-8"))
            elif name == "index.json":
                index = json.loads(_read(tf, member).decode("utf-8"))
            if manifest is not None and index is not None:
                break
    if manifest is None:
        return None
    ids = {_as_digest(manifest[0]["Config"]): "config"}
    for entry in (index or {}).get("manifests", []):
        digest = entry.get("digest", "")
        if digest.startswith("sha256:"):
            ids.setdefault(digest, "index")
    return ids


def check(rootfs: Path, image_tar: Path | None, version: str | None,
          quiet: bool = False) -> int:
    f = Findings(quiet)
    found = scan(rootfs)

    if found["members"] < 1000:
        f.fail(f"{rootfs.name} has only {found['members']} entries; that is not a rootfs")
        return 1
    f.ok(f"{found['members']} entries")

    # --- the same build as the Docker route ----------------------------------
    manifest = None
    if not found["rootfs_json"]:
        f.fail("/etc/arene/rootfs.json is missing (scripts/wsl/export-rootfs.sh writes it)")
    else:
        try:
            manifest = json.loads(found["rootfs_json"])
        except json.JSONDecodeError as exc:
            f.fail(f"/etc/arene/rootfs.json does not parse: {exc}")
    if manifest is not None:
        for key in ("image", "image_id", "version", "build_mode"):
            if not manifest.get(key):
                f.fail(f"/etc/arene/rootfs.json has no {key}")
        f.ok(f"built from {manifest.get('image')} ({manifest.get('image_id', '')[:19]})")

    if found["build_mode"] != "customer":
        f.fail(
            "/app/.docking_pro_build_mode is "
            f"{found['build_mode']!r}, not 'customer': this rootfs was exported from a "
            "development image and is_production_deploy() would be False at the customer"
        )
    else:
        f.ok("build marker is customer")

    if manifest is not None and found["build_mode"] != manifest.get("build_mode"):
        f.fail(
            f"rootfs.json says build_mode={manifest.get('build_mode')!r} but the marker "
            f"in the filesystem says {found['build_mode']!r}"
        )

    if version is not None:
        if found["version"] != version:
            f.fail(f"/app/VERSION is {found['version']!r}, expected {version!r}")
        elif manifest is not None and manifest.get("version") != version:
            f.fail(f"rootfs.json version is {manifest.get('version')!r}, expected {version!r}")
        else:
            f.ok(f"version {version}")

    if image_tar is not None:
        ids = image_tar_identities(image_tar)
        recorded = manifest.get("image_id") if manifest is not None else None
        if ids is None:
            f.fail(f"{image_tar.name} has no manifest.json; is it a docker save tar?")
        elif manifest is None:
            pass  # already reported
        elif recorded not in ids:
            held = ", ".join(f"{d} ({k})" for d, k in ids.items())
            f.fail(
                f"the rootfs was exported from {recorded} but "
                f"{image_tar.name} holds {held}: the two routes would ship different "
                "binaries and so different scores"
            )
        else:
            f.ok(f"same image as {image_tar.name} (matched its {ids[recorded]} digest)")

    # --- what the export drops, and what we put back -------------------------
    for tool, mode in (("serve", found["serve_mode"]), ("init-data", found["init_data_mode"])):
        if mode is None:
            f.fail(f"/opt/arene/bin/{tool} is missing"
                   + ("; nothing would start the API" if tool == "serve"
                      else "; the installer could not point the distro at the data folder"))
        elif not mode & 0o111:
            f.fail(f"/opt/arene/bin/{tool} is not executable (mode {mode:o})")
    if found["serve_mode"] and found["init_data_mode"]:
        f.ok("serve and init-data are present and executable")

    if not found["image_env"]:
        f.fail("/etc/arene/env is missing; docker export drops the image ENV and "
               "Open Babel and P2Rank fail without it")
    else:
        names = {
            line.split("=", 1)[0]
            for line in found["image_env"].splitlines()
            if "=" in line
        }
        missing = [n for n in IMAGE_ENV_REQUIRED if n not in names]
        if missing:
            f.fail(f"/etc/arene/env has no {', '.join(missing)}")
        else:
            f.ok(f"/etc/arene/env carries {len(names)} variables")

    conf = found["wsl_conf"] or ""
    if "appendWindowsPath=false" not in conf.replace(" ", ""):
        f.fail("/etc/wsl.conf does not set appendWindowsPath=false; Windows PATH "
               "entries would reach the pipeline and a lab's own vina.exe could win")
    elif "default=arene" not in conf.replace(" ", ""):
        f.fail("/etc/wsl.conf does not set the default user to arene")
    else:
        f.ok("/etc/wsl.conf keeps the Windows PATH out")

    # --- customer data survives an upgrade -----------------------------------
    links_ok = True
    for name in DATA_DIRS:
        target = found["symlinks"].get(name, "missing")
        if target == "missing":
            f.fail(f"/app/{name} is not in the rootfs at all")
            links_ok = False
        elif target is None:
            f.fail(f"/app/{name} is a real directory, not a symlink: an upgrade swaps "
                   "the whole distro and would delete it")
            links_ok = False
        elif target != f"/var/lib/arene/{name}":
            f.fail(f"/app/{name} points at {target}, not /var/lib/arene/{name}")
            links_ok = False
    if links_ok:
        f.ok("data directories point outside the distro")

    # --- the things we now distribute ourselves ------------------------------
    if found["copyright_files"] < MIN_COPYRIGHT_FILES:
        f.fail(f"only {found['copyright_files']} /usr/share/doc/*/copyright files; the "
               "rootfs ships the Debian packages themselves, so their licences have to "
               "ship with them")
    else:
        f.ok(f"{found['copyright_files']} package copyright files")

    if found["secrets"]:
        f.fail(f"secret-bearing file(s) under /app: {', '.join(sorted(found['secrets']))}")
    else:
        f.ok("no secret-bearing files under /app")

    if found["forbidden"]:
        f.fail(f"must not ship: {', '.join(sorted(found['forbidden']))}")
    else:
        f.ok("no licence mint script")

    if f.failures:
        print(f"[check-rootfs] FAILED {rootfs.name}: {len(f.failures)} problem(s)",
              file=sys.stderr)
        return 1
    print(f"[check-rootfs] PASS {rootfs.name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("rootfs", type=Path)
    parser.add_argument("--image-tar", type=Path, default=None,
                        help="docking-pro-image.tar, to prove both routes ship one build")
    parser.add_argument("--version", default=None, help="expected VERSION")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    if not args.rootfs.is_file():
        print(f"[check-rootfs] FAIL: {args.rootfs} does not exist", file=sys.stderr)
        return 2
    return check(args.rootfs, args.image_tar, args.version, args.quiet)


if __name__ == "__main__":
    raise SystemExit(main())
