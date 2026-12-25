"""GENERATED from design/tokens.json by scripts/apply-design.py. Do not edit; edit the tokens."""

from __future__ import annotations

COLORS: dict[str, tuple[int, int, int]] = {
    "ink": (28, 31, 30),
    "muted": (95, 100, 97),
    "bg": (247, 246, 243),
    "surface": (251, 250, 248),
    "border": (227, 225, 219),
    "border-strong": (212, 209, 201),
    "hover": (239, 237, 231),
    "field": (255, 255, 255),
    "accent": (31, 95, 74),
    "accent-hover": (23, 74, 57),
    "on-accent": (255, 255, 255),
    "danger": (163, 48, 31),
    "danger-text": (155, 44, 31),
    "danger-bg": (251, 238, 235),
    "danger-border": (239, 207, 200),
    "good-text": (46, 107, 69),
    "good-bg": (232, 242, 234),
    "warn-text": (107, 74, 12),
    "warn-bg": (251, 243, 226),
    "warn-border": (236, 217, 173),
    "code-bg": (35, 39, 38),
    "code-text": (228, 230, 227),
}

# The PDF report's text colour and table rule colour.
INK_RGB = COLORS["ink"]
RULE_RGB = COLORS["border-strong"]
ACCENT_RGB = COLORS["accent"]
MUTED_RGB = COLORS["muted"]
WARN_RGB = COLORS["warn-text"]
