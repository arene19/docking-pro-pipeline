"""The release tooling: signing, the manifest, and what refuses to ship.

The signature tests are the ones that matter. An attacker who can answer a
manifest request — a hostile proxy, a poisoned DNS answer, a compromised
download host — must not be able to change *anything* the client acts on, and
that includes where the client looks next time. So each field gets its own
test rather than one "tampering is detected" test, because the one that is
missing is the one that will be unsigned.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from _bash import resolve_posix_bash

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))

pytest.importorskip("cryptography")

import build_update_manifest as bum  # noqa: E402
import update_signing as signing  # noqa: E402


@pytest.fixture(scope="module")
def keypair() -> tuple[str, str]:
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


def a_manifest(**overrides) -> dict:
    base = {
        "schema": "arene-update/1",
        "latest_version": "1.0.6",
        "channel": "stable",
        "released": "2026-12-25",
        "payloads": {
            "full": {
                "url": "https://example.test/v1.0.6/arene-docking-1.0.6-full.areneupdate",
                "filename": "arene-docking-1.0.6-full.areneupdate",
                "size_bytes": 1234,
                "sha256": "a" * 64,
            }
        },
        "fixes": ["E3002"],
        "manifest_url": "https://example.test/stable/latest.json",
        "notes_url": None,
        "message": None,
        "minimum_version": None,
    }
    base.update(overrides)
    return base


# ------------------------------------------------------------- signing


def test_a_signed_manifest_verifies(keypair):
    priv, pub = keypair
    signed = signing.sign_manifest(a_manifest(), priv)
    ok, reason = signing.verify_manifest(signed, pub)
    assert ok, reason


def test_the_canonical_form_does_not_depend_on_key_order_or_spacing():
    """Signer and verifier must agree byte for byte without sharing a formatter."""
    one = {"b": 2, "a": 1, "payloads": {"z": 1, "y": 2}}
    two = {"a": 1, "payloads": {"y": 2, "z": 1}, "b": 2}
    assert signing.canonical_bytes(one) == signing.canonical_bytes(two)


def test_a_manifest_can_be_pretty_printed_without_breaking_its_signature(keypair, tmp_path):
    priv, pub = keypair
    signed = signing.sign_manifest(a_manifest(), priv)
    path = tmp_path / "latest.json"
    path.write_text(json.dumps(signed, indent=4, sort_keys=False), encoding="utf-8")
    reloaded = json.loads(path.read_text(encoding="utf-8"))
    ok, reason = signing.verify_manifest(reloaded, pub)
    assert ok, reason


@pytest.mark.parametrize(
    "field,value",
    [
        ("latest_version", "9.9.9"),
        ("channel", "beta"),
        ("fixes", ["E3002", "E9999"]),
        # The one that would otherwise be a takeover: redirect every future
        # check to a host of the attacker's choosing.
        ("manifest_url", "https://attacker.test/latest.json"),
        ("minimum_version", "0.0.1"),
        ("message", "Install this urgently"),
    ],
)
def test_changing_any_field_breaks_the_signature(keypair, field, value):
    priv, pub = keypair
    signed = signing.sign_manifest(a_manifest(), priv)
    signed[field] = value
    ok, reason = signing.verify_manifest(signed, pub)
    assert not ok
    assert "does not match" in reason


def test_changing_a_payload_url_or_hash_breaks_the_signature(keypair):
    priv, pub = keypair
    for key, value in (("url", "https://attacker.test/evil.exe"), ("sha256", "b" * 64)):
        signed = signing.sign_manifest(a_manifest(), priv)
        signed["payloads"]["full"][key] = value
        ok, _ = signing.verify_manifest(signed, pub)
        assert not ok, f"changing payloads.full.{key} was not detected"


def test_adding_a_payload_breaks_the_signature(keypair):
    priv, pub = keypair
    signed = signing.sign_manifest(a_manifest(), priv)
    signed["payloads"]["desktop"] = {"url": "https://attacker.test/x", "sha256": "c" * 64}
    ok, _ = signing.verify_manifest(signed, pub)
    assert not ok


def test_another_key_does_not_verify(keypair):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    priv, _ = keypair
    other = ed25519.Ed25519PrivateKey.generate().public_key()
    other_b64 = base64.b64encode(
        other.public_bytes(encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    ).decode()
    ok, _ = signing.verify_manifest(signing.sign_manifest(a_manifest(), priv), other_b64)
    assert not ok


@pytest.mark.parametrize(
    "manifest,expected",
    [
        (a_manifest(), "not signed"),
        ({**a_manifest(), "signature": "x", "signature_alg": "rsa-v9"}, "unknown signature algorithm"),
        ({**a_manifest(), "signature": "not base64!!", "signature_alg": signing.ALGORITHM}, "base64"),
    ],
)
def test_a_manifest_that_is_not_properly_signed_is_refused(keypair, manifest, expected):
    _, pub = keypair
    ok, reason = signing.verify_manifest(manifest, pub)
    assert not ok
    assert expected in reason


def test_verification_never_raises_on_rubbish(keypair):
    _, pub = keypair
    for manifest in ({}, {"signature": None}, {"signature_alg": 5, "signature": []}):
        ok, reason = signing.verify_manifest(manifest, pub)  # type: ignore[arg-type]
        assert not ok and reason


# ------------------------------------------------------- fixes from git


def _git_works() -> bool:
    """The customer image has no git, so these four skip there and run natively."""
    try:
        return subprocess.run(["git", "--version"], capture_output=True, timeout=30).returncode == 0
    except Exception:
        return False


needs_git = pytest.mark.skipif(not _git_works(), reason="no git on this machine")


@pytest.fixture
def git_repo(tmp_path, monkeypatch):
    def run(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    run("init", "-q", "-b", "main")
    run("config", "user.email", "t@test.invalid")
    run("config", "user.name", "T")
    (tmp_path / "a.txt").write_text("1", encoding="utf-8")
    run("add", "-A")
    run("commit", "-q", "-m", "first")
    run("tag", "v1.0.5")
    monkeypatch.setattr(bum, "REPO", tmp_path)

    def commit(message: str) -> None:
        (tmp_path / "a.txt").write_text(message, encoding="utf-8")
        run("add", "-A")
        run("commit", "-q", "-m", message)

    return commit


@needs_git
def test_fixes_are_collected_from_commit_trailers(git_repo):
    git_repo("Fix the docking crash\n\nFixes: E3002")
    git_repo("Another thing\n\nFixes: E2104")
    assert bum.fixes_since("v1.0.5") == ["E2104", "E3002"]


@needs_git
def test_a_commit_with_no_trailer_contributes_nothing(git_repo):
    git_repo("Tidy up the readme")
    assert bum.fixes_since("v1.0.5") == []


@needs_git
def test_one_trailer_can_name_several_codes(git_repo):
    git_repo("Big fix\n\nFixes: E3002, E3003 and E2104")
    assert bum.fixes_since("v1.0.5") == ["E2104", "E3002", "E3003"]


@needs_git
def test_the_same_code_twice_appears_once(git_repo):
    git_repo("One\n\nFixes: E3002")
    git_repo("Two\n\nFixes: E3002")
    assert bum.fixes_since("v1.0.5") == ["E3002"]


def test_a_code_the_catalogue_does_not_define_fails_the_release(monkeypatch, tmp_path):
    """A release must not promise a fix for an error nobody can look up."""
    catalogue = tmp_path / "catalogue.json"
    catalogue.write_text(json.dumps({"codes": {"E3002": {"title": "x"}}}), encoding="utf-8")
    monkeypatch.setattr(bum, "CATALOGUE", catalogue)
    with pytest.raises(SystemExit) as exit_info:
        bum.check_fixes(["E3002", "E9999"], strict=True)
    assert "E9999" in str(exit_info.value)
    assert "E3002" not in str(exit_info.value).split("define:")[1]


def test_a_checkout_with_no_catalogue_warns_rather_than_failing(monkeypatch, tmp_path, capsys):
    """This branch predates the catalogue; it must not block a release here."""
    monkeypatch.setattr(bum, "CATALOGUE", tmp_path / "missing.json")
    assert bum.check_fixes(["E3002"], strict=True) == ["E3002"]
    assert "could not be checked" in capsys.readouterr().err


# ---------------------------------------------------------- the manifest


def _build(tmp_path, *args: str) -> dict:
    out = tmp_path / "latest.json"
    code = bum.main([*args, "--unsigned", "--output", str(out)])
    assert code == 0
    return json.loads(out.read_text(encoding="utf-8"))


def test_a_manifest_records_each_payloads_size_and_hash(tmp_path):
    payload = tmp_path / "arene-docking-1.0.6-full.areneupdate"
    payload.write_bytes(b"pretend this is 300 MB")
    manifest = _build(
        tmp_path, "1.0.6", "--base-url", "https://example.test/v1.0.6", "--payload", f"full:{payload}"
    )
    entry = manifest["payloads"]["full"]
    assert entry["size_bytes"] == len(b"pretend this is 300 MB")
    assert entry["sha256"] == bum.sha256_of(payload)
    assert entry["url"].endswith(payload.name)


def test_a_code_payload_without_a_base_hash_is_refused(tmp_path):
    """A diff-shaped update onto an unknown base is how you brick an install."""
    payload = tmp_path / "arene-docking-1.0.6-code.areneupdate"
    payload.write_bytes(b"code")
    with pytest.raises(SystemExit) as exit_info:
        _build(tmp_path, "1.0.6", "--base-url", "https://e.test/v", "--payload", f"code:{payload}")
    assert "base-sha256" in str(exit_info.value)


def test_a_manifest_with_no_payloads_is_refused(tmp_path):
    with pytest.raises(SystemExit) as exit_info:
        _build(tmp_path, "1.0.6", "--base-url", "https://e.test/v")
    assert "not a release" in str(exit_info.value)
    assert "--download-url" in str(exit_info.value), "the refusal names the way out"


def test_an_announce_only_manifest_links_the_pack_and_carries_no_payloads(tmp_path, capsys):
    """A Docker-pack release: installs are told the version and where the pack is."""
    manifest = _build(tmp_path, "1.0.6", "--download-url", "https://example.test/docking-pro-pro-v1.0.6.zip")
    assert manifest["payloads"] == {}
    assert manifest["download_url"] == "https://example.test/docking-pro-pro-v1.0.6.zip"
    assert manifest["latest_version"] == "1.0.6"
    assert "announce-only" in capsys.readouterr().err


def test_the_download_link_is_inside_the_signed_body(tmp_path, keypair):
    priv, pub = keypair
    manifest = _build(tmp_path, "1.0.6", "--download-url", "https://example.test/pack.zip")
    signed = signing.sign_manifest(manifest, priv)
    signed["download_url"] = "https://attacker.test/pack.zip"
    ok, _ = signing.verify_manifest(signed, pub)
    assert not ok


@pytest.mark.parametrize("url", ["http://example.test/pack.zip", "ftp://example.test/pack.zip", "javascript:alert(1)"])
def test_a_download_link_that_is_not_https_is_refused(tmp_path, url):
    with pytest.raises(SystemExit) as exit_info:
        _build(tmp_path, "1.0.6", "--download-url", url)
    assert "https://" in str(exit_info.value)


def test_a_payload_still_needs_a_base_url(tmp_path):
    payload = tmp_path / "p.areneupdate"
    payload.write_bytes(b"x")
    with pytest.raises(SystemExit):
        _build(tmp_path, "1.0.6", "--payload", f"full:{payload}")


def test_a_payload_manifest_can_also_carry_the_link(tmp_path):
    payload = tmp_path / "arene-docking-1.0.6-full.areneupdate"
    payload.write_bytes(b"full")
    manifest = _build(
        tmp_path, "1.0.6", "--base-url", "https://e.test/v", "--payload", f"full:{payload}",
        "--download-url", "https://example.test/pack.zip",
    )
    assert set(manifest["payloads"]) == {"full"}
    assert manifest["download_url"] == "https://example.test/pack.zip"


def test_a_release_with_no_full_payload_warns(tmp_path, capsys):
    payload = tmp_path / "arene-docking-1.0.6-desktop.areneupdate"
    payload.write_bytes(b"desktop")
    _build(tmp_path, "1.0.6", "--base-url", "https://e.test/v", "--payload", f"desktop:{payload}")
    assert "no full payload" in capsys.readouterr().err


@pytest.mark.parametrize("version", ["1.0", "v1.0.6", "latest", "1.0.6.7", ""])
def test_a_version_that_is_not_a_version_is_refused(tmp_path, version):
    payload = tmp_path / "p.areneupdate"
    payload.write_bytes(b"x")
    with pytest.raises(SystemExit):
        _build(tmp_path, version, "--base-url", "https://e.test/v", "--payload", f"full:{payload}")


def test_an_unknown_payload_kind_is_refused(tmp_path):
    payload = tmp_path / "p.areneupdate"
    payload.write_bytes(b"x")
    with pytest.raises(SystemExit) as exit_info:
        _build(tmp_path, "1.0.6", "--base-url", "https://e.test/v", "--payload", f"rootfs:{payload}")
    assert "Unknown payload kind" in str(exit_info.value)


def test_the_manifest_url_redirect_is_inside_the_signed_body(tmp_path, keypair):
    """If it were outside, answering one request would take over every future one."""
    priv, pub = keypair
    payload = tmp_path / "p.areneupdate"
    payload.write_bytes(b"x")
    manifest = _build(
        tmp_path,
        "1.0.6",
        "--base-url",
        "https://e.test/v",
        "--payload",
        f"full:{payload}",
        "--manifest-url",
        "https://updates.example.test/stable/latest.json",
    )
    signed = signing.sign_manifest(manifest, priv)
    assert b"manifest_url" in signing.canonical_bytes(signed)
    signed["manifest_url"] = "https://attacker.test/latest.json"
    ok, _ = signing.verify_manifest(signed, pub)
    assert not ok


# ------------------------------------------------------------ release.sh


# Resolved, never the bare name: on Windows a bare ``bash`` is System32's WSL
# launcher (R-001). This gate used to probe the bare name, so a machine with
# Git's bash skipped the three tests below as having none.
_POSIX_BASH = resolve_posix_bash()

needs_bash = pytest.mark.skipif(
    _POSIX_BASH is None,
    reason="no POSIX bash on PATH (the Windows WSL launcher does not count)",
)


def _release_sh(tmp_path: Path, *args: str) -> subprocess.CompletedProcess:
    """Run the real script with ``gh`` logged out.

    A developer's machine has a live ``gh`` login, so if a refusal under test
    ever stopped refusing, the script would carry on towards publishing.
    """
    env = {k: v for k, v in os.environ.items() if k not in {"GH_TOKEN", "GITHUB_TOKEN"}}
    env["GH_CONFIG_DIR"] = str(tmp_path / "gh-logged-out")
    return subprocess.run(
        [_POSIX_BASH, str(SCRIPTS / "release.sh"), *args],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=REPO,
        env=env,
    )


@needs_bash
def test_release_sh_is_valid_bash():
    assert subprocess.run([_POSIX_BASH, "-n", str(SCRIPTS / "release.sh")]).returncode == 0


@needs_bash
def test_release_sh_explains_itself(tmp_path):
    result = _release_sh(tmp_path, "--help")
    assert result.returncode == 0
    for flag in ("--channel", "--dry-run", "--promote", "--pull", "--download-url", "--maintenance-exempt"):
        assert flag in result.stdout


@needs_bash
def test_release_sh_refuses_a_channel_it_does_not_have(tmp_path):
    result = _release_sh(tmp_path, "1.0.6", "--channel", "nightly")
    assert result.returncode != 0
    assert "stable or beta" in result.stderr


def test_the_secret_gate_knows_about_the_update_key():
    """The worst thing that could travel in a customer pack."""
    source = (SCRIPTS / "check_release_secrets.py").read_text(encoding="utf-8")
    assert "DOCKING_PRO_UPDATE_PRIVATE_KEY" in source


# ------------------------------------------------- maintenance exemption


def _severity_catalogue(tmp_path, monkeypatch, codes: dict[str, str | None]) -> None:
    """A flat catalogue like the real one: code -> entry, severity optional."""
    data = {"schema_version": 1}
    for code, severity in codes.items():
        entry = {"title": code}
        if severity:
            entry["severity"] = severity
        data[code] = entry
    path = tmp_path / "catalogue.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(bum, "CATALOGUE", path)


_CATALOGUE = {"E3002": "security", "E2104": None, "E5001": "data-loss"}


def _exempt_build(tmp_path, version: str, *extra: str) -> dict:
    return _build(tmp_path, version, "--since", "v1.0.5", "--download-url", "https://example.test/pack", *extra)


@needs_git
def test_an_exempt_release_names_only_the_catalogued_severe_fixes(git_repo, tmp_path, monkeypatch):
    git_repo("Close a hole\n\nFixes: E3002")
    git_repo("Ordinary fix\n\nFixes: E2104")
    _severity_catalogue(tmp_path, monkeypatch, _CATALOGUE)
    manifest = _exempt_build(tmp_path, "1.0.6", "--maintenance-exempt")
    assert manifest["fixes"] == ["E2104", "E3002"]
    assert manifest["maintenance_exempt"] == {"reason": "security", "fixes": ["E3002"]}


@needs_git
def test_security_wins_over_data_loss(git_repo, tmp_path, monkeypatch):
    git_repo("Lost runs\n\nFixes: E5001")
    git_repo("Close a hole\n\nFixes: E3002")
    _severity_catalogue(tmp_path, monkeypatch, _CATALOGUE)
    block = _exempt_build(tmp_path, "1.0.6", "--maintenance-exempt")["maintenance_exempt"]
    assert block == {"reason": "security", "fixes": ["E3002", "E5001"]}


@needs_git
def test_data_loss_alone_is_reason_data_loss(git_repo, tmp_path, monkeypatch):
    git_repo("Lost runs\n\nFixes: E5001")
    _severity_catalogue(tmp_path, monkeypatch, _CATALOGUE)
    block = _exempt_build(tmp_path, "1.0.6", "--maintenance-exempt")["maintenance_exempt"]
    assert block == {"reason": "data-loss", "fixes": ["E5001"]}


@needs_git
def test_a_release_not_asked_to_be_exempt_has_no_key_at_all(git_repo, tmp_path, monkeypatch):
    """Absent, not null: one way to say "not exempt"."""
    git_repo("Close a hole\n\nFixes: E3002")
    _severity_catalogue(tmp_path, monkeypatch, _CATALOGUE)
    assert "maintenance_exempt" not in _exempt_build(tmp_path, "1.0.6")


@needs_git
def test_exempt_with_only_ordinary_fixes_is_refused(git_repo, tmp_path, monkeypatch):
    git_repo("Ordinary fix\n\nFixes: E2104")
    _severity_catalogue(tmp_path, monkeypatch, _CATALOGUE)
    with pytest.raises(SystemExit) as exit_info:
        _exempt_build(tmp_path, "1.0.6", "--maintenance-exempt")
    assert "security or data-loss" in str(exit_info.value)


@needs_git
def test_an_unknown_severity_value_does_not_qualify(git_repo, tmp_path, monkeypatch):
    git_repo("Fix\n\nFixes: E2104")
    _severity_catalogue(tmp_path, monkeypatch, {"E2104": "critical"})
    with pytest.raises(SystemExit):
        _exempt_build(tmp_path, "1.0.6", "--maintenance-exempt")


@needs_git
@pytest.mark.parametrize("version", ["1.1.0", "2.0.0", "1.0.5", "1.0.4", "1.0.6-beta"])
def test_exempt_is_only_for_a_patch_over_the_since_tag(git_repo, tmp_path, monkeypatch, version):
    git_repo("Close a hole\n\nFixes: E3002")
    _severity_catalogue(tmp_path, monkeypatch, _CATALOGUE)
    with pytest.raises(SystemExit) as exit_info:
        _exempt_build(tmp_path, version, "--maintenance-exempt")
    assert "patch" in str(exit_info.value) or "MAJOR.MINOR.PATCH" in str(exit_info.value)


def test_exempt_without_since_is_refused(tmp_path, monkeypatch):
    _severity_catalogue(tmp_path, monkeypatch, _CATALOGUE)
    with pytest.raises(SystemExit) as exit_info:
        _build(tmp_path, "1.0.6", "--download-url", "https://example.test/pack", "--maintenance-exempt")
    assert "--since" in str(exit_info.value)


@needs_git
def test_exempt_without_a_catalogue_is_refused(git_repo, tmp_path, monkeypatch):
    git_repo("Close a hole\n\nFixes: E3002")
    monkeypatch.setattr(bum, "CATALOGUE", tmp_path / "missing.json")
    with pytest.raises(SystemExit) as exit_info:
        _exempt_build(tmp_path, "1.0.6", "--maintenance-exempt", "--allow-unknown-codes")
    assert "catalogue" in str(exit_info.value)


@needs_git
def test_the_exemption_is_inside_the_signature(git_repo, tmp_path, monkeypatch, keypair):
    """Nobody who can answer one request may add, widen or drop the exemption."""
    git_repo("Close a hole\n\nFixes: E3002")
    _severity_catalogue(tmp_path, monkeypatch, _CATALOGUE)
    priv, pub = keypair
    out = tmp_path / "signed.json"
    args = ["1.0.6", "--since", "v1.0.5", "--download-url", "https://example.test/pack"]
    assert bum.main([*args, "--maintenance-exempt", "--private-key", priv, "--output", str(out)]) == 0
    signed = json.loads(out.read_text(encoding="utf-8"))
    assert "maintenance_exempt" not in signing.SIGNATURE_FIELDS
    assert signing.verify_manifest(signed, pub)[0]

    widened = json.loads(json.dumps(signed))
    widened["maintenance_exempt"]["fixes"].append("E2104")
    assert not signing.verify_manifest(widened, pub)[0]
    dropped = {k: v for k, v in signed.items() if k != "maintenance_exempt"}
    assert not signing.verify_manifest(dropped, pub)[0]
    forged = json.loads(json.dumps(signed))
    forged["maintenance_exempt"]["reason"] = "data-loss"
    assert not signing.verify_manifest(forged, pub)[0]


def test_release_sh_passes_the_flag_through():
    script = (Path(__file__).resolve().parents[1] / "scripts" / "release.sh").read_text(encoding="utf-8")
    assert "--maintenance-exempt) MAINTENANCE_EXEMPT=1" in script
    assert 'manifest_args+=(--maintenance-exempt)' in script


@needs_git
def test_a_catalogue_from_before_severity_says_how_to_tag_the_fix(git_repo, tmp_path, monkeypatch):
    """The answer for pre-severity codes is to tag them in the fixing release."""
    git_repo("Close a hole\n\nFixes: E3002")
    _severity_catalogue(tmp_path, monkeypatch, {"E3002": None, "E2104": None})
    with pytest.raises(SystemExit) as exit_info:
        _exempt_build(tmp_path, "1.0.6", "--maintenance-exempt")
    assert "no code" in str(exit_info.value) and '"severity"' in str(exit_info.value)


@needs_git
def test_an_old_code_tagged_in_the_fixing_release_qualifies(git_repo, tmp_path, monkeypatch):
    """E3002 existed long before severity; tagging it now is enough."""
    git_repo("Close a hole in an old path\n\nFixes: E3002")
    _severity_catalogue(tmp_path, monkeypatch, {"E3002": "security", "E2104": None})
    assert _exempt_build(tmp_path, "1.0.6", "--maintenance-exempt")["maintenance_exempt"]["fixes"] == ["E3002"]
