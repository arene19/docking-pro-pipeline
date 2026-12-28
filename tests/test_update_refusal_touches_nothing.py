"""A refused update must leave the install exactly as it found it.

Why this file exists
--------------------
``tests/test_update_client.py`` already pins *which* manifests are refused: an
unsigned one, one signed by the wrong key, one naming an ``http`` payload, one
built for another base.  Every one of those tests asserts the returned
``status`` and a phrase from the message, and none of them asserts the thing a
customer actually depends on — that **nothing happened**.  Each is handed a
working fetcher and a working applier and never checks that neither was used,
so a change that moved the signature check to *after* the download, or that
staged bytes to disk before verifying them, would leave that whole file green.

The docstring of :func:`docking_pro.updates.client.update_from_manifest` states
the property plainly: "a refusal never touched the install".  This file is that
sentence as a test.  For each refusal class it asserts four things at once:

* the fetcher was never called, so no byte was requested from any host;
* the applier was never called, so nothing was unpacked or linked;
* the download directory was never even created, so nothing was staged; and
* every file under the install root is byte-for-byte what it was before.

The last one is a whole-tree hash comparison rather than a check of the files
we happen to think of, because the interesting failure is a file nobody
thought of — ``data/product/update_applied.json`` being written for an update
that was refused would make the install *claim* a version it is not running,
and that is the kind of thing only a tree comparison catches.

An ``up_to_date`` answer is in here beside the refusals on purpose.  A signed
manifest offering an **older** version than the install is the downgrade case:
it is correctly signed, so every signature check passes, and the only thing
standing between it and a downgrade is the version comparison in
:func:`docking_pro.updates.client.decide`.  It has to touch nothing for the
same reason a forged manifest does.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import tarfile
import zipfile
from pathlib import Path
from typing import Any, Callable

import pytest

pytest.importorskip("cryptography")

from docking_pro.updates import client, signing  # noqa: E402

HOST = "updates.example.com"
BASE_URL = f"https://{HOST}/stable/1.0.6"
BASE_HASH = "b" * 64
OTHER_BASE = "c" * 64
CURRENT = "1.0.5"


# ------------------------------------------------------------- fixtures


@pytest.fixture()
def install(monkeypatch, tmp_path):
    """An install root with a little state in it, so a stray write shows up."""
    root = tmp_path / "install"
    (root / "data" / "product").mkdir(parents=True)
    (root / "VERSION").write_text(f"{CURRENT}\n", encoding="utf-8")
    (root / "data" / "product" / "settings.json").write_text('{"keep": true}\n', encoding="utf-8")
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


def code_layer(path: Path, *, version: str = "1.0.6") -> Path:
    """An app-layer tarball, shaped as ``CodeLayerApplier`` requires."""
    with tarfile.open(path, "w:gz") as archive:
        for name, text in (
            ("src/docking_pro/__init__.py", '"""new code"""\n'),
            ("web/dist/index.html", "<!doctype html><title>new</title>\n"),
            ("VERSION", f"{version}\n"),
            ("pyproject.toml", "[project]\nname = 'docking-pro'\n"),
        ):
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return path


def manifest_for(payloads: dict[str, Path], *, version: str = "1.0.6", base: str = BASE_HASH, **extra) -> dict:
    entries: dict[str, Any] = {}
    for kind, path in payloads.items():
        entry = {
            "url": f"{BASE_URL}/{path.name}",
            "filename": path.name,
            "size_bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
        if kind == "code":
            entry["base_sha256"] = base
        entries[kind] = entry
    return {
        "schema": "arene-update/1",
        "latest_version": version,
        "channel": "stable",
        "released": "2026-12-26",
        "payloads": entries,
        "fixes": [],
        "notes_url": None,
        "message": None,
        "minimum_version": None,
        **extra,
    }


# ------------------------------------------------------- recording doubles


class Recorder:
    """A fetcher and an applier that record every call instead of working.

    Deliberately not a fetcher that *fails*: a double that raises would make a
    premature download look like a refusal, and the refusal message would then
    be asserted by the very test that was supposed to catch it.  These answer
    correctly and count.
    """

    def __init__(self, *files: Path) -> None:
        self.bodies = {f"{BASE_URL}/{path.name}": path.read_bytes() for path in files}
        self.fetched: list[str] = []
        self.applied: list[tuple[Path, str]] = []

    def fetch(self, url: str, timeout_s: float):
        self.fetched.append(url)
        if url not in self.bodies:
            raise AssertionError(f"the client asked for {url}, which nothing offered")
        return io.BytesIO(self.bodies[url])

    # Duck-typed CodeLayerApplier: only ``apply`` is ever called by apply_payload.
    def apply(self, payload_path: Path, *, version: str) -> dict[str, Any]:
        self.applied.append((Path(payload_path), version))
        return {"kind": "code", "version": version, "restart_required": True}

    def run(self, command) -> None:
        self.applied.append((Path(str(command[0])), "installer"))


def tree_digest(root: Path) -> dict[str, str]:
    """Every file under *root*, by relative path, with its SHA-256."""
    out: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            out[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def assert_untouched(
    result: dict[str, Any],
    recorder: Recorder,
    *,
    before: dict[str, str],
    root: Path,
    download_dir: Path,
) -> None:
    """The four things a non-applied outcome must be able to say for itself."""
    assert result["applied"] is False, result
    assert recorder.fetched == [], f"a refused update fetched {recorder.fetched}"
    assert recorder.applied == [], f"a refused update applied {recorder.applied}"
    assert not download_dir.exists(), (
        f"a refused update created the staging directory {download_dir} "
        f"(holding {[p.name for p in download_dir.rglob('*')]})"
    )
    assert tree_digest(root) == before, "a refused update changed the install tree"
    assert not (root / "data" / "product" / client.RECORD_NAME).exists(), (
        "a refused update left an update_applied.json, so the install now claims "
        "a version it is not running"
    )


# ------------------------------------------------------ the refusal classes


def _tampered(manifest: dict, private: str) -> dict:
    """Sign a manifest, then edit the payload host the signature covered.

    This is the redirect-ownership case ``signing`` exists for: the signature
    is real and the body is not the one it was made over.
    """
    signed = signing.sign_manifest(manifest, private)
    entry = dict(signed["payloads"]["code"])
    entry["url"] = entry["url"].replace(HOST, "attacker.example.net")
    signed["payloads"] = {"code": entry}
    return signed


def _refusal_cases(private: str, public: str, payload: Path) -> dict[str, tuple[Any, str]]:
    """``name -> (manifest, public_key)``, every one of which must change nothing."""
    good = manifest_for({"code": payload})
    return {
        "unsigned": (good, public),
        "wrong_key": (signing.sign_manifest(good, _OTHER_PRIVATE[0]), public),
        "tampered_after_signing": (_tampered(good, private), public),
        "unknown_algorithm": (
            {**signing.sign_manifest(good, private), "signature_alg": "ed25519-v2"},
            public,
        ),
        "no_public_key_on_this_install": (signing.sign_manifest(good, private), ""),
        "not_a_json_object": (["not", "a", "manifest"], public),
        "downgrade": (
            signing.sign_manifest(manifest_for({"code": payload}, version="1.0.4"), private),
            public,
        ),
        "same_version": (
            signing.sign_manifest(manifest_for({"code": payload}, version=CURRENT), private),
            public,
        ),
        "code_payload_for_another_base": (
            signing.sign_manifest(manifest_for({"code": payload}, base=OTHER_BASE), private),
            public,
        ),
        "no_payloads_at_all": (
            signing.sign_manifest({**manifest_for({"code": payload}), "payloads": {}}, private),
            public,
        ),
    }


#: One extra key, generated once, for the "signed by somebody else" case.
_OTHER_PRIVATE: list[str] = []


@pytest.fixture(autouse=True)
def _other_key(keypair):
    private, _ = keypair()
    _OTHER_PRIVATE.clear()
    _OTHER_PRIVATE.append(private)
    yield
    _OTHER_PRIVATE.clear()


CASE_NAMES = (
    "unsigned",
    "wrong_key",
    "tampered_after_signing",
    "unknown_algorithm",
    "no_public_key_on_this_install",
    "not_a_json_object",
    "downgrade",
    "same_version",
    "code_payload_for_another_base",
    "no_payloads_at_all",
)


@pytest.mark.parametrize("case", CASE_NAMES)
def test_an_online_update_that_is_not_applied_touches_nothing(
    case: str, install, keypair, tmp_path
) -> None:
    private, public = keypair()
    payload = code_layer(tmp_path / "arene-docking-1.0.6-code.areneupdate")
    manifest, key = _refusal_cases(private, public, payload)[case]
    recorder = Recorder(payload)
    download_dir = tmp_path / "staging"
    before = tree_digest(install)

    result = client.update_from_manifest(
        manifest,
        current_version=CURRENT,
        public_key=key,
        base_sha256=BASE_HASH,
        download_dir=download_dir,
        fetcher=recorder.fetch,
        applier=recorder,  # type: ignore[arg-type]
        runner=recorder.run,
    )

    assert result["status"] in {"refused", "up_to_date"}, result
    assert_untouched(result, recorder, before=before, root=install, download_dir=download_dir)


def _bundle(path: Path, manifest: dict, payload: Path) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as bundle:
        bundle.writestr(client.BUNDLE_MANIFEST, json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        bundle.write(payload, f"{client.BUNDLE_PAYLOAD_DIR}/{payload.name}")
    return path


@pytest.mark.parametrize("case", CASE_NAMES)
def test_an_offline_file_that_is_not_applied_touches_nothing(
    case: str, install, keypair, tmp_path
) -> None:
    """The air-gapped path gets the same guarantee, from the same manifests.

    A lab with no internet hands this file to the app by hand, which makes the
    "nothing happened" half of a refusal *more* important there, not less:
    there is no release server to ask what the install should be running.
    """
    private, public = keypair()
    payload = code_layer(tmp_path / "arene-docking-1.0.6-code.areneupdate")
    manifest, key = _refusal_cases(private, public, payload)[case]
    if not isinstance(manifest, dict):
        pytest.skip("read_offline_bundle refuses a non-object manifest before decide() sees it")
    recorder = Recorder(payload)
    before = tree_digest(install)
    bundle = _bundle(tmp_path / "offline.areneupdate", manifest, payload)

    result = client.apply_from_file(
        bundle,
        current_version=CURRENT,
        public_key=key,
        base_sha256=BASE_HASH,
        applier=recorder,  # type: ignore[arg-type]
        runner=recorder.run,
    )

    assert result["status"] in {"refused", "up_to_date"}, result
    assert result["applied"] is False, result
    assert recorder.applied == [], f"a refused update file applied {recorder.applied}"
    assert tree_digest(install) == before, "a refused update file changed the install tree"
    assert not (install / "data" / "product" / client.RECORD_NAME).exists()


def test_the_doubles_would_notice_a_real_update(install, keypair, tmp_path) -> None:
    """The control: with a good manifest the same doubles do record a call.

    Without this, every assertion above would also pass against a client that
    had stopped updating altogether.
    """
    private, public = keypair()
    payload = code_layer(tmp_path / "arene-docking-1.0.6-code.areneupdate")
    manifest = signing.sign_manifest(manifest_for({"code": payload}), private)
    recorder = Recorder(payload)
    download_dir = tmp_path / "staging"

    result = client.update_from_manifest(
        manifest,
        current_version=CURRENT,
        public_key=public,
        base_sha256=BASE_HASH,
        download_dir=download_dir,
        fetcher=recorder.fetch,
        applier=recorder,  # type: ignore[arg-type]
        runner=recorder.run,
    )

    assert result["status"] == "applied", result
    assert recorder.fetched == [f"{BASE_URL}/{payload.name}"]
    assert [version for _, version in recorder.applied] == ["1.0.6"]
    assert (install / "data" / "product" / client.RECORD_NAME).is_file()
