"""Where this install asks for the update manifest, and how that address moves.

Updates ship from GitHub Releases to begin with. Moving them to a host of our
own later only works while the old host still answers, and only if installs
*take the new address when they are told*. That is the ``manifest_url`` field:
optional, inside the signed manifest body, and the whole of the migration
mechanism.

    configured address  ->  GET latest.json  ->  verify signature
                                             ->  manifest_url differs?
                                             ->  write it here, use it next time

Two rules, both of which matter more than they look:

* **Only a verified manifest can redirect.** Anyone who can answer one manifest
  request for one install would otherwise own every future update for it. The
  signature is checked before this module is asked to record anything.
* **Only to HTTPS.** A signed redirect to ``http://`` would turn one key
  compromise into a permanent downgrade, so the target is refused outright.

The address an install ends up on is its own state, not vendor configuration,
so it lives in ``data/product/update_source.json`` beside the install's other
product state and not in ``config/product.yaml``, which is ours to write and
a customer's to read. If the configured address later changes to something
else, a recorded redirect is dropped: whoever edited the configuration meant
it, and a stale redirect would quietly override them.
"""

from __future__ import annotations

import ipaddress
import json
import re
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from docking_pro.logging_config import get_logger
from docking_pro.paths import get_project_root

logger = get_logger(__name__)

STORE_NAME = "update_source.json"
MAX_URL_LENGTH = 400
# The public key a release build trusts: the public half of the update signing
# key generated on 2026-12-27 (scripts/update_signing.py keygen). The private
# half is DOCKING_PRO_UPDATE_PRIVATE_KEY in vendor.env and never ships. It has
# to be in the build before the first customer install: an install with no key
# verifies no manifest, so it can neither be updated
# (docking_pro.updates.client) nor follow a signed change of update host
# (check_for_update in docking_pro.api.product_routes), and nothing can add the
# key to it later except a manual reinstall. config/product.yaml's
# update_public_key still overrides it, to try a manifest signed with a
# development key. Changing this value strands every install that carries the
# old one, so it changes only together with a signed rotation.
SHIPPED_PUBLIC_KEY = "Lksp9uxTGhcpr/MZbxgpL114N6PeVU1h/oqo27fgO8w="

# Where an install asks for updates when nothing is configured: the stable
# channel's manifest on GitHub Releases (decision 4 in
# docs/INSTALL_ROUTE_B_PLAN.md; scripts/release.sh publishes it at exactly this
# address). Asked only when the user clicks "Check for updates". Shipping it is
# what makes the signed manifest_url redirect reachable at all: an install with
# no address never fetches the manifest that would move it to our own host.
# Enterprise installs get no default (decision 5: off or pinned unless the lab
# configures one), which product_routes applies.
SHIPPED_MANIFEST_URL = "https://github.com/arene19/arene-docking-releases/releases/download/stable/latest.json"


def store_path() -> Path:
    return get_project_root() / "data" / "product" / STORE_NAME


def https_url(value: Any) -> str | None:
    """A redirect target we are willing to use, or None."""
    text = str(value or "").strip()
    if len(text) > MAX_URL_LENGTH:
        return None
    return text if re.match(r"^https://[^\s/?#]+[^\s]*$", text, re.IGNORECASE) else None


def manifest_fetch_url(value: Any) -> str | None:
    """An address this install may ask for its manifest, or None.

    ``https://`` always. ``http://`` only for this computer (``localhost``,
    ``127.0.0.0/8``, ``::1``), which is how a test or an on-box mirror serves
    it. The signature protects what a manifest says, but not whether it is the
    current one: over plain http anybody on the path could keep answering with
    an older signed manifest, or with nothing, and the install could not tell.
    """
    text = str(value or "").strip()
    if not text or len(text) > MAX_URL_LENGTH or re.search(r"\s", text):
        return None
    if https_url(text):
        return text
    parts = urllib.parse.urlsplit(text)
    if parts.scheme.lower() != "http" or not parts.hostname:
        return None
    host = parts.hostname.lower()
    if host == "localhost":
        return text
    try:
        return text if ipaddress.ip_address(host).is_loopback else None
    except ValueError:
        return None


def read_store() -> dict[str, Any]:
    path = store_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_store(payload: dict[str, Any]) -> None:
    path = store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def forget_redirect() -> None:
    try:
        store_path().unlink()
    except OSError:
        pass


def resolve_manifest_url(configured: str | None) -> tuple[str | None, dict[str, Any] | None]:
    """``(address to ask, the redirect record in force or None)``.

    ``configured`` is what ``config/product.yaml`` or the environment says.
    A redirect recorded against a *different* configured address is stale and
    is dropped here rather than silently overriding a deliberate edit.

    No address at all is not an edit. It is what an install sees while it runs
    as Enterprise with nothing configured, or when the tier could not be read
    and so no default address applied (``product_routes._shipped_manifest_url``).
    Nothing is asked then, but a recorded redirect is kept: Settings calls this
    on every load, and dropping the record on one bad tier read after a host
    move would leave the install asking an address that no longer answers.
    """
    if not str(configured or "").strip():
        return configured, None
    stored = read_store()
    target = https_url(stored.get("manifest_url"))
    if not target:
        return configured, None
    if str(stored.get("from") or "") != str(configured or ""):
        logger.info(
            "The configured update manifest URL changed, so the recorded redirect to %s was dropped.",
            target,
        )
        forget_redirect()
        return configured, None
    return target, stored


def record_redirect(*, asked: str, new_url: str, configured: str | None) -> dict[str, Any]:
    """Remember that ``asked`` told us, with a valid signature, to use ``new_url``.

    ``configured`` is stored as ``from`` so the record can be recognised as
    stale if the configured address is later edited by hand.
    """
    record = {
        "manifest_url": new_url,
        "from": str(configured or ""),
        "previous_url": asked,
        "recorded": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    _write_store(record)
    logger.warning(
        "Update checks move from %s to %s: the signed manifest said so and the signature verified.",
        asked,
        new_url,
    )
    return record


def redirect_in(manifest: dict[str, Any], *, asked: str | None) -> str | None:
    """The address a verified manifest wants future checks to use, if it differs.

    Returns None when the manifest names no redirect, names the address we
    already asked, or names something that is not an HTTPS URL. Only call this
    with a manifest whose signature has been verified.
    """
    target = https_url(manifest.get("manifest_url"))
    if not target or target == str(asked or ""):
        return None
    return target
