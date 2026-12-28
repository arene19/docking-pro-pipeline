"""Text a lab's install compares byte for byte must not depend on the checkout.

update-from-pack keeps a lab's config/ files and writes the pack's copy beside
any that differ. A pack built from a Windows checkout (core.autocrlf=true)
carried CRLF YAML, so an unedited config/default.yaml was reported as changed
(docs/validation/2026-12-28/install_update_e2e.md, finding 4). .gitattributes
pins these to LF in every checkout; this test keeps the pin from being lost.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _rules() -> dict[str, str]:
    rules: dict[str, str] = {}
    for line in (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            pattern, _, attrs = line.partition(" ")
            rules[pattern] = attrs.strip()
    return rules


def test_yaml_and_config_are_pinned_to_lf() -> None:
    rules = _rules()
    for pattern in ("*.yaml", "*.yml", "config/**"):
        assert pattern in rules, f".gitattributes does not pin {pattern}"
        assert "eol=lf" in rules[pattern], f"{pattern} is not eol=lf"


def test_the_shipped_config_is_lf_in_this_checkout() -> None:
    for path in [*(ROOT / "config").rglob("*.yaml"), ROOT / "docker-compose.customer.yml"]:
        assert b"\r\n" not in path.read_bytes(), f"{path.relative_to(ROOT)} has CRLF line endings"
