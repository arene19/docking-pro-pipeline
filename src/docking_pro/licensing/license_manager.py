"""License key verification for commercial deployments.

Customer packs verify keys with an embedded Ed25519 **public** key only.
The signing **private** key stays vendor-side (`DOCKING_PRO_LICENSE_PRIVATE_KEY`
in `vendor.env`). Customers never receive material that can mint new keys.

There is **one** way to be granted a paid tier: an Ed25519 signature this module
verifies. No build marker, no env var, no mount state and no filesystem check
grants anything. The legacy HMAC key path is gone — ``_DEFAULT_LICENSE_SECRET``
shipped inside ``src/``, so an HMAC "signature" was one a customer could mint.
Deploys still refuse to start with ``DOCKING_PRO_LICENSE_SECRET`` **or**
``DOCKING_PRO_LICENSE_PRIVATE_KEY`` set (BETA-SEC-001).

Perpetual licence, paid annual updates
--------------------------------------
A valid signature grants its tier **forever**. The date in the key is a
*maintenance window* — how long this install is entitled to new versions — and
not a kill switch, so an out-of-maintenance key keeps every paid feature and is
reported as "updates expired", never as unlicensed. The window is enforced in
one place only, the update path
(:func:`docking_pro.updates.maintenance.evaluate`, called by
:func:`docking_pro.updates.client._maintenance_gate`); nothing in this module
withdraws a feature because a date passed. Expiry must not withdraw a paid
feature and must not loosen access control (PR #140) — those are the same rule
seen from two sides, and both are now structural rather than a dated check.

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
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from docking_pro.licensing.tier_manager import ProductTier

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


def _b64decode(raw: str) -> bytes:
    pad = "=" * (-len(raw) % 4)
    return base64.urlsafe_b64decode((raw + pad).encode("ascii"))


def _ed25519_public_key(raw_b64: str | None = None):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    return Ed25519PublicKey.from_public_bytes(_b64decode(raw_b64 or _LICENSE_PUBLIC_KEY_B64))


def _signature_source(payload: str, signature: bytes) -> str | None:
    """Which key signed ``payload``: ``"vendor"``, ``"development"`` or None.

    The vendor key is compiled into this module. The development key exists only
    while :func:`arm_development_licence_issuer` has armed one in this process.
    """
    try:
        _ed25519_public_key().verify(signature, payload.encode("utf-8"))
        return "vendor"
    except Exception:
        pass
    dev = _DEV_LICENSE_PUBLIC_KEY_B64
    if dev:
        try:
            _ed25519_public_key(dev).verify(signature, payload.encode("utf-8"))
            return "development"
        except Exception:
            pass
    return None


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


# ── The development and test path ────────────────────────────────────────────
# Requirement: dev and test installs must reach paid tiers, and a shipped pack
# must not, with the difference unforgeable from configuration alone.
#
# This is NOT a branch that grants a tier. ``resolve_tier()`` has exactly one
# grant path and it is signature verification. What lives here is an in-process
# *issuer*: it mints a real Ed25519 key with a keypair generated in this process,
# and the real verifier then checks that key like any other. Delete this hook and
# the only thing lost is the ability to mint; nothing downstream gains a way in.
#
# Why this is not reachable from a customer pack:
#   * it is module state, so no env var, .env line, compose volume, mount or file
#     on disk sets it — only Python running in the process;
#   * :func:`arm_development_licence_issuer` refuses a caller inside the
#     ``docking_pro`` package, and both callers that exist live under ``tests/``
#     (the suite's conftest and ``tests/dev_licensed_run.py``), which is not in
#     the shipped image (``ls -d /app/tests`` in docking-pro:1.0.4 -> absent)
#     while ``src/`` ships wholesale (Dockerfile ``COPY src ./src``);
#   * the keypair is generated per process and never written anywhere, so a key
#     it mints verifies nowhere else. A development licence signed with a
#     repo-held key would be the opposite: any key able to verify it ships inside
#     ``src/``, and under perpetual licensing one leaked copy would be Enterprise
#     on every customer image, for ever, with no revocation.
#
# What it does not do: stop someone who can already execute code inside the
# container. A compose file sets ``command:`` as freely as ``volumes:``, so that
# person can write a three-line script that arms the issuer. That is the residual
# the module docstring concedes; the bar moves from editing configuration to
# executing code, and no further. Everything made under it is marked
# (:func:`licence_provenance`, :func:`development_licence_marking`).

_DEV_LICENSE_ISSUER = None
_DEV_LICENSE_PUBLIC_KEY_B64: str | None = None


def arm_development_licence_issuer(issuer, public_key_b64: str) -> None:
    """Install an in-process licence issuer. Test and development code only.

    ``issuer`` takes the requested tier name (``DOCKING_PRO_TIER``) and returns
    a licence key signed by the private half of ``public_key_b64``, or an empty
    string to decline. The key is then verified like any other, against the
    vendor key first and this process's development key second.

    Refuses a caller inside the ``docking_pro`` package, so that a stray call in
    shipped code fails loudly instead of quietly widening access.
    """
    global _DEV_LICENSE_ISSUER, _DEV_LICENSE_PUBLIC_KEY_B64
    caller = str(sys._getframe(1).f_globals.get("__name__", ""))
    owner = str(getattr(issuer, "__module__", "") or "")
    if caller == "docking_pro" or caller.startswith("docking_pro.") or owner.startswith("docking_pro"):
        raise RuntimeError(
            "arm_development_licence_issuer() refuses to arm from inside the docking_pro "
            "package. A shipped install gets its tier from a vendor-signed "
            "DOCKING_PRO_LICENSE_KEY and nothing else."
        )
    if not callable(issuer) or not str(public_key_b64 or "").strip():
        raise ValueError("an issuer needs a callable and the public half of its keypair")
    _DEV_LICENSE_ISSUER = issuer
    _DEV_LICENSE_PUBLIC_KEY_B64 = str(public_key_b64).strip()


def disarm_development_licence_issuer() -> None:
    """Remove the issuer and its key. Safe to call when none is armed."""
    global _DEV_LICENSE_ISSUER, _DEV_LICENSE_PUBLIC_KEY_B64
    _DEV_LICENSE_ISSUER = None
    _DEV_LICENSE_PUBLIC_KEY_B64 = None


def development_licence_issuer_armed() -> bool:
    """True when an in-process issuer is installed — for disclosure, not control."""
    return _DEV_LICENSE_ISSUER is not None


def _installed_license_key() -> str:
    """The licence key this install presents, from the environment or the issuer.

    A real ``DOCKING_PRO_LICENSE_KEY`` always wins, so a test that installs one
    is never second-guessed by the issuer.
    """
    key = os.environ.get("DOCKING_PRO_LICENSE_KEY", "").strip()
    if key:
        return key
    issuer = _DEV_LICENSE_ISSUER
    if issuer is None:
        return ""
    if is_production_deploy():
        # Deny-only: an issuer armed inside something that looks like a customer
        # pack issues nothing. This narrows the development path; it never widens
        # anything, so the build marker still cannot *grant* a tier.
        return ""
    try:
        return str(issuer(os.environ.get("DOCKING_PRO_TIER", "").strip().lower()) or "").strip()
    except Exception:
        # An issuer that throws must not take the process down: a convenience
        # for tests is never worth a crash in the code under test.
        return ""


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


def _paid_tier_is_in_play() -> bool:
    """Whether this install is running, or asking to run, a paid tier.

    The gate in :func:`enforce_production_deploy` used to read
    ``DOCKING_PRO_TIER`` alone and return early for anything that was not a paid
    word. That is the wrong question in two directions at once.

    ``resolve_tier()`` grants a tier from **one** thing: a signature it can
    verify. ``DOCKING_PRO_TIER`` grants nothing, in any environment. So an
    Academic pack — whose shipped ``.env`` literally says
    ``DOCKING_PRO_TIER=academic`` — with a verified Enterprise key in that same
    ``.env`` **runs as Enterprise**, and the old gate returned before every
    Enterprise startup check. Those checks were already written to handle this:
    :func:`_is_enterprise_production_tier` falls back to the verified key exactly
    so a wrong or absent variable cannot hide an Enterprise install. The gate
    above them read the variable and made them unreachable.

    That is not hypothetical. The product's own upgrade instruction tells a lab
    to add ``DOCKING_PRO_LICENSE_KEY`` to the install folder's ``.env`` and
    restart, and an Academic pack's ``.env`` already carries
    ``DOCKING_PRO_TIER=academic``. A lab following those instructions got an
    Enterprise install with ``AUDIT_TRAIL`` on and no ``DOCKING_PRO_AUDIT_HMAC_KEY``
    checked at startup — and then ``write_audit_trail`` raised
    ``ProductionDeployError`` at the end of a completed run, after the compute.
    Failing at startup is the whole point of this function.

    What does NOT change, and is the reason this is a disjunction rather than a
    swap: an install with no key, or with a key that does not verify, still
    returns early and still starts. P4-003 said Academic startup must never be
    blocked by a missing, stale or invalid key, and it still is not — an
    unverifiable key does not resolve to a paid tier. The only installs newly
    reaching the checks below are those *running* a paid tier on a signature that
    verifies, where the two raises immediately following (key missing, key
    invalid) cannot fire by construction.

    The second arm asks :func:`~docking_pro.licensing.tier_manager.TierManager.resolve_tier`
    rather than :func:`verify_license`, and the difference is
    ``DOCKING_PRO_FORCE_DOWNGRADE``. Support pins an install to Academic to get
    it *running*; holding that install to Enterprise's startup requirements
    because its key still verifies would break the one mechanism that exists to
    unstick it. ``resolve_tier`` honours the downgrade, so a pinned install
    starts. The first arm is kept for the opposite reason: a deploy whose
    variable asks for Pro with no key at all resolves to Academic, and it must
    still be told its key is missing rather than silently run Academic. It is told
    on the first screen, not by a refusal to start: ``enforce_production_deploy``
    returns without raising, the install starts as Academic, and ``license_status()``
    reports state ``missing`` (an unverifiable key: ``invalid``) at severity
    ``error``.
    """
    tier = os.environ.get("DOCKING_PRO_TIER", "academic").strip().lower()
    if tier in {"pro", "biotech", "premium", "enterprise"}:
        return True
    from docking_pro.licensing.tier_manager import TierManager

    return TierManager.resolve_tier() is not ProductTier.ACADEMIC


def license_lapsed() -> bool:
    """True when a license key is installed but no longer grants any paid tier.

    Tells "this install was licensed and the key has expired or stopped
    verifying" apart from "this install never had a key" (dev tree, Academic
    pack). Access control keys off this, never off the tier: a lapse must not
    loosen anything (see :func:`docking_pro.api.auth.api_identity_enforced`).

    Under perpetual licensing a past date is not a lapse: the key still
    verifies, the tier stands, and ``api_rbac_active()`` stays True, so identity
    enforcement holds without this branch. What lapses now is a key that stops
    verifying (edited, foreign-signed, or an old HMAC key). Both routes are
    pinned in ``tests/test_api_identity_survives_license_lapse.py``.
    """
    key = _installed_license_key()
    if not key:
        return False
    return verify_license(key) is None


def unlicensed_paid_tier() -> bool:
    """True when a paid tier is active with no verified license key behind it.

    Unreachable today, and kept on purpose as a canary: ``resolve_tier()`` grants
    a paid tier only for a key that verifies, so nothing currently produces this
    state (``tests/test_build_marker_shadowing.py`` pins it False). If a future
    change ever lets a paid tier through without a signature, this is the check
    that says so, every boot, in the log.
    """
    from docking_pro.licensing.tier_manager import TierManager

    if TierManager.resolve_tier() is ProductTier.ACADEMIC:
        return False
    key = _installed_license_key()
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
            "enabled without a license. A licensed deployment sets a vendor-signed "
            "DOCKING_PRO_LICENSE_KEY."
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
            "signing in production, so the audit trail is OFF (nothing is signed with a "
            "built-in key). With DOCKING_PRO_AUDIT_STRICT=1, which the customer pack "
            "ships, audited actions fail until it is set: runs, e-signatures, legal holds, "
            "retention purges and SSO sign-in are refused, and other audited admin actions "
            "can answer with an error after the change has taken effect; "
            "generate with `openssl rand -hex 32`."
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
    if not _paid_tier_is_in_play():
        # Academic-tier startup must never be blocked by a missing/stale/invalid
        # license key — only Pro/Enterprise require a verified license (P4-003).
        return
    license_key = os.environ.get("DOCKING_PRO_LICENSE_KEY", "").strip()
    if not license_key or verify_license(license_key) is None:
        # A key that is missing, mistyped, truncated or not vendor-signed grants no
        # tier: ``resolve_tier()`` answers Academic for it, so nothing paid runs and
        # there is nothing left for this check to protect. It used to raise here,
        # which made the container exit and restart in a loop: a lab owner who
        # mistyped the key got no page at all, and the reason ("... is required for
        # Pro/Enterprise tiers" / "... is invalid") was only in ``docker logs``
        # (tier test 6.05, 6.06). The install now starts as Academic and says why,
        # on the first screen and in ``/ui/client-config``: ``license_status()``
        # reports state ``missing`` or ``invalid`` at severity ``error`` on a
        # production deploy, and ``log_license_status()`` writes the same sentence to
        # the log. The Enterprise checks below need a verified key, so they are
        # skipped for an install that is not running Enterprise.
        return
    # A missing DOCKING_PRO_AUDIT_HMAC_KEY no longer refuses the boot. It used to
    # raise here, which a lab owner meets as a container that restarts in a loop
    # with the reason only in ``docker logs`` (the same dead page as the licence
    # key, tier test 6.05/6.06 and the webhook secret). What protects the audit
    # trail was never this check: ``audit_trail._audit_hmac_key`` refuses to sign
    # anything on a customer deploy without the key and never falls back to the
    # built-in development key. So the install starts, everything that does not
    # need the key works, ``shared.deploy_notices`` puts the reason on the first
    # screen and in ``/ui/client-config``, and the startup log carries it via
    # ``validate_deploy_secrets``. Under ``DOCKING_PRO_AUDIT_STRICT=1`` the audited
    # actions refuse (``audit_events.refuse_if_audit_unsigned_under_strict``, and
    # the writers themselves); without it the audit trail is off and says so.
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
    # N-008 -- webhooks never fail open on the customer pack -- is kept where it
    # cannot be bypassed: ``integrations.webhooks._post_webhook`` refuses to send
    # an unsigned payload whenever ``webhook_signing_required()`` says so, which
    # is every production deploy (so every customer pack, signed key or not) and
    # any install with ``DOCKING_PRO_WEBHOOK_URL`` set. A development start whose
    # only URL is a per-station ``workflow.webhook_url`` is neither, and there an
    # unsigned POST still goes out; that is not reachable on the pack this notice
    # is about, and narrowing it is a separate change. This function used to ALSO
    # refuse the boot for
    # a URL without a secret, which a lab meets as a container that will not come
    # up, with the reason only in ``docker compose logs`` -- the same dead page the
    # licence key used to give (tier test 6.05, 6.06). The owner's call, 2027-01-01:
    # boot, leave webhooks unsent, and say so on screen. See
    # ``shared.deploy_notices.deploy_notices()``, which ``/ui/client-config`` serves
    # and the app's banner shows.


def _sign_ed25519(payload: str, private_key) -> str:
    sig = private_key.sign(payload.encode("utf-8"))
    raw = f"v2:{payload}:{base64.urlsafe_b64encode(sig).decode('ascii').rstrip('=')}"
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")


def generate_license_key(tier: ProductTier, expiry: str = "2099-12-31") -> str:
    """Create a signed license key (vendor tooling). Ed25519 only.

    ``expiry`` is the end of the **maintenance window** — the last day this key
    entitles the install to a new version. It does not end the tier: see the
    module docstring.

    It must be a date :func:`_parse_expiry` can read, and this raises when it is
    not. ``2028-02-31`` is the case that motivated the check: it is the right
    shape, so a format check passes it, and ``datetime.fromisoformat`` then
    refuses it — which makes :func:`_signed_tier` return ``None`` and the key
    grant **nothing**. A vendor could sign such a key, ship it in a customer
    pack, and the install would refuse to start. Failing at the mint is the only
    place that cannot be bypassed by a caller with its own format check.

    There is no HMAC fallback. The old one keyed off a secret that ships inside
    ``src/``, so any customer could mint keys with it.
    """
    if _parse_expiry(expiry) is None:
        raise ValueError(
            f"Maintenance-window end {expiry!r} is not a date this product can read, "
            "so a key signed with it would verify as no tier at all and the install "
            "would refuse to start. Use YYYY-MM-DD with a real calendar date."
        )
    payload = f"{tier.value}:{expiry}"
    private_key = _ed25519_private_key()
    if private_key is None:
        raise RuntimeError(
            "Set DOCKING_PRO_LICENSE_PRIVATE_KEY in vendor.env to sign license keys. "
            "The legacy DOCKING_PRO_LICENSE_SECRET path has been removed: its default "
            "secret shipped inside src/, which made keys customer-mintable."
        )
    return _sign_ed25519(payload, private_key)


def _key_signature_source(decoded: str) -> str | None:
    """``"vendor"``/``"development"`` for a well-formed v2 key that verifies, else None."""
    if not decoded.startswith("v2:"):
        return None
    parts = decoded.split(":")
    # v2 : tier : expiry : signature
    if len(parts) != 4:
        return None
    _, tier_raw, expiry, sig_b64 = parts
    try:
        signature = _b64decode(sig_b64)
    except Exception:
        return None
    return _signature_source(f"{tier_raw}:{expiry}", signature)


def _verify_ed25519(decoded: str) -> ProductTier | None:
    if _key_signature_source(decoded) is None:
        return None
    _, tier_raw, expiry, _sig = decoded.split(":")
    return _signed_tier(tier_raw, expiry)


def _parse_expiry(expiry: str) -> datetime | None:
    """The maintenance-window end as a UTC datetime, or None when unreadable."""
    try:
        return datetime.fromisoformat(expiry).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _signed_tier(tier_raw: str, expiry: str) -> ProductTier | None:
    """The tier a verified payload grants — **regardless of the date in it**.

    The date is still required to be readable: a key whose expiry is malformed
    was not minted by our tooling, and we do not want to guess at it. But a date
    in the past no longer withdraws the tier. Under perpetual licensing that
    withdrawal was the defect (sweep D's F2), not the protection.
    """
    if _parse_expiry(expiry) is None:
        return None
    try:
        return ProductTier(tier_raw)
    except ValueError:
        return None


def verify_license(license_key: str) -> ProductTier | None:
    """Return the tier an Ed25519-signed key grants, or None.

    Never consults the clock for the tier. An out-of-maintenance key still
    returns its tier; ask :func:`maintenance_window_expired` separately if you
    care about the date, which only the update path should.
    """
    if not license_key or not license_key.strip():
        return None
    try:
        decoded = _b64decode(license_key.strip()).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None
    return _verify_ed25519(decoded)


def licence_provenance() -> str:
    """Where the tier in force comes from: ``vendor``, ``development`` or ``none``.

    ``development`` means the key was minted by an in-process issuer
    (:func:`arm_development_licence_issuer`), which only test and development
    code can arm. Artefacts made under it are marked; see
    :func:`development_licence_marking`.
    """
    key = _installed_license_key()
    if not key:
        return "none"
    try:
        decoded = _b64decode(key).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return "none"
    source = _key_signature_source(decoded)
    if source is None or _verify_ed25519(decoded) is None:
        return "none"
    return source


def development_licence_marking() -> str | None:
    """The line every exported artefact carries when its tier was not vendor-licensed.

    None for a vendor-signed licence and for Academic (which needs no licence).
    Refusal is the control for a customer install; marking is the fallback for
    the development path only, so an export made on a development build cannot
    later pass for a licensed result.
    """
    if licence_provenance() != "development":
        return None
    from docking_pro.licensing.tier_manager import TierManager

    tier = TierManager.resolve_tier()
    if tier is ProductTier.ACADEMIC:
        return None
    return (
        f"DEVELOPMENT LICENCE: produced by a development build running as "
        f"{_DISPLAY[tier.value]} on an in-process development key, not a vendor licence. "
        "Not a licensed result."
    )


# ── The maintenance window (the only thing the date governs) ─────────────────


def license_maintenance_expiry(license_key: str | None = None) -> str | None:
    """The maintenance-window end of the installed key, or None without one.

    A date string exactly as the key carries it, so a refusal can quote it back
    to the user unchanged.
    """
    key = _installed_license_key() if license_key is None else str(license_key or "")
    if not key.strip():
        return None
    try:
        decoded = _b64decode(key.strip()).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None
    parts = decoded.split(":")
    if not decoded.startswith("v2:") or len(parts) != 4:
        return None
    if _verify_ed25519(decoded) is None:
        return None
    return parts[2] or None


def maintenance_window_expired(license_key: str | None = None, *, now: datetime | None = None) -> bool:
    """True when the installed key is outside its maintenance window.

    False when there is no key at all: an Academic install is not "expired", it
    simply never bought updates, and the update path says so differently.
    """
    expiry = license_maintenance_expiry(license_key)
    if expiry is None:
        return False
    parsed = _parse_expiry(expiry)
    if parsed is None:
        return False
    return parsed < (now or datetime.now(timezone.utc))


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
    "legacy_rejected": (
        "the license key is an old-style key, and keys of that kind are no longer accepted "
        "anywhere (the secret behind them shipped inside the product, so they could be forged)"
    ),
    "unknown_tier": "the license key names an unknown edition",
}


def diagnose_license_key(license_key: str) -> tuple[ProductTier | None, str, str | None]:
    """Return ``(tier, code, expiry)`` for a key, and say *why* a key was refused.

    Codes: valid, maintenance_expired, missing, malformed, bad_signature,
    legacy_rejected, unknown_tier.

    ``tier`` is set for **both** accepted codes. Under perpetual licensing an
    out-of-maintenance key still grants its tier, so the invariant is
    ``verify_license(key) is not None`` ⇔ ``code in {"valid",
    "maintenance_expired"}`` — not ``code == "valid"``. A caller that tests for
    ``"valid"`` alone is asking whether updates are entitled, which is a
    different question from whether the tier is.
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
        _, tier_raw, expiry, _sig_b64 = parts
        if _key_signature_source(decoded) is None:
            return None, "bad_signature", expiry or None
    elif len(parts) == 3:
        # A legacy HMAC key. Refused everywhere now, dev included: the secret
        # behind it shipped inside src/, so these were customer-mintable.
        return None, "legacy_rejected", (parts[1] or None)
    else:
        return None, "malformed", None
    expiry_dt = _parse_expiry(expiry)
    if expiry_dt is None:
        return None, "malformed", None
    try:
        tier = ProductTier(tier_raw)
    except ValueError:
        return None, "unknown_tier", expiry
    if expiry_dt < datetime.now(timezone.utc):
        # The tier stands; only the update entitlement has run out.
        return tier, "maintenance_expired", expiry
    return tier, "valid", expiry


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
    key = _installed_license_key()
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
                f"Your {name[licensed.value]} licence covers updates until {expiry} "
                f"({max(days_left, 0)} days). {name[licensed.value]} features do not stop on that "
                "date — this install keeps them permanently — but versions released after it will "
                "not install. Ask your vendor for a renewal key to stay on updates."
            )
    elif code == "maintenance_expired" and licensed is not None:
        # Deliberately not an error: nothing is broken and nothing is withdrawn.
        # It is a warning because the install stops receiving fixes.
        state, severity = "maintenance_expired", "warning"
        message = (
            f"Your {name[licensed.value]} licence covered updates until {expiry}. "
            f"{name[licensed.value]} features keep working and this install keeps them "
            "permanently — nothing has been withdrawn and nothing has been deleted. What "
            "stops is new versions: releases built after that date will not install. Ask "
            "your vendor for a renewal key to resume updates."
        )
    elif code == "missing":
        # Not dependent on is_production_deploy() any more: a development tree
        # with no key is Academic exactly like a customer pack with no key, and a
        # lab should learn which edition it is on from this message rather than
        # from a locked feature.
        if requested == "academic":
            state, severity = "missing", "info"
            message = (
                "No license key is installed, so this is the Academic edition. Pro and "
                "Enterprise features need a vendor-signed key: put it in "
                "DOCKING_PRO_LICENSE_KEY in the install folder's .env and restart."
            )
        else:
            state, severity = "missing", "error"
            message = (
                f"No license key found. This install is set up for {name[requested]}, but "
                f"{name[requested]} features stay locked until a valid license key is added "
                f"(DOCKING_PRO_LICENSE_KEY in the install folder's .env). Running as {name[effective]}."
            )
    else:
        state = "invalid"
        severity = "error" if production else "warning"
        why = _REASON_TEXT.get(code, code)
        message = (
            f"License not accepted: {why}. Running as {name[effective]}. "
            "Ask your vendor for a new key. Nothing of yours has been removed: results, "
            "exports and user accounts stay exactly as they are, and a valid key restores "
            "access to them."
        )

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
        "provenance": licence_provenance(),
    }


def first_run_licence_notice() -> dict[str, str] | None:
    """The loud first-screen notice for an install with no verified licence.

    None when a signature-verified licence is in force (an out-of-maintenance one
    included: its tier stands). Otherwise a headline and a body naming the tier
    this install runs as, why, and where a key goes — so a lab learns its edition
    on the first screen, not at the first locked feature.
    """
    status = license_status()
    if status["licensed_tier"] is not None:
        return None
    effective = _DISPLAY.get(str(status["effective_tier"]), str(status["effective_tier"]))
    code = str(status["reason_code"])
    if code == "missing" and str(status.get("requested_tier") or "").lower() == "academic":
        # An install that asks for Academic and holds no key is simply Academic:
        # nothing is wrong, so no red banner (owner decision, KNOWN-PROBLEMS #172).
        # A key that was refused, or Pro/Enterprise requested with no key, still warns.
        return None
    if code == "missing":
        why = "No license key is installed."
    else:
        why = f"The installed license key was not accepted: {_REASON_TEXT.get(code, code)}."
    return {
        "severity": "error" if status["severity"] == "error" else "warning",
        "headline": f"No verified license — this install is running as {effective}.",
        "body": (
            f"{why} Pro and Enterprise features stay locked until a vendor-signed key is "
            "added: put it on one line as DOCKING_PRO_LICENSE_KEY=... in the .env file in "
            "your install folder, then restart Arene Docking. Nothing of yours is deleted "
            "while you are on Academic, and a valid key restores access to it."
        ),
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
