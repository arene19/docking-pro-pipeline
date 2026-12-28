"""Installation / operational qualification (IQ/OQ) kit.

Runnable checks and markdown reports for QA binders. Gate customer-facing
evidence zips on ``Feature.COMPLIANCE_PACK`` (see :mod:`evidence`).

This kit does **not** claim validated GxP / 21 CFR Part 11 status. Customers
still own CSV, protocol sign-off, and regulated-use validation.
"""

from __future__ import annotations

import argparse
import os
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from docking_pro.paths import get_project_root

CheckStatus = Literal["pass", "fail", "skip"]

_IQOQ_REL = ("workspaces", "_compliance", "iqoq")
_DISCLAIMER = (
    "Disclaimer: IQ/OQ results document installation and operational checks "
    "only. They do not constitute GxP validation, 21 CFR Part 11 compliance, "
    "or scientific validation of docking scores. See docs/SCIENTIFIC_LIMITATIONS.md."
)


@dataclass
class IqCheck:
    """One installation qualification check result."""

    id: str
    title: str
    status: CheckStatus
    detail: str
    evidence_path: str | None = None


@dataclass
class OqCheck:
    """One operational qualification check result."""

    id: str
    title: str
    status: CheckStatus
    detail: str
    evidence_path: str | None = None


def _check(
    cls: type[IqCheck] | type[OqCheck],
    check_id: str,
    title: str,
    status: CheckStatus,
    detail: str,
    evidence_path: str | Path | None = None,
) -> IqCheck | OqCheck:
    path = str(evidence_path) if evidence_path is not None else None
    return cls(id=check_id, title=title, status=status, detail=detail, evidence_path=path)


def iqoq_report_dir() -> Path:
    """Return ``<root>/workspaces/_compliance/iqoq``."""
    return get_project_root().joinpath(*_IQOQ_REL)


def _read_app_version() -> str:
    from docking_pro.compliance.audit_trail import _app_version

    return _app_version()


def _iq_version() -> IqCheck:
    try:
        version = _read_app_version()
        version_file = get_project_root() / "VERSION"
        if version_file.is_file() and version_file.read_text(encoding="utf-8").strip():
            return _check(
                IqCheck,
                "iq_version",
                "Application VERSION readable",
                "pass",
                f"VERSION={version}",
                evidence_path=version_file,
            )
        if version:
            return _check(
                IqCheck,
                "iq_version",
                "Application VERSION readable",
                "pass",
                f"Package __version__={version} (VERSION file absent under root)",
            )
        return _check(
            IqCheck,
            "iq_version",
            "Application VERSION readable",
            "fail",
            "Could not resolve application version",
        )
    except Exception as exc:  # noqa: BLE001 — IQ must not crash the suite
        return _check(
            IqCheck,
            "iq_version",
            "Application VERSION readable",
            "fail",
            f"Version check error: {exc}",
        )


def _iq_tier_license() -> IqCheck:
    """Certify the tier this install RUNS AS, naming the one it asks for beside it.

    Before this, the check read
    ``os.environ.get("DOCKING_PRO_TIER", "").strip() or get_tier_manager().tier.value``
    — the environment variable first, the resolved tier only as a fallback when
    the variable was empty. Since ``TierManager.resolve_tier()`` takes the tier
    from a verified signature alone, a customer deploy with
    ``DOCKING_PRO_TIER=enterprise`` and a key that is invalid, edited or in the
    retired HMAC format certified ``pass`` with ``tier='enterprise'`` while the
    install ran as Academic. Every shipped pack writes that variable into its
    ``.env``, so the variable almost always won.

    **This is pre-existing, not a regression introduced with the signature
    rule.** Before it the variable did grant a paid tier wherever
    ``is_production_deploy()`` was false, so reading it here was defensible.
    What changed is that the variable stopped granting anything, in every
    environment, and this check was not revisited with it. "The tier comes from
    a verified signature alone" is the sentence that would have told the next
    reader there was still something here to find.

    An IQ record is shown to an auditor, and one certifying ``tier='enterprise'``
    on a box running Academic is a false record. So the check reports **both**
    tiers and fails when the install claims MORE than it runs as. Reading the
    resolved tier alone was rejected deliberately: it would make the record agree
    with whatever the deploy claims, which is the same defect in different
    clothes. Claiming LESS is not a false record and passes — a lab with a
    verified Pro key and no ``DOCKING_PRO_TIER`` set is a paying customer, and
    the detail states the tier it actually runs as.
    """
    from docking_pro.licensing.license_manager import is_production_deploy, license_status
    from docking_pro.licensing.tier_manager import ProductTier

    status = license_status()
    # ``requested_tier`` is already normalised through the paid-tier aliases, so
    # ``biotech`` and ``premium`` arrive here as ``pro`` and cannot slip past a
    # membership test the way ``tier.lower() in {"pro", "enterprise"}`` let them.
    requested = str(status["requested_tier"])
    effective = str(status["effective_tier"])
    licensed = status["licensed_tier"]
    license_key = os.environ.get("DOCKING_PRO_LICENSE_KEY", "").strip()

    # Rank derived from ProductTier's declaration order, which is where that
    # order already lives. A tier added there ranks itself; a parallel dict here
    # would raise KeyError on it instead. If either name is somehow not a member
    # this reads False, so an unknown value cannot manufacture a failure against
    # a paying lab.
    order = [member.value for member in ProductTier]
    claims_more = (
        requested in order
        and effective in order
        and order.index(requested) > order.index(effective)
    )

    # What the deploy ASKED FOR, in the operator's own words. ``requested`` is
    # already normalised, and ``_requested_tier()`` maps both "unset" and
    # "unrecognised" onto "academic" -- so reporting it alone told an operator who
    # had typed DOCKING_PRO_TIER=entreprise that their pack "requests 'academic'",
    # which is what the product concluded and not what anyone wrote. A typo and a
    # deliberate Academic pack read identically, and the typo is the one that needs
    # saying. Derived from behaviour rather than from a copy of the alias table:
    # an unrecognised value is exactly one that normalises to academic while not
    # being academic.
    raw_tier = os.environ.get("DOCKING_PRO_TIER", "").strip()
    if not raw_tier:
        asked = "DOCKING_PRO_TIER is not set, so requests 'academic'"
    elif requested == ProductTier.ACADEMIC.value and raw_tier.lower() != requested:
        asked = (
            f"DOCKING_PRO_TIER={raw_tier!r} is not a tier this product recognises "
            f"and was treated as 'academic'"
        )
    elif raw_tier.lower() != requested:
        asked = f"requests {requested!r} (DOCKING_PRO_TIER={raw_tier!r})"
    else:
        asked = f"requests {requested!r}"

    # Every branch below says "requests <tier> ... runs as <tier>", in those words.
    # The phrasing is load-bearing: it is what an auditor reads and what
    # test_iqoq_tier_is_the_licensed_one.py asserts on. The fail branches first
    # said "requests tier='x'" while skip and pass said "requests 'x'", which the
    # tests caught on their first run -- a record whose wording changes with its
    # verdict cannot be searched for the verdicts.
    title = "Tier / license present (customer deploy)"
    if not is_production_deploy():
        return _check(
            IqCheck,
            "iq_tier_license",
            title,
            "skip",
            f"Not a customer/production deploy; {asked} "
            f"and this install runs as {effective!r} (license presence not required)",
        )
    if requested != ProductTier.ACADEMIC.value and not license_key:
        return _check(
            IqCheck,
            "iq_tier_license",
            title,
            "fail",
            f"Customer deploy {asked} but DOCKING_PRO_LICENSE_KEY is "
            f"unset, so this install runs as {effective!r}",
        )
    if claims_more:
        # Two different things make an install run lower than it asks for, and the
        # record must not describe one as the other. A deliberate downgrade of a
        # licence that DOES grant the tier is a local setting, not a licensing
        # failure -- saying "the licence does not grant it" on the same line as
        # "licensed tier 'enterprise'" contradicts itself, and an auditor reading
        # that cannot tell which half to believe.
        if status["state"] == "downgraded" and licensed is not None:
            why = (
                f"a valid {licensed!r} licence is installed, but "
                f"DOCKING_PRO_FORCE_DOWNGRADE is set, so this install runs as "
                f"{effective!r}. The licence grants {licensed!r}; this record cannot "
                f"certify a tier the install is not running."
            )
        elif licensed is not None:
            why = (
                f"the installed licence grants {licensed!r}, not {requested!r}: "
                f"licence state {status['state']!r}, reason {status['reason_code']!r}. "
                "The record cannot certify a tier the licence does not grant."
            )
        else:
            why = (
                f"no key verifies: licence state {status['state']!r}, reason "
                f"{status['reason_code']!r}. The record cannot certify a tier the "
                "licence does not grant."
            )
        return _check(
            IqCheck,
            "iq_tier_license",
            title,
            "fail",
            f"Customer deploy {asked} but this install runs as {effective!r} -- {why}",
        )
    detail = (
        f"Customer deploy; {asked}, this install runs as "
        f"{effective!r}; licensed tier={licensed!r}; "
        f"license_key={'set' if license_key else 'unset (academic ok)'}"
    )
    return _check(
        IqCheck,
        "iq_tier_license",
        title,
        "pass",
        detail,
    )


def _iq_audit_hmac_key() -> IqCheck:
    from docking_pro.licensing.license_manager import is_production_deploy

    raw = os.environ.get("DOCKING_PRO_AUDIT_HMAC_KEY", "").strip()
    if is_production_deploy():
        if raw:
            return _check(
                IqCheck,
                "iq_audit_hmac_key",
                "DOCKING_PRO_AUDIT_HMAC_KEY set (production)",
                "pass",
                "HMAC key is set for production/customer deploy",
            )
        return _check(
            IqCheck,
            "iq_audit_hmac_key",
            "DOCKING_PRO_AUDIT_HMAC_KEY set (production)",
            "fail",
            "DOCKING_PRO_AUDIT_HMAC_KEY must be set for production/customer deployments",
        )
    if raw:
        return _check(
            IqCheck,
            "iq_audit_hmac_key",
            "DOCKING_PRO_AUDIT_HMAC_KEY set (production)",
            "pass",
            "HMAC key is set (non-production environment)",
        )
    return _check(
        IqCheck,
        "iq_audit_hmac_key",
        "DOCKING_PRO_AUDIT_HMAC_KEY set (production)",
        "skip",
        "Non-production deploy; audit trail will use the built-in development HMAC key",
    )


def _iq_audit_round_trip() -> IqCheck:
    from docking_pro.compliance.audit_trail import _load_signed_envelope, write_audit_trail

    try:
        with tempfile.TemporaryDirectory(prefix="iqoq_audit_") as tmp:
            run_dir = Path(tmp) / "iq_audit_rt"
            run_dir.mkdir(parents=True, exist_ok=True)
            config = {
                "project_name": "IQOQ",
                "ligands": {"ethanol": "CCO"},
                "docking_params": {"random_seed": 1},
            }
            (run_dir / "config_snapshot.yaml").write_text("project_name: IQOQ\n", encoding="utf-8")
            out = write_audit_trail(run_dir, config, authenticated_user="iqoq-kit")
            record = _load_signed_envelope(out)
            return _check(
                IqCheck,
                "iq_audit_round_trip",
                "Audit write + verify round-trip",
                "pass",
                f"Signed audit.jsonl verified (run_id={record.get('run_id')})",
                evidence_path=out,
            )
    except Exception as exc:  # noqa: BLE001
        return _check(
            IqCheck,
            "iq_audit_round_trip",
            "Audit write + verify round-trip",
            "fail",
            f"Audit round-trip failed: {exc}",
        )


def _iq_retention_and_feature() -> IqCheck:
    from docking_pro.licensing.tier_manager import Feature, get_tier_manager

    try:
        import docking_pro.compliance.retention as retention_mod  # noqa: F401
        from docking_pro.compliance.pack import retention_policy as _rp  # noqa: F401

        enabled = get_tier_manager().is_feature_enabled(Feature.COMPLIANCE_PACK)
        return _check(
            IqCheck,
            "iq_retention_feature",
            "Retention importable; COMPLIANCE_PACK resolves",
            "pass",
            f"retention + retention_policy importable; Feature.COMPLIANCE_PACK={enabled}",
        )
    except Exception as exc:  # noqa: BLE001
        return _check(
            IqCheck,
            "iq_retention_feature",
            "Retention importable; COMPLIANCE_PACK resolves",
            "fail",
            f"Import/feature resolve failed: {exc}",
        )


def _iq_critical_packages() -> list[IqCheck]:
    """IQ for the packages the install cannot work without, and for one it can.

    The two are not graded the same way, and grading them the same way was a
    defect. RDKit is pinned in ``requirements.txt`` and ``requirements-docker.txt``
    and every ligand in the product goes through it: an install without RDKit
    cannot prepare a ligand, let alone dock one. Reporting that as ``skip`` made
    the report read ``pass=1 fail=0 skip=1`` and -- the part that matters --
    made ``iqoq --fail-on-fail`` exit 0, which is the machine-readable verdict a
    customer's install script gates on. An Installation Qualification that
    returns success for an installation that cannot run is the one thing it
    exists not to do.

    FastAPI is genuinely optional (the REST API is a Pro add-on and the unit-test
    environment does without it), so ``skip`` is the honest answer there and
    stays.

    PoseBusters is the third kind: pinned in ``requirements-docker.txt`` and
    deliberately **not** in ``requirements.txt``, because route B's whole premise
    is a Docker-free Windows install and PoseBusters is a heavyweight dependency.
    Shipping without it is a product decision, not a defect -- ``pose_validity``
    records ``None`` ("not checked"), never ``True``, when it is absent
    (``pose_validity.py:47``). What is not acceptable is the gap being
    discoverable only by noticing an absence in a results table, so IQ names it
    here. ``skip``, like FastAPI, with the consequence spelt out: the grade is a
    claim about consequence, not about presence.
    """
    checks: list[IqCheck] = []
    try:
        from rdkit import Chem  # noqa: F401

        checks.append(
            _check(
                IqCheck,
                "iq_rdkit",
                "RDKit importable",
                "pass",
                "rdkit.Chem imported successfully",
            )
        )
    except ImportError as exc:
        checks.append(
            _check(
                IqCheck,
                "iq_rdkit",
                "RDKit importable",
                "fail",
                "RDKit could not be imported, so this installation cannot prepare "
                "or dock a ligand. RDKit is a required dependency (pinned in "
                f"requirements.txt), not an optional one: {exc}",
            )
        )
    try:
        import fastapi  # noqa: F401

        checks.append(
            _check(
                IqCheck,
                "iq_fastapi",
                "FastAPI importable",
                "pass",
                "fastapi imported successfully",
            )
        )
    except ImportError as exc:
        checks.append(
            _check(
                IqCheck,
                "iq_fastapi",
                "FastAPI importable",
                "skip",
                "FastAPI not available; the Pro REST API will not start. This is "
                "a skip rather than a failure because the API is an optional "
                f"add-on and the desktop/UI install does not need it: {exc}",
            )
        )
    checks.append(_iq_posebusters())
    return checks


def _iq_posebusters() -> IqCheck:
    """IQ for PoseBusters, so a pose-validity gap is named at install time.

    Deliberately asks ``pose_validity.posebusters_available()`` rather than
    importing ``posebusters`` here: one answer about availability, from the module
    that acts on it. Two copies of an availability check is how a report comes to
    disagree with the pipeline it describes.
    """
    try:
        from docking_pro.pipeline.pose_validity import posebusters_available
    except Exception as exc:  # pragma: no cover - import of a first-party module
        return _check(
            IqCheck,
            "iq_posebusters",
            "PoseBusters pose validity available",
            "fail",
            "Could not determine whether PoseBusters is available, because "
            f"docking_pro.pipeline.pose_validity would not import: {exc}",
        )
    if posebusters_available():
        return _check(
            IqCheck,
            "iq_posebusters",
            "PoseBusters pose validity available",
            "pass",
            "posebusters imported successfully; pose validity will run the "
            "full PoseBusters battery.",
        )
    return _check(
        IqCheck,
        "iq_posebusters",
        "PoseBusters pose validity available",
        "skip",
        "PoseBusters is not installed, so this installation reports pose "
        "validity from the built-in geometry fallback only. The PoseBusters-only "
        "checks are recorded as \"not checked\" for every pose -- never as "
        "passing. This is a skip rather than a failure because posebusters==0.6.5 "
        "is pinned in requirements-docker.txt and intentionally omitted from "
        "requirements.txt: the Docker-free install ships without it by design. "
        "Install it if your workflow needs PoseBusters-grade pose filtering.",
    )


def run_iq_checks(*_args: Any, **_kwargs: Any) -> list[IqCheck]:
    """Run installation qualification checks and return structured results."""
    results: list[IqCheck] = [
        _iq_version(),
        _iq_tier_license(),
        _iq_audit_hmac_key(),
        _iq_audit_round_trip(),
        _iq_retention_and_feature(),
    ]
    results.extend(_iq_critical_packages())
    return results


_MINIMAL_PDB = """\
ATOM      1  N   ALA A   1      20.154  29.699  45.000  1.00 20.00           N  
ATOM      2  CA  ALA A   1      21.000  30.000  45.000  1.00 20.00           C  
ATOM      3  C   ALA A   1      22.000  29.500  45.000  1.00 20.00           C  
ATOM      4  O   ALA A   1      22.500  28.500  45.000  1.00 20.00           O  
END
"""


def _oq_dry_run_config() -> OqCheck:
    try:
        from docking_pro.pipeline.dry_run import validate_pipeline_config
    except Exception as exc:  # noqa: BLE001
        return _check(
            OqCheck,
            "oq_dry_run",
            "Dry-run config validation (fixture)",
            "skip",
            f"dry_run module unavailable: {exc}",
        )

    try:
        with tempfile.TemporaryDirectory(prefix="iqoq_dryrun_") as tmp:
            pdb_path = Path(tmp) / "iqoq_minimal.pdb"
            pdb_path.write_text(_MINIMAL_PDB, encoding="utf-8")
            config = {
                "project_name": "IQOQ-OQ",
                "ligands": {"ethanol": {"smiles": "CCO", "active": True}},
                "receptors": {
                    "IQOQ": {
                        "pdb_id": "XXXX",
                        "chain": "A",
                        "active": True,
                        "custom_pdb_path": str(pdb_path),
                        "force_center": [21.0, 30.0, 45.0],
                        "force_size": [20.0, 20.0, 20.0],
                    }
                },
                "docking_params": {"scoring_engine": "vina", "random_seed": 1},
                "workflow": {},
            }
            result = validate_pipeline_config(config, download_missing_pdb=False)
            if result.ok:
                return _check(
                    OqCheck,
                    "oq_dry_run",
                    "Dry-run config validation (fixture)",
                    "pass",
                    "Minimal fixture config validated (no PDB download, no docking)",
                    evidence_path=pdb_path,
                )
            return _check(
                OqCheck,
                "oq_dry_run",
                "Dry-run config validation (fixture)",
                "fail",
                f"Dry-run errors: {'; '.join(result.errors)}",
            )
    except ImportError as exc:
        return _check(
            OqCheck,
            "oq_dry_run",
            "Dry-run config validation (fixture)",
            "skip",
            f"Missing dependency for dry-run: {exc}",
        )
    except Exception as exc:  # noqa: BLE001
        return _check(
            OqCheck,
            "oq_dry_run",
            "Dry-run config validation (fixture)",
            "fail",
            f"Dry-run check error: {exc}",
        )


def _oq_audit_certificate() -> OqCheck:
    from docking_pro.compliance.audit_trail import (
        export_audit_certificate_bytes,
        write_audit_trail,
    )

    try:
        with tempfile.TemporaryDirectory(prefix="iqoq_cert_") as tmp:
            root = Path(tmp)
            run_id = "iqoq_oq_cert"
            run_dir = root / "runs" / run_id
            run_dir.mkdir(parents=True, exist_ok=True)
            config = {
                "project_name": "IQOQ-Cert",
                "ligands": {"ethanol": "CCO"},
                "docking_params": {"random_seed": 1},
            }
            (run_dir / "config_snapshot.yaml").write_text(
                "project_name: IQOQ-Cert\n", encoding="utf-8"
            )
            write_audit_trail(run_dir, config, authenticated_user="iqoq-kit")

            import docking_pro.compliance.audit_trail as audit_mod

            original_rel = audit_mod.rel
            try:
                audit_mod.rel = lambda *parts: root.joinpath(*parts)  # type: ignore[method-assign]
                cert = export_audit_certificate_bytes(run_id)
            finally:
                audit_mod.rel = original_rel  # type: ignore[method-assign]

            text = cert.decode("utf-8", errors="replace")
            if text.startswith("Audit certificate unavailable"):
                return _check(
                    OqCheck,
                    "oq_audit_certificate",
                    "Export audit certificate (synthetic)",
                    "fail",
                    text,
                )
            if "Arene Docking Audit Certificate" not in text:
                return _check(
                    OqCheck,
                    "oq_audit_certificate",
                    "Export audit certificate (synthetic)",
                    "fail",
                    "Certificate text missing expected header",
                )
            return _check(
                OqCheck,
                "oq_audit_certificate",
                "Export audit certificate (synthetic)",
                "pass",
                f"Certificate exported ({len(cert)} bytes)",
            )
    except Exception as exc:  # noqa: BLE001
        return _check(
            OqCheck,
            "oq_audit_certificate",
            "Export audit certificate (synthetic)",
            "fail",
            f"Certificate export failed: {exc}",
        )


def _oq_esign() -> OqCheck:
    try:
        from docking_pro.compliance.pack.esign import (
            SignatureMeaning,
            compute_artifact_sha256,
            create_esign_record,
            verify_esign_record,
        )
    except Exception as exc:  # noqa: BLE001
        return _check(
            OqCheck,
            "oq_esign",
            "Electronic signature create/verify",
            "skip",
            f"esign module unavailable: {exc}",
        )

    try:
        digest = compute_artifact_sha256(b"iqoq-oq-esign-fixture")
        record = create_esign_record(
            signer_user_id="iqoq@example.com",
            signer_display_name="IQOQ Kit",
            meaning=SignatureMeaning.REVIEWED,
            artifact_sha256=digest,
            artifact_kind="audit_certificate_text",
            run_id="iqoq_oq_esign",
        )
        verify_esign_record(record)
        return _check(
            OqCheck,
            "oq_esign",
            "Electronic signature create/verify",
            "pass",
            f"E-sign round-trip ok (meaning={record.meaning})",
        )
    except PermissionError as exc:
        return _check(
            OqCheck,
            "oq_esign",
            "Electronic signature create/verify",
            "skip",
            f"COMPLIANCE_PACK / AUDIT_TRAIL not enabled: {exc}",
        )
    except NotImplementedError as exc:
        return _check(
            OqCheck,
            "oq_esign",
            "Electronic signature create/verify",
            "skip",
            f"E-sign not implemented yet: {exc}",
        )
    except Exception as exc:  # noqa: BLE001
        return _check(
            OqCheck,
            "oq_esign",
            "Electronic signature create/verify",
            "fail",
            f"E-sign check failed: {exc}",
        )


def _oq_legal_hold() -> OqCheck:
    try:
        from docking_pro.compliance.pack.retention_policy import (
            clear_legal_hold,
            is_on_hold,
            set_legal_hold,
        )
        from docking_pro.compliance.retention import apply_retention_policy
    except Exception as exc:  # noqa: BLE001
        return _check(
            OqCheck,
            "oq_legal_hold",
            "Legal hold skip-purge",
            "skip",
            f"retention_policy unavailable: {exc}",
        )

    try:
        from docking_pro.workspace.manager import create_station

        station_id = create_station(f"iqoq_hold_{os.getpid()}")
        run_id = "iqoq_held_run"
        set_legal_hold(
            station_id,
            run_id,
            reason="IQOQ operational check",
            user_id="iqoq-kit",
        )
        if not is_on_hold(station_id, run_id):
            return _check(
                OqCheck,
                "oq_legal_hold",
                "Legal hold skip-purge",
                "fail",
                "set_legal_hold succeeded but is_on_hold returned False",
            )
        result = apply_retention_policy(
            1,
            station_id=station_id,
            run_ids=frozenset({run_id}),
            dry_run=True,
        )
        if run_id not in result.skipped_legal_hold:
            clear_legal_hold(station_id, run_id, user_id="iqoq-kit")
            return _check(
                OqCheck,
                "oq_legal_hold",
                "Legal hold skip-purge",
                "fail",
                f"Expected run in skipped_legal_hold; got {result.skipped_legal_hold!r}",
            )
        clear_legal_hold(station_id, run_id, user_id="iqoq-kit")
        return _check(
            OqCheck,
            "oq_legal_hold",
            "Legal hold skip-purge",
            "pass",
            f"Hold blocked purge preview for {station_id}/{run_id}",
        )
    except PermissionError as exc:
        return _check(
            OqCheck,
            "oq_legal_hold",
            "Legal hold skip-purge",
            "skip",
            f"COMPLIANCE_PACK not enabled: {exc}",
        )
    except NotImplementedError as exc:
        return _check(
            OqCheck,
            "oq_legal_hold",
            "Legal hold skip-purge",
            "skip",
            f"Legal hold not implemented yet: {exc}",
        )
    except Exception as exc:  # noqa: BLE001
        return _check(
            OqCheck,
            "oq_legal_hold",
            "Legal hold skip-purge",
            "fail",
            f"Legal hold check failed: {exc}",
        )


def run_oq_checks(*_args: Any, **_kwargs: Any) -> list[OqCheck]:
    """Run operational qualification checks and return structured results."""
    return [
        _oq_dry_run_config(),
        _oq_audit_certificate(),
        _oq_esign(),
        _oq_legal_hold(),
    ]


def _status_counts(checks: list[IqCheck] | list[OqCheck]) -> dict[str, int]:
    counts = {"pass": 0, "fail": 0, "skip": 0}
    for item in checks:
        counts[item.status] = counts.get(item.status, 0) + 1
    return counts


def render_iqoq_markdown(iq: list[IqCheck], oq: list[OqCheck]) -> str:
    """Render IQ + OQ results as markdown suitable for PDF conversion."""
    from docking_pro.licensing.tier_manager import get_tier_manager

    generated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    version = _read_app_version()
    tier = get_tier_manager().tier.value
    iq_counts = _status_counts(iq)
    oq_counts = _status_counts(oq)

    lines = [
        "# Arene Docking — Installation & Operational Qualification Report",
        "",
        f"- Generated (UTC): `{generated}`",
        f"- App version: `{version}`",
        f"- Tier: `{tier}`",
        f"- IQ summary: pass={iq_counts['pass']} fail={iq_counts['fail']} skip={iq_counts['skip']}",
        f"- OQ summary: pass={oq_counts['pass']} fail={oq_counts['fail']} skip={oq_counts['skip']}",
        "",
        f"> {_DISCLAIMER}",
        "",
        "## Installation Qualification (IQ)",
        "",
        "| ID | Title | Status | Detail |",
        "| --- | --- | --- | --- |",
    ]
    for item in iq:
        detail = item.detail.replace("|", "\\|").replace("\n", " ")
        lines.append(f"| `{item.id}` | {item.title} | **{item.status}** | {detail} |")

    lines.extend(
        [
            "",
            "## Operational Qualification (OQ)",
            "",
            "| ID | Title | Status | Detail |",
            "| --- | --- | --- | --- |",
        ]
    )
    for item in oq:
        detail = item.detail.replace("|", "\\|").replace("\n", " ")
        lines.append(f"| `{item.id}` | {item.title} | **{item.status}** | {detail} |")

    lines.extend(
        [
            "",
            "## Sign-off (customer QA)",
            "",
            "| Role | Name | Date | Signature |",
            "| --- | --- | --- | --- |",
            "| Executed by |  |  |  |",
            "| Reviewed by |  |  |  |",
            "| Approved by (QA) |  |  |  |",
            "",
            "_Print or export this markdown to PDF for the validation binder._",
            "",
        ]
    )
    return "\n".join(lines)


def write_iqoq_report(
    *,
    output_dir: Path | None = None,
    iq: list[IqCheck] | None = None,
    oq: list[OqCheck] | None = None,
) -> Path:
    """Run checks (unless provided), write markdown report, return report path."""
    iq_results = iq if iq is not None else run_iq_checks()
    oq_results = oq if oq is not None else run_oq_checks()
    markdown = render_iqoq_markdown(iq_results, oq_results)

    out_dir = output_dir or iqoq_report_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    report_path = out_dir / f"iqoq_report_{stamp}.md"
    report_path.write_text(markdown, encoding="utf-8")
    latest = out_dir / "iqoq_report_latest.md"
    latest.write_text(markdown, encoding="utf-8")

    summary_path = out_dir / f"iqoq_summary_{stamp}.json"
    summary_path.write_text(
        __import__("json").dumps(
            {
                "generated_at": stamp,
                "iq": [asdict(c) for c in iq_results],
                "oq": [asdict(c) for c in oq_results],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return report_path


def main(argv: list[str] | None = None) -> int:
    """CLI entry: run IQ/OQ and write report under workspaces/_compliance/iqoq/."""
    parser = argparse.ArgumentParser(
        description="Run Arene Docking Installation + Operational Qualification checks."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Override report directory (default: workspaces/_compliance/iqoq/)",
    )
    parser.add_argument(
        "--fail-on-fail",
        action="store_true",
        help="Exit non-zero if any check has status=fail",
    )
    args = parser.parse_args(argv)

    iq = run_iq_checks()
    oq = run_oq_checks()
    report_path = write_iqoq_report(output_dir=args.output_dir, iq=iq, oq=oq)
    print(f"IQ/OQ report written: {report_path}")
    print(f"Latest copy: {(args.output_dir or iqoq_report_dir()) / 'iqoq_report_latest.md'}")

    fails = [c for c in (*iq, *oq) if c.status == "fail"]
    if args.fail_on_fail and fails:
        for item in fails:
            print(f"FAIL {item.id}: {item.detail}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
