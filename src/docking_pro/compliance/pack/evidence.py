"""Customer-facing compliance evidence bundle (zip).

Assembles IQ/OQ reports, pack docs, and an anonymized sample audit
certificate for QA binders. Generation requires ``Feature.COMPLIANCE_PACK``.
"""

from __future__ import annotations

import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.paths import get_project_root

from docking_pro.compliance.pack.iqoq import (
    iqoq_report_dir,
    render_iqoq_markdown,
    run_iq_checks,
    run_oq_checks,
    write_iqoq_report,
)


def _require_compliance_pack() -> None:
    if not get_tier_manager().is_feature_enabled(Feature.COMPLIANCE_PACK):
        raise PermissionError(
            "Evidence bundle requires Feature.COMPLIANCE_PACK "
            "(Enterprise Compliance & validation pack)."
        )


def _repo_docs_root() -> Path:
    """Prefer the source checkout docs/ even when DOCKING_PRO_ROOT is a temp workspace."""
    # Package lives at <repo>/src/docking_pro/compliance/pack/evidence.py → parents[4] = repo
    package_repo = Path(__file__).resolve().parents[4]
    if (package_repo / "docs" / "COMPLIANCE_PACK.md").is_file():
        return package_repo
    root = get_project_root()
    if (root / "docs" / "COMPLIANCE_PACK.md").is_file():
        return root
    return package_repo


def _anonymized_sample_certificate() -> str:
    """Return a synthetic, anonymized audit certificate text (no real SMILES/users)."""
    version_file = _repo_docs_root() / "VERSION"
    version = "unknown"
    if version_file.is_file():
        version = version_file.read_text(encoding="utf-8").strip() or "unknown"
    elif (get_project_root() / "VERSION").is_file():
        version = (get_project_root() / "VERSION").read_text(encoding="utf-8").strip() or "unknown"

    try:
        from docking_pro.compliance.audit_trail import (
            export_audit_certificate_bytes,
            write_audit_trail,
        )
        import tempfile

        with tempfile.TemporaryDirectory(prefix="evidence_cert_") as tmp:
            root = Path(tmp)
            run_id = "sample_anonymized"
            run_dir = root / "runs" / run_id
            run_dir.mkdir(parents=True, exist_ok=True)
            config = {
                "project_name": "ANONYMIZED",
                "ligands": {"ligand_a": "CCO"},
                "docking_params": {"random_seed": 1},
            }
            (run_dir / "config_snapshot.yaml").write_text(
                "project_name: ANONYMIZED\n", encoding="utf-8"
            )
            write_audit_trail(run_dir, config, authenticated_user="redacted@example.com")

            import docking_pro.compliance.audit_trail as audit_mod

            original_rel = audit_mod.rel
            try:
                audit_mod.rel = lambda *parts: root.joinpath(*parts)  # type: ignore[method-assign]
                cert = export_audit_certificate_bytes(run_id).decode("utf-8", errors="replace")
            finally:
                audit_mod.rel = original_rel  # type: ignore[method-assign]

            if not cert.startswith("Audit certificate unavailable"):
                # Redact user line for binder sample
                lines = []
                for line in cert.splitlines():
                    if line.startswith("User:"):
                        lines.append("User: [redacted]")
                    else:
                        lines.append(line)
                return "\n".join(lines) + "\n"
    except Exception:  # noqa: BLE001 — fall through to static sample
        pass

    return (
        "Arene Docking Audit Certificate\n"
        "Run ID: sample_anonymized\n"
        "Station: n/a\n"
        f"App version: {version}\n"
        "Generated: [synthetic]\n"
        "User: [redacted]\n"
        "Tier: enterprise\n"
        "\n"
        "Hashes:\n"
        "  config_sha256: [synthetic]\n"
        "  smiles_sha256: [synthetic]\n"
        "  docking_params_sha256: [synthetic]\n"
    )


def build_evidence_bundle(
    output_zip: Path,
    *,
    iq_report_markdown: str | None = None,
    include_fresh_iqoq: bool = True,
) -> Path:
    """Build a compliance evidence zip at ``output_zip``.

    Requires ``Feature.COMPLIANCE_PACK``. Contents (no secrets):

    - ``iqoq/iqoq_report.md`` — IQ/OQ markdown report
    - ``VERSION`` — app version string
    - ``tier.json`` — tier name only
    - ``docs/COMPLIANCE_PACK.md``
    - ``docs/SCIENTIFIC_LIMITATIONS.md``
    - ``docs/IQOQ_RUNBOOK.md`` (when present)
    - ``sample_audit_certificate.txt`` — anonymized sample
    - ``MANIFEST.json`` — member list + generation metadata
    """
    _require_compliance_pack()

    output_zip = Path(output_zip)
    output_zip.parent.mkdir(parents=True, exist_ok=True)

    if iq_report_markdown is None and include_fresh_iqoq:
        iq = run_iq_checks()
        oq = run_oq_checks()
        iq_report_markdown = render_iqoq_markdown(iq, oq)
        # Also persist under the standard IQ/OQ directory for the binder trail.
        try:
            write_iqoq_report(iq=iq, oq=oq)
        except Exception:  # noqa: BLE001 — zip still ships the in-memory report
            pass
    elif iq_report_markdown is None:
        latest = iqoq_report_dir() / "iqoq_report_latest.md"
        if latest.is_file():
            iq_report_markdown = latest.read_text(encoding="utf-8")
        else:
            iq_report_markdown = render_iqoq_markdown(run_iq_checks(), run_oq_checks())

    docs_root = _repo_docs_root()
    version_path = docs_root / "VERSION"
    if not version_path.is_file():
        version_path = get_project_root() / "VERSION"
    version_text = version_path.read_text(encoding="utf-8").strip() if version_path.is_file() else "unknown"

    tier = get_tier_manager().tier.value
    tier_payload = {"tier": tier, "secrets_included": False}

    members: dict[str, bytes] = {
        "iqoq/iqoq_report.md": iq_report_markdown.encode("utf-8"),
        "VERSION": (version_text + "\n").encode("utf-8"),
        "tier.json": (json.dumps(tier_payload, indent=2) + "\n").encode("utf-8"),
        "sample_audit_certificate.txt": _anonymized_sample_certificate().encode("utf-8"),
    }

    for rel_doc in (
        "docs/COMPLIANCE_PACK.md",
        "docs/SCIENTIFIC_LIMITATIONS.md",
        "docs/IQOQ_RUNBOOK.md",
    ):
        src = docs_root / rel_doc
        if src.is_file():
            members[rel_doc] = src.read_bytes()

    generated = datetime.now(timezone.utc).isoformat()
    manifest = {
        "generated_at": generated,
        "app_version": version_text,
        "tier": tier,
        "members": sorted(members.keys()),
        "disclaimer": (
            "Evidence bundle for QA binders. Not a claim of validated GxP / "
            "Part 11 status. No license secrets or HMAC keys are included."
        ),
    }
    members["MANIFEST.json"] = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")

    with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in sorted(members.items()):
            zf.writestr(name, data)

    return output_zip.resolve()


def main(argv: list[str] | None = None) -> int:
    """CLI: ``python -m docking_pro.compliance.pack.evidence [output.zip]``."""
    import argparse

    parser = argparse.ArgumentParser(description="Build Compliance pack evidence zip.")
    parser.add_argument(
        "output_zip",
        nargs="?",
        type=Path,
        default=None,
        help="Output zip path (default: workspaces/_compliance/iqoq/evidence_bundle.zip)",
    )
    args = parser.parse_args(argv)
    out = args.output_zip or (iqoq_report_dir() / "evidence_bundle.zip")
    path = build_evidence_bundle(out)
    print(f"Evidence bundle written: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
