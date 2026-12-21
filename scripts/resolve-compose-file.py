#!/usr/bin/env python3
"""Canonical Docker Compose file resolver for Arene Docking launchers.

Used by start.sh, stop scripts, Tauri desktop (lib.rs), and CI.
Rules (keep in sync with desktop/src-tauri/src/lib.rs fallback):
  1. --gpu / DOCKING_PRO_GPU=1 → docker-compose.customer.gpu.yml when present,
     else docker-compose.gpu.yml (dev)
  2. Explicit DOCKING_PRO_DEV=1, or install_root under DockingProBuild
     dev-root.txt — never treat a customer pack as dev just because that
     leftover file exists on the machine
  3. DOCKING_PRO_USE_PREBUILT=true → docker-compose.customer.yml
  4. Default → docker-compose.yml when present, else customer compose
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

DEFAULT = "docker-compose.yml"
CUSTOMER = "docker-compose.customer.yml"
CUSTOMER_GPU = "docker-compose.customer.gpu.yml"
GPU = "docker-compose.gpu.yml"


class ComposeResolveError(Exception):
    """No valid Docker Compose file could be resolved for this install root."""


def _read_dev_root_file() -> Path | None:
    localappdata = os.environ.get("LOCALAPPDATA", "").strip()
    if not localappdata:
        return None
    path = Path(localappdata) / "DockingProBuild" / "dev-root.txt"
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return None
    return Path(text)


def _env_get(root: Path, key: str) -> str | None:
    env_path = root / ".env"
    if not env_path.is_file():
        return None
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        name, _, value = line.partition("=")
        if name.strip() == key:
            return value.strip().strip('"').strip("'")
    return None


def env_prebuilt_enabled(root: Path) -> bool:
    value = _env_get(root, "DOCKING_PRO_USE_PREBUILT")
    if value is None:
        return False
    return value.lower() in ("true", "1", "yes")


def is_dev_mode(root: Path | None = None) -> bool:
    """Return True only for real source-tree / explicit-dev launches.

    Important: a leftover ``%LOCALAPPDATA%\\DockingProBuild\\dev-root.txt`` from a
    developer machine must NOT force every customer pack on that PC into
    ``docker-compose.yml`` (customer packs only ship ``docker-compose.customer.yml``).
    """
    flag = os.environ.get("DOCKING_PRO_DEV", "").strip().lower()
    if flag in ("1", "true", "yes"):
        return True
    if flag in ("0", "false", "no"):
        return False

    # Process env from customer launchers (open.bat / start-desktop).
    prebuilt = os.environ.get("DOCKING_PRO_USE_PREBUILT", "").strip().lower()
    if prebuilt in ("true", "1", "yes"):
        return False

    if root is not None:
        if env_prebuilt_enabled(root):
            return False
    dev_root = _read_dev_root_file()
    if dev_root is None or not dev_root.is_dir():
        return False
    if root is None:
        # Without an install root, do not infer global "everything is dev".
        return False
    try:
        resolved_root = root.resolve()
        resolved_dev = dev_root.resolve()
    except OSError:
        return False
    if resolved_root == resolved_dev:
        return True
    try:
        return resolved_root.is_relative_to(resolved_dev)
    except AttributeError:
        # Python < 3.9
        try:
            resolved_root.relative_to(resolved_dev)
            return True
        except ValueError:
            return False


def resolve_compose_file(root: Path, *, force_gpu: bool = False) -> str:
    root = root.resolve()
    gpu_requested = force_gpu or os.environ.get("DOCKING_PRO_GPU", "").strip() == "1"

    if gpu_requested:
        # 16#10: the customer GPU bundle used to win before is_dev_mode was ever
        # consulted, so a --gpu launch inside the source tree (where both files
        # exist) got the customer stack: pinned image, DOCKING_PRO_DEPLOY=customer
        # and no source mounts. The CPU branch below checks is_dev_mode first;
        # these two now agree.
        if is_dev_mode(root) and (root / GPU).is_file():
            return GPU
        # Customer GPU bundle first (prebuilt, no source mounts).
        if (root / CUSTOMER_GPU).is_file():
            return CUSTOMER_GPU
        if (root / GPU).is_file():
            return GPU
        if is_dev_mode(root) and (root / DEFAULT).is_file():
            return DEFAULT
        raise ComposeResolveError(
            f"GPU mode requested but neither {CUSTOMER_GPU} nor {GPU} found in {root}."
        )

    if is_dev_mode(root):
        if (root / DEFAULT).is_file():
            return DEFAULT
        # Dev marker present but this folder is a customer pack — fall through.
        if not (root / CUSTOMER).is_file():
            raise ComposeResolveError(f"Dev mode but {DEFAULT} not found in {root}.")

    if env_prebuilt_enabled(root):
        if (root / CUSTOMER).is_file():
            return CUSTOMER
        raise ComposeResolveError(
            "DOCKING_PRO_USE_PREBUILT=true is set but "
            f"{CUSTOMER} is missing from {root}."
        )

    if (root / DEFAULT).is_file():
        return DEFAULT

    if (root / CUSTOMER).is_file():
        raise ComposeResolveError(
            f"{CUSTOMER} is present, but .env must set DOCKING_PRO_USE_PREBUILT=true."
        )

    raise ComposeResolveError(
        f"No Docker Compose file found in {root}. Expected {DEFAULT} or {CUSTOMER}."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Resolve Arene Docking compose file name")
    parser.add_argument("--root", type=Path, default=Path("."), help="Install / project root")
    parser.add_argument("--gpu", action="store_true", help="Force GPU compose file")
    args = parser.parse_args(argv)
    try:
        print(resolve_compose_file(args.root, force_gpu=args.gpu))
    except ComposeResolveError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
