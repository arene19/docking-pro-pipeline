"""License key verification for commercial deployments.

Customer packs verify keys with an embedded Ed25519 **public** key only.
The signing **private** key stays vendor-side (`DOCKING_PRO_LICENSE_PRIVATE_KEY`
in `vendor.env`). Customers never receive material that can mint new keys.

Legacy HMAC keys (`DOCKING_PRO_LICENSE_SECRET`) remain verifiable **only in
non-production** (dev/tests). Customer/prebuilt deploys reject HMAC verify and
refuse to start with ``DOCKING_PRO_LICENSE_SECRET`` **or**
``DOCKING_PRO_LICENSE_PRIVATE_KEY`` set (BETA-SEC-001).

What build-mode detection can and cannot do
-------------------------------------------
``is_production_deploy()`` decides whether ``DOCKING_PRO_TIER`` alone may grant a
paid tier. It reads a build marker, evidence that the marker was shadowed, and
two runtime env vars — all of them inside a container whose compose file the
customer owns. **None of that can prevent tier escalation, and no in-image signal
can.** A compose file sets ``command:`` as freely as it sets ``volumes:``, so
whoever can edit it can run arbitrary Python in the container:

    command: ["python", "-c", "import docking_pro.licensing.license_manager as lm;
              lm.is_production_deploy = lambda: False; ..."]

That grants Enterprise with every marker intact and no mounts at all. Software
license enforcement on hardware the customer controls is defeatable in principle,
and claiming otherwise in this module would be the real defect.

What these checks are for is therefore narrower and worth stating:

* the **license key** is the control that matters — an Ed25519 signature the
  customer cannot mint, verified against a public key compiled into the source;
* build-mode detection stops the *cheap* bypasses — deleting a line from
  ``.env``, shadowing the marker — that need no knowledge of the product;
* anything beyond that is **detected and recorded, not prevented**:
  :func:`build_marker_tamper_evidence` and :func:`license_status` make an
  unlicensed paid tier visible in the startup log and in ``/ui/client-config``
  rather than silent, which is what a dispute later turns on.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from datetime import datetime, timezone
from pathlib import Path

from docking_pro.licensing.tier_manager import ProductTier

_DEFAULT_LICENSE_SECRET = "docking-pro-dev-secret"

# Vendor Ed25519 public key (raw 32 bytes, urlsafe base64). Private key lives
# only in vendor.env — never ship it in customer packs or .env.customer.*.
_LICENSE_PUBLIC_KEY_B64 = "IaM25zmgpoUWPruhlduq-feGA6gOpvwVO91dQT3gD1g="

# Build-time marker baked into the Docker image by scripts/publish-image.sh
# (see Dockerfile/Dockerfile.gpu `DOCKING_PRO_BUILD_MODE` build arg). Unlike
# the DOCKING_PRO_DEPLOY/DOCKING_PRO_USE_PREBUILT *runtime* env vars below —
# which live in docker-compose.customer.yml / .env, files every customer has
# local read/write access to — this marker is written into an image layer at
# build time and cannot be flipped by editing a compose file or .env on disk.
# (H-06: a customer could otherwise delete the `DOCKING_PRO_DEPLOY=customer`
# line from their own docker-compose.customer.yml and self-grant Pro/
# Enterprise via DOCKING_PRO_TIER alone, with no license key.)
_BUILD_MODE_MARKER_FILENAME = ".docking_pro_build_mode"
# Written inside the package by the Dockerfiles, so it moves only if the code does.
_PACKAGE_BUILD_MODE_FILENAME = "_build_mode"


def _license_secret() -> bytes:
    return os.environ.get("DOCKING_PRO_LICENSE_SECRET", _DEFAULT_LICENSE_SECRET).encode("utf-8")


def _b64decode(raw: str) -> bytes:
    pad = "=" * (-len(raw) % 4)
    return base64.urlsafe_b64decode((raw + pad).encode("ascii"))


def _ed25519_public_key():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    return Ed25519PublicKey.from_public_bytes(_b64decode(_LICENSE_PUBLIC_KEY_B64))


def _ed25519_private_key():
    """Load vendor private key from env, or None if unset."""
    raw = os.environ.get("DOCKING_PRO_LICENSE_PRIVATE_KEY", "").strip()
    if not raw:
        return None
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    try:
        return Ed25519PrivateKey.from_private_bytes(_b64decode(raw))
    except (ValueError, TypeError):
        return None


def _build_mode_marker_paths() -> tuple[Path, ...]:
    """Fixed places the build marker can live, none of them env-controlled.

    10#5: this used to read ``get_project_root() / .docking_pro_build_mode``,
    and ``get_project_root()`` honours ``DOCKING_PRO_ROOT`` — which a customer
    sets in their own compose file. Pointing it at a directory without the
    marker made ``_is_customer_build()`` False, so with
    ``DOCKING_PRO_DEPLOY``/``DOCKING_PRO_USE_PREBUILT`` dropped as well,
    ``is_production_deploy()`` was False, ``DOCKING_PRO_TIER=enterprise`` was
    honoured with no key, and self-signed HMAC keys were accepted again. That
    is exactly the bypass the H-06 build marker exists to close.

    The marker is therefore looked for relative to the installed package and at
    the image's own absolute path, both of which are fixed when the image is
    built.
    """
    here = Path(__file__).resolve()
    candidates = [
        # /app/src/docking_pro/_build_mode — inside the package itself.
        here.parents[1] / _PACKAGE_BUILD_MODE_FILENAME,
        # /app/.docking_pro_build_mode, reached through the package, not the env.
        here.parents[3] / _BUILD_MODE_MARKER_FILENAME,
        here.parents[2] / _BUILD_MODE_MARKER_FILENAME,
        # The documented absolute path the Dockerfiles write.
        Path("/app") / _BUILD_MODE_MARKER_FILENAME,
    ]
    seen: list[Path] = []
    for candidate in candidates:
        if candidate not in seen:
            seen.append(candidate)
    return tuple(seen)


def _is_customer_build() -> bool:
    """True when this image was built with DOCKING_PRO_BUILD_MODE=customer.

    Reads the build-time marker baked in by scripts/publish-image.sh from a
    fixed location (see :func:`_build_mode_marker_paths`). Returns False, and
    never raises, for local/dev environments where no marker exists.

    ``ValueError`` is caught beside ``OSError`` because it is reachable: the
    marker is read as UTF-8, and ``read_text`` raises ``UnicodeDecodeError`` --
    a ``ValueError``, not an ``OSError`` -- on bytes that are not valid UTF-8.
    This function is called from ``resolve_tier``, so every request and every
    run went through it, and the docstring above promised it never raises.
    A marker this function cannot read is reported by
    :func:`build_marker_unreadable`, which is what makes it fail closed; here
    it only means "could not confirm customer".
    """
    for marker in _build_mode_marker_paths():
        try:
            if marker.is_file() and marker.read_text(encoding="utf-8").strip().lower() == "customer":
                return True
        except (OSError, ValueError):
            continue
    return False


_MOUNTINFO_PATH = Path("/proc/self/mountinfo")


def _mount_targets() -> frozenset[str]:
    """Mount points of this process's own mount namespace, or empty off Linux.

    Field 5 of ``/proc/self/mountinfo`` is the mount point, with spaces, tabs,
    newlines and backslashes written as octal escapes.
    """
    try:
        raw = _MOUNTINFO_PATH.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return frozenset()
    targets: set[str] = set()
    for line in raw.splitlines():
        fields = line.split(" ")
        if len(fields) < 5:
            continue
        target = fields[4]
        for escape, char in (("\\040", " "), ("\\011", "\t"), ("\\012", "\n"), ("\\134", "\\")):
            target = target.replace(escape, char)
        targets.add(target)
    return frozenset(targets)


def build_marker_tamper_evidence() -> tuple[str, ...]:
    """Build-marker paths that are themselves bind-mount targets.

    The H-06 marker is defeated by shadowing it: bind-mount an empty file over
    ``/app/.docking_pro_build_mode`` and ``/app/src/docking_pro/_build_mode``,
    drop the ``DOCKING_PRO_DEPLOY=customer`` line, and ``is_production_deploy()``
    goes False, which makes ``DOCKING_PRO_TIER=enterprise`` grant every paid
    feature with no license key at all. Both are lines in a file the customer
    owns by design, so the marker cannot defend itself by content.

    A shadowed marker does leave one trace the mount itself cannot hide: the
    marker *path* appears as a mount point in this process's mount namespace.
    That distinguishes the bypass from the two legitimate cases, which is the
    whole point:

    * **Customer pack as shipped** — no mounts under ``/app``; markers read
      ``customer`` from the image layer.
    * **A development tree bind-mounted at /app** (our own container suite, and
      ``docker-compose.yml``'s ``./src:/app/src``) — the mount point is the
      *directory*, ``/app`` or ``/app/src``, and the marker paths inside it are
      absent rather than shadowed. A dev tree still reads as development, which
      is what keeps ``is_production_deploy()`` False for tests (PR #115's
      mis-mount guard in ``tests/conftest.py`` depends on it).

    This detects the shadowing; it cannot prevent tampering, and nothing in the
    image can — see the module docstring.
    """
    targets = _mount_targets()
    if not targets:
        return ()
    # ``as_posix`` so the comparison holds when the suite runs on a Windows host
    # with a stubbed mountinfo; mount targets are POSIX paths either way.
    return tuple(
        marker.as_posix() for marker in _build_mode_marker_paths() if marker.as_posix() in targets
    )


def build_marker_unreadable() -> tuple[str, ...]:
    """Build-marker paths that exist but cannot be read or decoded.

    The companion to :func:`build_marker_tamper_evidence`, for the same reason
    and by the same rule. A marker shadowed by a bind-mount proves nothing about
    the build, and neither does one that is present but unreadable -- a
    permission or I/O error, or bytes that are not valid UTF-8. In both cases
    the marker is there and refuses to answer, and a trust check that cannot
    answer must not answer "allowed".

    Only a marker that **exists** counts. An absent marker is the ordinary
    development case: no marker is baked into a dev tree, and a bind-mounted
    source tree leaves the marker paths inside it absent rather than shadowed.
    Treating absence as untrustworthy would put every dev tree and the whole
    container suite into production mode, and would break the mis-mount guard
    in ``tests/conftest.py``, which depends on a dev tree reading as dev.
    """
    unreadable: list[str] = []
    for marker in _build_mode_marker_paths():
        try:
            if not marker.is_file():
                continue
        except OSError:
            # Cannot even stat it. Nothing is being claimed about the build.
            continue
        try:
            marker.read_text(encoding="utf-8")
        except (OSError, ValueError):
            unreadable.append(marker.as_posix())
    return tuple(unreadable)


def is_production_deploy() -> bool:
    """True when running a customer/prebuilt deployment (not local dev bind-mount).

    Checks the tamper-resistant build-time image marker (authoritative for any
    image built via scripts/publish-image.sh), evidence that the marker has been
    shadowed or is unreadable, and the legacy runtime env vars (kept for
    dev/CI/switch-tier.sh, which never bake the marker).
    """
    if _is_customer_build():
        return True
    if build_marker_unreadable():
        # The marker is present and will not say what it is, so its content
        # proves nothing -- exactly as for a shadowed one below. Fail closed.
        return True
    if build_marker_tamper_evidence():
        # The marker was shadowed, so its content proves nothing. Fail closed:
        # treat this as a customer deployment, which means no paid tier without
        # a vendor-signed key and no legacy HMAC keys.
        return True
    if os.environ.get("DOCKING_PRO_DEPLOY", "").strip().lower() == "customer":
        return True
    return os.environ.get("DOCKING_PRO_USE_PREBUILT", "").strip().lower() in {"1", "true", "yes"}


def _is_enterprise_production_tier() -> bool:
    tier = os.environ.get("DOCKING_PRO_TIER", "academic").strip().lower()
    if tier == "enterprise":
        return True
    license_key = os.environ.get("DOCKING_PRO_LICENSE_KEY", "").strip()
    if license_key:
        verified = verify_license(license_key)
        if verified == ProductTier.ENTERPRISE:
            return True
    return False


def license_lapsed() -> bool:
    """True when a license key is installed but no longer grants any paid tier.

    Tells "this install was licensed and the key has expired or stopped
    verifying" apart from "this install never had a key" (dev tree, Academic
    pack). Access control keys off this, never off the tier: a lapse must not
    loosen anything (see :func:`docking_pro.api.auth.api_identity_enforced`).
    """
    key = os.environ.get("DOCKING_PRO_LICENSE_KEY", "").strip()
    if not key:
        return False
    return verify_license(key) is None


def unlicensed_paid_tier() -> bool:
    """True when a paid tier is active with no verified license key behind it.

    The honest name for a development build, and for any install that reached a
    paid tier by defeating build-mode detection. Never prevented here — only
    stated, every boot, in the log and in ``license_status()``.
    """
    from docking_pro.licensing.tier_manager import TierManager

    if TierManager.resolve_tier() is ProductTier.ACADEMIC:
        return False
    key = os.environ.get("DOCKING_PRO_LICENSE_KEY", "").strip()
    if not key:
        return True
    return verify_license(key) is None


def validate_deploy_secrets() -> list[str]:
    """Return warning messages for insecure production secret defaults.

    The first two are reported on *every* deployment, production or not: they are
    how an unlicensed paid tier stops being silent. Everything after them is
    production-only.
    """
    warnings: list[str] = []
    tamper = build_marker_tamper_evidence()
    if tamper:
        warnings.append(
            "Build-mode marker is shadowed by a bind mount ("
            + ", ".join(tamper)
            + ") so its content proves nothing; treating this as a customer deployment. "
            "Paid tiers need a vendor-signed DOCKING_PRO_LICENSE_KEY. Remove the mount "
            "from your compose file if this was not deliberate."
        )
    if unlicensed_paid_tier():
        from docking_pro.licensing.tier_manager import TierManager

        warnings.append(
            f"Running as {_DISPLAY[TierManager.resolve_tier().value]} with no verified "
            "license key: this is a development/unlicensed build, and paid features are "
            "enabled without a license. A licensed deployment sets DOCKING_PRO_LICENSE_KEY "
            "and shows a license expiry."
        )
    if not is_production_deploy():
        return warnings
    secret = os.environ.get("DOCKING_PRO_LICENSE_SECRET", "").strip()
    if secret:
        warnings.append(
            "DOCKING_PRO_LICENSE_SECRET is set — remove it from customer .env "
            "(Ed25519 public-key verify does not need it; HMAC enables key forgery)."
        )
    if _is_enterprise_production_tier() and not os.environ.get("DOCKING_PRO_AUDIT_HMAC_KEY", "").strip():
        warnings.append(
            "DOCKING_PRO_AUDIT_HMAC_KEY is unset — required for Enterprise audit "
            "signing in production; generate with `openssl rand -hex 32`."
        )
    sso_enabled = os.environ.get("DOCKING_PRO_SSO_ENABLED", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    if _is_enterprise_production_tier() and sso_enabled:
        cookie_secret = os.environ.get("DOCKING_PRO_SSO_COOKIE_SECRET", "").strip()
        if len(cookie_secret) < 32:
            warnings.append(
                "DOCKING_PRO_SSO_COOKIE_SECRET is unset or shorter than 32 characters — "
                "required when Enterprise SSO is enabled; generate with `openssl rand -hex 32`."
            )
    if _is_enterprise_production_tier():
        webhook_url = os.environ.get("DOCKING_PRO_WEBHOOK_URL", "").strip()
        webhook_secret = os.environ.get("DOCKING_PRO_WEBHOOK_SECRET", "").strip()
        if webhook_url and not webhook_secret:
            warnings.append(
                "DOCKING_PRO_WEBHOOK_SECRET is unset while DOCKING_PRO_WEBHOOK_URL is set — "
                "required for signed Enterprise webhook delivery; generate with "
                "`openssl rand -hex 32`."
            )
    return warnings


class ProductionDeployError(RuntimeError):
    """Raised when a customer/prebuilt deployment is misconfigured."""

    def __init__(self, message: str, *, fix_hint: str = "") -> None:
        super().__init__(message)
        self.fix_hint = fix_hint


def enforce_production_deploy() -> None:
    """Fail fast when a customer/prebuilt deployment uses insecure defaults."""
    if not is_production_deploy():
        return
    # Any LICENSE_SECRET on a customer pack enables self-forged HMAC keys.
    # Customer packs verify Ed25519 LICENSE_KEY with the embedded public key only.
    secret = os.environ.get("DOCKING_PRO_LICENSE_SECRET", "").strip()
    if secret:
        raise ProductionDeployError(
            "DOCKING_PRO_LICENSE_SECRET must not be set in customer/production deployments.",
            fix_hint=(
                "Remove DOCKING_PRO_LICENSE_SECRET from customer .env. "
                "Pro/Enterprise packs only need DOCKING_PRO_LICENSE_KEY from your vendor."
            ),
        )
    # Signing private key must never land in a customer container (docs + packs).
    private_key = os.environ.get("DOCKING_PRO_LICENSE_PRIVATE_KEY", "").strip()
    if private_key:
        raise ProductionDeployError(
            "DOCKING_PRO_LICENSE_PRIVATE_KEY must not be set in customer/production deployments.",
            fix_hint=(
                "Remove DOCKING_PRO_LICENSE_PRIVATE_KEY from customer .env. "
                "Keep the signing key only in vendor.env on the vendor machine."
            ),
        )
    allow_unverified = os.environ.get("DOCKING_PRO_SSO_ALLOW_UNVERIFIED_EMAIL", "").strip().lower()
    if allow_unverified in {"1", "true", "yes", "on"}:
        raise ProductionDeployError(
            "DOCKING_PRO_SSO_ALLOW_UNVERIFIED_EMAIL must not be enabled in customer/production deployments.",
            fix_hint=(
                "Remove DOCKING_PRO_SSO_ALLOW_UNVERIFIED_EMAIL from .env. "
                "Require IdP email_verified=true for Enterprise SSO."
            ),
        )
    tier = os.environ.get("DOCKING_PRO_TIER", "academic").strip().lower()
    if tier not in {"pro", "biotech", "premium", "enterprise"}:
        # Academic-tier startup must never be blocked by a missing/stale/invalid
        # license key — only Pro/Enterprise require a verified license (P4-003).
        return
    license_key = os.environ.get("DOCKING_PRO_LICENSE_KEY", "").strip()
    if not license_key:
        raise ProductionDeployError(
            "DOCKING_PRO_LICENSE_KEY is required for Pro/Enterprise tiers in production deployments.",
            fix_hint=(
                "Add DOCKING_PRO_LICENSE_KEY from your vendor to .env, then restart. "
                "Vendors: run ./scripts/generate-customer-license.sh pro"
            ),
        )
    if verify_license(license_key) is None:
        raise ProductionDeployError(
            "DOCKING_PRO_LICENSE_KEY is invalid or expired.",
            fix_hint="Request a new license key from your vendor.",
        )
    if _is_enterprise_production_tier() and not os.environ.get("DOCKING_PRO_AUDIT_HMAC_KEY", "").strip():
        raise ProductionDeployError(
            "DOCKING_PRO_AUDIT_HMAC_KEY must be set for Enterprise production deployments.",
            fix_hint=(
                "Generate a unique key with `openssl rand -hex 32`, add "
                "DOCKING_PRO_AUDIT_HMAC_KEY to .env, then restart."
            ),
        )
    sso_enabled = os.environ.get("DOCKING_PRO_SSO_ENABLED", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    if _is_enterprise_production_tier() and sso_enabled:
        from docking_pro.shared.sso import sso_misconfiguration_error

        # Cookie secret + IdP credentials (shared helper with API startup).
        sso_err = sso_misconfiguration_error()
        if sso_err:
            raise ProductionDeployError(
                sso_err,
                fix_hint=(
                    "Complete Enterprise SSO setup in `.env` (cookie secret ≥32 chars "
                    "and IdP CLIENT_ID / CLIENT_SECRET / SERVER_METADATA_URL), then restart. "
                    "See docs/SSO_SETUP.md and docs/ENTERPRISE_SHARED_LAB_CHECKLIST.md."
                ),
            )
    # N-008: Enterprise webhooks in production must not fail-open without a signing secret.
    if _is_enterprise_production_tier():
        webhook_url = os.environ.get("DOCKING_PRO_WEBHOOK_URL", "").strip()
        webhook_secret = os.environ.get("DOCKING_PRO_WEBHOOK_SECRET", "").strip()
        if webhook_url and not webhook_secret:
            raise ProductionDeployError(
                "DOCKING_PRO_WEBHOOK_SECRET must be set when DOCKING_PRO_WEBHOOK_URL is "
                "configured for Enterprise production deployments.",
                fix_hint=(
                    "Generate a unique secret with `openssl rand -hex 32`, add "
                    "DOCKING_PRO_WEBHOOK_SECRET to .env, then restart."
                ),
            )


def _sign_ed25519(payload: str, private_key) -> str:
    sig = private_key.sign(payload.encode("utf-8"))
    raw = f"v2:{payload}:{base64.urlsafe_b64encode(sig).decode('ascii').rstrip('=')}"
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")


def _sign_hmac(payload: str) -> str:
    signature = hmac.new(_license_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    raw = f"{payload}:{signature}"
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")


def generate_license_key(tier: ProductTier, expiry: str = "2099-12-31") -> str:
    """Create a signed license key (vendor tooling).

    Prefers Ed25519 via ``DOCKING_PRO_LICENSE_PRIVATE_KEY``. Falls back to
    legacy HMAC ``DOCKING_PRO_LICENSE_SECRET`` for tests and older vendor flows.
    """
    payload = f"{tier.value}:{expiry}"
    private_key = _ed25519_private_key()
    if private_key is not None:
        return _sign_ed25519(payload, private_key)

    secret = os.environ.get("DOCKING_PRO_LICENSE_SECRET", "").strip()
    if not secret or secret == _DEFAULT_LICENSE_SECRET:
        raise RuntimeError(
            "Set DOCKING_PRO_LICENSE_PRIVATE_KEY in vendor.env (preferred) "
            "or a non-default DOCKING_PRO_LICENSE_SECRET for legacy HMAC keys."
        )
    return _sign_hmac(payload)


def _verify_ed25519(decoded: str) -> ProductTier | None:
    if not decoded.startswith("v2:"):
        return None
    parts = decoded.split(":")
    # v2 : tier : expiry : signature
    if len(parts) != 4:
        return None
    _, tier_raw, expiry, sig_b64 = parts
    payload = f"{tier_raw}:{expiry}"
    try:
        signature = _b64decode(sig_b64)
        _ed25519_public_key().verify(signature, payload.encode("utf-8"))
    except Exception:
        return None
    return _tier_if_unexpired(tier_raw, expiry)


def _verify_hmac(decoded: str) -> ProductTier | None:
    parts = decoded.split(":")
    if len(parts) != 3:
        return None
    tier_raw, expiry, signature = parts
    payload = f"{tier_raw}:{expiry}"
    expected = hmac.new(_license_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(expected, signature):
        return None
    return _tier_if_unexpired(tier_raw, expiry)


def _tier_if_unexpired(tier_raw: str, expiry: str) -> ProductTier | None:
    try:
        expiry_dt = datetime.fromisoformat(expiry).replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    if expiry_dt < datetime.now(timezone.utc):
        return None
    try:
        return ProductTier(tier_raw)
    except ValueError:
        return None


def verify_license(license_key: str) -> ProductTier | None:
    """Return tier when license key is valid and not expired."""
    if not license_key or not license_key.strip():
        return None
    try:
        decoded = _b64decode(license_key.strip()).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None
    ed = _verify_ed25519(decoded)
    if ed is not None:
        return ed
    # Legacy HMAC: dev/tests only. Customer builds must not accept self-signed HMAC.
    if is_production_deploy():
        return None
    return _verify_hmac(decoded)


# ── License status (user-visible diagnosis) ──────────────────────────────────
# verify_license() answers "which tier, or None". These helpers say *why* a key
# was refused, so a customer build never drops to Academic without telling the
# user (server log + /ui/client-config "license" block rendered as a UI banner).
# Never include the key itself in any message.

_PAID_TIER_ALIASES = {"pro": "pro", "biotech": "pro", "premium": "pro", "enterprise": "enterprise"}
_DISPLAY = {"academic": "Academic", "pro": "Pro", "enterprise": "Enterprise"}
_EXPIRY_WARNING_DAYS = 30

_REASON_TEXT = {
    "malformed": "the license key is not in a recognised format (it may be truncated or mistyped)",
    "bad_signature": "the license key's signature does not match this product (wrong or edited key)",
    "hmac_rejected": "the license key is an old-style key that customer builds no longer accept",
    "unknown_tier": "the license key names an unknown edition",
}


def diagnose_license_key(license_key: str) -> tuple[ProductTier | None, str, str | None]:
    """Return ``(tier, code, expiry)`` for a key. ``tier`` is set only when code == "valid".

    Codes: valid, missing, malformed, bad_signature, hmac_rejected, expired, unknown_tier.
    Must agree with :func:`verify_license` (valid ⇔ verify_license(key) is not None).
    """
    key = (license_key or "").strip()
    if not key:
        return None, "missing", None
    try:
        decoded = _b64decode(key).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None, "malformed", None
    parts = decoded.split(":")
    if decoded.startswith("v2:"):
        if len(parts) != 4:
            return None, "malformed", None
        _, tier_raw, expiry, sig_b64 = parts
        try:
            _ed25519_public_key().verify(_b64decode(sig_b64), f"{tier_raw}:{expiry}".encode("utf-8"))
        except Exception:
            return None, "bad_signature", expiry or None
    elif len(parts) == 3:
        tier_raw, expiry, signature = parts
        if is_production_deploy():
            return None, "hmac_rejected", expiry or None
        expected = hmac.new(
            _license_secret(), f"{tier_raw}:{expiry}".encode("utf-8"), hashlib.sha256
        ).hexdigest()[:32]
        if not hmac.compare_digest(expected, signature):
            return None, "bad_signature", expiry or None
    else:
        return None, "malformed", None
    try:
        expiry_dt = datetime.fromisoformat(expiry).replace(tzinfo=timezone.utc)
    except ValueError:
        return None, "malformed", None
    if expiry_dt < datetime.now(timezone.utc):
        return None, "expired", expiry
    try:
        return ProductTier(tier_raw), "valid", expiry
    except ValueError:
        return None, "unknown_tier", expiry


def _requested_tier() -> str:
    raw = os.environ.get("DOCKING_PRO_TIER", "academic").strip().lower()
    return _PAID_TIER_ALIASES.get(raw, "academic")


def license_status() -> dict[str, object]:
    """Plain-language license state for logs and the UI. Contains no secrets.

    Keys: state, severity (ok|info|warning|error), message, requested_tier,
    effective_tier, licensed_tier, expiry, customer_build, production.
    """
    from docking_pro.licensing.tier_manager import TierManager

    production = is_production_deploy()
    customer_build = _is_customer_build()
    requested = _requested_tier()
    effective = TierManager.resolve_tier().value
    key = os.environ.get("DOCKING_PRO_LICENSE_KEY", "")
    licensed, code, expiry = diagnose_license_key(key)
    name = _DISPLAY

    state, severity, message = "valid", "ok", ""
    force_downgrade = os.environ.get(TierManager.FORCE_DOWNGRADE_ENV_VAR, "").strip().lower() in {
        "1", "true", "yes",
    }
    if force_downgrade and licensed is not None:
        state, severity = "downgraded", "info"
        message = (
            f"A valid {name[licensed.value]} license is installed, but DOCKING_PRO_FORCE_DOWNGRADE "
            f"is set, so this install runs as {name[effective]}."
        )
    elif code == "valid" and licensed is not None:
        days_left = (
            datetime.fromisoformat(expiry).replace(tzinfo=timezone.utc) - datetime.now(timezone.utc)
        ).days if expiry else None
        if days_left is not None and days_left <= _EXPIRY_WARNING_DAYS:
            severity = "warning"
            message = (
                f"Your {name[licensed.value]} license expires on {expiry} ({max(days_left, 0)} days). "
                "Ask your vendor for a renewal key before then."
            )
    elif code == "missing":
        if not production and unlicensed_paid_tier():
            # A development build, or one that defeated build-mode detection.
            # Either way it is running paid features with nothing behind them,
            # and that must be on the record rather than reported as fine.
            state, severity = "unlicensed", "warning"
            message = (
                f"Running as {name[effective]} with no license key. This is a "
                "development/unlicensed build: paid features are enabled without a "
                "license. A licensed deployment sets DOCKING_PRO_LICENSE_KEY."
            )
        elif not production:
            state, severity = "not_required", "ok"
        elif requested == "academic":
            state, severity = "missing", "info"
            message = "No license key is installed, so this is the Academic edition."
        else:
            state, severity = "missing", "error"
            message = (
                f"No license key found. This install is set up for {name[requested]}, but "
                f"{name[requested]} features stay locked until a valid license key is added "
                f"(DOCKING_PRO_LICENSE_KEY in the install folder's .env). Running as {name[effective]}."
            )
    else:
        state = "expired" if code == "expired" else "invalid"
        severity = "error" if production else "warning"
        why = f"the license key expired on {expiry}" if code == "expired" else _REASON_TEXT.get(code, code)
        fix = "Ask your vendor to renew it." if code == "expired" else "Ask your vendor for a new key."
        message = f"License not accepted: {why}. Running as {name[effective]}. {fix}"

    return {
        "state": state,
        "severity": severity,
        "message": message,
        "reason_code": code,
        "requested_tier": requested,
        "effective_tier": effective,
        "licensed_tier": licensed.value if licensed is not None else None,
        "expiry": expiry,
        "customer_build": customer_build,
        "production": production,
        "build_marker_tampered": bool(build_marker_tamper_evidence()),
    }


_last_logged_license_state: tuple[str, str, str] | None = None


def log_license_status(logger=None, *, force: bool = False) -> dict[str, object]:
    """Log the license status when it changes (startup, runtime expiry). Returns it."""
    import logging

    global _last_logged_license_state
    log = logger or logging.getLogger("docking_pro.licensing")
    status = license_status()
    fingerprint = (str(status["state"]), str(status["effective_tier"]), str(status["reason_code"]))
    if force or fingerprint != _last_logged_license_state:
        _last_logged_license_state = fingerprint
        sev = status["severity"]
        text = status["message"] or (
            f"License OK: {status['licensed_tier'] or status['effective_tier']} "
            f"(expires {status['expiry'] or 'n/a'})"
        )
        if sev == "error":
            log.error("LICENSE: %s", text)
        elif sev == "warning":
            log.warning("LICENSE: %s", text)
        else:
            log.info("LICENSE: %s", text)
    return status
