"""The tier gate's behaviour when something goes wrong, and the enum it gates on.

Why this file exists
--------------------
``tests/test_license_manager.py`` and ``tests/test_tier_manager.py`` cover the
gate working: a valid key grants its tier, a forged one does not, the baked
build marker beats the env var.  What neither covers is the gate *failing* —
every path in ``licensing`` that swallows an exception or reads a file that
might not read.  The build marker is the whole of the H-06 defence, and it is a
file read inside a ``try``.

Two separate properties are checked here and they are not the same thing:

* **The documented contract.** ``_is_customer_build`` says in its own docstring
  that it "Returns False, and never raises".  It catches ``OSError`` only, so a
  marker whose bytes are not valid UTF-8 raises ``UnicodeDecodeError`` straight
  through it, through ``is_production_deploy()`` and out of
  ``TierManager.resolve_tier()`` — which every request and every pipeline run
  calls.  That is a contract violation, not a policy question.
* **The fail-closed policy.** A marker that exists but cannot be read is
  currently treated as no marker at all, which turns the tamper-resistant half
  of the gate off.  Whether that should instead be read as "customer build"
  is a decision; the test states the fail-closed side of it so the decision is
  visible rather than implicit.

The last two tests are about the ``Feature`` enum itself.  ``is_feature_enabled``
answers from two frozensets and returns ``False`` for anything in neither, so a
feature added to the enum and to no set is sold on the website and disabled on
every tier including Enterprise, silently.  Nothing asserted the partition.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from docking_pro.licensing import license_manager
from docking_pro.licensing.license_manager import is_production_deploy
from docking_pro.licensing.tier_manager import (
    _ENTERPRISE_FEATURES,
    _PRO_FEATURES,
    Feature,
    ProductTier,
    TierManager,
)
from docking_pro.paths import clear_paths_cache

REPO_ROOT = Path(__file__).resolve().parents[1]
TIER_DOC = REPO_ROOT / "docs" / "TIER_COMPARISON.md"


@pytest.fixture(autouse=True)
def _no_deploy_env(monkeypatch, tmp_path):
    """No runtime deploy hints, so only the marker can decide."""
    for var in (
        "DOCKING_PRO_DEPLOY",
        "DOCKING_PRO_USE_PREBUILT",
        "DOCKING_PRO_LICENSE_KEY",
        "DOCKING_PRO_LICENSE_SECRET",
        "DOCKING_PRO_LICENSE_PRIVATE_KEY",
        "DOCKING_PRO_FORCE_DOWNGRADE",
        "DOCKING_PRO_TIER",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    yield
    clear_paths_cache()


def _marker_at(monkeypatch, path: Path) -> Path:
    """Point the fixed marker lookup at *path* and nowhere else."""
    monkeypatch.setattr(license_manager, "_build_mode_marker_paths", lambda: (path,))
    return path


# ------------------------------------------------- the documented contract


def test_a_marker_whose_bytes_are_not_utf8_does_not_raise(monkeypatch, tmp_path) -> None:
    """KNOWN RED on main at 168b905.

    ``_is_customer_build`` catches ``OSError``.  ``Path.read_text(encoding="utf-8")``
    on bytes that are not valid UTF-8 raises ``UnicodeDecodeError``, which is a
    ``ValueError`` and is not caught, so it propagates out of
    ``is_production_deploy()`` — called by ``TierManager.resolve_tier()`` on
    every tier lookup, and by ``tests/conftest.py``'s own session guard.  The
    docstring of ``_is_customer_build`` states the opposite:

        Returns False, and never raises, for local/dev environments

    One stray byte in the marker an image bakes therefore takes the whole
    install down rather than resolving a tier, and nothing in the suite says so.
    """
    marker = _marker_at(monkeypatch, tmp_path / ".docking_pro_build_mode")
    marker.write_bytes(b"customer\xff\n")

    try:
        result = is_production_deploy()
    except Exception as exc:  # noqa: BLE001 - the point of the test is which one
        pytest.fail(
            f"is_production_deploy() raised {type(exc).__name__}: {exc}. "
            "_is_customer_build catches OSError, and a marker that is not valid "
            "UTF-8 raises UnicodeDecodeError past it, so every tier lookup on "
            "that install raises instead of resolving a tier."
        )

    assert isinstance(result, bool)


def test_a_marker_that_cannot_be_read_is_treated_as_a_customer_build(monkeypatch, tmp_path) -> None:
    """KNOWN RED on main at 168b905 — fail-closed policy, for decision.

    The build marker exists because ``DOCKING_PRO_DEPLOY`` lives in a compose
    file the customer owns (H-06).  A marker that is present but unreadable is
    currently indistinguishable from no marker, so the read failing is enough
    to put the install back in dev mode: ``DOCKING_PRO_TIER=enterprise`` is
    honoured with no key, and self-signed HMAC keys verify again.  That is the
    same end state as the 10#5 bypass the fixed marker paths closed.

    Failing closed means a marker that exists and does not read is read as
    "customer", which is also what makes the error visible.
    """
    marker = _marker_at(monkeypatch, tmp_path / ".docking_pro_build_mode")
    marker.write_text("customer\n", encoding="utf-8")
    real_read_text = Path.read_text

    def refusing_read_text(self, *args, **kwargs):
        if self == marker:
            raise PermissionError(13, "Permission denied", str(self))
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", refusing_read_text)

    assert is_production_deploy() is True, (
        "a build marker that exists and cannot be read turns production mode off, "
        "which re-enables env-var tier grants and self-signed HMAC keys"
    )


def test_resolve_tier_never_grants_a_paid_tier_when_verification_raises(monkeypatch) -> None:
    """A gate whose verifier blows up must not hand out Pro.

    ``resolve_tier`` calls ``verify_license`` with no guard of its own.  Raising
    is an acceptable answer — nothing was granted — and Academic is an
    acceptable answer; a paid tier is not, and this pins that rather than the
    particular one of the two.
    """
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", "whatever-the-customer-pasted")
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")

    def boom(_key: str):
        raise RuntimeError("the cryptography backend is unusable on this machine")

    monkeypatch.setattr(license_manager, "verify_license", boom)

    try:
        resolved: ProductTier | None = TierManager.resolve_tier()
    except Exception:
        # A crash grants nothing, which is the fail-closed outcome.
        resolved = None

    assert resolved in (None, ProductTier.ACADEMIC), (
        f"a license verifier that raised produced {resolved}"
    )


# ------------------------------------------------------- the Feature enum


def test_every_feature_belongs_to_exactly_one_tier_set() -> None:
    """A feature in neither set is disabled on every tier, Enterprise included.

    ``TierManager.is_feature_enabled`` tests ``_ENTERPRISE_FEATURES`` first,
    then ``_PRO_FEATURES``, then returns ``False``.  So a member added to the
    enum and forgotten in both sets is off everywhere — the customer-visible
    shape of that is a paid feature that never turns on — and a member put in
    both is Enterprise-only with a ``_PRO_FEATURES`` entry that reads as a
    promise and does nothing.  Neither is detectable from
    ``docs/TIER_COMPARISON.md``, which the existing doc test checks instead.
    """
    in_neither = sorted(
        f.value for f in Feature if f not in _PRO_FEATURES and f not in _ENTERPRISE_FEATURES
    )
    in_both = sorted(f.value for f in Feature if f in _PRO_FEATURES and f in _ENTERPRISE_FEATURES)

    assert not in_neither, f"Features gated to no tier at all (off on Enterprise too): {in_neither}"
    assert not in_both, f"Features in both tier sets (the Pro entry does nothing): {in_both}"


#: Enterprise-only capabilities and the text their row in the tier doc carries.
#: Only the seven, spelled out here rather than imported from the other doc
#: test, because this file checks a different thing about the same rows.
_ENTERPRISE_DOC_MARKERS: dict[Feature, str] = {
    Feature.CLOUD_BATCH: "cloud batch",
    Feature.AUDIT_TRAIL: "audit trail",
    Feature.WEBHOOK_NOTIFICATIONS: "webhook",
    Feature.TEAM_WORKSPACE: "team workspace",
    Feature.ELN_CONNECTORS: "eln/lims connectors",
    Feature.COMPLIANCE_PACK: "compliance & validation pack",
    Feature.IDENTITY_METERING: "identity & metering",
}

_ROW = re.compile(r"^\|(?P<capability>[^|]+)\|(?P<cells>.+)\|\s*$")

#: The two things a capability cell can be. Anything else is a limit value.
_TICK = {"✓"}
_DASH = {"—", "-", "–"}


def _capability_rows() -> list[tuple[str, list[str]]]:
    """``(capability, [academic, pro, enterprise])`` for each four-column row."""
    rows: list[tuple[str, list[str]]] = []
    for line in TIER_DOC.read_text(encoding="utf-8").splitlines():
        match = _ROW.match(line.strip())
        if not match:
            continue
        cells = [cell.strip() for cell in match.group("cells").split("|")]
        if len(cells) != 3:
            continue
        # Capability rows only. The doc also carries limit tables whose cells
        # are values ("Local, Slurm, AWS", "100 ligands"), and a row from one of
        # those matched by the same words would be read as a capability denied.
        if cells[2] not in _TICK and cells[2] not in _DASH:
            continue
        rows.append((match.group("capability").strip().lower(), cells))
    return rows


def test_the_doc_marks_enterprise_only_features_as_enterprise_only() -> None:
    """What ``test_enterprise_only_features_are_not_marked_pro_available`` says it does.

    That test's docstring promises a "sanity check that Pro/Enterprise-only
    distinction in the doc matches tier_manager", and its body asserts only that
    the marker appears *somewhere* in the file — the same assertion as
    ``test_every_gated_feature_is_documented`` right above it.  A row that moved
    an Enterprise capability's tick into the Pro column would pass both.  This
    reads the row.
    """
    rows = _capability_rows()
    assert rows, f"no capability rows parsed out of {TIER_DOC}"

    wrong: list[str] = []
    for feature, marker in _ENTERPRISE_DOC_MARKERS.items():
        matched = [(name, cells) for name, cells in rows if marker in name]
        if not matched:
            wrong.append(f"{feature.value}: no capability row naming {marker!r}")
            continue
        for name, cells in matched:
            academic, pro, enterprise = cells
            if "✓" in pro:
                wrong.append(f"{feature.value}: row {name!r} offers it to Pro ({pro!r})")
            if "✓" not in enterprise:
                wrong.append(f"{feature.value}: row {name!r} does not offer it to Enterprise")
            if "✓" in academic:
                wrong.append(f"{feature.value}: row {name!r} offers it to Academic ({academic!r})")

    assert not wrong, "docs/TIER_COMPARISON.md disagrees with _ENTERPRISE_FEATURES:\n" + "\n".join(wrong)
