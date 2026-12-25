#!/usr/bin/env python3
"""Vendor-only release gate: fail if secrets could ship to a customer.

Checks customer packs (folders), Docker image tars (``docker save`` output) and
single files (e.g. the desktop .exe) for:

* forbidden files: dev/vendor ``.env``, ``.env.backup*``, ``.env.pre-upgrade*``,
  ``vendor.env*``, the license mint script, PEM private keys;
* the literal values of vendor/dev secrets (the Ed25519 signing key in
  ``vendor.env``, the API/SSO/cookie/HMAC secrets in the dev ``.env`` and its
  backups) appearing inside any shipped file, including binaries.

Only file names and secret *names* are printed, never values.

A customer pack legitimately contains one generated ``.env`` at its root (a
fresh API key + the customer's license key). ``--pack`` allows exactly that
file, but it is still checked: it must not carry signing keys and none of its
values may equal a vendor/dev secret.

Do NOT ship this script in customer packs (it reads vendor.env).

Usage:
  python3 scripts/check_release_secrets.py --pack release/docking-pro-pro-v1.0.4
  python3 scripts/check_release_secrets.py docking-pro-image.tar
  python3 scripts/check_release_secrets.py "bin/Arene Docking.exe"
Exit status: 0 clean, 1 findings, 2 usage error.
"""
from __future__ import annotations

import argparse
import fnmatch
import glob
import os
import re
import sys
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

FORBIDDEN_NAMES = (
    ".env.backup*",
    ".env.pre-upgrade*",
    "vendor.env",
    "vendor.env.*",
    "generate-customer-license.sh",
)
ALLOWED_NAMES = ("vendor.env.example", ".env.example", ".env.customer.template")
# Keys whose values are vendor/dev secrets. DOCKING_PRO_LICENSE_KEY is a
# customer-facing credential (it is meant to ship), so it is not in this set.
SECRET_KEY_RE = re.compile(r"(SECRET|PRIVATE_KEY|API_KEY|HMAC_KEY|TOKEN|PASSWORD|COOKIE)")
SIGNING_KEYS = (
    "DOCKING_PRO_LICENSE_PRIVATE_KEY",
    "DOCKING_PRO_LICENSE_SECRET",
    # The update signing key (scripts/update_signing.py). A leak of this one
    # lets somebody sign an update that every install will accept, so it is
    # the single worst thing that could travel in a customer pack.
    "DOCKING_PRO_UPDATE_PRIVATE_KEY",
)
MAX_SCAN_BYTES = 64 * 1024 * 1024
MIN_SECRET_LEN = 12


def parse_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return out
    for line in text.splitlines():
        m = re.match(r"^\s*(?:export\s+)?([A-Z_][A-Z0-9_]*)\s*=\s*(.*)$", line.strip())
        if m:
            out[m.group(1)] = m.group(2).strip().strip("'\"")
    return out


def load_known_secrets(extra_env_files: list[Path]) -> dict[bytes, str]:
    """Map secret value bytes -> label like 'vendor.env:DOCKING_PRO_LICENSE_PRIVATE_KEY'."""
    sources: list[tuple[Path, bool]] = [(REPO / "vendor.env", True), (REPO / ".env", False)]
    backup_dir = Path(
        os.environ.get("DOCKING_PRO_ENV_BACKUP_DIR", REPO.parent / "secrets-archive" / "env-backups")
    )
    for p in sorted(glob.glob(str(backup_dir / ".env*"))) + sorted(glob.glob(str(REPO / ".env.backup*"))):
        sources.append((Path(p), False))
    sources += [(p, False) for p in extra_env_files]
    known: dict[bytes, str] = {}
    for path, take_all in sources:
        for key, val in parse_env(path).items():
            if len(val) < MIN_SECRET_LEN or val.startswith("REPLACE_WITH"):
                continue
            if take_all or SECRET_KEY_RE.search(key):
                known.setdefault(val.encode(), f"{path.name}:{key}")
    return known


class Report:
    def __init__(self) -> None:
        self.findings: list[str] = []

    def add(self, where: str, why: str) -> None:
        self.findings.append(f"{where}: {why}")


def name_forbidden(name: str) -> bool:
    if name in ALLOWED_NAMES:
        return False
    return any(fnmatch.fnmatch(name, pat) for pat in FORBIDDEN_NAMES)


def scan_bytes(data: bytes, where: str, known: dict[bytes, str], rep: Report) -> None:
    for val, label in known.items():
        if val in data:
            rep.add(where, f"contains the value of {label}")
    if b"-----BEGIN" in data and b"PRIVATE KEY-----" in data:
        rep.add(where, "contains a PEM private key")


def check_pack_env(path: Path, where: str, known: dict[bytes, str], rep: Report) -> None:
    env = parse_env(path)
    for k in SIGNING_KEYS:
        if env.get(k):
            rep.add(where, f"customer .env sets {k}")
    for k, v in env.items():
        label = known.get(v.encode())
        if label and len(v) >= MIN_SECRET_LEN:
            rep.add(where, f"{k} reuses a vendor/dev secret ({label})")


def scan_dir(root: Path, known: dict[bytes, str], rep: Report, allow_pack_env: bool) -> None:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in (".git", "node_modules", "__pycache__")]
        for fn in filenames:
            p = Path(dirpath) / fn
            rel = p.relative_to(root).as_posix()
            if fn == ".env":
                if allow_pack_env and Path(dirpath) == root:
                    check_pack_env(p, rel, known, rep)
                    continue
                rep.add(rel, "a .env file outside the pack root (dev/vendor .env must never ship)")
                continue
            if name_forbidden(fn):
                rep.add(rel, "forbidden secret-bearing file")
                continue
            if fn.endswith(".tar") and tarfile.is_tarfile(p):
                scan_image_tar(p, known, rep, prefix=f"{rel}!")
                continue
            try:
                if p.is_symlink() or p.stat().st_size > MAX_SCAN_BYTES:
                    continue
                scan_bytes(p.read_bytes(), rel, known, rep)
            except OSError:
                continue


def _scan_layer(tf: tarfile.TarFile, where: str, known: dict[bytes, str], rep: Report) -> None:
    for m in tf:
        if not m.isfile():
            continue
        base = m.name.rsplit("/", 1)[-1]
        if base.startswith(".wh."):
            continue
        if base == ".env" or name_forbidden(base):
            rep.add(f"{where}{m.name}", "forbidden secret-bearing file in image")
            continue
        # Content scan only our own tree; OS/site-packages are third-party.
        name = m.name.lstrip("./")
        if name.startswith("app/") and m.size <= MAX_SCAN_BYTES:
            f = tf.extractfile(m)
            if f is not None:
                scan_bytes(f.read(), f"{where}{m.name}", known, rep)


def scan_image_tar(path: Path, known: dict[bytes, str], rep: Report, prefix: str = "") -> None:
    with tarfile.open(path, "r:*") as outer:
        for m in outer:
            if not m.isfile():
                continue
            f = outer.extractfile(m)
            if f is None:
                continue
            is_layer = m.name.endswith("layer.tar") or m.name.startswith("blobs/")
            if not is_layer:
                if m.size <= MAX_SCAN_BYTES:
                    scan_bytes(f.read(), f"{prefix}{path.name}:{m.name}", known, rep)
                continue
            try:
                with tarfile.open(fileobj=f, mode="r|*") as layer:
                    _scan_layer(layer, f"{prefix}{path.name}:{m.name[:19]}:/", known, rep)
            except tarfile.ReadError:
                continue  # config/manifest JSON blobs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*", type=Path)
    ap.add_argument("--pack", action="append", type=Path, default=[],
                    help="customer pack folder (its root .env is allowed but value-checked)")
    ap.add_argument("--secrets-env", action="append", type=Path, default=[],
                    help="extra env file whose secret values must not ship (testing)")
    args = ap.parse_args(argv)
    targets = [(p, False) for p in args.paths] + [(p, True) for p in args.pack]
    if not targets:
        ap.print_usage(sys.stderr)
        return 2
    known = load_known_secrets(args.secrets_env)
    if not (REPO / "vendor.env").exists():
        print("[check-release-secrets] note: vendor.env not found; checking dev secrets only", file=sys.stderr)
    rep = Report()
    for path, is_pack in targets:
        if not path.exists():
            print(f"[check-release-secrets] missing: {path}", file=sys.stderr)
            return 2
        if path.is_dir():
            scan_dir(path, known, rep, allow_pack_env=is_pack)
        elif tarfile.is_tarfile(path) and path.suffix == ".tar":
            scan_image_tar(path, known, rep)
        else:
            if path.name == ".env" or name_forbidden(path.name):
                rep.add(str(path), "forbidden secret-bearing file")
            elif path.stat().st_size <= MAX_SCAN_BYTES * 4:
                scan_bytes(path.read_bytes(), str(path), known, rep)
    if rep.findings:
        print(f"[check-release-secrets] FAIL: {len(rep.findings)} finding(s)", file=sys.stderr)
        for f in rep.findings:
            print(f"  - {f}", file=sys.stderr)
        return 1
    print(f"[check-release-secrets] OK: {', '.join(str(p) for p, _ in targets)} "
          f"({len(known)} known secret values checked)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
