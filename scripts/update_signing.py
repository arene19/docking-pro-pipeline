#!/usr/bin/env python3
"""The update signing key: make one, sign a manifest, verify a manifest.

This is the key the *app* trusts to decide that a download is ours. It is a
different key from the Ed25519 licence key in ``vendor.env``
(``DOCKING_PRO_LICENSE_PRIVATE_KEY``), deliberately: a leak of one must not
compromise the other, and they have different lifetimes - a licence key is
rotated when a customer relationship changes, an update key only if it leaks,
and rotating the update key means every install needs a new public key.

    python3 scripts/update_signing.py keygen
    python3 scripts/update_signing.py sign latest.json
    python3 scripts/update_signing.py verify latest.json --public-key <b64>

## What is signed, exactly

:mod:`docking_pro.updates.signing` says, and this script imports it rather
than keeping a second copy: the app has to verify exactly what this signs, and
two copies of a canonical form are two copies that can drift. In short: the
manifest as canonical JSON with the signature fields removed, which covers
every field including the ``manifest_url`` redirect.

Exit status: 0 fine, 1 verification failed or refused, 2 usage error.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from docking_pro.updates.signing import (  # noqa: E402
    ALGORITHM,
    PRIVATE_ENV,
    PUBLIC_ENV,
    SIGNATURE_FIELDS,
    SigningUnavailable,
    canonical_bytes,
    verify_manifest,
)
from docking_pro.updates.signing import sign_manifest as _sign_manifest  # noqa: E402

__all__ = [
    "ALGORITHM",
    "PRIVATE_ENV",
    "PUBLIC_ENV",
    "SIGNATURE_FIELDS",
    "canonical_bytes",
    "sign_manifest",
    "verify_manifest",
]


def _ed25519():
    try:
        from cryptography.hazmat.primitives.asymmetric import ed25519
    except ImportError:  # pragma: no cover - depends on the machine
        sys.exit("The cryptography package is not installed here. pip install cryptography")
    return ed25519


def sign_manifest(manifest: dict[str, Any], private_b64: str) -> dict[str, Any]:
    """Sign, and turn a bad key into a usage error rather than a traceback."""
    try:
        return _sign_manifest(manifest, private_b64)
    except SigningUnavailable as exc:  # pragma: no cover - depends on the machine
        sys.exit(str(exc))
    except ValueError as exc:
        sys.exit(str(exc))


# ---------------------------------------------------------------- commands


def cmd_keygen(args: argparse.Namespace) -> int:
    ed25519 = _ed25519()
    from cryptography.hazmat.primitives import serialization

    private = ed25519.Ed25519PrivateKey.generate()
    private_b64 = base64.b64encode(
        private.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
    ).decode("ascii")
    public_b64 = base64.b64encode(
        private.public_key().public_bytes(
            encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
        )
    ).decode("ascii")

    print("A new update signing key.\n")
    print("1. Put the private half in vendor.env, which is never shipped:\n")
    print(f"   {PRIVATE_ENV}={private_b64}\n")
    print("2. Put the public half in the app, where every install will trust it:\n")
    print(f"   {PUBLIC_ENV}={public_b64}\n")
    print("Keep a copy of the private half somewhere you will still have it in five")
    print("years and nobody else ever has. Losing it means no install can be updated")
    print("again without a new build carrying a new public key; leaking it means")
    print("somebody else can sign an update that every install will accept.")
    print("\nThis is NOT the licence key (DOCKING_PRO_LICENSE_PRIVATE_KEY). Do not")
    print("reuse one for the other.")
    return 0


def _load(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit(f"Could not read {path}: {exc}")
    if not isinstance(data, dict):
        sys.exit(f"{path} is not a JSON object")
    return data


def cmd_sign(args: argparse.Namespace) -> int:
    private_b64 = args.private_key or os.environ.get(PRIVATE_ENV, "")
    if not private_b64:
        sys.exit(f"No signing key. Pass --private-key or set {PRIVATE_ENV} (vendor.env).")
    path = Path(args.manifest)
    signed = sign_manifest(_load(path), private_b64)
    out = Path(args.output) if args.output else path
    out.write_text(json.dumps(signed, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Signed {out} (signature {signed['signature'][:16]}...)")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    public_b64 = args.public_key or os.environ.get(PUBLIC_ENV, "")
    if not public_b64:
        sys.exit(f"No public key. Pass --public-key or set {PUBLIC_ENV}.")
    ok, reason = verify_manifest(_load(Path(args.manifest)), public_b64)
    if ok:
        print(f"{args.manifest}: signature good")
        return 0
    print(f"{args.manifest}: REFUSED - {reason}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Make, use and check the update signing key.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("keygen", help="Make a new update signing key.").set_defaults(func=cmd_keygen)

    p_sign = sub.add_parser("sign", help="Sign a manifest in place.")
    p_sign.add_argument("manifest")
    p_sign.add_argument("--private-key", default="", help=f"Base64 key (or {PRIVATE_ENV}).")
    p_sign.add_argument("--output", default="", help="Write here instead of in place.")
    p_sign.set_defaults(func=cmd_sign)

    p_verify = sub.add_parser("verify", help="Check a manifest's signature.")
    p_verify.add_argument("manifest")
    p_verify.add_argument("--public-key", default="", help=f"Base64 key (or {PUBLIC_ENV}).")
    p_verify.set_defaults(func=cmd_verify)

    args = parser.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
