"""Narrow PubChem PUG-REST compound lookup client."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from urllib.parse import quote

import requests

PUBCHEM_HOST = "https://pubchem.ncbi.nlm.nih.gov"
PUBCHEM_TIMEOUT_SECONDS = 10


class PubChemError(RuntimeError):
    """Base error safe to surface through the API."""


class PubChemNotFound(PubChemError):
    pass


class PubChemRateLimited(PubChemError):
    pass


class PubChemUnavailable(PubChemError):
    pass


class PubChemMalformedResponse(PubChemError):
    pass


@dataclass(frozen=True)
class PubChemCompound:
    cid: int
    name: str
    canonical_smiles: str
    isomeric_smiles: str

    def to_dict(self) -> dict[str, str | int]:
        return asdict(self)


def lookup_compound(query: str, *, timeout: float = PUBCHEM_TIMEOUT_SECONDS) -> PubChemCompound:
    """Look up exactly one PubChem CID or compound name."""
    value = (query or "").strip()
    if not value:
        raise ValueError("Enter a PubChem compound name or CID.")
    if not 0 < timeout <= 30:
        raise ValueError("PubChem timeout must be between 0 and 30 seconds.")
    namespace = "cid" if value.isdigit() else "name"
    encoded = quote(value, safe="")
    url = (
        f"{PUBCHEM_HOST}/rest/pug/compound/{namespace}/{encoded}/property/"
        "Title,CanonicalSMILES,IsomericSMILES/JSON"
    )
    try:
        # Do not follow an outbound redirect to an untrusted host. PUG-REST's
        # canonical HTTPS endpoint should answer directly.
        response = requests.get(url, timeout=timeout, allow_redirects=False)
    except requests.Timeout as exc:
        raise PubChemUnavailable("PubChem lookup timed out. Try again.") from exc
    except requests.ConnectionError as exc:
        raise PubChemUnavailable(
            "PubChem is unavailable while this station is offline. Try again when connected."
        ) from exc
    except requests.RequestException as exc:
        raise PubChemUnavailable("PubChem lookup failed due to a network error. Try again.") from exc

    if response.status_code == 404:
        raise PubChemNotFound(f"No PubChem compound found for '{value}'.")
    if response.status_code == 429:
        raise PubChemRateLimited("PubChem rate limit reached. Wait briefly and try again.")
    if 300 <= response.status_code < 400:
        raise PubChemUnavailable("PubChem returned an unexpected redirect. Try again.")
    if not response.ok:
        raise PubChemUnavailable(f"PubChem lookup failed (HTTP {response.status_code}). Try again.")

    try:
        properties = response.json()["PropertyTable"]["Properties"]
        item = properties[0]
        cid = int(item["CID"])
        canonical = str(item.get("CanonicalSMILES") or item.get("ConnectivitySMILES") or "").strip()
        isomeric = str(item.get("IsomericSMILES") or item.get("SMILES") or canonical).strip()
        name = str(item.get("Title") or f"CID_{cid}").strip()
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise PubChemMalformedResponse("PubChem returned a malformed compound response.") from exc
    if not canonical or not isomeric:
        raise PubChemMalformedResponse("PubChem returned a compound without usable SMILES.")
    return PubChemCompound(
        cid=cid,
        name=name or f"CID_{cid}",
        canonical_smiles=canonical,
        isomeric_smiles=isomeric,
    )
