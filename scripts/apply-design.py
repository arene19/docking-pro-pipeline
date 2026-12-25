#!/usr/bin/env python3
"""Regenerate every design file from design/tokens.json.

design/tokens.json is the one place the look of Arene Docking is set: colours,
fonts, corner radii and the icon. This script writes it out to everything
that needs it:

  web/src/tokens.css                       web app (React)
  desktop/ui/tokens.css                    desktop shell pages (splash, quit, settings)
  src/docking_pro/export/design_tokens.py  PDF report colours
  desktop/src-tauri/icons/*, web/public/favicon.png   app icons (needs Pillow)

Usage:
  python scripts/apply-design.py            regenerate everything
  python scripts/apply-design.py --check    exit 1 if a generated text file is stale
  python scripts/apply-design.py --no-icons skip the icon step

It only writes files. To rebuild and install the result everywhere, run
scripts/apply-ui-everywhere.ps1 (Windows) instead.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOKENS = ROOT / "design" / "tokens.json"

WEB_CSS = ROOT / "web" / "src" / "tokens.css"
DESKTOP_CSS = ROOT / "desktop" / "ui" / "tokens.css"
PDF_PY = ROOT / "src" / "docking_pro" / "export" / "design_tokens.py"
TAURI_ICONS = ROOT / "desktop" / "src-tauri" / "icons"
FAVICON = ROOT / "web" / "public" / "favicon.png"

HEADER = "GENERATED from design/tokens.json by scripts/apply-design.py. Do not edit; edit the tokens."

REQUIRED_COLORS = (
    "ink", "muted", "bg", "surface", "border", "border-strong", "hover", "field",
    "accent", "accent-hover", "on-accent",
    "danger", "danger-text", "danger-bg", "danger-border", "good-text", "good-bg",
    "warn-text", "warn-bg", "warn-border", "code-bg", "code-text",
)


def load_tokens() -> dict:
    data = json.loads(TOKENS.read_text(encoding="utf-8"))
    colors = data.get("color", {})
    missing = [name for name in REQUIRED_COLORS if name not in colors]
    if missing:
        raise SystemExit(f"design/tokens.json is missing colours: {', '.join(missing)}")
    for name, value in colors.items():
        hex_to_rgb(value, name)
    return data


def hex_to_rgb(value: str, name: str = "") -> tuple[int, int, int]:
    text = value.strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    if len(text) != 6:
        raise SystemExit(f"colour {name!r} must be #rrggbb, got {value!r}")
    try:
        return tuple(int(text[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        raise SystemExit(f"colour {name!r} must be #rrggbb, got {value!r}") from None


def css(tokens: dict) -> str:
    colors = tokens["color"]
    r, g, b = hex_to_rgb(colors["accent"])
    lines = [f"/* {HEADER} */", ":root {"]
    for name, value in colors.items():
        lines.append(f"  --{name}: {value.lower()};")
    lines.append(f"  --accent-soft: rgba({r}, {g}, {b}, 0.09);")
    font = tokens.get("font", {})
    lines.append(f"  --sans: {font.get('sans', 'system-ui, sans-serif')};")
    lines.append(f"  --mono: {font.get('mono', 'ui-monospace, monospace')};")
    lines.append(f"  --base-size: {font.get('base-size', '15px')};")
    for name, value in tokens.get("radius", {}).items():
        lines.append(f"  --radius-{name}: {value};")
    lines.append("}")
    return "\n".join(lines) + "\n"


def pdf_module(tokens: dict) -> str:
    colors = tokens["color"]
    body = [f'"""{HEADER}"""', "", "from __future__ import annotations", "", "COLORS: dict[str, tuple[int, int, int]] = {"]
    for name, value in colors.items():
        body.append(f'    "{name}": {hex_to_rgb(value, name)},')
    body += [
        "}",
        "",
        "# The PDF report's text colour and table rule colour.",
        'INK_RGB = COLORS["ink"]',
        'RULE_RGB = COLORS["border-strong"]',
        'ACCENT_RGB = COLORS["accent"]',
        'MUTED_RGB = COLORS["muted"]',
        'WARN_RGB = COLORS["warn-text"]',
        "",
    ]
    return "\n".join(body)


def text_outputs(tokens: dict) -> dict[Path, str]:
    sheet = css(tokens)
    return {WEB_CSS: sheet, DESKTOP_CSS: sheet, PDF_PY: pdf_module(tokens)}


def write_icons(tokens: dict) -> None:
    try:
        from PIL import Image
    except ImportError:
        print("[apply-design] Pillow not installed: icons NOT regenerated (pip install Pillow)")
        return
    generator = tokens.get("icon-generator")
    if generator:
        # The icon is drawn from the token colours; redraw it so colour edits reach it.
        import runpy

        runpy.run_path(str(ROOT / generator), run_name="__main__")
    source_path = ROOT / tokens.get("icon", "design/icon.png")
    if not source_path.is_file():
        raise SystemExit(f"icon file not found: {source_path}")
    img = Image.open(source_path).convert("RGBA")
    side = min(img.size)
    left, top = (img.width - side) // 2, (img.height - side) // 2
    img = img.crop((left, top, left + side, top + side))

    TAURI_ICONS.mkdir(parents=True, exist_ok=True)
    for name, size in [("32x32.png", 32), ("128x128.png", 128), ("128x128@2x.png", 256), ("icon.png", 512)]:
        img.resize((size, size), Image.Resampling.LANCZOS).save(TAURI_ICONS / name, format="PNG", optimize=True)
    ico_sizes = [16, 24, 32, 48, 64, 128, 256]
    frames = [img.resize((s, s), Image.Resampling.LANCZOS) for s in ico_sizes]
    frames[-1].save(TAURI_ICONS / "icon.ico", format="ICO", sizes=[(s, s) for s in ico_sizes], append_images=frames[:-1])

    FAVICON.parent.mkdir(parents=True, exist_ok=True)
    img.resize((64, 64), Image.Resampling.LANCZOS).save(FAVICON, format="PNG", optimize=True)
    print(f"[apply-design] icons: {TAURI_ICONS.relative_to(ROOT)}, {FAVICON.relative_to(ROOT)}")


def _same(path: Path, text: str) -> bool:
    """True if path already holds text. Line endings are ignored: Windows checkouts get CRLF."""
    if not path.is_file():
        return False
    return path.read_text(encoding="utf-8").replace("\r\n", "\n") == text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="exit 1 if a generated text file is out of date")
    parser.add_argument("--no-icons", action="store_true", help="skip regenerating icons")
    args = parser.parse_args(argv)

    tokens = load_tokens()
    outputs = text_outputs(tokens)

    if args.check:
        stale = [p for p, text in outputs.items() if not _same(p, text)]
        for path in stale:
            print(f"[apply-design] stale: {path.relative_to(ROOT)}")
        if stale:
            print("[apply-design] run: python scripts/apply-design.py")
            return 1
        print("[apply-design] generated files match design/tokens.json")
        return 0

    for path, text in outputs.items():
        if _same(path, text):
            continue  # unchanged (ignoring line endings): leave the file alone
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"[apply-design] wrote {path.relative_to(ROOT)}")
    if not args.no_icons:
        write_icons(tokens)
    return 0


if __name__ == "__main__":
    sys.exit(main())
