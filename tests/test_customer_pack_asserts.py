"""Customer pack safety asserts (BETA-SEC-001 / BETA-OPS-002 / BETA-SHIP-002).

Scans ``release/docking-pro-*-v*/`` when present. Fixture-based tests cover
new staleness gates without requiring a full image rebuild. Skips cleanly when
no packs exist so CI without release artifacts stays green.
"""

from __future__ import annotations

import gzip
import io
import os
import re
import stat
import subprocess

from _bash import require_posix_bash
import tarfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
RELEASE_DIR = REPO_ROOT / "release"
ASSERT_SCRIPT = REPO_ROOT / "scripts" / "assert-customer-pack.sh"


def _release_packs() -> list[Path]:
    if not RELEASE_DIR.is_dir():
        return []
    return sorted(p for p in RELEASE_DIR.glob("docking-pro-*-v*") if p.is_dir())


def _tier_for_pack(pack: Path) -> str:
    name = pack.name
    if name.startswith("docking-pro-academic-"):
        return "academic"
    if name.startswith("docking-pro-enterprise-"):
        return "enterprise"
    if name.startswith("docking-pro-pro-"):
        return "pro"
    return "unknown"


def _image_tar_has_ed25519(tar_path: Path) -> bool:
    """Mirror assert-customer-pack.sh layer scan for Ed25519 licensing markers.

    Bare ``Ed25519`` false-positives from gpg/libgcrypt; use unique markers.
    """
    needles = (b"_LICENSE_PUBLIC_KEY_B64", b"Ed25519PublicKey")
    with tarfile.open(tar_path, "r") as tf:
        for mem in tf:
            if not mem.isfile() or mem.size > 600_000_000:
                continue
            raw = tf.extractfile(mem).read()
            try:
                data = gzip.decompress(raw)
            except Exception:
                data = raw
            if any(n in data for n in needles):
                return True
            try:
                with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as inner:
                    for im in inner:
                        if not im.isfile() or im.size > 200_000_000:
                            continue
                        chunk = inner.extractfile(im).read()
                        if any(n in chunk for n in needles):
                            return True
            except tarfile.TarError:
                pass
    return False


def _write_fake_image_tar(path: Path, *, with_ed25519: bool) -> None:
    """Minimal docker-save-like tar: one gzip layer blob containing a marker."""
    payload = (
        b'_LICENSE_PUBLIC_KEY_B64 = "test"\nfrom cryptography... Ed25519PublicKey\n'
        if with_ed25519
        else b"HMAC only license\n"
    )
    layer_buf = io.BytesIO()
    with tarfile.open(fileobj=layer_buf, mode="w") as layer:
        info = tarfile.TarInfo(name="app/docking_pro/licensing/license_manager.py")
        info.size = len(payload)
        layer.addfile(info, io.BytesIO(payload))
    compressed = gzip.compress(layer_buf.getvalue())
    with tarfile.open(path, mode="w") as outer:
        info = tarfile.TarInfo(name="abcd1234/layer.tar")
        # Store compressed bytes as the layer member (matches docker blob scan path).
        info.size = len(compressed)
        outer.addfile(info, io.BytesIO(compressed))


def _minimal_start_sh(*, with_banner: bool) -> str:
    body = "#!/usr/bin/env bash\nsh scripts/set-env-image.sh \"$(pwd)\"\necho starting\n"
    if with_banner:
        body += 'echo "  DOCKING PRO FAILED TO START"\n'
    return body


def _make_pack(
    tmp_path: Path,
    *,
    tier: str = "pro",
    with_banner: bool = True,
    with_ed25519: bool = True,
    env_mode: int = 0o600,
    env_extra: str = "DOCKING_PRO_LICENSE_KEY=testkey\n",
) -> Path:
    pack = tmp_path / f"docking-pro-{tier}-v9.9.9"
    pack.mkdir()
    (pack / "scripts").mkdir()
    (pack / "start.sh").write_text(_minimal_start_sh(with_banner=with_banner), encoding="utf-8")
    env_path = pack / ".env"
    env_text = f"DOCKING_PRO_TIER={tier}\n{env_extra}"
    if tier == "enterprise" and "AUDIT_HMAC" not in env_extra:
        env_text += "DOCKING_PRO_AUDIT_HMAC_KEY=deadbeef\n"
    env_path.write_text(env_text, encoding="utf-8")
    os.chmod(env_path, env_mode)
    _write_fake_image_tar(pack / "docking-pro-image.tar", with_ed25519=with_ed25519)
    (pack / "CUSTOMER_INSTALL.md").write_text(
        "# Install\n\nMinimal page so the reference check has something to read.\n",
        encoding="utf-8",
    )
    (pack / "open.bat").write_text(
        (REPO_ROOT / "open.bat").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (pack / "start-windows.bat").write_text(
        (REPO_ROOT / "start-windows.bat").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (pack / "update-from-pack.bat").write_text(
        (REPO_ROOT / "update-from-pack.bat").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (pack / "backup-projects.bat").write_text(
        (REPO_ROOT / "backup-projects.bat").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    for rel in ("update-from-pack.sh", "scripts/set-env-image.sh", "scripts/set-env-image.ps1"):
        (pack / rel).write_text((REPO_ROOT / rel).read_text(encoding="utf-8"), encoding="utf-8")
    return pack


def _run_assert(pack: Path) -> subprocess.CompletedProcess[str]:
    assert ASSERT_SCRIPT.is_file()
    return subprocess.run(
        [require_posix_bash(), str(ASSERT_SCRIPT), str(pack)],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


# ── Live release packs (when present) ─────────────────────────────────────────


@pytest.mark.skipif(not _release_packs(), reason="no release/docking-pro-*-v* packs present")
@pytest.mark.parametrize("pack", _release_packs(), ids=lambda p: p.name)
def test_customer_pack_no_license_mint_script(pack: Path) -> None:
    assert not (pack / "scripts" / "generate-customer-license.sh").is_file()


@pytest.mark.skipif(not _release_packs(), reason="no release/docking-pro-*-v* packs present")
@pytest.mark.parametrize("pack", _release_packs(), ids=lambda p: p.name)
def test_customer_pack_env_has_no_signing_secrets(pack: Path) -> None:
    env_path = pack / ".env"
    if not env_path.is_file():
        pytest.skip(".env missing")
    text = env_path.read_text(encoding="utf-8", errors="replace")
    assert not re.search(r"^DOCKING_PRO_LICENSE_SECRET=.+", text, re.M)
    assert not re.search(r"^DOCKING_PRO_LICENSE_PRIVATE_KEY=.+", text, re.M)


@pytest.mark.skipif(not _release_packs(), reason="no release/docking-pro-*-v* packs present")
@pytest.mark.parametrize("pack", _release_packs(), ids=lambda p: p.name)
def test_academic_pack_has_no_gpu_artifacts(pack: Path) -> None:
    if _tier_for_pack(pack) != "academic":
        pytest.skip("not academic")
    assert not (pack / "docking-pro-gpu-image.tar").is_file(), (
        "Academic pack must not include docking-pro-gpu-image.tar — "
        f"remove with: rm {pack / 'docking-pro-gpu-image.tar'}"
    )
    assert not (pack / "docker-compose.customer.gpu.yml").is_file()


@pytest.mark.skipif(not _release_packs(), reason="no release/docking-pro-*-v* packs present")
@pytest.mark.parametrize("pack", _release_packs(), ids=lambda p: p.name)
def test_live_pack_assert_fails_without_ed25519_image(pack: Path) -> None:
    """Jul 13 CPU tars lack Ed25519 — assert-customer-pack must fail (BETA-SHIP-002).

    Packs may also fail earlier on stale start.sh banner or world-readable .env;
    any non-zero exit is correct until a rebuilt image is assembled.
    """
    tar = pack / "docking-pro-image.tar"
    if not tar.is_file():
        pytest.skip("no docking-pro-image.tar")
    if _image_tar_has_ed25519(tar):
        pytest.skip("image already has Ed25519 — full assert may pass after rebuild")
    assert not _image_tar_has_ed25519(tar)
    result = _run_assert(pack)
    assert result.returncode != 0, "stale Jul 13 image must not PASS assert-customer-pack"


# ── Fixture-based assert gates ─────────────────────────────────────────────────


def test_assert_passes_minimal_good_pack(tmp_path: Path) -> None:
    pack = _make_pack(tmp_path)
    result = _run_assert(pack)
    assert result.returncode == 0, result.stderr
    assert "PASS" in result.stdout


def _with_silent_launcher(pack: Path, *, exe: bool) -> Path:
    (pack / "launch-silent.vbs").write_text(
        (REPO_ROOT / "launch-silent.vbs").read_text(encoding="utf-8"), encoding="utf-8"
    )
    if exe:
        (pack / "bin").mkdir(exist_ok=True)
        (pack / "bin" / "Arene Docking.exe").write_bytes(b"MZ")
    return pack


def test_assert_fails_a_pack_whose_desktop_shortcut_has_no_exe(tmp_path: Path) -> None:
    """The shortcut open.bat creates runs launch-silent.vbs, which needs bin/Arene Docking.exe."""
    pack = _with_silent_launcher(_make_pack(tmp_path), exe=False)
    result = _run_assert(pack)
    assert result.returncode == 1
    assert "Arene Docking.exe" in result.stderr


def test_assert_passes_a_pack_with_the_windows_exe(tmp_path: Path) -> None:
    pack = _with_silent_launcher(_make_pack(tmp_path), exe=True)
    result = _run_assert(pack)
    assert result.returncode == 0, result.stderr
    assert "bin/Arene Docking.exe present" in result.stdout


def test_a_browser_only_pack_is_let_through_with_a_warning(tmp_path: Path) -> None:
    pack = _with_silent_launcher(_make_pack(tmp_path), exe=False)
    result = subprocess.run(
        [require_posix_bash(), str(ASSERT_SCRIPT), str(pack)],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
        env={**os.environ, "ARENE_PACK_BROWSER_ONLY": "1"},
    )
    assert result.returncode == 0, result.stderr
    assert "browser-only pack" in result.stdout


def test_assert_fails_without_fail_closed_banner(tmp_path: Path) -> None:
    pack = _make_pack(tmp_path, with_banner=False)
    result = _run_assert(pack)
    assert result.returncode == 1
    assert "FAILED TO START" in result.stderr


def test_assert_fails_without_ed25519_in_cpu_image(tmp_path: Path) -> None:
    pack = _make_pack(tmp_path, with_ed25519=False)
    result = _run_assert(pack)
    assert result.returncode == 1
    assert "Ed25519" in result.stderr


def test_assert_fails_missing_cpu_image(tmp_path: Path) -> None:
    pack = _make_pack(tmp_path)
    (pack / "docking-pro-image.tar").unlink()
    result = _run_assert(pack)
    assert result.returncode == 1
    assert "docking-pro-image.tar" in result.stderr


def _filesystem_stores_unix_permissions(directory: Path) -> bool:
    """Mirror of the probe in assert-customer-pack.sh: can chmod clear other-read?

    On a Windows drive, and on drvfs without the "metadata" option, every file
    reads 0777 and chmod is a no-op, so no pack could ever satisfy a hard check.
    """
    probe = directory / ".perm-probe"
    probe.write_text("", encoding="utf-8")
    try:
        probe.chmod(0o600)
        return not (probe.stat().st_mode & stat.S_IROTH)
    finally:
        probe.unlink()


def test_an_unreadable_image_tar_is_not_reported_as_missing_licensing(
    tmp_path: Path,
) -> None:
    """A tar the probe cannot open is not a tar without Ed25519 licensing.

    Until 2026-12-28 the probe let tarfile's error escape; the traceback exited 1,
    and 1 is the verdict "licensing absent". So a truncated or corrupt archive
    told the operator to rebuild an image whose contents had never been read --
    an absence of evidence rendered as evidence of absence. The gate still fails,
    because it is a gate, but it now says which of the two happened.
    """
    pack = _make_pack(tmp_path)
    (pack / "docking-pro-image.tar").write_bytes(b"this is not a tar archive at all")
    result = _run_assert(pack)
    assert result.returncode == 1
    assert "could not be read as an archive" in result.stderr, result.stderr
    assert "missing Ed25519 licensing" not in result.stderr, result.stderr


def test_assert_fails_world_readable_env(tmp_path: Path) -> None:
    """A world-readable .env fails the gate where permissions mean something, and
    warns where they do not.

    This asserted ``returncode == 1`` unconditionally until 2026-12-28, which
    pinned the opposite of what the script documents. The .env probe exits 3 on a
    filesystem that cannot store Unix permissions, and assert-customer-pack.sh
    downgrades that to a WARN on purpose, because chmod there is a no-op and no
    pack could pass. So the old assertion held only on Linux and failed on the
    very platform the downgrade exists for -- it was pinning one branch while
    looking like it pinned the contract. What it pins now is both branches: a
    hard fail naming "world-readable" where permissions are enforceable, and the
    documented WARN with a zero exit where they are not. The behaviour still
    worth pinning is that a world-readable .env never passes silently.
    """
    pack = _make_pack(tmp_path, env_mode=0o644)
    assert (pack / ".env").stat().st_mode & stat.S_IROTH
    result = _run_assert(pack)
    if _filesystem_stores_unix_permissions(tmp_path):
        assert result.returncode == 1, result.stdout + result.stderr
        assert "world-readable" in result.stderr
    else:
        assert result.returncode == 0, result.stdout + result.stderr
        assert "not enforceable on this filesystem" in result.stdout


def test_assert_accepts_env_mode_600(tmp_path: Path) -> None:
    pack = _make_pack(tmp_path, env_mode=0o600)
    result = _run_assert(pack)
    assert result.returncode == 0, result.stderr


def test_assert_fails_on_license_mint_script(tmp_path: Path) -> None:
    pack = _make_pack(tmp_path)
    (pack / "scripts" / "generate-customer-license.sh").write_text("#!/bin/sh\n", encoding="utf-8")
    result = _run_assert(pack)
    assert result.returncode == 1
    assert "generate-customer-license" in result.stderr


@pytest.mark.parametrize(
    "rel",
    [
        "update-from-pack.bat",
        "update-from-pack.sh",
        "scripts/set-env-image.ps1",
        "scripts/set-env-image.sh",
    ],
)
def test_assert_fails_without_upgrade_scripts(tmp_path: Path, rel: str) -> None:
    pack = _make_pack(tmp_path)
    (pack / rel).unlink()
    result = _run_assert(pack)
    assert result.returncode == 1
    assert Path(rel).name in result.stderr


def test_shipped_pre_1_0_4_packs_are_not_rechecked_for_image_guard(tmp_path: Path) -> None:
    """v1.0.1-v1.0.3 packs predate the upgrade scripts and are frozen."""
    pack = _make_pack(tmp_path)
    for rel in ("update-from-pack.sh", "scripts/set-env-image.sh", "scripts/set-env-image.ps1"):
        (pack / rel).unlink()
    old = pack.rename(pack.with_name("docking-pro-pro-v1.0.3"))
    result = _run_assert(old)
    assert result.returncode == 0, result.stderr
    assert "not required for pre-1.0.4 pack 1.0.3" in result.stdout
    # The same pack named v1.0.10 must still fail (numeric version compare).
    newer = old.rename(old.with_name("docking-pro-pro-v1.0.10"))
    assert _run_assert(newer).returncode == 1


@pytest.mark.parametrize(
    "needle,message",
    [
        ('scripts\\set-env-image.ps1', "set-env-image"),
        ("{{.Config.Image}}", ".Config.Image"),
    ],
)
def test_assert_fails_when_open_bat_lacks_image_guard(tmp_path: Path, needle: str, message: str) -> None:
    pack = _make_pack(tmp_path)
    bat = pack / "open.bat"
    bat.write_text(bat.read_text(encoding="utf-8").replace(needle, "REMOVED"), encoding="utf-8")
    result = _run_assert(pack)
    assert result.returncode == 1
    assert message in result.stderr


def test_fake_image_tar_scan_helpers(tmp_path: Path) -> None:
    good = tmp_path / "good.tar"
    bad = tmp_path / "bad.tar"
    _write_fake_image_tar(good, with_ed25519=True)
    _write_fake_image_tar(bad, with_ed25519=False)
    assert _image_tar_has_ed25519(good)
    assert not _image_tar_has_ed25519(bad)


def test_start_desktop_bat_supports_gpu_flag() -> None:
    text = (REPO_ROOT / "start-desktop.bat").read_text(encoding="utf-8")
    assert "--gpu" in text
    assert "DOCKING_PRO_GPU=1" in text


def test_update_customer_chmod_env_and_skip_image_gate() -> None:
    text = (REPO_ROOT / "scripts" / "update-customer.sh").read_text(encoding="utf-8")
    assert "chmod 600" in text
    assert "SKIP_IMAGE_FORCE" in text
    assert "license_manager.py" in text
    assert "VALIDATION_CHECKLIST.md" in text
    assert "docker-compose.customer.gpu.yml" in text
    assert 'cp .env.example' in text
    assert "start.sh" in text
    assert 'cp open.bat "${release_dir}/"' in text
    assert "cp start-windows.bat" in text
    assert "cp start.bat" not in text
    assert "cp start-desktop.bat" not in text


def test_start_sh_tightens_env_permissions_non_fatally() -> None:
    text = (REPO_ROOT / "start.sh").read_text(encoding="utf-8")
    assert "chmod 600 .env 2>/dev/null || true" in text
    # Must run before .env is read (and after the template may be created).
    # 16#8: start.sh no longer sources .env as shell code -- it reads the few
    # keys it needs with read_env_key -- so the anchor moved. The requirement
    # this test exists for, tightening the mode before the file is read, is
    # unchanged and still asserted.
    assert text.index("chmod 600 .env") < text.index('read_env_key "${_key}"')


def test_update_customer_copies_third_party_notices_when_present() -> None:
    text = (REPO_ROOT / "scripts" / "update-customer.sh").read_text(encoding="utf-8")
    assert "if [[ -f THIRD_PARTY_NOTICES.txt ]]; then" in text
    assert 'cp THIRD_PARTY_NOTICES.txt "${release_dir}/"' in text


def test_pack_assert_checks_hardened_windows_launcher() -> None:
    text = ASSERT_SCRIPT.read_text(encoding="utf-8")
    assert "docker rm -f" in text
    assert "must never force-remove" in text
    assert "PORT_8000_PROCESS_CONFLICT" in text
    assert "must not require Python" in text
    assert "set /p APP_VERSION" in text


def test_assert_only_warns_where_permissions_cannot_be_stored() -> None:
    """World-readable .env still fails on Linux filesystems; the WARN branch is
    only taken when chmod 600 has no effect (Windows drive under WSL)."""
    text = (Path(__file__).resolve().parents[1] / "scripts" / "assert-customer-pack.sh").read_text(encoding="utf-8")
    assert "os.chmod(probe, 0o600)" in text
    assert "sys.exit(1 if can_store_perms else 3)" in text
    assert 'fail ".env is world-readable (other-read); chmod 600 required"' in text


def test_academic_pack_ships_the_start_page_its_docs_point_at() -> None:
    """Academic packs must contain the pack-root START_HERE.md they advertise.

    `docs/FIRST_PAID_HOUR.md` sent customers to pack-root `START_HERE.md`, as
    did `docs/BETA_SUPPORT.md` before it stopped shipping, and
    `update-customer.sh` printed the same
    instruction at the end of every build. Until 2026-12-30 that file was written
    for `pro` only, so an Academic pack -- the tier the professor beta ships --
    sent its reader to a file it did not contain. The 2026-12-30 first-hour walk
    hit this. `docs/FIRST_PAID_HOUR.md` now names `CUSTOMER_INSTALL.md` outright,
    because it ships to Pro and Enterprise and Enterprise has no `START_HERE.md`.
    """
    text = (REPO_ROOT / "scripts" / "update-customer.sh").read_text(encoding="utf-8")
    assert 'cp docs/START_HERE_ACADEMIC.md "${release_dir}/START_HERE.md"' in text
    assert 'cp docs/START_HERE_PRO.md "${release_dir}/START_HERE.md"' in text
    # The closing note must be gated on the file being there, not on a tier list,
    # so a tier that ships no START_HERE.md cannot print a pointer to one.
    assert 'if [[ -f "${release_dir}/START_HERE.md" ]]; then' in text

    # FIRST_PAID_HOUR.md is a Pro document -- its own opening says Academic uses a
    # different route and "not this Pro guided wizard" -- so it must not be the
    # thing an Academic pack hands the reader as its first hour. `docs+=(...)` on
    # one line was the academic-only add; the Pro/Enterprise add is a multi-line
    # array, so this pins the academic one alone and does not match the comment
    # above it either.
    assert "docs+=(FIRST_PAID_HOUR.md)" not in text
    # Control for that: the Pro/Enterprise array must still carry it, or the
    # assertion above would also pass on a script that dropped the file entirely.
    assert "      FIRST_PAID_HOUR.md\n" in text


def test_academic_start_page_satisfies_the_pack_gate() -> None:
    """The new doc must pass the four START_HERE checks the pack gate applies.

    Mirrors `scripts/assert-customer-pack.sh` (the `START_HERE.md` block): the
    gate only runs them when the file is in a pack, so without this a broken edit
    is caught no earlier than a release build.
    """
    doc = REPO_ROOT / "docs" / "START_HERE_ACADEMIC.md"
    text = doc.read_text(encoding="utf-8")
    assert "open.bat" in text, "must document open.bat for Windows"
    assert not re.search(r"`(start|start-desktop|start-pro-windows)\.bat", text), (
        "must not document competing Windows launchers"
    )
    assert "workspaces/" in text, "must say project data lives in workspaces/"
    assert "update-from-pack.bat" in text, "must document update-from-pack.bat"

    # The gate's wording is the contract; if those checks are renamed or added to,
    # this test is the copy that goes stale, so pin that it still owns them.
    gate = ASSERT_SCRIPT.read_text(encoding="utf-8")
    assert "START_HERE.md must document open.bat for Windows" in gate
    assert "START_HERE.md must not document competing Windows launchers" in gate

# ── Shipped pages must resolve inside the pack (A5 first hour, F5/F6) ─────────
#
# The gate reports one line per unresolved reference. These tests assert the
# EXACT set it reports, not membership: membership answers "can the instrument
# see anything", and only the exact set answers "does it see only what I think
# is there". A fixture pack carries one real page, so a pass here is a pass over
# a pack that was actually read -- see _make_pack.

_REF_LINE = re.compile(r"^\[assert-customer-pack]\s+(\S+): (link|name) -> (.+)$", re.M)


def _unresolved_refs(proc: subprocess.CompletedProcess[str]) -> set[tuple[str, str, str]]:
    return {(m.group(1), m.group(2), m.group(3))
            for m in _REF_LINE.finditer(proc.stdout + proc.stderr)}


def _page(pack: Path, rel: str, body: str) -> None:
    path = pack / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def test_reference_check_passes_a_pack_whose_pages_all_resolve(tmp_path: Path) -> None:
    pack = _make_pack(tmp_path)
    _page(pack, "docs/GUIDE.md", "See [the install page](../CUSTOMER_INSTALL.md).\n")
    _page(pack, "docs/OTHER.md", "Back to [GUIDE.md](GUIDE.md) and `GUIDE.md`.\n")
    proc = _run_assert(pack)
    assert _unresolved_refs(proc) == set()
    assert "every shipped page's links and named pages resolve" in proc.stdout
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_reference_check_flags_a_planted_dead_link(tmp_path: Path) -> None:
    """The control for every pass above: plant one dead link, see it flagged."""
    pack = _make_pack(tmp_path)
    _page(pack, "docs/GUIDE.md", "See [VALIDATION.md](VALIDATION.md) for numbers.\n")
    proc = _run_assert(pack)
    assert _unresolved_refs(proc) == {("docs/GUIDE.md", "link", "VALIDATION.md")}
    assert proc.returncode != 0
    assert "reference pages this pack does not hold" in proc.stderr


def test_reference_check_flags_a_backticked_page_name(tmp_path: Path) -> None:
    """CUSTOMER_INSTALL.md pointed at `docs/BETA_SUPPORT.md` with no link at all.

    A link-only scan reports such a pack clean, which is how that one survived.
    """
    pack = _make_pack(tmp_path)
    _page(pack, "CUSTOMER_INSTALL.md", "Support details: `docs/BETA_SUPPORT.md`.\n")
    proc = _run_assert(pack)
    assert _unresolved_refs(proc) == {("CUSTOMER_INSTALL.md", "name", "docs/BETA_SUPPORT.md")}
    assert proc.returncode != 0


def test_reference_check_flags_a_target_outside_the_pack(tmp_path: Path) -> None:
    """DUAL_TRACK.md linked ../Dockerfile and ../src/.../license_manager.py."""
    pack = _make_pack(tmp_path)
    _page(pack, "docs/GUIDE.md",
          "Built by [Dockerfile](../Dockerfile), see [lm.py](../src/docking_pro/x.py).\n")
    proc = _run_assert(pack)
    assert _unresolved_refs(proc) == {
        ("docs/GUIDE.md", "link", "../Dockerfile"),
        ("docs/GUIDE.md", "link", "../src/docking_pro/x.py"),
    }
    assert proc.returncode != 0


def test_reference_check_reports_every_unresolved_reference_not_just_the_first(
    tmp_path: Path,
) -> None:
    pack = _make_pack(tmp_path)
    _page(pack, "docs/A.md",
          "[gone](GONE.md), [here](B.md), `ALSO_GONE.md`, [anchor](#x), "
          "[web](https://example.com/x.md), [mail](mailto:a@b.c)\n")
    _page(pack, "docs/B.md", "[up](../CUSTOMER_INSTALL.md)\n")
    proc = _run_assert(pack)
    assert _unresolved_refs(proc) == {
        ("docs/A.md", "link", "GONE.md"),
        ("docs/A.md", "name", "ALSO_GONE.md"),
    }
    assert proc.returncode != 0


def test_reference_check_resolves_a_link_that_carries_an_anchor(tmp_path: Path) -> None:
    """SCIENTIFIC_LIMITATIONS.md links VALIDATION.md#results--screening-power.

    The file must resolve; whether the anchor names a real heading is a
    different question this gate does not answer, and must not fail on.
    """
    pack = _make_pack(tmp_path)
    _page(pack, "docs/GUIDE.md", "[numbers](OTHER.md#no-such-heading)\n")
    _page(pack, "docs/OTHER.md", "# Other\n")
    proc = _run_assert(pack)
    assert _unresolved_refs(proc) == set()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_reference_check_ignores_non_page_paths(tmp_path: Path) -> None:
    """Container paths and files the customer creates are out of scope.

    Checking them would be almost all false positives, so the gate says only
    that every PAGE a shipped page points at is in the pack. This test pins
    that limit so a later change cannot widen it by accident.
    """
    pack = _make_pack(tmp_path)
    _page(pack, "docs/GUIDE.md",
          "Edit `workspaces/my_station/config.yaml`, read "
          "`results/docked_poses/T/T_screening_results.csv`, "
          "check `/app/.docking_pro_build_mode`.\n")
    proc = _run_assert(pack)
    assert _unresolved_refs(proc) == set()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_a_pack_with_no_pages_at_all_is_not_a_silent_pass(tmp_path: Path) -> None:
    """A reference gate over zero pages would read as "all references resolve"."""
    pack = _make_pack(tmp_path)
    (pack / "CUSTOMER_INSTALL.md").unlink()
    proc = _run_assert(pack)
    assert "holds no .md page at all" in proc.stderr
    assert proc.returncode != 0


def test_reference_check_ignores_a_runs_own_markdown_output(tmp_path: Path) -> None:
    """VALIDATION.md names `summary.md` and `screening_summary.md`; IQOQ_RUNBOOK.md
    names `workspaces/_compliance/iqoq/iqoq_report_latest.md`. All three are
    files a run writes, named correctly, and none will ever be in a pack.
    """
    pack = _make_pack(tmp_path)
    _page(pack, "docs/GUIDE.md",
          "Each run writes `results.csv` and `summary.md`, plus "
          "`screening_summary.md`, and the report at "
          "`workspaces/_compliance/iqoq/iqoq_report_latest.md`.\n")
    proc = _run_assert(pack)
    assert _unresolved_refs(proc) == set()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_reference_check_still_flags_a_lowercase_page_given_as_a_path(
    tmp_path: Path,
) -> None:
    """The bare-lowercase exclusion is by name only. A '/' makes it a pack path
    whatever its case, so the gap documented in the script is narrow: only a
    bare lowercase name with no path and no link escapes.
    """
    pack = _make_pack(tmp_path)
    _page(pack, "docs/GUIDE.md", "See `docs/getting-started.md` and `summary.md`.\n")
    proc = _run_assert(pack)
    assert _unresolved_refs(proc) == {
        ("docs/GUIDE.md", "name", "docs/getting-started.md"),
    }
    assert proc.returncode != 0


@pytest.mark.skipif(not _release_packs(), reason="no release/docking-pro-*-v* packs present")
@pytest.mark.parametrize("pack", _release_packs(), ids=lambda p: p.name)
def test_live_pack_pages_resolve_inside_the_pack(pack: Path) -> None:
    proc = _run_assert(pack)
    assert _unresolved_refs(proc) == set(), (
        "pages in this pack reference pages it does not hold; either ship the "
        "page (scripts/update-customer.sh docs=()) or name it in prose"
    )


def test_vendor_playbook_is_not_in_any_tier_docs_array() -> None:
    """BETA_SUPPORT.md is the vendor's rollout and triage playbook.

    It told the reader which labs to ship to and in what order, carried a
    "Vendor triage template" addressed at whoever receives the customer's
    report, linked four vendor-only pages including VENDOR_LICENSE_KEYS.md
    (vendor-only on purpose, BETA-SEC-001), and closed by telling the reader not
    to ship a vendor doc in a customer pack -- from inside a customer pack. Its
    customer-facing half is in pack-root CUSTOMER_INSTALL.md under "Support".
    """
    text = (REPO_ROOT / "scripts" / "update-customer.sh").read_text(encoding="utf-8")
    assert "    BETA_SUPPORT.md\n" not in text
    assert (REPO_ROOT / "docs" / "BETA_SUPPORT.md").is_file(), (
        "the page is still the vendor's own playbook; it is not shipped, not deleted"
    )
    assert (REPO_ROOT / "docs" / "VENDOR_RELEASE.md").is_file()
    assert "    VENDOR_RELEASE.md\n" not in text


def test_validation_page_ships_because_shipped_pages_send_readers_to_it() -> None:
    """VALIDATION_CHECKLIST.md is what CUSTOMER_INSTALL.md offers a reader who
    asks whether to trust a score, and it sent them to VALIDATION.md for the
    measured accuracy; SCIENTIFIC_LIMITATIONS.md tells them to read its
    per-target numbers before quoting an enrichment figure. Both shipped and it
    did not.
    """
    text = (REPO_ROOT / "scripts" / "update-customer.sh").read_text(encoding="utf-8")
    assert "    VALIDATION.md\n" in text
    checklist = (REPO_ROOT / "docs" / "VALIDATION_CHECKLIST.md").read_text(encoding="utf-8")
    assert "[VALIDATION.md](VALIDATION.md)" in checklist


# ── The tier-scoped exemption ────────────────────────────────────────────────
# An all-tier page may NAME a page that only a higher tier ships, provided the
# sentence says which pack carries it: "docs/BENCHMARK_PACK.md, included with
# the Pro pack" tells an Academic reader the page exists and is not theirs,
# which is not a dead end. CUSTOMER_INSTALL.md used that convention for
# ENTERPRISE_SHARED_LAB_CHECKLIST.md before this gate existed. An exemption is
# the one way a reference gate turns false-green, so each of these asserts a
# way it must still go red.


def test_tier_scoped_page_named_with_its_pack_resolves(tmp_path: Path) -> None:
    pack = _make_pack(tmp_path)
    _page(pack, "docs/GUIDE.md",
          "See `docs/BENCHMARK_PACK.md`, included with the Pro pack.\n")
    proc = _run_assert(pack)
    assert _unresolved_refs(proc) == set()
    assert proc.returncode == 0


def test_tier_scoped_page_named_with_no_pack_is_still_a_dead_end(tmp_path: Path) -> None:
    """The exemption is the sentence, not the filename."""
    pack = _make_pack(tmp_path)
    _page(pack, "docs/GUIDE.md", "See `docs/BENCHMARK_PACK.md` for details.\n")
    proc = _run_assert(pack)
    assert _unresolved_refs(proc) == {
        ("docs/GUIDE.md", "name", "docs/BENCHMARK_PACK.md")}
    assert proc.returncode == 1


def test_a_page_no_tier_ships_is_not_excused_by_a_tier_word(tmp_path: Path) -> None:
    """BETA_SUPPORT.md and VENDOR_RELEASE.md are in no docs=() array at all."""
    pack = _make_pack(tmp_path)
    _page(pack, "docs/GUIDE.md",
          "See `docs/BETA_SUPPORT.md`, included with the Pro pack.\n"
          "Also `docs/VENDOR_RELEASE.md` for Enterprise vendors.\n")
    proc = _run_assert(pack)
    assert _unresolved_refs(proc) == {
        ("docs/GUIDE.md", "name", "docs/BETA_SUPPORT.md"),
        ("docs/GUIDE.md", "name", "docs/VENDOR_RELEASE.md"),
    }
    assert proc.returncode == 1


def test_the_tier_word_window_is_two_lines_not_the_whole_page(tmp_path: Path) -> None:
    """A page mentioning Pro anywhere must not excuse every pointer on it."""
    pack = _make_pack(tmp_path)
    _page(pack, "docs/NEAR.md", "See `docs/SSO_SETUP.md`\nincluded with the Enterprise pack.\n")
    _page(pack, "docs/FAR.md", "See `docs/SSO_SETUP.md`\nfor details\nabout the Enterprise pack.\n")
    proc = _run_assert(pack)
    assert _unresolved_refs(proc) == {("docs/FAR.md", "name", "docs/SSO_SETUP.md")}
    assert proc.returncode == 1


def test_a_vendor_decision_record_resolves_when_named_as_the_vendors(tmp_path: Path) -> None:
    pack = _make_pack(tmp_path)
    _page(pack, "docs/GUIDE.md",
          "See the note `docs/decisions/POSE_VALIDITY_POSEBUSTERS.md`\n"
          "in the vendor's repository.\n")
    proc = _run_assert(pack)
    assert _unresolved_refs(proc) == set()
    assert proc.returncode == 0
