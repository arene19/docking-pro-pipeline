"""One place for the mark that says a rendered pose failed its physical checks.

``limitations.py`` promises that a failing pose is "MARKED, never removed or
reordered, on every surface that renders it". That promise was kept by the
detailed PDF, the figures and ChimeraX, and broken by the medchem pack, which
rendered a clashing pose as the top hit with nothing to say so (review of
PR #103, found 2026-12-28). The glyph lived as a private helper inside
``pdf_export``; it lives here now so a new surface has one obvious thing to
call, and ``tests/test_pose_mark_surfaces.py`` holds every renderer to it.
"""

from __future__ import annotations

from typing import Any

POSE_MARK_LEGEND = (
    "A ligand marked {glyph} has a top-ranked pose that FAILED a physical check "
    "(clash, geometry, stereochemistry or box containment). It is kept and ranked "
    "where its score put it, and it is not a reliable binding mode."
)


def pose_validity_glyph(row: Any) -> str:
    """The glyph for a hit-table ligand name, empty when the pose passed or was not checked.

    A blank ``Pose_Valid`` is deliberately not marked: unchecked is not failed, and
    ``limitations.py`` says so in those words.
    """
    from docking_pro.pipeline.pose_validity import (
        POSE_INVALID_FIGURE_GLYPH,
        POSE_VALIDITY_CHECKS_COLUMN,
        PoseValidity,
        decode_checks,
    )

    checks = decode_checks(row.get(POSE_VALIDITY_CHECKS_COLUMN))
    if not checks:
        return ""
    return POSE_INVALID_FIGURE_GLYPH if PoseValidity(checks=checks).valid is False else ""


def pose_mark_legend() -> str:
    """The sentence that explains the glyph, for a surface that has just used it."""
    from docking_pro.pipeline.pose_validity import POSE_INVALID_FIGURE_GLYPH

    return POSE_MARK_LEGEND.format(glyph=POSE_INVALID_FIGURE_GLYPH)
