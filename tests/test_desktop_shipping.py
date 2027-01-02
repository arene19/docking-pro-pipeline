"""Three desktop-packaging invariants that nothing checked, each from a merged PR.

Found by the verification pass of 2027-01-02
(``docs/reviews/VERIFICATION-66-ITEMS-2027-01-02.md``), which looked for a test
covering every merged PR whose body recorded no verification and found none for
these three. All three fail at a lab's machine rather than in a build: a blank
window, a stale icon, an old splash page. None of them fails loudly.

* **#70** moved ``index.html``, ``quit.html`` and ``settings.html`` into
  ``desktop/ui/`` and pointed ``frontendDist`` there. Tauri resolves
  ``WebviewUrl::App("quit.html")`` inside that directory at runtime, so a page
  that is renamed or left behind gives an empty window, not a build error.
* **#93** added ``cargo clean --release -p <crate>`` to both desktop build
  scripts, because Cargo does not rebuild the crate when only an embedded icon
  or shell page changed, so a build shipped the previous one. The clean names
  the crate; rename the crate in ``Cargo.toml`` and the clean silently stops
  matching.
* **#95** gives every icon version its own file name, because Windows caches a
  shortcut's picture by path. The name must follow the icon's **contents**: a
  tag taken from anything else stops busting the cache, with no error anywhere.

These read the files rather than running them. Running them would need Windows
with a desktop session (#95), a Rust toolchain (#93) and a built bundle (#70);
the rules leg has none of those, so a test that needed them would skip in
exactly the place it is meant to guard.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DESKTOP = REPO / "desktop"
TAURI = DESKTOP / "src-tauri"
SHORTCUTS = REPO / "scripts" / "sync-shortcuts.ps1"
BUILDS = (REPO / "scripts" / "build-desktop-windows.ps1",
          REPO / "scripts" / "build-desktop-linux.sh")

APP_PAGE = re.compile(r'WebviewUrl::App\("([^"]+)"')
# [package] name = "..." -- the first `name` after [package], not [lib]'s or [[bin]]'s.
PACKAGE_NAME = re.compile(r'^\[package\]$.*?^name\s*=\s*"([^"]+)"', re.M | re.S)
# The build, however it is spelled: `npm run tauri build` on Windows, `"${TAURI}" build`
# on Linux. Comment lines are dropped first so prose about the crate's build script does
# not read as the build itself.
BUILD_LINE = re.compile(r'^(?![ \t]*#).*(?:tauri|cargo).*\bbuild\b.*$', re.M | re.I)


def frontend_dir() -> Path:
    """Where Tauri looks for the shell pages, resolved the way Tauri resolves it."""
    config = json.loads((TAURI / "tauri.conf.json").read_text(encoding="utf-8"))
    return (TAURI / config["build"]["frontendDist"]).resolve()


def test_every_shell_page_the_app_opens_exists_where_tauri_looks_for_it() -> None:
    where = frontend_dir()
    assert where.is_dir(), f"frontendDist points at {where}, which is not a directory"

    lib = (TAURI / "src" / "lib.rs").read_text(encoding="utf-8")
    pages = sorted({*APP_PAGE.findall(lib), "index.html"})
    assert len(pages) >= 3, (
        f"found only {pages} in lib.rs; the regex is broken, not the code")

    missing = [p for p in pages if not (where / p).is_file()]
    assert missing == [], f"{missing} are opened by lib.rs but are not in {where}"

    # CONTROL: the same existence check must be able to say no.
    assert not (where / "no-such-page.html").is_file()


def test_both_desktop_builds_clean_the_crate_they_are_about_to_build() -> None:
    cargo_toml = (TAURI / "Cargo.toml").read_text(encoding="utf-8")
    match = PACKAGE_NAME.search(cargo_toml)
    assert match, "no [package] name in desktop/src-tauri/Cargo.toml"
    crate = match.group(1)
    assert crate and " " not in crate, crate

    for script in BUILDS:
        text = script.read_text(encoding="utf-8")
        clean = text.find(f"cargo clean --release -p {crate}")
        assert clean >= 0, (
            f"{script.name} does not clean {crate!r} before building it, so a changed icon "
            "or shell page can be left out of the bundle")
        builds = [m for m in BUILD_LINE.finditer(text) if "clean" not in m.group(0)]
        assert builds, f"{script.name} never builds; this test is aimed at the wrong file"
        assert clean < builds[0].start(), (
            f"{script.name} cleans after it builds: {builds[0].group(0).strip()!r}")

    # CONTROL: the probe must come back empty for a crate that is not cleaned.
    for script in BUILDS:
        assert "cargo clean --release -p no-such-crate" not in script.read_text(encoding="utf-8")


def test_the_shortcut_icon_file_name_follows_the_icon_contents() -> None:
    text = SHORTCUTS.read_text(encoding="utf-8")

    # The tag is a hash of the icon the shortcuts are given, not of anything else.
    source = re.search(r'^\$ico\s*=\s*(.+)$', text, re.M)
    assert source, "sync-shortcuts.ps1 no longer has an $ico to hash"
    assert re.search(r'\$tag\s*=\s*\(Get-FileHash[^)]*-LiteralPath \$ico\)', text), (
        "the versioned name is no longer derived from the icon file's own bytes, so a new "
        "icon reuses the old file name and Windows keeps showing the cached picture")

    # The name carries the tag, and the shortcut is pointed at that name.
    assert re.search(r'\$versioned\s*=\s*Join-Path \$iconDir "arene-\$tag\.ico"', text), text[:0]
    assert "$lnk.IconLocation = \"$versioned,0\"" in text, (
        "the shortcut is not pointed at the versioned copy")
    assert '$lnk.IconLocation = "$ico' not in text, (
        "the shortcut points at the unversioned icon, which is the cache bug #95 fixed")
