#!/usr/bin/env python3
"""The update signing key: make one, sign a manifest, verify a manifest.

This is the key the *app* trusts to decide that a download is ours. It is a
different key from the Ed25519 licence key in ``vendor.env``
(``DOCKING_PRO_LICENSE_PRIVATE_KEY``), deliberately: a leak of one must not
compromise the other, and they have different lifetimes — a licence key is
rotated when a customer relationship changes, an update key only if it leaks,
and rotating the update key means every install needs a new public key.

    python3 scripts/update_signing.py keygen
    python3 scripts/update_signing.py sign latest.json
    python3 scripts/update_signing.py verify latest.json --public-key <b64>

## What is signed, exactly

The manifest, as canonical JSON, **with the signature fields removed**:

    json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

encoded UTF-8. Sorted keys and no spaces so that signer and verifier agree
byte for byte without either one preserving the other's formatting, and so a
manifest can be pretty-printed for a human without invalidating it.

The signature covers **every** field, which is the point: the version, the
download URLs, each file's SHA-256, the channel, the ``fixes`` list and the
``manifest_url`` redirect. An attacker who can answer the manifest request can
therefore change none of them — including where the next check goes.

The payload files themselves are not signed individually. Their SHA-256 is in
the signed manifest, which is equivalent and much cheaper: the client verifies
the manifest's signature, then checks each file it downloads against the hash
the manifest gave.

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

SIGNATURE_FIELDS = ("signature", "signature_alg")
ALGORITHM = "ed25519-v1"
PRIVATE_ENV = "DOCKING_PRO_UPDATE_PRIVATE_KEY"
PUBLIC_ENV = "DOCKING_PRO_UPDATE_PUBLIC_KEY"


def _ed25519():
    try:
        from cryptography.hazmat.primitives.asymmetric import ed25519
    except ImportError:  # pragma: no cover - depends on the machine
        sys.exit("The cryptography package is not installed here. pip install cryptography")
    return ed25519


def canonical_bytes(manifest: dict[str, Any]) -> bytes:
    """The exact bytes that get signed and verified.

    Both sides must produce these identically, so this function is the
    contract between ``release.sh`` and the updater in the app. Changing it
    invalidates every manifest ever signed, which is what ``signature_alg``
    is for.
    """
    body = {k: v for k, v in manifest.items() if k not in SIGNATURE_FIELDS}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sign_manifest(manifest: dict[str, Any], private_b64: str) -> dict[str, Any]:
    """Return a copy of ``manifest`` carrying its signature."""
    ed25519 = _ed25519()
    try:
        key = ed25519.Ed25519PrivateKey.from_private_bytes(base64.b64decode(private_b64))
    except Exception as exc:
        sys.exit(f"The private key is not a base64 Ed25519 key: {exc}")
    signed = dict(manifest)
    signed.pop("signature", None)
    signed["signature_alg"] = ALGORITHM
    signature = key.sign(canonical_bytes(signed))
    signed["signature"] = base64.b64encode(signature).decode("ascii")
    return signed


def verify_manifest(manifest: dict[str, Any], public_b64: str) -> tuple[bool, str]:
    """``(ok, reason)``. Never raises: a bad manifest is an answer, not a crash."""
    ed25519 = _ed25519()
    # Order matters for the message, not for the outcome: a manifest with
    # neither field is "not signed", which is the common and useful answer,
    # while one that names an algorithm we do not know is a different problem.
    signature_b64 = str(manifest.get("signature") or "")
    if not signature_b64:
        return False, "the manifest is not signed"
    algorithm = str(manifest.get("signature_alg") or "")
    if algorithm != ALGORITHM:
        return False, f"unknown signature algorithm {algorithm!r} (expected {ALGORITHM})"
    try:
        key = ed25519.Ed25519PublicKey.from_public_bytes(base64.b64decode(public_b64))
    except Exception as exc:
        return False, f"the public key is not a base64 Ed25519 key: {exc}"
    try:
        signature = base64.b64decode(signature_b64)
    except Exception:
        return False, "the signature is not valid base64"
    try:
        key.verify(signature, canonical_bytes(manifest))
    except Exception:
        return False, "the signature does not match this manifest"
    return True, ""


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
