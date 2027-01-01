"""Applying an update: what gets taken, what gets refused, and in which order.

The client half of plan step 10. The checks these tests pin down are the ones
that cannot be fixed after installs are in the field:

* a manifest that is not signed by the key this install trusts is refused
  whole, exactly as the update *check* refuses one;
* the payload's SHA-256 is checked **before** anything is applied, so a
  tampered payload never reaches the applier;
* a code payload is applied only to the base it was built for;
* a payload is fetched over HTTPS and only from a host the signed manifest
  names - including across redirects;
* an air-gapped lab gets the same guarantees from a file.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import tarfile
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("cryptography")

from docking_pro.updates import client, signing  # noqa: E402

HOST = "updates.example.com"
BASE_URL = f"https://{HOST}/stable/1.0.6"
BASE_HASH = "b" * 64
OTHER_BASE = "c" * 64


# ------------------------------------------------------------- fixtures


@pytest.fixture()
def install(monkeypatch, tmp_path):
    """An install root, so recorded state lands in tmp_path and not in the repo."""
    root = tmp_path / "install"
    (root / "data").mkdir(parents=True)
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(root))
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    yield root
    clear_paths_cache()


@pytest.fixture()
def keypair():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    def make() -> tuple[str, str]:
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

    return make


def code_layer(path: Path, *, version: str = "1.0.6", marker: str = "new code") -> Path:
    """An app-layer tarball: src/, web/dist/, VERSION, pyproject.toml."""
    with tarfile.open(path, "w:gz") as archive:
        for name, text in (
            ("src/docking_pro/__init__.py", f'"""{marker}"""\n'),
            ("web/dist/index.html", f"<!doctype html><title>{marker}</title>\n"),
            ("VERSION", f"{version}\n"),
            ("pyproject.toml", "[project]\nname = 'docking-pro'\n"),
        ):
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return path


def manifest_for(
    payloads: dict[str, Path],
    *,
    version: str = "1.0.6",
    base_sha256: str = BASE_HASH,
    base_url: str = BASE_URL,
    **extra,
) -> dict:
    """A manifest shaped exactly like scripts/build_update_manifest.py's output."""
    entries = {}
    for kind, path in payloads.items():
        entry = {
            "url": f"{base_url}/{path.name}",
            "filename": path.name,
            "size_bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
        if kind == "code":
            entry["base_sha256"] = base_sha256
        entries[kind] = entry
    return {
        "schema": "arene-update/1",
        "latest_version": version,
        "channel": "stable",
        "released": "2026-12-26",
        "payloads": entries,
        "fixes": ["E2104"],
        "notes_url": None,
        "message": None,
        "minimum_version": None,
        **extra,
    }


def serving(*files: Path, host: str = HOST, base_url: str = BASE_URL):
    """A fetcher that answers for these files, and raises for anything else."""
    bodies = {f"{base_url}/{path.name}": path.read_bytes() for path in files}

    def fetch(url: str, timeout_s: float):
        if url not in bodies:
            raise AssertionError(f"the client asked for {url}, which nothing offered")
        return io.BytesIO(bodies[url])

    return fetch


def applier_in(tmp_path: Path, *, started: list | None = None, healthy: bool = True) -> client.CodeLayerApplier:
    """A CodeLayerApplier over a stand-in distro, since the real one is steps 2-9."""
    arene = tmp_path / "opt" / "arene"
    app = tmp_path / "app"
    (arene / "app").mkdir(parents=True)
    app.mkdir(parents=True)
    restarts = started if started is not None else []
    return client.CodeLayerApplier(
        arene_root=arene,
        app_root=app,
        restart=lambda: restarts.append("restart"),
        health_check=lambda: healthy,
        backup=lambda: restarts.append("backup") or None,
    )


def install_layer(applier: client.CodeLayerApplier, version: str) -> Path:
    """Put a layer in place as the installer would have, so there is a previous one."""
    layer = applier.layers_dir / version
    (layer / "src").mkdir(parents=True)
    (layer / "web" / "dist").mkdir(parents=True)
    (layer / "VERSION").write_text(f"{version}\n", encoding="utf-8")
    (layer / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    applier._point_at(layer)
    return layer


# --------------------------------------------------------- the good update


def test_a_good_code_update_is_verified_downloaded_and_applied(install, keypair, tmp_path) -> None:
    private, public = keypair()
    payload = code_layer(tmp_path / "arene-docking-1.0.6-code.areneupdate")
    manifest = signing.sign_manifest(manifest_for({"code": payload}), private)
    applier = applier_in(tmp_path)
    install_layer(applier, "1.0.5")

    result = client.update_from_manifest(
        manifest,
        current_version="1.0.5",
        public_key=public,
        base_sha256=BASE_HASH,
        fetcher=serving(payload),
        applier=applier,
    )

    assert result["status"] == "applied", result["message"]
    assert result["verified"] is True
    assert result["latest_version"] == "1.0.6"
    layer = applier.layers_dir / "1.0.6"
    assert (layer / "VERSION").read_text(encoding="utf-8").strip() == "1.0.6"
    assert (applier.app_root / "src").resolve() == (layer / "src").resolve(), "the app points at the new layer"
    assert (applier.app_root / "VERSION").read_text(encoding="utf-8").strip() == "1.0.6"
    assert (applier.layers_dir / "1.0.5").is_dir(), "the previous version is kept, for Start previous version"
    record = json.loads((install / "data" / "product" / "update_applied.json").read_text(encoding="utf-8"))
    assert record["latest"]["version"] == "1.0.6"


def test_an_install_already_on_the_release_applies_nothing(install, keypair, tmp_path) -> None:
    private, public = keypair()
    payload = code_layer(tmp_path / "code.areneupdate")
    manifest = signing.sign_manifest(manifest_for({"code": payload}), private)

    result = client.update_from_manifest(
        manifest,
        current_version="1.0.6",
        public_key=public,
        base_sha256=BASE_HASH,
        fetcher=serving(payload),
        applier=applier_in(tmp_path),
    )
    assert result["status"] == "up_to_date"
    assert result["applied"] is False


# ------------------------------------------------------- a tampered payload


def test_a_tampered_payload_is_refused_before_it_is_applied(install, keypair, tmp_path) -> None:
    private, public = keypair()
    payload = code_layer(tmp_path / "code.areneupdate")
    manifest = signing.sign_manifest(manifest_for({"code": payload}), private)
    # The manifest keeps the hash of the real file; the host serves bytes that
    # were changed in place, so the length still matches and only the hash can
    # tell the difference.
    raw = bytearray(payload.read_bytes())
    raw[len(raw) // 2] ^= 0xFF
    payload.write_bytes(bytes(raw))
    applier = applier_in(tmp_path)
    install_layer(applier, "1.0.5")

    result = client.update_from_manifest(
        manifest,
        current_version="1.0.5",
        public_key=public,
        base_sha256=BASE_HASH,
        fetcher=serving(payload),
        applier=applier,
    )

    assert result["status"] == "refused"
    assert "SHA-256" in result["message"]
    assert not (applier.layers_dir / "1.0.6").exists(), "nothing was unpacked"
    assert (applier.app_root / "src").resolve() == (applier.layers_dir / "1.0.5" / "src").resolve()


def test_a_download_longer_than_the_manifest_promised_is_refused(install, tmp_path) -> None:
    payload = code_layer(tmp_path / "code.areneupdate")
    entry = client.Payload(
        kind="code",
        url=f"{BASE_URL}/code.areneupdate",
        filename="code.areneupdate",
        sha256=hashlib.sha256(payload.read_bytes()).hexdigest(),
        size_bytes=payload.stat().st_size,
        base_sha256=BASE_HASH,
    )
    padded = tmp_path / "padded"
    padded.write_bytes(payload.read_bytes() + b"\x00" * 4096)
    padded.replace(payload)

    with pytest.raises(client.UpdateRefused, match="larger than"):
        client.download_payload(entry, tmp_path / "dl", allowed_hosts={HOST}, fetcher=serving(payload))
    assert not (tmp_path / "dl" / "code.areneupdate").exists(), "a payload nobody can vouch for is not kept"


# ----------------------------------------------------------- the wrong key


def test_a_manifest_signed_by_the_wrong_key_is_refused_whole(install, keypair, tmp_path) -> None:
    _, public = keypair()
    other_private, _ = keypair()
    payload = code_layer(tmp_path / "code.areneupdate")
    manifest = signing.sign_manifest(manifest_for({"code": payload}), other_private)
    applier = applier_in(tmp_path)

    def nothing(url: str, timeout_s: float):
        raise AssertionError("a manifest we cannot place must not be acted on at all")

    result = client.update_from_manifest(
        manifest,
        current_version="1.0.5",
        public_key=public,
        base_sha256=BASE_HASH,
        fetcher=nothing,
        applier=applier,
    )

    assert result["status"] == "refused"
    assert result["verified"] is False
    assert "signature does not match" in result["message"]
    assert not any(applier.layers_dir.iterdir())


def test_an_unsigned_manifest_is_refused(install, keypair, tmp_path) -> None:
    _, public = keypair()
    payload = code_layer(tmp_path / "code.areneupdate")
    result = client.update_from_manifest(
        manifest_for({"code": payload}),
        current_version="1.0.5",
        public_key=public,
        base_sha256=BASE_HASH,
        fetcher=serving(payload),
        applier=applier_in(tmp_path),
    )
    assert result["status"] == "refused"
    assert "not signed" in result["message"]


def test_an_install_with_no_public_key_applies_nothing(install, keypair, tmp_path) -> None:
    private, _ = keypair()
    payload = code_layer(tmp_path / "code.areneupdate")
    manifest = signing.sign_manifest(manifest_for({"code": payload}), private)
    result = client.update_from_manifest(
        manifest,
        current_version="1.0.5",
        public_key="",
        base_sha256=BASE_HASH,
        fetcher=serving(payload),
        applier=applier_in(tmp_path),
    )
    assert result["status"] == "refused"
    assert "no update public key" in result["message"]


# ------------------------------------------------------------- the base gate


def test_a_code_payload_for_another_base_is_refused(install, keypair, tmp_path) -> None:
    private, public = keypair()
    payload = code_layer(tmp_path / "code.areneupdate")
    manifest = signing.sign_manifest(manifest_for({"code": payload}, base_sha256=OTHER_BASE), private)
    applier = applier_in(tmp_path)
    install_layer(applier, "1.0.5")

    def nothing(url: str, timeout_s: float):
        raise AssertionError("a code payload for another base must not even be downloaded")

    result = client.update_from_manifest(
        manifest,
        current_version="1.0.5",
        public_key=public,
        base_sha256=BASE_HASH,
        fetcher=nothing,
        applier=applier,
    )

    assert result["status"] == "refused"
    assert "built for a different base" in result["refused"]["code"]
    assert not (applier.layers_dir / "1.0.6").exists()


def test_a_base_mismatch_takes_the_full_payload_when_the_release_has_one(install, keypair, tmp_path) -> None:
    private, public = keypair()
    code = code_layer(tmp_path / "code.areneupdate")
    full = tmp_path / "full.areneupdate"
    full.write_bytes(b"NSIS installer bytes")
    manifest = signing.sign_manifest(
        manifest_for({"code": code, "full": full}, base_sha256=OTHER_BASE), private
    )
    ran: list[list[str]] = []

    result = client.update_from_manifest(
        manifest,
        current_version="1.0.5",
        public_key=public,
        base_sha256=BASE_HASH,
        fetcher=serving(code, full),
        runner=ran.append,
    )

    assert result["status"] == "applied"
    assert result["kind"] == "full", "the base gate sends an install to the full update, not to a dead end"
    assert ran and ran[0][-1] == "/S", "the signed installer is run silently"
    assert "built for a different base" in result["refused"]["code"]


def test_an_install_with_no_base_hash_is_refused_a_code_payload(install, keypair, tmp_path) -> None:
    private, public = keypair()
    payload = code_layer(tmp_path / "code.areneupdate")
    manifest = signing.sign_manifest(manifest_for({"code": payload}), private)
    result = client.update_from_manifest(
        manifest,
        current_version="1.0.5",
        public_key=public,
        base_sha256="",
        fetcher=serving(payload),
        applier=applier_in(tmp_path),
    )
    assert result["status"] == "refused"
    assert "records no base hash" in result["refused"]["code"]


def test_a_code_payload_without_a_base_hash_in_the_manifest_is_refused(install, keypair, tmp_path) -> None:
    private, public = keypair()
    payload = code_layer(tmp_path / "code.areneupdate")
    manifest = manifest_for({"code": payload})
    del manifest["payloads"]["code"]["base_sha256"]
    result = client.update_from_manifest(
        signing.sign_manifest(manifest, private),
        current_version="1.0.5",
        public_key=public,
        base_sha256=BASE_HASH,
        fetcher=serving(payload),
        applier=applier_in(tmp_path),
    )
    assert result["status"] == "refused"
    assert "no base hash" in result["refused"]["code"]


def test_an_install_below_the_minimum_version_is_refused_a_code_payload(install, keypair, tmp_path) -> None:
    private, public = keypair()
    code = code_layer(tmp_path / "code.areneupdate")
    manifest = signing.sign_manifest(manifest_for({"code": code}, minimum_version="1.0.4"), private)
    result = client.update_from_manifest(
        manifest,
        current_version="1.0.2",
        public_key=public,
        base_sha256=BASE_HASH,
        fetcher=serving(code),
        applier=applier_in(tmp_path),
    )
    assert result["status"] == "refused"
    assert "older than the 1.0.4" in result["refused"]["code"]


def test_the_base_hash_is_read_from_the_distro(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("DOCKING_PRO_UPDATE_BASE_SHA256", raising=False)
    arene = tmp_path / "arene"
    arene.mkdir()
    (arene / "base.sha256").write_text(f"{BASE_HASH}  rootfs.tar.gz\n", encoding="utf-8")
    assert client.installed_base_sha256(arene) == BASE_HASH
    (arene / "base.sha256").write_text("not a hash\n", encoding="utf-8")
    assert client.installed_base_sha256(arene) == "", "an unreadable base hash is no base hash"
    monkeypatch.setenv("DOCKING_PRO_UPDATE_BASE_SHA256", OTHER_BASE)
    assert client.installed_base_sha256(arene) == OTHER_BASE


# ------------------------------------------------------------ http and hosts


def test_a_payload_url_that_is_not_https_is_refused(install, keypair, tmp_path) -> None:
    private, public = keypair()
    payload = code_layer(tmp_path / "code.areneupdate")
    manifest = signing.sign_manifest(
        manifest_for({"code": payload}, base_url=f"http://{HOST}/stable/1.0.6"), private
    )
    result = client.update_from_manifest(
        manifest,
        current_version="1.0.5",
        public_key=public,
        base_sha256=BASE_HASH,
        fetcher=serving(payload, base_url=f"http://{HOST}/stable/1.0.6"),
        applier=applier_in(tmp_path),
    )
    assert result["status"] == "refused"
    assert "not an HTTPS address" in result["refused"]["code"], "an update may never drop to plain http"


def test_a_payload_on_a_host_the_manifest_did_not_name_is_refused(install, tmp_path) -> None:
    payload = code_layer(tmp_path / "code.areneupdate")
    entry = client.Payload(
        kind="code",
        url="https://evil.example.net/stable/code.areneupdate",
        filename="code.areneupdate",
        sha256=hashlib.sha256(payload.read_bytes()).hexdigest(),
        size_bytes=payload.stat().st_size,
        base_sha256=BASE_HASH,
    )

    def nothing(url: str, timeout_s: float):
        raise AssertionError("a host the manifest did not name must not be asked")

    with pytest.raises(client.UpdateRefused, match="does not name"):
        client.download_payload(entry, tmp_path / "dl", allowed_hosts={HOST}, fetcher=nothing)


def test_the_allowed_hosts_come_from_the_signed_manifest(tmp_path) -> None:
    payload = code_layer(tmp_path / "code.areneupdate")
    manifest = manifest_for({"code": payload})
    manifest["payloads"]["full"] = {
        "url": "https://cdn.example.org/full.areneupdate",
        "filename": "full.areneupdate",
        "sha256": "a" * 64,
        "size_bytes": 10,
    }
    assert client.payload_hosts(manifest) == {HOST, "cdn.example.org"}
    manifest["notes_url"] = "https://notes.example.net/1.0.6"
    assert client.payload_hosts(manifest) == {HOST, "cdn.example.org"}, "only payload hosts, nothing else"


def test_a_redirect_off_the_named_hosts_is_refused() -> None:
    handler = client._RedirectWithinHosts({HOST})
    headers: dict = {}
    with pytest.raises(client.UpdateRefused, match="does not name"):
        handler.redirect_request(
            None, None, 302, "Found", headers, "https://evil.example.net/code.areneupdate"
        )
    with pytest.raises(client.UpdateRefused, match="does not name"):
        handler.redirect_request(None, None, 302, "Found", headers, f"http://{HOST}/code.areneupdate")


def _redirect(handler, from_url: str, to_url: str):
    import urllib.request

    req = urllib.request.Request(from_url)
    return handler.redirect_request(req, None, 302, "Found", {}, to_url)


def test_github_may_redirect_to_its_own_download_hosts_over_https() -> None:
    """KNOWN-PROBLEMS #87 (owner: yes, GitHub hosts only, 2027-01-01)."""
    handler = client._RedirectWithinHosts({"github.com"})
    out = _redirect(
        handler,
        "https://github.com/x/y/releases/download/v1/code.areneupdate",
        "https://objects.githubusercontent.com/abc/code.areneupdate",
    )
    assert out is not None and out.full_url.startswith("https://objects.githubusercontent.com/")


def test_only_the_github_to_github_hop_is_new() -> None:
    bad = "does not name"
    github = client._RedirectWithinHosts({"github.com"})
    with pytest.raises(client.UpdateRefused, match=bad):
        _redirect(github, "https://github.com/x/code", "https://evil.example.net/code")
    with pytest.raises(client.UpdateRefused, match=bad):
        _redirect(github, "https://github.com/x/code", "http://objects.githubusercontent.com/code")
    with pytest.raises(client.UpdateRefused, match=bad):
        _redirect(github, "https://github.com/x/code", "https://githubusercontent.com.evil.net/code")
    other = client._RedirectWithinHosts({"updates.example.org"})
    with pytest.raises(client.UpdateRefused, match=bad):
        _redirect(other, "https://updates.example.org/code", "https://objects.githubusercontent.com/code")


# --------------------------------------------------------------- the file


def test_an_offline_file_is_verified_and_applied(install, keypair, tmp_path) -> None:
    private, public = keypair()
    payload = code_layer(tmp_path / "arene-docking-1.0.6-code.areneupdate")
    manifest = signing.sign_manifest(manifest_for({"code": payload}), private)
    bundle = client.write_offline_bundle(
        tmp_path / "AreneDocking-1.0.6.areneupdate", manifest=manifest, payloads={"code": payload}
    )
    applier = applier_in(tmp_path)
    install_layer(applier, "1.0.5")

    result = client.apply_from_file(
        bundle,
        current_version="1.0.5",
        public_key=public,
        base_sha256=BASE_HASH,
        applier=applier,
    )

    assert result["status"] == "applied", result["message"]
    assert result["latest_version"] == "1.0.6"
    layer = applier.layers_dir / "1.0.6"
    assert (applier.app_root / "web" / "dist").resolve() == (layer / "web" / "dist").resolve()
    read_manifest, held = client.read_offline_bundle(bundle)
    assert held == {"code"}
    assert read_manifest == manifest, "the file carries the manifest as it was signed, byte for byte"


def test_an_offline_file_signed_by_the_wrong_key_is_refused(install, keypair, tmp_path) -> None:
    _, public = keypair()
    other_private, _ = keypair()
    payload = code_layer(tmp_path / "code.areneupdate")
    bundle = client.write_offline_bundle(
        tmp_path / "bad.areneupdate",
        manifest=signing.sign_manifest(manifest_for({"code": payload}), other_private),
        payloads={"code": payload},
    )
    applier = applier_in(tmp_path)

    result = client.apply_from_file(
        bundle, current_version="1.0.5", public_key=public, base_sha256=BASE_HASH, applier=applier
    )
    assert result["status"] == "refused"
    assert result["verified"] is False
    assert not any(applier.layers_dir.iterdir()), "an air-gapped lab gets no weaker a guarantee"


def test_a_tampered_offline_payload_is_refused(install, keypair, tmp_path) -> None:
    private, public = keypair()
    payload = code_layer(tmp_path / "code.areneupdate")
    manifest = signing.sign_manifest(manifest_for({"code": payload}), private)
    bundle = tmp_path / "tampered.areneupdate"
    client.write_offline_bundle(bundle, manifest=manifest, payloads={"code": payload})
    # Rewrite the zip with other bytes under the same name, manifest untouched.
    swapped = tmp_path / "swapped.areneupdate"
    other = code_layer(tmp_path / "other.tar.gz", marker="someone else's code")
    with zipfile.ZipFile(bundle) as source, zipfile.ZipFile(swapped, "w") as out:
        for item in source.namelist():
            out.writestr(
                item,
                other.read_bytes() if item.startswith("payload/") else source.read(item),
            )
    applier = applier_in(tmp_path)

    result = client.apply_from_file(
        swapped, current_version="1.0.5", public_key=public, base_sha256=BASE_HASH, applier=applier
    )
    assert result["status"] == "refused"
    assert "does not match its manifest" in result["message"]
    assert not any(applier.layers_dir.iterdir())


def test_a_file_that_is_not_an_update_file_is_refused(install, keypair, tmp_path) -> None:
    _, public = keypair()
    rubbish = tmp_path / "holiday-photo.areneupdate"
    rubbish.write_bytes(b"\x89PNG\r\n\x1a\n not a zip at all")
    result = client.apply_from_file(rubbish, current_version="1.0.5", public_key=public)
    assert result["status"] == "refused"
    assert "not an Arene update file" in result["message"]


def test_a_file_whose_payload_this_install_cannot_apply_is_refused(install, keypair, tmp_path) -> None:
    private, public = keypair()
    desktop = tmp_path / "desktop.areneupdate"
    desktop.write_bytes(b"NSIS desktop bundle")
    manifest = signing.sign_manifest(manifest_for({"desktop": desktop}), private)
    bundle = client.write_offline_bundle(
        tmp_path / "desktop-only.areneupdate", manifest=manifest, payloads={"desktop": desktop}
    )
    result = client.apply_from_file(
        bundle, current_version="1.0.5", public_key=public, base_sha256=BASE_HASH
    )
    assert result["status"] == "refused"
    assert "carries nothing this install can apply" in result["message"]


# ------------------------------------------------------------- the applier


def test_a_version_that_does_not_come_back_healthy_is_rolled_back(install, keypair, tmp_path) -> None:
    private, public = keypair()
    payload = code_layer(tmp_path / "code.areneupdate")
    manifest = signing.sign_manifest(manifest_for({"code": payload}), private)
    steps: list[str] = []
    applier = applier_in(tmp_path, started=steps, healthy=False)
    previous = install_layer(applier, "1.0.5")

    result = client.update_from_manifest(
        manifest,
        current_version="1.0.5",
        public_key=public,
        base_sha256=BASE_HASH,
        fetcher=serving(payload),
        applier=applier,
    )

    assert result["status"] == "refused"
    assert "returned to 1.0.5" in result["message"]
    assert (applier.app_root / "src").resolve() == (previous / "src").resolve()
    assert (applier.app_root / "VERSION").read_text(encoding="utf-8").strip() == "1.0.5"
    assert steps.count("restart") == 2, "stopped, started, and started again on the old layer"
    assert "backup" in steps, "the projects are backed up before the swap, not after"


def test_a_payload_whose_version_is_not_the_promised_one_is_refused(install, tmp_path) -> None:
    applier = applier_in(tmp_path)
    install_layer(applier, "1.0.5")
    payload = code_layer(tmp_path / "code.areneupdate", version="9.9.9")
    with pytest.raises(client.UpdateRefused, match="carries version 9.9.9"):
        applier.apply(payload, version="1.0.6")
    assert not (applier.layers_dir / "1.0.6").exists()


def test_an_archive_that_is_not_an_app_layer_is_refused(install, tmp_path) -> None:
    applier = applier_in(tmp_path)
    install_layer(applier, "1.0.5")
    stray = tmp_path / "stray.tar.gz"
    with tarfile.open(stray, "w:gz") as archive:
        info = tarfile.TarInfo("notes.txt")
        info.size = 5
        archive.addfile(info, io.BytesIO(b"hello"))
    with pytest.raises(client.UpdateRefused, match="not a whole app layer"):
        applier.apply(stray, version="1.0.6")


def test_a_payload_missing_part_of_the_app_layer_is_refused(install, tmp_path) -> None:
    """Every /app symlink points into the layer in use; a gap would dangle."""
    applier = applier_in(tmp_path)
    install_layer(applier, "1.0.5")
    partial = tmp_path / "partial.tar.gz"
    with tarfile.open(partial, "w:gz") as archive:
        for name, text in (("src/docking_pro/__init__.py", "x\n"), ("VERSION", "1.0.6\n")):
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    with pytest.raises(client.UpdateRefused, match="web/dist, pyproject.toml"):
        applier.apply(partial, version="1.0.6")
    assert not (applier.layers_dir / "1.0.6").exists()


def test_an_archive_that_writes_outside_the_layer_is_refused(install, tmp_path) -> None:
    applier = applier_in(tmp_path)
    install_layer(applier, "1.0.5")
    escaping = tmp_path / "escaping.tar.gz"
    with tarfile.open(escaping, "w:gz") as archive:
        info = tarfile.TarInfo("../../etc/cron.d/arene")
        info.size = 2
        archive.addfile(info, io.BytesIO(b"hi"))
    with pytest.raises(client.UpdateRefused, match="outside the app layer"):
        applier.apply(escaping, version="1.0.6")
    assert not (tmp_path / "etc").exists()


def test_older_layers_are_pruned_and_the_previous_one_is_kept(install, keypair, tmp_path) -> None:
    private, public = keypair()
    payload = code_layer(tmp_path / "code.areneupdate")
    manifest = signing.sign_manifest(manifest_for({"code": payload}), private)
    applier = applier_in(tmp_path)
    install_layer(applier, "1.0.3")
    install_layer(applier, "1.0.4")
    install_layer(applier, "1.0.5")

    result = client.update_from_manifest(
        manifest,
        current_version="1.0.5",
        public_key=public,
        base_sha256=BASE_HASH,
        fetcher=serving(payload),
        applier=applier,
    )

    assert result["status"] == "applied"
    kept = sorted(p.name for p in applier.layers_dir.iterdir())
    assert kept == ["1.0.5", "1.0.6"], "the previous version stays, older ones go"


def test_a_health_check_that_raises_still_rolls_back(install, keypair, tmp_path) -> None:
    """KNOWN-PROBLEMS #87: an exception from restart/health_check left the new layer in place."""
    private, public = keypair()
    payload = code_layer(tmp_path / "code.areneupdate")
    manifest = signing.sign_manifest(manifest_for({"code": payload}), private)
    applier = applier_in(tmp_path)
    previous = install_layer(applier, "1.0.5")

    def boom() -> bool:
        raise RuntimeError("probe blew up")

    applier.health_check = boom

    result = client.update_from_manifest(
        manifest,
        current_version="1.0.5",
        public_key=public,
        base_sha256=BASE_HASH,
        fetcher=serving(payload),
        applier=applier,
    )
    assert result["status"] == "refused"
    assert (applier.app_root / "src").resolve() == (previous / "src").resolve()


def test_a_truncated_download_is_a_refusal_not_a_crash(install, keypair, tmp_path) -> None:
    import http.client

    private, public = keypair()
    payload = code_layer(tmp_path / "code.areneupdate")
    manifest = signing.sign_manifest(manifest_for({"code": payload}), private)

    class Broken:
        def read(self, *_a):
            raise http.client.IncompleteRead(b"partial")

        def close(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    applier = applier_in(tmp_path)
    install_layer(applier, "1.0.5")
    result = client.update_from_manifest(
        manifest,
        current_version="1.0.5",
        public_key=public,
        base_sha256=BASE_HASH,
        fetcher=lambda url, timeout_s: Broken(),
        applier=applier,
    )
    assert result["status"] == "refused"
