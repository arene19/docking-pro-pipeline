"""Update checking: the signed manifest, and the address it comes from.

Signing and verification live in :mod:`docking_pro.updates.signing`; which
address an install asks, and how a signed ``manifest_url`` moves it, live in
:mod:`docking_pro.updates.source`. Downloading and applying a payload is plan
step 10's remaining half and is not here yet.
"""

from __future__ import annotations

from docking_pro.updates.signing import (
    ALGORITHM,
    PRIVATE_ENV,
    PUBLIC_ENV,
    SIGNATURE_FIELDS,
    canonical_bytes,
    sign_manifest,
    verify_manifest,
)
from docking_pro.updates.source import (
    SHIPPED_PUBLIC_KEY,
    forget_redirect,
    record_redirect,
    redirect_in,
    resolve_manifest_url,
)

__all__ = [
    "ALGORITHM",
    "PRIVATE_ENV",
    "PUBLIC_ENV",
    "SIGNATURE_FIELDS",
    "SHIPPED_PUBLIC_KEY",
    "canonical_bytes",
    "forget_redirect",
    "record_redirect",
    "redirect_in",
    "resolve_manifest_url",
    "sign_manifest",
    "verify_manifest",
]
