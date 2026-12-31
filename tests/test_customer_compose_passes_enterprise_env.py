"""The Enterprise settings a pack ``.env`` can carry must reach the container (tier test F3).

The documents for e-signature, webhooks, SCIM, retention, ELN and seat quotas tell a lab to
put ``DOCKING_PRO_ESIGN_REAUTH_SECRET``, ``DOCKING_PRO_WEBHOOK_*``, ``DOCKING_PRO_SCIM_TOKEN``,
``DOCKING_PRO_RETENTION_DAYS``, ``DOCKING_PRO_ELN_ENABLED`` ... in ``.env`` -- and the app's
own error message says "add it to ``.env``". Docker Compose reads ``.env`` only to substitute
``${NAME:-}`` references, so a name the service's ``environment:`` list does not mention
never reaches the API. The shipped compose forwarded none of them: e-signature answered 400,
webhooks were skipped with a log line, SCIM stayed disabled, retention stayed at its default.

This file holds the three places together, in the manner of
``test_customer_compose_passes_product_env.py``:

  * each customer compose file passes every name as ``NAME=${NAME:-}`` (an empty default);
  * the names are checked against the *source* of the Enterprise modules, so a setting added
    there and forgotten here fails this file instead of being dropped in silence -- every
    ``"DOCKING_PRO_*"`` literal those modules own is either passed or listed with the reason
    it is not;
  * an empty string behaves exactly like an unset variable in the readers, which is what
    makes the empty default safe for an Academic or Pro pack whose ``.env`` never mentions them.

``scripts/wsl/serve.sh`` mirrors the compose list; its parity tests live in
``test_wsl_serve_parity.py`` and fail if the two sides drift.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from test_customer_compose_passes_product_env import COMPOSE_FILES, ROOT, passed_with_default

# What an Enterprise lab can put in the pack .env and have the container see.
ENTERPRISE_NAMES = frozenset(
    {
        "DOCKING_PRO_ESIGN_REAUTH_SECRET",
        "DOCKING_PRO_WEBHOOK_URL",
        "DOCKING_PRO_WEBHOOK_SECRET",
        "DOCKING_PRO_WEBHOOK_ALLOWLIST",
        "DOCKING_PRO_SCIM_TOKEN",
        "DOCKING_PRO_SCIM_PATH_PREFIX",
        "DOCKING_PRO_SCIM_DEFAULT_ROLE",
        "DOCKING_PRO_RETENTION_DAYS",
        "DOCKING_PRO_AUDIT_EVENT_RETENTION_DAYS",
        "DOCKING_PRO_ELN_ENABLED",
        "DOCKING_PRO_ELN_MAX_LIGANDS",
        "DOCKING_PRO_BENCHLING_BASE_URL",
        "DOCKING_PRO_BENCHLING_API_KEY",
        "DOCKING_PRO_BENCHLING_SCHEMA_ID",
        "DOCKING_PRO_BENCHLING_ASSAY_ID",
        "DOCKING_PRO_BENCHLING_PROJECT_ID",
        "DOCKING_PRO_DOTMATICS_BASE_URL",
        "DOCKING_PRO_DOTMATICS_API_TOKEN",
        "DOCKING_PRO_DOTMATICS_USER",
        "DOCKING_PRO_DOTMATICS_PASSWORD",
        "DOCKING_PRO_DOTMATICS_STUDY_ID",
        "DOCKING_PRO_DOTMATICS_PROJECT_ID",
        "DOCKING_PRO_DOTMATICS_ENDPOINT_PATH",
        "DOCKING_PRO_DOTMATICS_FIELD_MAP",
        "DOCKING_PRO_CDD_BASE_URL",
        "DOCKING_PRO_CDD_API_KEY",
        "DOCKING_PRO_CDD_VAULT_ID",
        "DOCKING_PRO_CDD_PROTOCOL_ID",
        "DOCKING_PRO_CDD_READOUT_DEFINITION",
        "DOCKING_PRO_LICENSE_SEATS",
        "DOCKING_PRO_LICENSE_JOBS_PER_MONTH",
        "DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON",
        "DOCKING_PRO_FORCE_DOWNGRADE",
    }
)

# Names the Enterprise modules own that the container is deliberately NOT given from .env,
# each with the reason. A name listed here that the code stops reading, or that compose starts
# passing, fails: the list cannot go stale quietly.
NOT_PASSED = {
    **{
        name: (
            "cloud batch (AWS Batch / Slurm): needs a scheduler or AWS credentials that the pack "
            "container does not carry, so passing the queue or bucket name alone would offer a "
            "setting that cannot work (tier test 4.10, NOT RUN)"
        )
        for name in (
            "DOCKING_PRO_AWS_S3_BUCKET",
            "DOCKING_PRO_AWS_S3_PREFIX",
            "DOCKING_PRO_AWS_BATCH_QUEUE",
            "DOCKING_PRO_AWS_BATCH_JOB_DEFINITION",
            "DOCKING_PRO_AWS_FORWARD_LICENSE_KEY",
            "DOCKING_PRO_AWS_CLEANUP_INPUTS",
            "DOCKING_PRO_BATCH_S3_PREFIX",
            "DOCKING_PRO_CLOUD_BACKEND",
            "DOCKING_PRO_CLOUD_OUT",
            "DOCKING_PRO_LICENSE_SECRET_ARN",
            "DOCKING_PRO_REQUIRE_RESULTS_UPLOAD",
            "DOCKING_PRO_REQUIRE_AUDIT_ANCHOR",
        )
    },
    "DOCKING_PRO_USER": "a display label for run manifests, not an Enterprise setting; the docs say not to rely on it",
    "DOCKING_PRO_STATION": "set per command by the CLI helpers, never from a pack .env",
    "DOCKING_PRO_USE_PREBUILT": "read on the host to choose the compose file; the container's mode is the literal DOCKING_PRO_DEPLOY=customer",
    "DOCKING_PRO_DEPLOY": "compose writes it literally as `customer`; a .env value must not move it",
    "DOCKING_PRO_PURGE_PAID_ARTIFACTS": (
        "a destructive support switch (after a downgrade it quarantines and then removes paid-tier "
        "artifacts); deliberately not offered from a pack .env"
    ),
}

# Source that owns the Enterprise settings: every whole-string "DOCKING_PRO_*" constant in it.
ENTERPRISE_SOURCES = (
    "src/docking_pro/integrations",
    "src/docking_pro/identity_gov",
    "src/docking_pro/compliance",
    "src/docking_pro/cloud",
    "src/docking_pro/api/scim_router.py",
    "src/docking_pro/licensing/tier_manager.py",
)

_WHOLE_STRING = re.compile(r'"(DOCKING_PRO_[A-Z0-9_]+)"')


def names_in_source(text: str) -> set[str]:
    """Every ``"DOCKING_PRO_*"`` that is a whole string literal: a name used, not mentioned in prose."""
    return set(_WHOLE_STRING.findall(text))


def enterprise_source_names() -> set[str]:
    found: set[str] = set()
    for entry in ENTERPRISE_SOURCES:
        path = ROOT / entry
        assert path.exists(), f"{entry} moved; update ENTERPRISE_SOURCES"
        files = [path] if path.is_file() else sorted(path.rglob("*.py"))
        for file in files:
            found |= names_in_source(file.read_text(encoding="utf-8"))
    return found


def test_the_name_scan_finds_names_and_ignores_prose() -> None:
    sample = 'A = "DOCKING_PRO_ALPHA"\nmsg = "set DOCKING_PRO_BETA first"\nB = os.environ.get("DOCKING_PRO_GAMMA")\n'
    assert names_in_source(sample) == {"DOCKING_PRO_ALPHA", "DOCKING_PRO_GAMMA"}


def test_the_scan_sees_the_names_this_file_is_about() -> None:
    found = enterprise_source_names()
    # Control: names known to be read by each family the lab was told to set.
    assert {
        "DOCKING_PRO_ESIGN_REAUTH_SECRET",
        "DOCKING_PRO_WEBHOOK_SECRET",
        "DOCKING_PRO_SCIM_TOKEN",
        "DOCKING_PRO_RETENTION_DAYS",
        "DOCKING_PRO_ELN_ENABLED",
        "DOCKING_PRO_FORCE_DOWNGRADE",
    } <= found
    assert ENTERPRISE_NAMES <= found, f"no longer in the source: {sorted(ENTERPRISE_NAMES - found)}"


@pytest.mark.parametrize("compose", COMPOSE_FILES)
def test_compose_passes_every_enterprise_name_with_an_empty_default(compose: str) -> None:
    passed = passed_with_default(compose)
    assert passed["DOCKING_PRO_SSO_ENABLED"] == ""  # control: an empty default is read as ""
    assert passed["DOCKING_PRO_TIER"] != ""  # control: a non-empty one is not
    wrong = {name: passed.get(name, "<not passed>") for name in sorted(ENTERPRISE_NAMES) if passed.get(name) != ""}
    assert not wrong, (
        f"{compose}: these Enterprise settings must be passed as `- NAME=${{NAME:-}}` so a pack .env "
        f"can set them: {wrong}"
    )


@pytest.mark.parametrize("compose", COMPOSE_FILES)
def test_every_enterprise_setting_in_the_source_is_passed_or_exempt_for_a_stated_reason(compose: str) -> None:
    passed = passed_with_default(compose)
    owned = enterprise_source_names()
    unaccounted = sorted(n for n in owned if n not in passed and n not in NOT_PASSED)
    assert not unaccounted, (
        f"{compose}: the Enterprise modules read these, but the API service does not pass them from "
        f".env, so setting them there does nothing: {unaccounted}. Pass each as `- NAME=${{NAME:-}}` (and "
        "add it to ARENE_ALLOWLIST in scripts/wsl/serve.sh and to ENTERPRISE_NAMES here), or list it in "
        "NOT_PASSED with the reason it must not reach the container."
    )
    stale = sorted(n for n in NOT_PASSED if n not in owned or n in passed)
    assert not stale, f"NOT_PASSED lists names the source no longer reads or compose now passes: {stale}"
    assert not (ENTERPRISE_NAMES & set(NOT_PASSED))


def test_the_tripwire_can_fail() -> None:
    """A name the source reads and nobody listed is reported (not silently passed over)."""
    owned = names_in_source('X = "DOCKING_PRO_BRAND_NEW_SETTING"\nY = "DOCKING_PRO_SCIM_TOKEN"')
    passed = {name: "" for name in ENTERPRISE_NAMES}
    assert sorted(n for n in owned if n not in passed and n not in NOT_PASSED) == ["DOCKING_PRO_BRAND_NEW_SETTING"]


def test_the_wsl_launcher_allowlist_has_the_same_names() -> None:
    """``serve.sh`` mirrors compose; the detailed parity tests are in test_wsl_serve_parity.py."""
    text = (ROOT / "scripts" / "wsl" / "serve.sh").read_text(encoding="utf-8")
    lines = {line.strip() for line in text.splitlines()}
    assert "DOCKING_PRO_STATION_ZIP_MAX_MB=" in lines  # control: the allowlist is read line by line
    missing = sorted(n for n in ENTERPRISE_NAMES if f"{n}=" not in lines)
    assert not missing, f"scripts/wsl/serve.sh ARENE_ALLOWLIST lacks {missing}"


# --------------------------------------------- empty is the same as unset ----
def _readers_snapshot() -> dict[str, object]:
    from docking_pro.compliance import retention
    from docking_pro.compliance.pack import esign, retention_policy
    from docking_pro.identity_gov import entitlements, scim
    from docking_pro.integrations import webhooks
    from docking_pro.integrations.eln import config as eln_config
    from docking_pro.integrations.eln import payload as eln_payload
    from docking_pro.licensing.tier_manager import TierManager

    return {
        "esign": esign.esign_reauth_secret_configured(),
        "retention_days": retention.get_retention_days(),
        "audit_event_retention_days": retention_policy.get_audit_event_retention_days(),
        "scim": (scim.scim_enabled(), scim.scim_token(), scim.scim_base_path(), scim.scim_default_role()),
        "webhook": (
            webhooks.resolve_webhook_url(),
            webhooks.webhook_signing_secret(),
            webhooks._parse_webhook_allowlist(),
        ),
        "entitlements": entitlements.load_entitlements(),
        "eln_enabled": eln_config.resolve_enabled_connectors(),
        "eln_statuses": eln_config.list_connector_statuses(),
        "eln_max_ligands": eln_payload._max_ligands_from_env(),
        "tier": TierManager.resolve_tier(),
    }


def test_empty_values_behave_like_unset_variables(monkeypatch, tmp_path: Path) -> None:
    """Compose passes ``NAME=${NAME:-}``: an unset name arrives as "". That is only safe because
    every reader treats "" as not set; this is the test that says so."""
    from docking_pro.paths import clear_paths_cache

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    for name in sorted(ENTERPRISE_NAMES):
        monkeypatch.delenv(name, raising=False)
    unset = _readers_snapshot()
    for name in sorted(ENTERPRISE_NAMES):
        monkeypatch.setenv(name, "")
    empty = _readers_snapshot()
    assert empty == unset

    # Control: the same snapshot does move when the settings are really set.
    monkeypatch.setenv("DOCKING_PRO_SCIM_TOKEN", "t" * 16)
    monkeypatch.setenv("DOCKING_PRO_RETENTION_DAYS", "45")
    monkeypatch.setenv("DOCKING_PRO_ESIGN_REAUTH_SECRET", "pin")
    monkeypatch.setenv("DOCKING_PRO_ELN_ENABLED", "benchling")
    moved = _readers_snapshot()
    assert moved["scim"] != unset["scim"]
    assert moved["retention_days"] == 45
    assert moved["esign"] is True
    assert moved["eln_enabled"] == ["benchling"]
