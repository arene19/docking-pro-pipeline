"""The update address: where an install asks, and how a signed manifest moves it.

The redirect is the only thing that keeps a change of update host possible
later, and getting it wrong in either direction is expensive: honour an
unsigned one and whoever answers a single manifest request owns every future
update for that install; honour none and the first customer install is stuck
on GitHub Releases for good.
"""

from __future__ import annotations

import base64
import json

import pytest

pytest.importorskip("cryptography")

from docking_pro.updates import signing, source  # noqa: E402

NEW = "https://updates.example.com/stable/latest.json"
OLD = "https://github.com/arene19/arene-docking-releases/releases/latest/download/latest.json"


@pytest.fixture()
def install(monkeypatch, tmp_path):
    """An install root, so the recorded address lands in tmp_path."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    yield tmp_path
    clear_paths_cache()


@pytest.fixture()
def keypair():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    private = ed25519.Ed25519PrivateKey.generate()
    priv = base64.b64encode(
        private.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
    ).decode()
    pub = base64.b64encode(
        private.public_key().public_bytes(
            encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
        )
    ).decode()
    return priv, pub


# ------------------------------------------------------------ the address


def test_with_nothing_recorded_the_configured_address_is_used(install) -> None:
    assert source.resolve_manifest_url(OLD) == (OLD, None)
    assert source.resolve_manifest_url(None) == (None, None)


def test_a_recorded_redirect_is_used_from_the_next_check(install) -> None:
    source.record_redirect(asked=OLD, new_url=NEW, configured=OLD)
    url, record = source.resolve_manifest_url(OLD)
    assert url == NEW
    assert record is not None and record["previous_url"] == OLD
    assert source.store_path().is_file(), "the address an install ended up on is its own state"


def test_editing_the_configured_address_drops_a_recorded_redirect(install) -> None:
    source.record_redirect(asked=OLD, new_url=NEW, configured=OLD)
    other = "https://mirror.example.net/latest.json"
    assert source.resolve_manifest_url(other) == (other, None), "a deliberate edit wins"
    assert not source.store_path().exists(), "and the stale record is gone"


def test_an_unreadable_record_is_ignored_rather_than_fatal(install) -> None:
    path = source.store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{ not json", encoding="utf-8")
    assert source.resolve_manifest_url(OLD) == (OLD, None)
    path.write_text(json.dumps({"manifest_url": "http://plain.example.com/l.json", "from": OLD}), encoding="utf-8")
    assert source.resolve_manifest_url(OLD) == (OLD, None), "a stored http address is not used either"


# ------------------------------------------------------- what may redirect


@pytest.mark.parametrize(
    "target",
    [
        "http://updates.example.com/latest.json",
        "javascript:alert(1)",
        "file:///C:/Windows/latest.json",
        "ftp://updates.example.com/latest.json",
        "   ",
        None,
        12,
        "https://" + "a" * 500 + ".example.com/latest.json",
    ],
)
def test_only_an_https_address_can_be_redirected_to(target) -> None:
    assert source.https_url(target) is None
    assert source.redirect_in({"manifest_url": target}, asked=OLD) is None


def test_a_redirect_to_the_address_we_already_asked_is_not_one(install) -> None:
    assert source.redirect_in({"manifest_url": OLD}, asked=OLD) is None
    assert source.redirect_in({}, asked=OLD) is None
    assert source.redirect_in({"manifest_url": NEW}, asked=OLD) == NEW


# --------------------------------------------------------- with signatures


def a_manifest(**overrides) -> dict:
    manifest = {
        "schema": "arene-update/1",
        "latest_version": "1.0.6",
        "channel": "stable",
        "payloads": {"full": {"url": f"{OLD}/f", "sha256": "0" * 64}},
        "fixes": [],
    }
    manifest.update(overrides)
    return manifest


def test_the_redirect_is_inside_what_the_signature_covers(keypair) -> None:
    priv, pub = keypair
    signed = signing.sign_manifest(a_manifest(manifest_url=NEW), priv)
    assert signing.verify_manifest(signed, pub) == (True, "")

    tampered = {**signed, "manifest_url": "https://attacker.example.com/latest.json"}
    ok, reason = signing.verify_manifest(tampered, pub)
    assert not ok and "does not match" in reason

    added = signing.sign_manifest(a_manifest(), priv)
    added["manifest_url"] = NEW
    ok, reason = signing.verify_manifest(added, pub)
    assert not ok, "a redirect bolted onto a validly signed manifest must not verify"


def test_an_install_with_no_public_key_verifies_nothing(keypair) -> None:
    priv, _ = keypair
    ok, reason = signing.verify_manifest(signing.sign_manifest(a_manifest(), priv), "")
    assert not ok and "no update public key" in reason


def test_the_script_and_the_app_sign_the_same_bytes() -> None:
    """``scripts/update_signing.py`` must not grow a second canonical form."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import update_signing  # noqa: PLC0415

    manifest = a_manifest(manifest_url=NEW)
    assert update_signing.canonical_bytes(manifest) == signing.canonical_bytes(manifest)
    assert update_signing.ALGORITHM == signing.ALGORITHM


def test_no_configured_address_asks_nothing_but_keeps_a_recorded_redirect(install) -> None:
    """Enterprise with nothing configured, or a failed tier read: not an edit, so not a reason to forget."""
    source.record_redirect(asked=OLD, new_url=NEW, configured=OLD)
    assert source.resolve_manifest_url(None) == (None, None)
    assert source.resolve_manifest_url("") == ("", None)
    assert source.store_path().is_file()
    assert source.resolve_manifest_url(OLD)[0] == NEW


# ------------------------------------------------- the address an install asks


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/arene19/arene-docking-releases/releases/download/stable/latest.json",
        "http://127.0.0.1:8443/latest.json",
        "http://127.8.9.10/latest.json",
        "http://localhost/latest.json",
        "http://LOCALHOST:9000/latest.json",
        "http://[::1]:8443/latest.json",
    ],
)
def test_https_or_this_computer_may_be_asked_for_a_manifest(url) -> None:
    assert source.manifest_fetch_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "http://updates.example.com/latest.json",
        "http://127.0.0.1.attacker.test/latest.json",
        "http://localhost.attacker.test/latest.json",
        "http://10.0.0.5/latest.json",
        "http://host.docker.internal:8443/latest.json",
        "ftp://127.0.0.1/latest.json",
        "file:///C:/latest.json",
        "http://127.0.0.1/latest json",
        "",
        None,
    ],
)
def test_plain_http_off_this_computer_is_not_asked(url) -> None:
    """The signature says what a manifest claims, not that it is the newest one."""
    assert source.manifest_fetch_url(url) is None
