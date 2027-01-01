"""The webhook pair: what `.env.example` promises against what the boot check does.

PR 345 made `DOCKING_PRO_WEBHOOK_URL` reach the container for the first time, so a
check that had never been reachable on the shipped pack became reachable:
``enforce_production_deploy()`` refuses to start an Enterprise production deploy
that has the URL set and no signing secret (N-008 — never send unsigned events).
`.env.example` meanwhile called the secret "Optional HMAC secret", which is how a
lab sets a URL, restarts, and gets a container that will not come up with the
reason only in `docker compose logs` (tier-fix review, 2026-12-31).

This pins the pair together: if the refusal is ever relaxed, or the wording ever
goes back to optional, one half of this file fails.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.licensing.license_manager import (
    ProductionDeployError,
    enforce_production_deploy,
    generate_license_key,
)
from docking_pro.licensing.tier_manager import ProductTier
from license_test_keys import install_test_keypair

ROOT = Path(__file__).resolve().parents[1]


def _enterprise_production(monkeypatch) -> None:
    """A licensed Enterprise customer pack: the only deploy the check applies to.

    The key has to verify, or ``enforce_production_deploy`` returns at the
    unlicensed-key branch and never reaches the webhook pair at all.
    """
    install_test_keypair(monkeypatch)
    key = generate_license_key(ProductTier.ENTERPRISE)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_USE_PREBUILT", "true")
    # Everything else an Enterprise production deploy insists on, so the webhook
    # pair is the only variable between the two tests below.
    monkeypatch.setenv("DOCKING_PRO_AUDIT_HMAC_KEY", "a" * 48)
    monkeypatch.delenv("DOCKING_PRO_SSO_ENABLED", raising=False)
    monkeypatch.delenv("DOCKING_PRO_ALLOW_UNVERIFIED_LICENSE", raising=False)


def test_a_url_without_a_secret_still_stops_an_enterprise_boot(monkeypatch) -> None:
    _enterprise_production(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_WEBHOOK_URL", "https://hooks.example.test/abc")
    monkeypatch.delenv("DOCKING_PRO_WEBHOOK_SECRET", raising=False)
    with pytest.raises(ProductionDeployError) as refused:
        enforce_production_deploy()
    assert "DOCKING_PRO_WEBHOOK_SECRET" in str(refused.value)


def test_the_same_boot_is_fine_with_both_or_neither(monkeypatch) -> None:
    """The control: the refusal is about the pair, not about webhooks existing."""
    _enterprise_production(monkeypatch)
    monkeypatch.delenv("DOCKING_PRO_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("DOCKING_PRO_WEBHOOK_SECRET", raising=False)
    enforce_production_deploy()

    monkeypatch.setenv("DOCKING_PRO_WEBHOOK_URL", "https://hooks.example.test/abc")
    monkeypatch.setenv("DOCKING_PRO_WEBHOOK_SECRET", "x" * 32)
    enforce_production_deploy()


def test_env_example_does_not_call_the_secret_optional() -> None:
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    block = text.split("--- Enterprise job notifications", 1)[1].split("\n\n", 1)[0]
    assert "DOCKING_PRO_WEBHOOK_SECRET" in block, "the webhook block moved; re-aim this test"
    assert "Optional HMAC secret" not in block, (
        ".env.example calls the signing secret optional again; the container refuses "
        "to start without it when the URL is set (N-008)"
    )
    assert "REQUIRED" in block and "refuses to" in block


def test_the_install_doc_warns_about_the_pair() -> None:
    text = (ROOT / "CUSTOMER_INSTALL.md").read_text(encoding="utf-8")
    assert "set both or neither" in text, (
        "CUSTOMER_INSTALL.md lists the webhook settings as pass-through without saying "
        "that a URL on its own stops the boot"
    )
