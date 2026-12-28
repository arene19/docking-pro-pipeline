"""Update checking: the signed manifest, and the address it comes from.

Signing and verification live in :mod:`docking_pro.updates.signing`; which
address an install asks, and how a signed ``manifest_url`` moves it, live in
:mod:`docking_pro.updates.source`. Downloading a payload that manifest names,
checking it and applying it live in :mod:`docking_pro.updates.client`.
"""

from __future__ import annotations

from docking_pro.updates.client import (
    DEFAULT_KINDS,
    KINDS,
    CodeLayerApplier,
    Decision,
    Payload,
    UpdateRefused,
    apply_from_file,
    apply_payload,
    decide,
    download_payload,
    installed_base_sha256,
    payload_hosts,
    read_offline_bundle,
    update_from_manifest,
    write_offline_bundle,
)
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
    SHIPPED_MANIFEST_URL,
    SHIPPED_PUBLIC_KEY,
    forget_redirect,
    manifest_fetch_url,
    record_redirect,
    redirect_in,
    resolve_manifest_url,
)

__all__ = [
    "ALGORITHM",
    "DEFAULT_KINDS",
    "KINDS",
    "CodeLayerApplier",
    "Decision",
    "Payload",
    "UpdateRefused",
    "apply_from_file",
    "apply_payload",
    "decide",
    "download_payload",
    "installed_base_sha256",
    "payload_hosts",
    "read_offline_bundle",
    "update_from_manifest",
    "write_offline_bundle",
    "PRIVATE_ENV",
    "PUBLIC_ENV",
    "SIGNATURE_FIELDS",
    "SHIPPED_MANIFEST_URL",
    "SHIPPED_PUBLIC_KEY",
    "canonical_bytes",
    "forget_redirect",
    "manifest_fetch_url",
    "record_redirect",
    "redirect_in",
    "resolve_manifest_url",
    "sign_manifest",
    "verify_manifest",
]
