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
