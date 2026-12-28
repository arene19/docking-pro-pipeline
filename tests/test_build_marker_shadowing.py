"""A customer pack must not self-grant Enterprise by shadowing the build marker (F1).

The H-06 build-mode marker is two files inside the image. Nothing mounts over
``/app/src``, so two file bind-mounts in the customer's own compose file shadow
both, and deleting the ``DOCKING_PRO_DEPLOY=customer`` line removes the runtime
fallback. ``is_production_deploy()`` then goes False, ``DOCKING_PRO_TIER=enterprise``
is honoured with no licence key at all, every paid flag turns on,
``max_batch_ligands`` becomes unlimited, and self-minted HMAC keys verify again.

A shadowed marker leaves one trace the mount cannot hide: the marker *path* is
itself a mount point. That is what these tests pin — along with the case it must
never catch, a development tree bind-mounted at ``/app``, which is how our own
container suite runs and what ``tests/conftest.py``'s mis-mount guard depends on.

This detects the cheap bypass. It does not prevent tampering and nothing in the
image can: a compose file sets ``command:`` as freely as ``volumes:``. See the
``license_manager`` module docstring.
"""

from __future__ import annotations

import pytest

MARKER_APP = "/app/.docking_pro_build_mode"
MARKER_PKG = "/app/src/docking_pro/_build_mode"


def _mountinfo(tmp_path, *targets: str):
    """Write a minimal ``/proc/self/mountinfo`` with ``targets`` as mount points."""
    lines = [
        f"{i} 24 0:52 / {target} rw,relatime - overlay overlay rw"
        for i, target in enumerate(targets, start=100)
    ]
    path = tmp_path / "mountinfo"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _customer_image_paths(monkeypatch, tmp_path, *, markers_shadowed: bool):
    """Model the customer image's marker layout, with or without the shadow mounts."""
    from pathlib import Path

    from docking_pro.licensing import license_manager

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.setattr(
        license_manager, "_build_mode_marker_paths", lambda: (Path(MARKER_PKG), Path(MARKER_APP))
    )
    # Shadowed with an empty file: present, and saying nothing.
    monkeypatch.setattr(license_manager, "_is_customer_build", lambda: False)
    if markers_shadowed:
        monkeypatch.setattr(
            license_manager, "_MOUNTINFO_PATH", _mountinfo(tmp_path, MARKER_APP, MARKER_PKG)
        )
    else:
        monkeypatch.setattr(license_manager, "_MOUNTINFO_PATH", _mountinfo(tmp_path))
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()


def test_shadowed_marker_is_treated_as_a_customer_deployment(monkeypatch, tmp_path) -> None:
    from docking_pro.licensing import license_manager

    _customer_image_paths(monkeypatch, tmp_path, markers_shadowed=True)

    assert license_manager.build_marker_tamper_evidence() == (MARKER_PKG, MARKER_APP)
    assert license_manager.is_production_deploy() is True


def test_shadowed_marker_does_not_grant_a_paid_tier(monkeypatch, tmp_path) -> None:
    from docking_pro.licensing.tier_manager import Feature, ProductTier, TierManager

    _customer_image_paths(monkeypatch, tmp_path, markers_shadowed=True)
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")

    tier = TierManager.resolve_tier()
    assert tier is ProductTier.ACADEMIC
    manager = TierManager(tier)
    assert not manager.is_feature_enabled(Feature.GNINA)
    assert not manager.is_feature_enabled(Feature.CLOUD_BATCH)
    assert not manager.is_feature_enabled(Feature.AUDIT_TRAIL)
    assert manager.limits.max_batch_ligands == 100


def test_shadowed_marker_refuses_a_forged_credential(monkeypatch, tmp_path) -> None:
    """Rewritten 2026-12-28 (tier hardening), from
    ``test_shadowed_marker_refuses_self_minted_hmac_keys``.

    What #140's test pinned was that a pack whose marker has been shadowed still
    refuses a *forged credential*. The forged credential it used was an HMAC key
    minted with the secret that shipped in ``src/``; the HMAC path is gone, so
    that key is now refused everywhere, which keeps it in here but no longer
    makes it the interesting case. The credential a forger can make today is a
    well-formed ``v2:`` key signed with a key of their own, and an edited copy of
    a real one. All three must be refused with the marker shadowed, and no
    ``DOCKING_PRO_TIER`` value may stand in for them.
    """
    import base64
    import hashlib
    import hmac

    from docking_pro.licensing import license_manager
    from docking_pro.licensing.tier_manager import ProductTier, TierManager
    from license_test_keys import install_test_keypair

    _customer_image_paths(monkeypatch, tmp_path, markers_shadowed=True)
    assert license_manager.is_production_deploy() is True

    # 1. The old self-mintable key, with the secret that shipped in src/.
    secret = "docking-pro-dev-secret"
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SECRET", secret)
    payload = "enterprise:2099-12-31"
    sig = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]
    legacy = base64.urlsafe_b64encode(f"{payload}:{sig}".encode()).decode("ascii")

    # 2. A v2 key signed by the forger's own Ed25519 pair, not the vendor's.
    vendor_public = license_manager._LICENSE_PUBLIC_KEY_B64
    install_test_keypair(monkeypatch)
    self_signed = license_manager.generate_license_key(ProductTier.ENTERPRISE)
    monkeypatch.setattr(license_manager, "_LICENSE_PUBLIC_KEY_B64", vendor_public)

    # 3. A genuinely vendor-signed key with its tier edited upwards.
    install_test_keypair(monkeypatch)
    genuine = license_manager.generate_license_key(ProductTier.PRO)
    raw = license_manager._b64decode(genuine).decode()
    edited = base64.urlsafe_b64encode(raw.replace(":pro:", ":enterprise:").encode()).decode().rstrip("=")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)

    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    for forged in (legacy, self_signed, edited):
        assert license_manager.verify_license(forged) is None
        monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", forged)
        assert TierManager.resolve_tier() is ProductTier.ACADEMIC
    # The genuine key still works, so the refusals above are about forgery.
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", genuine)
    assert TierManager.resolve_tier() is ProductTier.PRO


def test_shadowing_is_warned_about_and_recorded(monkeypatch, tmp_path) -> None:
    from docking_pro.licensing import license_manager

    _customer_image_paths(monkeypatch, tmp_path, markers_shadowed=True)
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")

    warnings = license_manager.validate_deploy_secrets()
    assert any("shadowed by a bind mount" in message for message in warnings)
    assert license_manager.license_status()["build_marker_tampered"] is True


def test_customer_pack_as_shipped_is_unchanged(monkeypatch, tmp_path) -> None:
    from docking_pro.licensing import license_manager

    _customer_image_paths(monkeypatch, tmp_path, markers_shadowed=False)
    monkeypatch.setattr(license_manager, "_is_customer_build", lambda: True)

    assert license_manager.build_marker_tamper_evidence() == ()
    assert license_manager.is_production_deploy() is True
    assert license_manager.license_status()["build_marker_tampered"] is False


def test_dev_tree_mounted_at_app_still_reads_as_development(monkeypatch, tmp_path) -> None:
    """The case this must never catch — our own container suite, and ``./src:/app/src``.

    The mount point is the *directory*; the marker paths inside it are absent
    rather than shadowed. If this ever fails, ``tests/conftest.py``'s
    ``pytest_sessionstart`` guard aborts every container run of the suite.
    """
    from pathlib import Path

    from docking_pro.licensing import license_manager

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    monkeypatch.setattr(
        license_manager, "_build_mode_marker_paths", lambda: (Path(MARKER_PKG), Path(MARKER_APP))
    )
    monkeypatch.setattr(
        license_manager, "_MOUNTINFO_PATH", _mountinfo(tmp_path, "/", "/app", "/app/src")
    )

    assert license_manager.build_marker_tamper_evidence() == ()
    assert license_manager.is_production_deploy() is False


def test_mount_targets_is_empty_when_there_is_no_procfs(monkeypatch, tmp_path) -> None:
    """Windows and macOS hosts have no ``/proc``; absence must never read as tamper."""
    from docking_pro.licensing import license_manager

    monkeypatch.setattr(license_manager, "_MOUNTINFO_PATH", tmp_path / "does-not-exist")
    assert license_manager._mount_targets() == frozenset()
    assert license_manager.build_marker_tamper_evidence() == ()


def test_mount_targets_decodes_octal_escapes(monkeypatch, tmp_path) -> None:
    from docking_pro.licensing import license_manager

    path = tmp_path / "mountinfo"
    path.write_text(
        "100 24 0:52 / /app/a\\040b rw,relatime - overlay overlay rw\n", encoding="utf-8"
    )
    monkeypatch.setattr(license_manager, "_MOUNTINFO_PATH", path)
    assert license_manager._mount_targets() == frozenset({"/app/a b"})


def test_dev_build_asking_for_pro_with_no_key_is_academic(monkeypatch, tmp_path, no_development_licence) -> None:
    """Revised 2026-12-28 (tier hardening): this was "a dev build running Pro with
    no key must say so". A dev build no longer runs Pro with no key at all:
    ``DOCKING_PRO_TIER`` grants nothing, so the shadowed-marker bypass has nothing
    left to unlock. The state is still reported, as a locked tier."""
    from docking_pro.licensing import license_manager

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setattr(license_manager, "_build_mode_marker_paths", lambda: ())

    assert license_manager.unlicensed_paid_tier() is False
    status = license_manager.license_status()
    assert status["effective_tier"] == "academic"
    assert status["state"] == "missing"
    assert status["severity"] == "error"
    assert "stay locked" in str(status["message"])


def test_academic_without_a_key_is_still_fine(monkeypatch, tmp_path) -> None:
    from docking_pro.licensing import license_manager

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    monkeypatch.setattr(license_manager, "_build_mode_marker_paths", lambda: ())

    assert license_manager.unlicensed_paid_tier() is False
    status = license_manager.license_status()
    # Was "not_required": a key-less dev tree now reads exactly like a key-less
    # customer pack, Academic and said so (requirement 3).
    assert status["state"] == "missing" and status["severity"] == "info"
    assert license_manager.validate_deploy_secrets() == []
