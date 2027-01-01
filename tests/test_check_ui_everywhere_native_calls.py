"""KNOWN-PROBLEMS #94: check-ui-everywhere.ps1 set $ErrorActionPreference = "Stop"
and redirected native stderr with ``2>$null``, which throws in Windows PowerShell 5.1
when the command writes to stderr. Every native call goes through Invoke-Native, the
one place that redirects."""

from pathlib import Path

SCRIPT = (Path(__file__).resolve().parents[1] / "scripts" / "check-ui-everywhere.ps1").read_text(
    encoding="utf-8"
)


def test_stderr_is_only_redirected_inside_the_helper() -> None:
    lines = [ln for ln in SCRIPT.splitlines() if "2>$null" in ln]
    assert len(lines) == 1 and "& $Block 2>$null" in lines[0], lines
