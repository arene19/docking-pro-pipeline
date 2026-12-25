"""Verify (and sign) the update manifest. One definition, both sides.

The release tooling signs ``latest.json``; the app verifies it before it
believes a word of it. Signer and verifier have to agree byte for byte on what
is signed, so both use the functions here: ``scripts/update_signing.py``
imports this module rather than keeping a second copy, because a hand-copied
canonical form is exactly the kind of thing that drifts and then fails on
release day.

What is signed is the manifest as canonical JSON **with the signature fields
removed**::

    json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

encoded UTF-8. Sorted keys and no spaces so neither side has to preserve the
other's formatting, and so a manifest can be pretty-printed for a human
without invalidating it.

The signature covers *every* field: the version, the download URLs, each
file's SHA-256, the channel, the ``fixes`` list and the ``manifest_url``
redirect. That last one is why this exists at all — an unsigned redirect would
let anyone who can answer one manifest request own every future update for
that install.

This is **not** the licence key (``DOCKING_PRO_LICENSE_PRIVATE_KEY``). The two
are deliberately different keys with different lifetimes.
"""

from __future__ import annotations

import base64
import json
from typing import Any

SIGNATURE_FIELDS = ("signature", "signature_alg")
ALGORITHM = "ed25519-v1"
PRIVATE_ENV = "DOCKING_PRO_UPDATE_PRIVATE_KEY"
PUBLIC_ENV = "DOCKING_PRO_UPDATE_PUBLIC_KEY"


class SigningUnavailable(RuntimeError):
    """The cryptography package is not installed on this machine."""


def _ed25519():
    try:
        from cryptography.hazmat.primitives.asymmetric import ed25519
    except ImportError as exc:  # pragma: no cover - depends on the machine
        raise SigningUnavailable(
            "The cryptography package is not installed here. pip install cryptography"
        ) from exc
    return ed25519


def canonical_bytes(manifest: dict[str, Any]) -> bytes:
    """The exact bytes that get signed and verified.

    This function is the contract between ``release.sh`` and the updater in
    the app. Changing it invalidates every manifest ever signed, which is what
    ``signature_alg`` is for.
    """
    body = {k: v for k, v in manifest.items() if k not in SIGNATURE_FIELDS}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sign_manifest(manifest: dict[str, Any], private_b64: str) -> dict[str, Any]:
    """Return a copy of ``manifest`` carrying its signature.

    Raises ``ValueError`` if the key is not a base64 Ed25519 private key.
    """
    ed25519 = _ed25519()
    try:
        key = ed25519.Ed25519PrivateKey.from_private_bytes(base64.b64decode(private_b64))
    except Exception as exc:
        raise ValueError(f"The private key is not a base64 Ed25519 key: {exc}") from exc
    signed = dict(manifest)
    signed.pop("signature", None)
    signed["signature_alg"] = ALGORITHM
    signature = key.sign(canonical_bytes(signed))
    signed["signature"] = base64.b64encode(signature).decode("ascii")
    return signed


def verify_manifest(manifest: Any, public_b64: str) -> tuple[bool, str]:
    """``(ok, reason)``. Never raises: a bad manifest is an answer, not a crash.

    An install runs this on whatever a server chose to send it, so every
    failure mode here has to come back as a reason rather than an exception.
    """
    if not isinstance(manifest, dict):
        return False, "the manifest is not a JSON object"
    if not str(public_b64 or "").strip():
        return False, "this install has no update public key"
    try:
        ed25519 = _ed25519()
    except SigningUnavailable as exc:  # pragma: no cover - depends on the machine
        return False, str(exc)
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
