"""Tests for export timezone helpers."""

from __future__ import annotations

from datetime import datetime, timezone

from docking_pro.export.timezone_utils import export_filename_stamp, export_now, resolve_export_timezone


def test_streamlit_offset_maps_to_local_time() -> None:
    from docking_pro.export.timezone_utils import timezone_from_streamlit_offset

    # Browser UTC+2 reports timezone_offset=-120 (JS getTimezoneOffset convention).
    tz = timezone_from_streamlit_offset(-120)
    local = datetime(2026, 7, 7, 13, 45, tzinfo=timezone.utc).astimezone(tz)
    assert local.hour == 15
    assert local.minute == 45


def test_export_filename_stamp_uses_explicit_timezone() -> None:
    stamp = export_filename_stamp("Europe/Berlin")
    now = export_now("Europe/Berlin")
    assert stamp == now.strftime("%Y%m%d_%H%M")


def test_resolve_export_timezone_converts_utc_to_local() -> None:
    tz = resolve_export_timezone("Europe/Berlin")
    local = datetime(2026, 7, 7, 13, 45, 0, tzinfo=timezone.utc).astimezone(tz)
    assert local.hour == 15
    assert local.minute == 45
