"""Pytest configuration for Arene Docking."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))


def pytest_configure(config: pytest.Config) -> None:
    """Register optional markers (P12-007) even when unused in a given run."""
    config.addinivalue_line("markers", "docker: tests that require Docker")
    config.addinivalue_line("markers", "gpu: tests that require a GPU / GNINA CUDA stack")
    config.addinivalue_line("markers", "aws: tests that hit live AWS (not default CI)")
    config.addinivalue_line("markers", "integration: broader integration / smoke tests")


def _production_deploy_cause() -> str:
    """Name what made ``is_production_deploy()`` True, for the guard's message."""
    import os

    from docking_pro.licensing import license_manager

    for marker in license_manager._build_mode_marker_paths():
        try:
            if marker.is_file() and marker.read_text(encoding="utf-8").strip().lower() == "customer":
                return f"build marker {marker}"
        except (OSError, ValueError):
            # Same catch as ``_is_customer_build``: the marker is read as UTF-8
            # and ``read_text`` raises ``UnicodeDecodeError`` -- a ``ValueError``
            # -- on bytes that are not. This helper only runs once the guard has
            # already fired, and an unreadable marker is now one of the things
            # that fires it, so catching only ``OSError`` here would replace the
            # guard's explanation with a traceback in exactly the new case.
            continue
    unreadable = license_manager.build_marker_unreadable()
    if unreadable:
        return f"unreadable build marker {', '.join(unreadable)}"
    for var in ("DOCKING_PRO_DEPLOY", "DOCKING_PRO_USE_PREBUILT"):
        if os.environ.get(var, "").strip():
            return f"{var}={os.environ[var].strip()}"
    return "unknown"


def _arm_development_licence_issuer() -> None:
    """Let ``DOCKING_PRO_TIER=pro`` in a test mean "this test holds a Pro licence".

    ``DOCKING_PRO_TIER`` grants nothing by itself any more, anywhere. About 220
    tests set it inside the test body, after every fixture has run, so no fixture
    could translate it into a key; the translation happens where the tier is read.
    This arms an in-process issuer that mints a real Ed25519 key for the requested
    tier with a keypair generated for this session, and the production verifier
    checks it like any vendor key. ``tests/`` is not in the shipped image, so a
    customer pack has no caller for this. Tests that need "no licence at all" use
    the ``no_development_licence`` fixture.
    """
    from license_test_keys import arm_development_issuer

    arm_development_issuer()


@pytest.fixture
def no_development_licence():
    """Disarm the session's licence issuer for one test, so env alone is tested."""
    from docking_pro.licensing import license_manager as lm

    saved = (lm._DEV_LICENSE_ISSUER, lm._DEV_LICENSE_PUBLIC_KEY_B64)
    lm.disarm_development_licence_issuer()
    yield
    lm._DEV_LICENSE_ISSUER, lm._DEV_LICENSE_PUBLIC_KEY_B64 = saved


def pytest_sessionstart(session: pytest.Session) -> None:
    """Refuse to run the suite as a customer production deployment.

    Run in the image with the tree mounted anywhere but ``/app`` and the image's
    own build marker stays visible, so ``is_production_deploy()`` is True for
    every test: the tier env var is refused without a signed key and the API
    fixtures raise ``ProductionDeployError``. That produced a fictitious ~382
    failures on main that stood for a day and was used as a baseline.

    This checks ``is_production_deploy()`` itself, deliberately not the project
    root or the tier: with ``DOCKING_PRO_ROOT`` pointed at the mount the marker
    is still found (its lookup ignores the env var by design, see
    ``_build_mode_marker_paths``), so a root assertion passes during exactly the
    fault it exists to catch, and the mis-mount sets the marker, not the tier.

    It runs once, against the real environment, before collection. Tests that
    simulate a production deploy do so with ``monkeypatch`` inside the test and
    are unaffected.

    One opt-in, and only one: ``DOCKING_PRO_TESTS_AGAINST_CUSTOMER_IMAGE=1``,
    set by ``scripts/smoke-test-image.sh`` alone. That release gate runs a
    pytest subset inside a customer image with only ``tests/`` mounted, where
    ``is_production_deploy()`` is legitimately True (the image's own marker);
    those modules neutralise the marker per test. A mis-mount never sets the
    variable, so the fault this guard exists for is still caught.
    """
    import os

    from docking_pro.licensing.license_manager import is_production_deploy

    _arm_development_licence_issuer()
    if os.environ.get("DOCKING_PRO_TESTS_AGAINST_CUSTOMER_IMAGE", "").strip() == "1":
        return
    if is_production_deploy():
        raise pytest.UsageError(
            "test suite is running as a customer production deployment "
            f"(is_production_deploy() is True: {_production_deploy_cause()}); the usual cause "
            "is mounting the tree somewhere other than /app in the container — "
            "mount it with -v <tree>:/app -w /app"
        )


@pytest.fixture(autouse=True)
def _reset_cancel_flag():
    """A cancel requested by one test must not leak into the next.

    ``request_cancel()`` sets a process-wide ``threading.Event`` that nothing
    resets between tests, and six test files call it. Whatever ran next then saw
    ``is_cancelled()`` return True and died with ``PipelineCancelledError``, so
    the outcome depended on collection order: ``tests/test_covalent_engine.py``
    passes 10/10 on its own and loses five tests in a full run. That made the
    full-suite failure set order-dependent, which is exactly what the audit's
    baseline comparisons rest on — two checkouts of the same commit disagreed by
    those five names.

    Cleared before as well as after: a leak from an earlier session-scoped
    fixture would otherwise reach the first test that runs. ``clear_cancel()``
    touches only the scope bound to the caller, which outside a job or batch
    scope is the process default — the one ``request_cancel()`` sets. Job and
    batch scopes are context-managed and unwind with their own ``with`` blocks.
    """
    from docking_pro.pipeline.cancel import clear_cancel

    clear_cancel()
    yield
    clear_cancel()


@pytest.fixture(autouse=True)
def _reset_active_station():
    """A station set by one test must not leak into the next (P3-019).

    ``set_active_station`` writes both the ContextVar and ``DOCKING_PRO_STATION``
    directly, so a test that sets a station without clearing it leaves both
    behind for the rest of the session — ``monkeypatch`` does not manage either.
    That used to be invisible: the env var took precedence, so the next test's
    own ``monkeypatch.setenv`` overrode the leak. Now that the ContextVar wins,
    a leaked station would shadow the next test's env var instead, so clear both
    after every test. This fixture is set up first and therefore torn down last,
    after ``monkeypatch`` has already undone the test's own env changes.
    """
    yield
    from docking_pro.paths import get_active_station, set_active_station

    if get_active_station() is not None:
        set_active_station(None)


@pytest.fixture
def tmp_station(tmp_path, monkeypatch):
    """Create an isolated station under a temporary DOCKING_PRO_ROOT (P12-007)."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station
    from docking_pro.workspace.manager import create_station, delete_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station(None)
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    default_yaml = ROOT / "config" / "default.yaml"
    if default_yaml.is_file():
        (tmp_path / "config" / "default.yaml").write_text(
            default_yaml.read_text(encoding="utf-8"), encoding="utf-8"
        )
    station_id = create_station("TmpStation")
    set_active_station(station_id)
    yield station_id, tmp_path
    set_active_station(None)
    delete_station(station_id)
    clear_paths_cache()
