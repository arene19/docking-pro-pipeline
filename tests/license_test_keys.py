"""Ephemeral Ed25519 helpers for license tests (never use production keys)."""

from __future__ import annotations

import base64

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=") + "="


def mint_test_keypair() -> tuple[str, str]:
    """Return (private_b64, public_b64) for a throwaway Ed25519 pair."""
    private = Ed25519PrivateKey.generate()
    priv_b64 = _b64(
        private.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    pub_b64 = _b64(
        private.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
    )
    return priv_b64, pub_b64


def install_test_keypair(monkeypatch) -> str:
    """Monkeypatch embedded public key + env private key; return private_b64."""
    import docking_pro.licensing.license_manager as lm

    priv_b64, pub_b64 = mint_test_keypair()
    monkeypatch.setattr(lm, "_LICENSE_PUBLIC_KEY_B64", pub_b64)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", priv_b64)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    return priv_b64


_PAID = {"pro": "pro", "biotech": "pro", "premium": "pro", "enterprise": "enterprise"}


def make_development_issuer(maintenance_end: str = "2099-12-31"):
    """Return ``(issuer, public_b64)`` for ``arm_development_licence_issuer``.

    The issuer turns a paid ``DOCKING_PRO_TIER`` value into a real Ed25519 key
    signed with a keypair that exists only in this process, so the production
    verifier checks it like any vendor key. Unknown or Academic tiers get ``""``.
    """
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey as _Priv

    import docking_pro.licensing.license_manager as lm

    priv_b64, pub_b64 = mint_test_keypair()
    private = _Priv.from_private_bytes(base64.urlsafe_b64decode(priv_b64))
    cache: dict[str, str] = {}

    def issue(tier_name: str) -> str:
        tier = _PAID.get(str(tier_name or "").strip().lower())
        if tier is None:
            return ""
        if tier not in cache:
            cache[tier] = lm._sign_ed25519(f"{tier}:{maintenance_end}", private)
        return cache[tier]

    return issue, pub_b64


def arm_development_issuer() -> None:
    """Arm a fresh in-process issuer (what conftest does for the session)."""
    import docking_pro.licensing.license_manager as lm

    issuer, pub = make_development_issuer()
    lm.arm_development_licence_issuer(issuer, pub)
