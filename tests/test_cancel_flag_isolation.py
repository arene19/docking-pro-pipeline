"""The process-wide cancel flag must not leak between tests.

Six test files call ``request_cancel()`` and nothing reset the flag between
tests, so whatever ran next saw ``is_cancelled()`` return True. The symptom was
order-dependent: ``tests/test_covalent_engine.py`` passed 10/10 on its own and
lost five tests in a full run, which made the audit's full-suite baseline
disagree by five names between two checkouts of the same commit.
"""

from __future__ import annotations

from docking_pro.pipeline.cancel import check_cancelled, is_cancelled, request_cancel


def test_a_cancel_requested_here_does_not_reach_the_next_test() -> None:
    """Leaves the flag set deliberately. The autouse fixture must clear it, so
    the test below passes — the name ordering keeps these two adjacent."""
    request_cancel()
    assert is_cancelled()


def test_b_starts_with_no_pending_cancel() -> None:
    assert not is_cancelled(), (
        "the cancel flag leaked from the previous test; the _reset_cancel_flag "
        "fixture in tests/conftest.py is what keeps the suite order-independent"
    )
    check_cancelled()  # must not raise


def test_covalent_engine_imports_without_the_vina_package(monkeypatch) -> None:
    """The suite's answer must not depend on an optional native package.

    ``covalent_engine`` imported ``vina`` at module level, so wherever the
    package is absent the module — and every test importing it — failed to load.
    The audit's full-suite baselines for commit 9e884a7 differed between two
    checkouts for exactly this reason: one reported ten collected tests and five
    failures, the other a single collection error.
    """
    import builtins
    import importlib
    import sys

    real_import = builtins.__import__

    def _no_vina(name, *args, **kwargs):
        if name == "vina" or name.startswith("vina."):
            raise ImportError("simulated: vina is not installed")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _no_vina)
    monkeypatch.delitem(sys.modules, "docking_pro.pipeline.covalent_engine", raising=False)
    monkeypatch.delitem(sys.modules, "vina", raising=False)

    module = importlib.import_module("docking_pro.pipeline.covalent_engine")
    assert module.Vina is None, "the import must degrade, not raise"
    assert callable(module.virtual_screening_covalent)
