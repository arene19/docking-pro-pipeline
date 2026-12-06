"""Release gate: scripts/check_release_secrets.py must block secrets from shipping."""
from __future__ import annotations

import importlib.util
import io
import tarfile
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "check_release_secrets",
    Path(__file__).resolve().parent.parent / "scripts" / "check_release_secrets.py",
)
crs = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(crs)

FAKE_SIGNING = "fake-ed25519-signing-key-0123456789abcdef"
FAKE_API = "dev-api-key-abcdef0123456789abcdef"


@pytest.fixture()
def secrets_env(tmp_path: Path) -> Path:
    p = tmp_path / "vendor-secrets.env"
    p.write_text(
        f"DOCKING_PRO_LICENSE_PRIVATE_KEY={FAKE_SIGNING}\nDOCKING_PRO_API_KEY={FAKE_API}\n"
        "DOCKING_PRO_TIER=enterprise\n"
    )
    return p


def _pack(tmp_path: Path) -> Path:
    pack = tmp_path / "docking-pro-pro-v9.9.9"
    (pack / "scripts").mkdir(parents=True)
    (pack / "docs").mkdir()
    (pack / ".env").write_text("DOCKING_PRO_TIER=pro\nDOCKING_PRO_API_KEY=freshly-generated-customer-key-1234\n")
    (pack / ".env.example").write_text("DOCKING_PRO_API_KEY=\n")
    (pack / "docs" / "README.md").write_text("hello\n")
    return pack


def _run(secrets_env: Path, *args: str) -> int:
    return crs.main(["--secrets-env", str(secrets_env), *args])


def test_clean_pack_passes(tmp_path, secrets_env):
    assert _run(secrets_env, "--pack", str(_pack(tmp_path))) == 0


@pytest.mark.parametrize(
    "relpath",
    ["vendor.env", ".env.backup.20260101_000000", ".env.pre-upgrade.20260101",
     "scripts/generate-customer-license.sh", "config/.env"],
)
def test_forbidden_files_fail(tmp_path, secrets_env, relpath, capsys):
    pack = _pack(tmp_path)
    target = pack / relpath
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("x=1\n")
    assert _run(secrets_env, "--pack", str(pack)) == 1
    assert relpath.split("/")[-1] in capsys.readouterr().err


def test_root_env_not_allowed_without_pack_flag(tmp_path, secrets_env):
    assert _run(secrets_env, str(_pack(tmp_path))) == 1


def test_secret_value_inside_any_file_fails_without_printing_it(tmp_path, secrets_env, capsys):
    pack = _pack(tmp_path)
    (pack / "docs" / "notes.txt").write_bytes(b"\x00binary" + FAKE_SIGNING.encode() + b"\x00")
    assert _run(secrets_env, "--pack", str(pack)) == 1
    err = capsys.readouterr().err
    assert "DOCKING_PRO_LICENSE_PRIVATE_KEY" in err
    assert FAKE_SIGNING not in err


def test_pack_env_reusing_dev_secret_fails(tmp_path, secrets_env):
    pack = _pack(tmp_path)
    (pack / ".env").write_text(f"DOCKING_PRO_API_KEY={FAKE_API}\n")
    assert _run(secrets_env, "--pack", str(pack)) == 1


def test_pack_env_with_signing_key_fails(tmp_path, secrets_env):
    pack = _pack(tmp_path)
    (pack / ".env").write_text("DOCKING_PRO_LICENSE_PRIVATE_KEY=anything-at-all-123\n")
    assert _run(secrets_env, "--pack", str(pack)) == 1


def _image_tar(tmp_path: Path, files: dict[str, bytes]) -> Path:
    layer = io.BytesIO()
    with tarfile.open(fileobj=layer, mode="w") as lt:
        for name, data in files.items():
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            lt.addfile(ti, io.BytesIO(data))
    layer_bytes = layer.getvalue()
    img = tmp_path / "image.tar"
    with tarfile.open(img, "w") as it:
        ti = tarfile.TarInfo("abc123/layer.tar")
        ti.size = len(layer_bytes)
        it.addfile(ti, io.BytesIO(layer_bytes))
    return img


def test_image_tar_clean(tmp_path, secrets_env):
    img = _image_tar(tmp_path, {"app/src/x.py": b"print(1)\n"})
    assert _run(secrets_env, str(img)) == 0


def test_image_tar_with_env_file_fails(tmp_path, secrets_env):
    img = _image_tar(tmp_path, {"app/.env": b"A=1\n"})
    assert _run(secrets_env, str(img)) == 1


def test_image_tar_with_secret_value_fails(tmp_path, secrets_env):
    img = _image_tar(tmp_path, {"app/config/default.yaml": FAKE_API.encode()})
    assert _run(secrets_env, str(img)) == 1


def test_pem_private_key_fails_but_public_ca_bundle_passes(tmp_path, secrets_env):
    pack = _pack(tmp_path)
    (pack / "docs" / "cacert.pem").write_text("-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n")
    assert _run(secrets_env, "--pack", str(pack)) == 0
    (pack / "docs" / "signing.pem").write_text("-----BEGIN PRIVATE KEY-----\nMC4C\n-----END PRIVATE KEY-----\n")
    assert _run(secrets_env, "--pack", str(pack)) == 1


def test_template_scrubber_blanks_commented_out_values(tmp_path: Path) -> None:
    """A commented-out KEY=value can still carry a live secret; the template must drop it."""
    import re
    import shutil
    import subprocess

    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("bash not available")
    script = (Path(__file__).resolve().parent.parent / "scripts" / "update-customer.sh").read_text()
    fn = re.search(r"^_write_scrubbed_env_template\(\) \{.*?^\}", script, re.S | re.M)
    assert fn, "scrubber function not found"
    (tmp_path / ".env.customer.enterprise").write_text(
        f"DOCKING_PRO_API_KEY={FAKE_API}\n"
        f"# DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON={FAKE_API}\n"
        "#   OLD_THING=also-secret\n"
        "# plain comment, kept\n"
        "DOCKING_PRO_TIER=enterprise\n"
    )
    subprocess.run(
        [bash, "-c", fn.group(0) + "\n_write_scrubbed_env_template enterprise out.template"],
        cwd=tmp_path, check=True,
    )
    out = (tmp_path / "out.template").read_text()
    assert FAKE_API not in out
    assert "also-secret" not in out
    assert "# DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON=\n" in out
    assert "# plain comment, kept" in out
    assert "DOCKING_PRO_TIER=enterprise" in out
    assert "DOCKING_PRO_API_KEY=REPLACE_WITH_CUSTOMER_API_KEY" in out
