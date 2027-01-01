"""Configuration problems a lab must meet on a screen, not in `docker logs`.

A customer pack is configured by editing `.env` and restarting, so a mistake in
it surfaces at boot. Some of those mistakes used to be answered by refusing to
start, which a lab owner meets as a dead page: the tier test recorded it for a
missing or mistyped licence key (rows 6.05, 6.06), and the webhook pair was the
same defect one door along — `DOCKING_PRO_WEBHOOK_URL` set with no
`DOCKING_PRO_WEBHOOK_SECRET` stopped the container from coming up at all.

The licence key now boots as Academic and explains itself; this module is the
same answer for the rest. The install comes up, the misconfigured feature stays
off on its own terms, and the reason travels to ``/ui/client-config`` and the
app's banner.

The startup log already carries these conditions: ``validate_deploy_secrets()``
warns about this one and ``server.py`` logs every warning it returns, so this
module adds a screen, not a second log line.

**This module never decides whether a feature runs.** Each feature still refuses
for itself, which is what keeps the control rather than the boot check: for
webhooks, ``integrations.webhooks._post_webhook`` refuses to send an unsigned
payload whenever ``webhook_signing_required()`` says so -- every production
deploy, and any install with ``DOCKING_PRO_WEBHOOK_URL`` set (N-008) -- with or
without this notice. What changes is that the lab can see why nothing arrived.
"""

from __future__ import annotations

import logging
import os
from typing import Any

WEBHOOK_URL_ENV = "DOCKING_PRO_WEBHOOK_URL"
WEBHOOK_SECRET_ENV = "DOCKING_PRO_WEBHOOK_SECRET"


def _webhook_secret_missing() -> dict[str, str] | None:
    """Webhooks configured without the signing secret delivery insists on."""
    if not os.environ.get(WEBHOOK_URL_ENV, "").strip():
        return None
    if os.environ.get(WEBHOOK_SECRET_ENV, "").strip():
        return None
    from docking_pro.licensing.tier_manager import Feature, get_tier_manager

    # On a tier without webhooks the URL does nothing at all, and the tier
    # banner already says so: a second notice would only add noise.
    if not get_tier_manager().is_feature_enabled(Feature.WEBHOOK_NOTIFICATIONS):
        return None
    return {
        "code": "webhook_secret_missing",
        "severity": "error",
        "message": (
            "Webhooks are configured but cannot be sent: DOCKING_PRO_WEBHOOK_URL is set "
            "and DOCKING_PRO_WEBHOOK_SECRET is empty, and an unsigned webhook is never "
            "sent. Runs finish and results are unaffected; no notification leaves this "
            "install. Add DOCKING_PRO_WEBHOOK_SECRET to the install folder's .env "
            "(openssl rand -hex 32), give your receiver the same value, and restart."
        ),
    }


#: Every check, in the order a notice should be read.
_CHECKS = (_webhook_secret_missing,)


def deploy_notices() -> list[dict[str, Any]]:
    """Config problems this install has right now, in a lab owner's words.

    Each entry carries ``code`` (stable, for tests and support), ``severity``
    (``error`` or ``warning``, as the banner reads it) and ``message``. Never
    raises and never contains a secret: a check that fails is not a reason to
    keep the app from starting, which is the whole point of the module.
    """
    notices: list[dict[str, Any]] = []
    for check in _CHECKS:
        try:
            notice = check()
        except Exception:  # noqa: BLE001 - a broken check must not break the boot
            logging.getLogger(__name__).warning(
                "Deploy notice check %s failed", getattr(check, "__name__", "?"), exc_info=True
            )
            continue
        if notice:
            notices.append(notice)
    return notices


