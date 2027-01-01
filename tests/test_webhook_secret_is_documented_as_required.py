"""The webhook pair: the boot, the notice, and what the two documents promise.

PR 345 made `DOCKING_PRO_WEBHOOK_URL` reach the container for the first time, so a
check that had never been reachable on the shipped pack became reachable:
``enforce_production_deploy()`` refused to start an Enterprise production deploy
that had the URL set and no signing secret. A lab met that as a container that
would not come up, with the reason only in `docker compose logs` — the dead page
the licence key used to give (tier test 6.05, 6.06). Owner's call, 2027-01-01:
boot, send nothing, and say so on screen.

N-008 is unchanged and is not what this file relaxes: ``_post_webhook`` refuses to
send an unsigned payload whenever ``webhook_signing_required()`` says so -- which
on a customer pack is always, since it is a production deploy -- and that is pinned in
``tests/test_webhooks.py`` and asserted here too, because it is the reason booting
is safe. What this file pins is the three halves that can drift apart — the boot
that must not raise, the notice that must say why, and the two documents that must
not call the secret optional again.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.licensing.license_manager import (
    enforce_production_deploy,
    generate_license_key,
)
from docking_pro.shared.deploy_notices import deploy_notices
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


def test_a_url_without_a_secret_boots_and_says_why(monkeypatch) -> None:
    """The dead page is gone, and the reason is in the payload the SPA reads."""
    _enterprise_production(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_WEBHOOK_URL", "https://hooks.example.test/abc")
    monkeypatch.delenv("DOCKING_PRO_WEBHOOK_SECRET", raising=False)

    enforce_production_deploy()  # no longer raises

    notices = deploy_notices()
    assert [n["code"] for n in notices] == ["webhook_secret_missing"]
    notice = notices[0]
    assert notice["severity"] == "error"
    assert "DOCKING_PRO_WEBHOOK_SECRET" in notice["message"]
    assert "openssl rand -hex 32" in notice["message"]
    # No secret value can reach a banner, even when one is set.
    monkeypatch.setenv("DOCKING_PRO_WEBHOOK_SECRET", "s3cret-value-not-for-the-screen")
    assert all("s3cret-value" not in n["message"] for n in deploy_notices())


def test_nothing_unsigned_is_sent_while_that_notice_stands(monkeypatch) -> None:
    """Why booting is safe: delivery refuses on its own, notice or no notice."""
    from docking_pro.integrations import webhooks

    _enterprise_production(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_WEBHOOK_URL", "https://hooks.example.test/abc")
    monkeypatch.delenv("DOCKING_PRO_WEBHOOK_SECRET", raising=False)
    assert webhooks.webhook_signing_required() is True
    assert webhooks.webhook_signing_secret() is None
    with pytest.raises(webhooks.WebhookDeliveryError, match="unsigned"):
        webhooks._post_webhook("https://hooks.example.test/abc", {"event": "run.completed"})


def test_no_notice_with_both_or_with_neither(monkeypatch) -> None:
    """The control: the notice is about the pair, not about webhooks existing."""
    _enterprise_production(monkeypatch)
    monkeypatch.delenv("DOCKING_PRO_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("DOCKING_PRO_WEBHOOK_SECRET", raising=False)
    enforce_production_deploy()
    assert deploy_notices() == []

    monkeypatch.setenv("DOCKING_PRO_WEBHOOK_URL", "https://hooks.example.test/abc")
    monkeypatch.setenv("DOCKING_PRO_WEBHOOK_SECRET", "x" * 32)
    enforce_production_deploy()
    assert deploy_notices() == []


def test_a_tier_without_webhooks_is_not_told_about_a_secret(monkeypatch) -> None:
    """Academic sets a URL: webhooks are not its feature, so the notice is noise."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_WEBHOOK_URL", "https://hooks.example.test/abc")
    monkeypatch.delenv("DOCKING_PRO_WEBHOOK_SECRET", raising=False)
    assert deploy_notices() == []


def test_env_example_does_not_call_the_secret_optional() -> None:
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    block = text.split("--- Enterprise job notifications", 1)[1].split("\n\n", 1)[0]
    assert "DOCKING_PRO_WEBHOOK_SECRET" in block, "the webhook block moved; re-aim this test"
    assert "Optional HMAC secret" not in block, (
        ".env.example calls the signing secret optional again; without it a configured "
        "webhook is never sent (N-008)"
    )
    assert "REQUIRED" in block and "never sent" in block


def test_the_install_doc_warns_about_the_pair() -> None:
    text = (ROOT / "CUSTOMER_INSTALL.md").read_text(encoding="utf-8")
    assert "set both or neither" in text, (
        "CUSTOMER_INSTALL.md lists the webhook settings as pass-through without saying "
        "that a URL on its own sends nothing"
    )
