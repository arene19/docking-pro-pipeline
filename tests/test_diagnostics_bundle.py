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


def _bundle(wsl_log_dir) -> str:
    from docking_pro.shared.diagnostics import build_diagnostics_bundle

    return build_diagnostics_bundle(
        tier_display="Academic", user_label="anonymous", version="1.0.4", wsl_log_dir=wsl_log_dir
    )


def test_wsl_install_adds_its_start_up_logs_redacted(tmp_path) -> None:
    """Plan step 4: what the desktop saw is in the same download, not a second one."""
    (tmp_path / "wsl-status.txt").write_text("WSL version: 2.6.3.0\n", encoding="utf-8")
    (tmp_path / "launch.log").write_text(
        "2026-12-29T19:30:12Z E1009 ref 7KQ-4F2: Port 8000 is in use\n"
        "DOCKING_PRO_API_KEY=abcdef\n"
        "E1024: C:\\Users\\Ada Lovelace\\AppData\\Arene does not exist\n",
        encoding="utf-8",
    )
    (tmp_path / "serve.log").write_text(
        "".join(f"line {i}\n" for i in range(80)) + "docking SMILES=CCO from /mnt/c/Users/ada/x\n",
        encoding="utf-8",
    )
    text = _bundle(tmp_path)
    assert "WSL version: 2.6.3.0" in text
    assert "E1009 ref 7KQ-4F2" in text
    assert "line 79" in text and "line 10\n" not in text
    for secret in ("abcdef", "CCO", "ada", "Lovelace"):
        assert secret not in text


def test_other_installs_have_no_wsl_section(tmp_path) -> None:
    assert "---" not in _bundle(tmp_path / "absent")
