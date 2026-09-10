"""Tests for sidebar diagnostics bundle."""

from docking_pro.ui import app as ui_app


def test_build_diagnostics_bundle_contains_tier_and_version(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_IMAGE", "docking-pro:9.9.9")
    bundle = ui_app._build_diagnostics_bundle()
    assert "Tier:" in bundle
    assert "Version:" in bundle
    assert "Image:" in bundle
    assert "docking-pro:9.9.9" in bundle
