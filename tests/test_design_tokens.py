"""design/tokens.json is the one place the look is set; keep everything wired to it."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEX = re.compile(r"#[0-9a-fA-F]{3,8}\b")


def test_generated_files_match_tokens() -> None:
    """Edit design/tokens.json, then run scripts/apply-design.py; this fails if you forgot."""
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "apply-design.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_web_stylesheet_has_no_hard_coded_colours() -> None:
    """Colours in styles.css must come from tokens (var(--...)), so one edit reaches everything."""
    text = (ROOT / "web" / "src" / "styles.css").read_text(encoding="utf-8")
    assert HEX.findall(text) == []


def test_desktop_pages_use_tokens() -> None:
    for name in ("index.html", "quit.html", "settings.html"):
        text = (ROOT / "desktop" / "ui" / name).read_text(encoding="utf-8")
        assert 'href="tokens.css"' in text, name
        style = text.split("<style>", 1)[1].split("</style>", 1)[0]
        assert HEX.findall(style) == [], name


def test_pdf_colours_come_from_tokens() -> None:
    from docking_pro.export import design_tokens, pdf_export

    assert pdf_export._INK_RGB == design_tokens.INK_RGB
    assert pdf_export._RULE_RGB == design_tokens.RULE_RGB
