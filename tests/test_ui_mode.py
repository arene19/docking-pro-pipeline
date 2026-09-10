"""Tests for DOCKING_PRO_UI mode helper."""

from __future__ import annotations


def test_resolve_ui_mode_default(monkeypatch) -> None:
    from docking_pro.ui_mode import resolve_ui_mode

    monkeypatch.delenv("DOCKING_PRO_UI", raising=False)
    assert resolve_ui_mode() == "react"


def test_resolve_ui_mode_react(monkeypatch) -> None:
    from docking_pro.ui_mode import resolve_ui_mode, ui_app_url

    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_REACT_DEV", "1")
    assert resolve_ui_mode() == "react"
    assert "5173" in ui_app_url(react_dev=True)


def test_resolve_ui_mode_streamlit(monkeypatch) -> None:
    from docking_pro.ui_mode import resolve_ui_mode, ui_app_url

    monkeypatch.setenv("DOCKING_PRO_UI", "streamlit")
    assert resolve_ui_mode() == "streamlit"
    assert "8501" in ui_app_url()


def test_resolve_ui_mode_invalid_falls_back(monkeypatch) -> None:
    from docking_pro.ui_mode import resolve_ui_mode

    monkeypatch.setenv("DOCKING_PRO_UI", "flutter")
    assert resolve_ui_mode() == "react"
