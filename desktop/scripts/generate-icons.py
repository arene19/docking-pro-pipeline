#!/usr/bin/env python3
"""Generate Tauri icon set from the Arene Docking source artwork."""
from __future__ import annotations

from pathlib import Path

try:
    from PIL import Image
except ImportError as exc:
    raise SystemExit("Install Pillow: pip install Pillow") from exc

ROOT = Path(__file__).resolve().parents[1]
ICON_DIR = ROOT / "src-tauri" / "icons"
SOURCE_CANDIDATES = [
    ROOT / "assets" / "docking-pro-icon-source.png",
    ICON_DIR / "icon.png",
]


def _load_source() -> Image.Image:
    for candidate in SOURCE_CANDIDATES:
        if candidate.is_file():
            img = Image.open(candidate).convert("RGBA")
            side = min(img.size)
            left = (img.width - side) // 2
            top = (img.height - side) // 2
            return img.crop((left, top, left + side, top + side))
    raise FileNotFoundError(
        "No icon source found. Add desktop/assets/docking-pro-icon-source.png"
    )


def main() -> None:
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    source = _load_source()

    for name, size in [
        ("32x32.png", 32),
        ("128x128.png", 128),
        ("128x128@2x.png", 256),
        ("icon.png", 512),
    ]:
        resized = source.resize((size, size), Image.Resampling.LANCZOS)
        resized.save(ICON_DIR / name, format="PNG", optimize=True)

    ico_sizes = [16, 24, 32, 48, 64, 128, 256]
    frames = [source.resize((size, size), Image.Resampling.LANCZOS) for size in ico_sizes]
    frames[-1].save(
        ICON_DIR / "icon.ico",
        format="ICO",
        sizes=[(size, size) for size in ico_sizes],
        append_images=frames[:-1],
    )
    print(f"Generated Tauri icons in {ICON_DIR}")


if __name__ == "__main__":
    main()
