"""The job-redaction default must not switch off when Enterprise is downgraded.

``DOCKING_PRO_API_REDACT_JOBS`` unset means "redact SMILES and server paths in
job responses wherever per-user identity is enforced". ``_api_redact_enabled``
used to read that from ``api_rbac_active()``, which follows the *tier*, so an
install that minted per-user keys under Enterprise and then dropped to Pro (or
whose key stopped verifying) went back to returning every submitted SMILES and
every server path to its authenticated users, while per-user identity (#140,
#160) was still being enforced on the same requests.

Shipped Enterprise packs set the variable to ``1`` explicitly
(``scripts/assert-customer-pack.sh``), so this is the path of an install where
it is unset. Needs ``fcntl`` (``api/server.py`` imports the job store): run it
in the image, not on the Windows host.
"""

from __future__ import annotations

import pytest

from test_api_identity_survives_license_lapse import (
    REFUSED,
    SHARED_KEY,
    VALID,
    _downgrade_to_pro,
    _enterprise_pack,
)

ENV = "DOCKING_PRO_API_REDACT_JOBS"


@pytest.fixture(autouse=True)
def _no_baked_build_marker(monkeypatch):
    from docking_pro.licensing import license_manager

    monkeypatch.setattr(license_manager, "_build_mode_marker_paths", lambda: ())
    monkeypatch.delenv(ENV, raising=False)


def _install(monkeypatch, tmp_path, licence: str) -> None:
    _enterprise_pack(monkeypatch, tmp_path, expiry=REFUSED if licence == "lapsed" else VALID)
    if licence == "pro":
        _downgrade_to_pro(monkeypatch)


@pytest.mark.parametrize("licence", ["enterprise", "pro", "lapsed"])
def test_unset_redaction_follows_enforced_identity_not_the_tier(monkeypatch, tmp_path, licence):
    from docking_pro.api import auth
    from docking_pro.api.server import _api_redact_enabled

    _install(monkeypatch, tmp_path, licence)
    assert auth.api_identity_enforced() is True, "premise: per-user identity is enforced"
    assert auth.api_rbac_active() is (licence == "enterprise"), "premise: the tier is what changed"

    assert _api_redact_enabled() is True


@pytest.mark.parametrize("licence", ["enterprise", "pro", "lapsed"])
def test_an_explicit_setting_still_wins_over_the_default(monkeypatch, tmp_path, licence):
    from docking_pro.api.server import _api_redact_enabled

    _install(monkeypatch, tmp_path, licence)

    monkeypatch.setenv(ENV, "0")
    assert _api_redact_enabled() is False
    monkeypatch.setenv(ENV, "1")
    assert _api_redact_enabled() is True


@pytest.mark.parametrize("tier", ["academic", "pro"])
def test_an_install_with_no_per_user_keys_still_does_not_redact_by_default(
    monkeypatch, tmp_path, tier
):
    """Control: no keys, nothing enforced, so the default is unchanged (off)."""
    from docking_pro.api import auth
    from docking_pro.api.server import _api_redact_enabled

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_SSO_ENABLED", raising=False)
    monkeypatch.setenv("DOCKING_PRO_API_KEY", SHARED_KEY)
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    assert auth.api_identity_enforced() is False, "premise: this install enforces nothing"

    assert _api_redact_enabled() is False
