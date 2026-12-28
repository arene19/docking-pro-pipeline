"""The maintenance gate: a perpetual licence entitles an install to releases
built inside its update period, plus security and data-loss patch releases.

See ``docking_pro.updates.maintenance`` for the model. Every licence key here is
an ephemeral Ed25519 key (``license_test_keys``); every manifest is signed with
an ephemeral update key, so nothing in this file trusts a key that ships.
"""

from __future__ import annotations

import base64
import json
import sqlite3
from datetime import datetime, timezone

import pytest

pytest.importorskip("cryptography")

from docking_pro.licensing.tier_manager import ProductTier, TierManager  # noqa: E402
from docking_pro.updates import maintenance, signing  # noqa: E402
from license_test_keys import install_test_keypair  # noqa: E402

WINDOW_END = "2027-06-30"
INSIDE = "2027-03-01"
AFTER = "2027-09-15"
NOW = datetime(2027, 10, 1, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _install(monkeypatch, tmp_path, no_development_licence):
    """An install with its own workspace, no build marker, and no licence yet."""
    from docking_pro.licensing import license_manager
    from docking_pro.paths import clear_paths_cache, get_project_root

    monkeypatch.setattr(license_manager, "_build_mode_marker_paths", lambda: ())
    for var in ("DOCKING_PRO_LICENSE_KEY", "DOCKING_PRO_DEPLOY", "DOCKING_PRO_USE_PREBUILT", "DOCKING_PRO_TIER"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    clear_paths_cache()
    yield tmp_path
    get_project_root.cache_clear()
    clear_paths_cache()


def _licence(monkeypatch, tier: ProductTier = ProductTier.PRO, window_end: str = WINDOW_END) -> str:
    from docking_pro.licensing.license_manager import generate_license_key

    install_test_keypair(monkeypatch)
    key = generate_license_key(tier, expiry=window_end)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
    return key


def _manifest(version: str = "1.0.6", released: str = AFTER, **extra) -> dict:
    return {
        "schema": "arene-update/1",
        "latest_version": version,
        "channel": "stable",
        "released": released,
        "payloads": {},
        "fixes": ["E2001", "E9999"],
        **extra,
    }


def _exempt(reason: str = "security", fixes=("E9999",)) -> dict:
    return {maintenance.EXEMPT_FIELD: {"reason": reason, "fixes": list(fixes)}}


def _update_keypair() -> tuple[str, str]:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    private = ed25519.Ed25519PrivateKey.generate()
    raw_private = private.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )
    raw_public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw_private).decode(), base64.b64encode(raw_public).decode()


# ── the window ────────────────────────────────────────────────────────────────


def test_a_release_inside_the_update_period_is_allowed(monkeypatch):
    _licence(monkeypatch)
    verdict = maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=NOW)
    assert verdict.allowed and verdict.exempt is None
    assert verdict.window_end == WINDOW_END


def test_a_release_after_the_update_period_is_refused_naming_both_dates(monkeypatch):
    _licence(monkeypatch)
    verdict = maintenance.evaluate(_manifest(released=AFTER), current_version="1.0.5", now=NOW)
    assert not verdict.allowed and verdict.code == "E5004"
    assert AFTER in verdict.reason and WINDOW_END in verdict.reason
    assert "keep working" in verdict.reason


def test_the_refused_install_keeps_its_tier(monkeypatch):
    """Perpetual: refusing the update withdraws nothing from the version in use."""
    _licence(monkeypatch, ProductTier.ENTERPRISE, window_end="2001-01-01")
    assert not maintenance.evaluate(_manifest(), current_version="1.0.5", now=NOW).allowed
    assert TierManager.resolve_tier() is ProductTier.ENTERPRISE


def test_a_release_with_no_build_date_is_refused_for_a_licensed_install(monkeypatch):
    _licence(monkeypatch)
    manifest = _manifest()
    del manifest["released"]
    verdict = maintenance.evaluate(manifest, current_version="1.0.5", now=NOW)
    assert not verdict.allowed and verdict.code == "E5004"


def test_an_install_that_never_held_a_licence_is_not_gated_and_writes_nothing(_install):
    verdict = maintenance.evaluate(_manifest(), current_version="1.0.5", now=NOW)
    assert verdict.allowed and verdict.window_source == "none"
    assert not (_install / "workspaces" / "_team.db").exists()


def test_a_lapsed_install_without_its_key_takes_academic_updates(monkeypatch):
    """MASTER 2 reversed this 2026-12-28: an ex-customer must never be worse off
    than someone who never paid. Remove the key and the install updates as Academic."""
    _licence(monkeypatch)
    assert not maintenance.evaluate(_manifest(released=AFTER), current_version="1.0.5", now=NOW).allowed
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY")
    verdict = maintenance.evaluate(_manifest(released=AFTER), current_version="1.0.5", now=NOW)
    assert verdict.allowed and verdict.window_source == "none"


@pytest.mark.parametrize("tier", [ProductTier.PRO, ProductTier.ENTERPRISE])
def test_removing_the_key_drops_every_paid_entitlement(monkeypatch, tier):
    """MASTER 2's condition for the reversal: letting a keyless install update is
    free only if removing the key really drops it to Academic. The tier gate, not
    the updater, is what must hold - so this pins the tier gate."""
    from docking_pro.licensing.tier_manager import _ENTERPRISE_FEATURES, _PRO_FEATURES

    _licence(monkeypatch, tier, window_end="2001-01-01")
    monkeypatch.setenv("DOCKING_PRO_TIER", tier.value)
    assert TierManager.resolve_tier() is tier
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY")
    assert TierManager.resolve_tier() is ProductTier.ACADEMIC
    manager = TierManager.from_env()
    for feature in (*_PRO_FEATURES, *_ENTERPRISE_FEATURES):
        assert not manager.is_feature_enabled(feature), feature


def test_the_gate_reads_the_released_field_not_minimum_version(monkeypatch):
    """New logic over an existing signed field: ``released`` was never read before."""
    _licence(monkeypatch)
    allowed = _manifest(released=INSIDE, minimum_version="9.9.9")
    refused = _manifest(released=AFTER, minimum_version=None)
    assert maintenance.evaluate(allowed, current_version="1.0.5", now=NOW).allowed
    assert not maintenance.evaluate(refused, current_version="1.0.5", now=NOW).allowed


# ── the exemption ─────────────────────────────────────────────────────────────


def test_a_security_patch_release_is_exempt_and_recorded(monkeypatch):
    _licence(monkeypatch)
    verdict = maintenance.evaluate(_manifest(**_exempt()), current_version="1.0.5", now=NOW)
    assert verdict.allowed
    assert verdict.exempt["reason"] == "security" and verdict.exempt["fixes"] == ["E9999"]
    assert verdict.exempt["unverifiable"] == [
        {"code": "E9999", "why": "this install's error catalogue does not have this code (it is newer than this version)"}
    ]
    maintenance.record_exempt_delivery(verdict, version="1.0.6", kind="code")
    (event,) = maintenance.licence_events("exempt_delivery")
    assert event["detail"]["version"] == "1.0.6"
    assert event["detail"]["reason"] == "security"
    assert event["detail"]["released"] == AFTER and event["detail"]["window_end"] == WINDOW_END


def test_an_old_code_tagged_in_its_fixing_release_is_still_deliverable(monkeypatch):
    """No veto by omission: E2001 exists here without a severity, because the tag
    arrives with the release that fixes it."""
    _licence(monkeypatch)
    verdict = maintenance.evaluate(_manifest(**_exempt("data-loss", ["E2001"])), current_version="1.0.5", now=NOW)
    assert verdict.allowed
    assert verdict.exempt["unverifiable"] == [
        {"code": "E2001", "why": "this install's error catalogue lists this code with no severity"}
    ]


def test_nothing_on_the_client_refuses_a_well_formed_claim(monkeypatch):
    """Stated as a test so it cannot drift into an implied check: the exemption is
    a signed vendor assertion. An ordinary-looking code is recorded, not refused."""
    _licence(monkeypatch)
    verdict = maintenance.evaluate(
        _manifest(fixes=["E2001"], **_exempt("security", ["E2001"])), current_version="1.0.5", now=NOW
    )
    assert verdict.allowed
    assert "Not guaranteed: that the claim is true" in maintenance.__doc__


@pytest.mark.parametrize(
    ("version", "current"),
    [("1.1.0", "1.0.5"), ("2.0.0", "1.0.5"), ("1.0.5", "1.0.5")],
)
def test_only_a_patch_release_can_be_exempt(monkeypatch, version, current):
    """Fixes-only, checked structurally: a new minor or major is never exempt."""
    _licence(monkeypatch)
    verdict = maintenance.evaluate(_manifest(version=version, **_exempt()), current_version=current, now=NOW)
    assert not verdict.allowed
    assert "patch release" in verdict.reason


@pytest.mark.parametrize(
    "claim",
    [
        {"reason": "performance", "fixes": ["E9999"]},
        {"reason": "security", "fixes": []},
        {"reason": "security", "fixes": ["E1234"]},  # not in the release's own fixes
        {"reason": "security"},
        "security",
    ],
)
def test_a_malformed_or_overreaching_exemption_is_refused(monkeypatch, claim):
    _licence(monkeypatch)
    verdict = maintenance.evaluate(
        _manifest(**{maintenance.EXEMPT_FIELD: claim}), current_version="1.0.5", now=NOW
    )
    assert not verdict.allowed and verdict.code == "E5004"
    assert "not exempt" in verdict.reason


def test_the_exemption_marker_is_not_a_signature_field():
    """THE guard. ``canonical_bytes`` signs every field except these, so the day
    someone adds the marker here, an exemption becomes something anyone on the
    wire can add to a release. The two tests below keep passing until then."""
    assert maintenance.EXEMPT_FIELD not in signing.SIGNATURE_FIELDS


def test_canonical_bytes_change_when_the_marker_changes():
    plain = _manifest()
    exempt = _manifest(**_exempt())
    relabelled = _manifest(**_exempt("data-loss"))
    assert signing.canonical_bytes(plain) != signing.canonical_bytes(exempt)
    assert signing.canonical_bytes(exempt) != signing.canonical_bytes(relabelled)


def test_a_marker_inserted_after_signing_is_refused():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from update_signing import sign_manifest

    private, public = _update_keypair()
    signed = sign_manifest(_manifest(), private)
    assert signing.verify_manifest(signed, public)[0] is True
    tampered = json.loads(json.dumps(signed))
    tampered.update(_exempt())
    assert signing.verify_manifest(tampered, public)[0] is False


# ── the clock ─────────────────────────────────────────────────────────────────


def test_a_clock_behind_the_high_water_mark_is_refused_not_crashed(monkeypatch):
    _licence(monkeypatch)
    assert maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=NOW).allowed
    assert maintenance.high_water_mark() == NOW.date()
    rolled_back = datetime(2027, 4, 1, tzinfo=timezone.utc)
    verdict = maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=rolled_back)
    assert not verdict.allowed and verdict.code == "E5005"
    assert "reanchor" in verdict.reason


def test_a_clock_behind_a_signed_release_date_is_refused_on_first_run(monkeypatch):
    """No record yet, but the release's own signed date proves the clock wrong."""
    _licence(monkeypatch)
    early = datetime(2027, 1, 1, tzinfo=timezone.utc)
    verdict = maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=early)
    assert not verdict.allowed and verdict.code == "E5005"


def test_reanchor_is_explicit_logged_and_consumed(monkeypatch):
    _licence(monkeypatch)
    maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=NOW)
    reset = datetime(2027, 4, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        maintenance.reanchor_clock("", now=reset)
    done = maintenance.reanchor_clock("CMOS battery replaced", now=reset, actor="admin@lab")
    assert done["reanchored"] is True and done["to"] == "2027-04-01"
    (event,) = maintenance.licence_events("clock_reanchor")
    assert event["detail"]["reason"] == "CMOS battery replaced" and event["detail"]["from"] == NOW.date().isoformat()
    # Consumed: nothing left to re-anchor, so it cannot be issued ahead of time.
    assert maintenance.reanchor_clock("again", now=reset)["reanchored"] is False
    assert maintenance.evaluate(_manifest(released="2027-03-30"), current_version="1.0.5", now=reset).allowed


def test_the_mark_lives_in_the_workspace_database(monkeypatch, _install):
    """Next to the install's users and grants - not a standalone file."""
    _licence(monkeypatch)
    maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=NOW)
    db = _install / "workspaces" / "_team.db"
    with sqlite3.connect(db) as conn:
        rows = dict(conn.execute("SELECT key, value FROM licence_state").fetchall())
    assert rows == {"clock_high_water": NOW.date().isoformat()}


# ── the update paths ──────────────────────────────────────────────────────────


def test_update_from_manifest_refuses_before_downloading(monkeypatch):
    from docking_pro.updates import client

    # Real clock on this path, so both dates sit safely in the past.
    _licence(monkeypatch, window_end="2026-06-30")
    private, public = _update_keypair()
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from update_signing import sign_manifest

    manifest = _manifest(released="2026-12-01")
    manifest["payloads"] = {
        "full": {"url": "https://example.invalid/full.areneupdate", "filename": "full.areneupdate",
                 "size_bytes": 1, "sha256": "0" * 64}
    }
    signed = sign_manifest(manifest, private)

    def no_fetch(url, timeout):  # pragma: no cover - reaching here is the failure
        raise AssertionError("downloaded a release the licence does not cover")

    result = client.update_from_manifest(
        signed, current_version="1.0.5", public_key=public, fetcher=no_fetch, kinds=("full",)
    )
    assert result["status"] == "refused" and result["code"] == "E5004"
    assert result["maintenance"]["window_end"] == "2026-06-30"


# ── behaviours carried over from the parallel implementation's tests ─────────
# (tier-hardening-654ffcff wrote its own tests for the same gate; MASTER 2 asked
# for the behaviours they pin that these did not. Written here against this
# implementation, not copied.)


def _signed(manifest: dict) -> tuple[dict, str]:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from update_signing import sign_manifest

    private, public = _update_keypair()
    return sign_manifest(manifest, private), public


def test_a_late_release_is_refused_as_late_whichever_payload_would_have_fitted(monkeypatch):
    """Entitlement does not depend on payload kind: a code payload for another
    base, with no full payload, still reads as E5004, not "nothing fits"."""
    from docking_pro.updates import client

    _licence(monkeypatch, window_end="2026-06-30")
    manifest = _manifest(released="2026-12-01")
    manifest["payloads"] = {
        "code": {"url": "https://example.invalid/c", "filename": "c", "size_bytes": 1,
                 "sha256": "0" * 64, "base_sha256": "1" * 64}
    }
    signed, public = _signed(manifest)
    result = client.update_from_manifest(signed, current_version="1.0.5", public_key=public,
                                         base_sha256="2" * 64, kinds=("code", "full"))
    assert result["status"] == "refused" and result["code"] == "E5004"


def test_an_up_to_date_install_is_never_told_about_entitlement(monkeypatch):
    """"You already have this" beats "you may not have this"."""
    from docking_pro.updates import client

    _licence(monkeypatch, window_end="2026-06-30")
    signed, public = _signed(_manifest(version="1.0.5", released="2026-12-01"))
    result = client.update_from_manifest(signed, current_version="1.0.5", public_key=public)
    assert result["status"] == "up_to_date" and "code" not in result


def test_check_for_update_reports_entitlement_without_moving_the_clock_mark(monkeypatch, _install):
    from docking_pro.api import product_routes

    _licence(monkeypatch, window_end="2026-06-30")
    signed, public = _signed(_manifest(released="2026-12-01"))

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, n):
            return json.dumps(signed).encode()

    monkeypatch.setattr(product_routes.urllib.request, "urlopen", lambda *a, **k: _Resp())
    monkeypatch.setenv("DOCKING_PRO_UPDATE_CHECK", "1")
    body = product_routes.check_for_update("https://updates.example.invalid/latest.json", "1.0.5",
                                           public_key=public, follow_redirect=False)
    assert body["update_available"] is True
    assert body["entitled"] is False and body["maintenance"]["code"] == "E5004"
    assert maintenance.high_water_mark() is None
    assert not (_install / "workspaces" / "_team.db").exists()


def test_the_delivery_record_keeps_a_history(monkeypatch):
    _licence(monkeypatch)
    for version in ("1.0.6", "1.0.7", "1.0.8"):
        verdict = maintenance.evaluate(_manifest(version=version, **_exempt()), current_version="1.0.5", now=NOW)
        maintenance.record_exempt_delivery(verdict, version=version, kind="code")
    assert [e["detail"]["version"] for e in maintenance.licence_events("exempt_delivery")] == [
        "1.0.6", "1.0.7", "1.0.8"
    ]


def test_small_backwards_drift_is_not_a_rollback(monkeypatch):
    from datetime import timedelta

    _licence(monkeypatch)
    assert maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=NOW).allowed
    drift = NOW - timedelta(days=1)
    assert maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=drift).allowed
    assert maintenance.high_water_mark() == NOW.date(), "the mark never moves backwards"


def test_a_rollback_refusal_deletes_nothing(monkeypatch, _install):
    from datetime import timedelta

    _licence(monkeypatch)
    maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=NOW)
    before = sorted(p.relative_to(_install) for p in _install.rglob("*"))
    verdict = maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=NOW - timedelta(days=30))
    assert verdict.code == "E5005"
    assert sorted(p.relative_to(_install) for p in _install.rglob("*")) == before
    assert maintenance.high_water_mark() == NOW.date()


# ── an unusable licence record never turns a check into a traceback ──────────
# The decision compares two signed dates; the record only feeds rollback
# detection. So when the record cannot be read or written, the gate decides on
# the dates, says the clock check was skipped, and raises nothing.


def _unusable_by_regular_file(install):
    (install / "workspaces").write_text("not a directory", encoding="utf-8")


def _unusable_by_corruption(install):
    (install / "workspaces").mkdir()
    (install / "workspaces" / "_team.db").write_bytes(b"this is not a sqlite database" * 64)


@pytest.mark.parametrize("break_it", [_unusable_by_regular_file, _unusable_by_corruption], ids=["not-a-dir", "corrupt"])
@pytest.mark.parametrize(("released", "allowed"), [(INSIDE, True), (AFTER, False)])
def test_an_unusable_record_still_decides_on_the_signed_dates(monkeypatch, _install, break_it, released, allowed):
    _licence(monkeypatch)
    break_it(_install)
    before = sorted((p.relative_to(_install), p.read_bytes() if p.is_file() else None) for p in _install.rglob("*"))
    verdict = maintenance.evaluate(_manifest(released=released), current_version="1.0.5", now=NOW)
    assert verdict.allowed is allowed
    assert verdict.code == ("" if allowed else "E5004")
    assert verdict.clock_record == "unavailable"
    assert sorted((p.relative_to(_install), p.read_bytes() if p.is_file() else None) for p in _install.rglob("*")) == before


def test_a_record_locked_past_the_busy_timeout_does_not_raise(monkeypatch):
    _licence(monkeypatch)
    maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=NOW)  # creates the record

    def locked(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(maintenance.sqlite3, "connect", locked)
    verdict = maintenance.evaluate(_manifest(released=AFTER), current_version="1.0.5", now=NOW)
    assert (verdict.allowed, verdict.code, verdict.clock_record) == (False, "E5004", "unavailable")


def test_an_unreadable_record_on_the_install_path_is_a_refusal_not_a_traceback(monkeypatch, _install):
    from docking_pro.updates import client

    _licence(monkeypatch)
    _unusable_by_corruption(_install)
    monkeypatch.setattr(maintenance, "_today", lambda now=None: NOW.date())
    signed, public = _signed(_manifest(released=AFTER))
    result = client.update_from_manifest(signed, current_version="1.0.5", public_key=public)
    assert result["status"] == "refused" and result["code"] == "E5004"


def test_the_mark_only_moves_forward_even_from_a_stale_reader(monkeypatch):
    """Two processes at once: the one that read the older mark cannot lower it."""
    _licence(monkeypatch)
    maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=NOW)
    with maintenance._state(create=True) as conn:
        maintenance._raise_mark(conn, datetime(2027, 1, 1).date())
    assert maintenance.high_water_mark() == NOW.date()


# ── from the cloud review of this branch ─────────────────────────────────────


def test_a_behind_clock_never_holds_back_an_exempt_fix(monkeypatch):
    """A security or data-loss fix goes through a clock problem; the record says so."""
    _licence(monkeypatch)
    maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=NOW)
    rolled_back = datetime(2027, 8, 1, tzinfo=timezone.utc)
    exempt = _manifest(released=AFTER, **_exempt())
    verdict = maintenance.evaluate(exempt, current_version="1.0.5", now=rolled_back)
    assert verdict.allowed and verdict.exempt and verdict.clock_record == "behind"
    assert maintenance.high_water_mark() == NOW.date(), "a behind clock never lowers the mark"
    maintenance.record_exempt_delivery(verdict, version="1.0.6", kind="code")
    (event,) = maintenance.licence_events("exempt_delivery")
    assert event["detail"]["clock_record"] == "behind"
    # The same clock still refuses an ordinary release.
    plain = maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=rolled_back)
    assert plain.code == "E5005"


def test_a_malformed_claim_does_not_get_past_a_behind_clock(monkeypatch):
    _licence(monkeypatch)
    maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=NOW)
    rolled_back = datetime(2027, 8, 1, tzinfo=timezone.utc)
    bad = _manifest(released=AFTER, **_exempt(reason="performance"))
    assert maintenance.evaluate(bad, current_version="1.0.5", now=rolled_back).code == "E5005"


@pytest.mark.parametrize("value", ["1", "true", "yes"])
def test_a_force_downgraded_install_is_gated_like_academic(monkeypatch, value):
    """Support pinned it to Academic: it takes Academic's updates, not E5004."""
    _licence(monkeypatch)
    monkeypatch.setenv(TierManager.FORCE_DOWNGRADE_ENV_VAR, value)
    assert TierManager.resolve_tier() is ProductTier.ACADEMIC
    verdict = maintenance.evaluate(_manifest(released=AFTER), current_version="1.0.5", now=NOW)
    assert verdict.allowed and verdict.window_source == "none"
    monkeypatch.delenv(TierManager.FORCE_DOWNGRADE_ENV_VAR)
    assert maintenance.evaluate(_manifest(released=AFTER), current_version="1.0.5", now=NOW).code == "E5004"


# ── E5005 must say WHICH date refused it ─────────────────────────────────────
# Two dates can refuse: the install's own high-water mark, and the signed date
# the release was built on. Only the first is what ``reanchor_clock()`` moves,
# so a refusal driven by the second must neither claim the install "has already
# seen" that date nor offer a re-anchor that cannot clear it. The refusal itself
# is unchanged either way; these pin the words, not the decision.


def test_a_release_date_refusal_claims_no_record_and_offers_no_reanchor(monkeypatch):
    _licence(monkeypatch)
    assert maintenance.high_water_mark() is None, "this test needs an install with no record"
    early = datetime(2027, 1, 1, tzinfo=timezone.utc)

    verdict = maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=early)

    assert not verdict.allowed and verdict.code == "E5005", "the refusal itself must not change"
    assert INSIDE in verdict.reason and early.date().isoformat() in verdict.reason
    assert "already seen" not in verdict.reason, "the install has seen nothing; saying so is false"
    assert "reanchor" not in verdict.reason, "a re-anchor cannot clear a release-date refusal"
    assert "the clock on this computer is wrong" in verdict.reason
    assert not verdict.reason.endswith("."), "the UI appends the full stop (ProductSettings.tsx)"

    # ...and the reason it is not offered: it would do nothing if it were taken.
    assert maintenance.reanchor_clock("tried what the message said", now=early)["reanchored"] is False
    assert maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=early).code == "E5005"


def test_a_high_water_mark_refusal_still_names_the_record_and_the_reanchor(monkeypatch):
    """The other half: when the mark IS the floor, both sentences are true."""
    _licence(monkeypatch)
    assert maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=NOW).allowed
    assert maintenance.high_water_mark() == NOW.date()
    rolled_back = datetime(2026, 11, 1, tzinfo=timezone.utc)

    verdict = maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=rolled_back)

    assert not verdict.allowed and verdict.code == "E5005"
    assert "already seen" in verdict.reason and NOW.date().isoformat() in verdict.reason
    assert "reanchor" in verdict.reason
    assert maintenance.reanchor_clock("CMOS battery replaced", now=rolled_back)["reanchored"] is True


# ── where the mark actually lives ────────────────────────────────────────────


def test_the_mark_is_found_through_the_project_root_and_moves_with_it(monkeypatch, tmp_path):
    """Pin the property the module docstring must keep describing honestly.

    ``_team.db`` is ``get_project_root() / "workspaces" / "_team.db"``, and
    ``get_project_root()`` honours ``DOCKING_PRO_ROOT``. So the mark IS
    relocatable from configuration; what placing it in the workspace database
    buys is co-location with the install's users and grants, not unreachability.
    The module docstring once claimed the opposite — that the mark was
    "deliberately not in a file of its own" because such a file would be
    "relocatable from configuration". It is in a file found exactly that way.
    """
    from docking_pro.db.workspace_db import team_db_path
    from docking_pro.paths import clear_paths_cache, get_project_root

    _licence(monkeypatch)
    first_root = get_project_root()
    assert team_db_path() == first_root / "workspaces" / "_team.db"

    assert maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=NOW).allowed
    assert maintenance.high_water_mark() == NOW.date()

    elsewhere = tmp_path / "relocated"
    elsewhere.mkdir()
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(elsewhere))
    get_project_root.cache_clear()
    clear_paths_cache()
    assert get_project_root() == elsewhere
    assert maintenance.high_water_mark() is None, "the mark did not follow DOCKING_PRO_ROOT"
    assert not team_db_path().is_file(), "and neither did the workspace it sits beside"


# ── a waived rollback is on the record even when the release needed no exemption ──


def test_a_waived_rollback_is_recorded_even_for_an_in_window_release(monkeypatch):
    """``clock_record == "behind"`` means an E5005 refusal was waived.

    ``evaluate()`` waives it before it compares the release against the window,
    so an exempt patch that turns out to be INSIDE the window returns on the
    in-window branch with ``exempt`` unset. As #172 merged it, nothing was then
    written at all, and the event log claimed a completeness it did not have.
    """
    _licence(monkeypatch)
    assert maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=NOW).allowed
    rolled_back = datetime(2026, 1, 1, tzinfo=timezone.utc)

    verdict = maintenance.evaluate(
        _manifest(released=INSIDE, **_exempt()), current_version="1.0.5", now=rolled_back
    )

    assert verdict.allowed and verdict.code == ""
    assert verdict.clock_record == "behind"
    assert verdict.exempt is None, "the release was inside the window, so no exemption was used"
    assert maintenance.high_water_mark() == NOW.date(), "a behind clock never lowers the mark"

    maintenance.record_exempt_delivery(verdict, version="1.0.6", kind="code")

    assert maintenance.licence_events("exempt_delivery") == []
    (event,) = maintenance.licence_events("clock_waived")
    assert event["detail"]["clock_record"] == "behind"
    assert event["detail"]["version"] == "1.0.6"
    assert event["detail"]["released"] == INSIDE


def test_a_verdict_with_nothing_to_report_still_writes_nothing(monkeypatch):
    """The control for the test above: an ordinary delivery earns no row."""
    _licence(monkeypatch)
    verdict = maintenance.evaluate(_manifest(released=INSIDE), current_version="1.0.5", now=NOW)
    assert verdict.allowed and verdict.exempt is None and verdict.clock_record == "ok"
    maintenance.record_exempt_delivery(verdict, version="1.0.6", kind="code")
    assert maintenance.licence_events() == []
