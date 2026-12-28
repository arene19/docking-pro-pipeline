"""Enterprise Admin tab: compliance, team workspace, user management, run history."""

from __future__ import annotations

import os
from datetime import datetime, time, timezone

import pandas as pd
import streamlit as st

from docking_pro.licensing.rbac import Permission, UserIdentity
from docking_pro.licensing.tier import enterprise_feature_label, pro_feature_label
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.ui.auth import can, current_identity
from docking_pro.ui.components.user_management import (
    render_api_keys_panel,
    render_station_access_panel,
    render_user_management_panel,
)
from docking_pro.workflow.run_manager import list_run_history

_AUDIT_HASHES_HELP = (
    "SHA-256 fingerprints of the run configuration, ligand SMILES, and docking parameters "
    "captured at job start. Compare these against archived files or the signed audit "
    "certificate when verifying GLP-style traceability."
)

_AUDIT_EXPORT_HELP = (
    "Exports the **central audit-event stream** (Task 2) — run starts/completions/failures, "
    "logins, role changes, and station-access grants/revocations across every run and user, "
    "not just the current station. Distinct from the per-run audit certificate above, which "
    "covers config/SMILES/receptor hashes for a single run. Hand this file to your security "
    "team's SIEM ingestion pipeline.\n\n"
    "**JSONL is the recommended export format** (default below). CSV is available but cells "
    "are formula-sanitized for Excel safety.\n\n"
    "Each SQLite row is HMAC-protected (tamper detection on export), but the table is **not** "
    "append-only WORM storage — a privileged operator with direct database access could delete "
    "or rewrite rows. Per-run ``audit.jsonl`` files under each run directory provide a separate "
    "signed fingerprint trail for GLP-style run provenance."
)

_TEAM_RUNS_HELP = (
    "**run_id** — folder name under `workspaces/<station>/runs/` (e.g. `run_20260707_201737`). "
    "Use it in the **Audit certificate run** selector above, match the **Run** column in "
    "**Run history** below, or open `workspaces/<station>/runs/<run_id>/manifest.json` on disk.\n\n"
    "**station_id** — which Docking Station the job used (same as the sidebar selector).\n\n"
    "**user_id** — SSO email of whoever started the run (Enterprise attribution).\n\n"
    "**manifest_path** — on-disk path to that run's `manifest.json` for status, timestamps, and "
    "the config hash shown in Run history.\n\n"
    "Tip: pick a **run_id** here, then scroll to **Run history** to see project name, status, "
    "and config hash for the same job."
)

_RETENTION_HELP = (
    "Purges **bulk run artifacts** (docked poses, plots, CSVs, logs) older than the configured "
    "retention threshold while preserving the signed audit envelope (`audit.jsonl`), "
    "`manifest.json`, and `config_snapshot.yaml` tombstones for GLP-style provenance.\n\n"
    "This is an **admin-confirmed** action — nothing is deleted until you preview and confirm. "
    "Set `DOCKING_PRO_RETENTION_DAYS` in `.env` to define the threshold (0 or unset = disabled)."
)

_USAGE_DASHBOARD_HELP = (
    "Operational visibility for shared Enterprise servers: docking jobs per user and station, "
    "average run duration (from on-disk manifests), and current cloud-batch queue depth "
    "(from per-station `results/cloud_jobs/` metadata).\n\n"
    "Dollar-cost estimates are **not** shown — the current AWS Batch integration does not capture "
    "instance-type or billing-duration data needed for reliable cost figures.\n\n"
    "License **seat** and **monthly job** entitlements (when configured) appear under "
    "**Identity & metering** below — see `docs/IDENTITY_METERING.md`."
)

_IDENTITY_METERING_HELP = (
    "Enterprise Identity & metering pack: SAML→OIDC bridge readiness (OIDC-only runtime — "
    "no native SAML SP), SCIM provisioning status (token configured yes/no only), and "
    "seat / monthly job license quotas.\n\n"
    "See `docs/IDENTITY_METERING.md`, `docs/SCIM_SETUP.md`, and `docs/SAML_SSO_OPTIONS.md` "
    "(Option B)."
)

_ELN_CONNECTORS_HELP = (
    "After a successful docking run, Enterprise can push top hit rows to Benchling, Dotmatics, "
    "or CDD Vault. Enable connectors with `DOCKING_PRO_ELN_ENABLED` (comma list) and set the "
    "vendor env vars listed below — secret values are never shown here.\n\n"
    "Use the **Benchling dry-run wizard** below to check readiness, preview the sample payload, "
    "and optionally push labeled demo rows (after confirm) before waiting on a full docking run. "
    "This is unrelated to pipeline dry-run validation on the Run tab.\n\n"
    "See `docs/ELN_CONNECTORS.md` for the full setup guide."
)

_COMPLIANCE_PACK_HELP = (
    "Enterprise Compliance & validation pack: electronic signatures on audit certificates, "
    "legal holds that block retention purge, and IQ/OQ checks with an evidence zip for QA "
    "binders.\n\n"
    "This pack supports governance and procurement questionnaires. It is **not** a claim of "
    "full 21 CFR Part 11 / GxP validation. See `docs/COMPLIANCE_PACK.md` and "
    "`docs/SCIENTIFIC_LIMITATIONS.md`."
)

_ESIGN_MEANING_LABELS = {
    "reviewed": "Reviewed",
    "approved": "Approved",
    "released_for_archive": "Released for archive",
}


def _render_help_popover(label: str, body: str) -> None:
    with st.popover(label):
        st.markdown(body)


def _render_section_heading(title: str, *, help_body: str | None = None) -> None:
    if help_body:
        col_title, col_help = st.columns([12, 1])
        with col_title:
            st.markdown(f"**{title}**")
        with col_help:
            _render_help_popover("?", help_body)
    else:
        st.markdown(f"**{title}**")


def _scoped_user_id() -> str:
    identity = current_identity()
    return identity.email if identity is not None else os.environ.get("DOCKING_PRO_USER", "local")


def _render_compliance_section(active_station: str) -> None:
    st.subheader("Compliance & team workspace")
    if not get_tier_manager().is_feature_enabled(Feature.AUDIT_TRAIL):
        st.info(enterprise_feature_label("Audit trail and team workspace database"))
        return

    from docking_pro.compliance.audit_trail import (
        export_audit_certificate_bytes,
        export_audit_certificate_pdf_bytes,
        load_audit_trail,
    )
    from docking_pro.db.workspace_db import list_team_runs

    # Per-run audit certificates are peer-visible otherwise — gate like the
    # central export on VIEW_AUDIT_TRAIL (N-005).
    if not can(Permission.VIEW_AUDIT_TRAIL):
        st.caption(
            "Downloading per-run audit certificates requires the Manager or Admin role."
        )
    else:
        history = list_run_history(limit=10)
        run_ids = [item.get("run_id", "") for item in history if item.get("run_id")]
        if run_ids:
            audit_run = st.selectbox("Audit certificate run", run_ids, key="audit_run_sel")
            audit = load_audit_trail(audit_run)
            if audit:
                user_source = audit.get("user_source", "env_fallback")
                if get_tier_manager().is_enterprise_accessible() and user_source == "env_fallback":
                    st.warning(
                        "**Unauthenticated env fallback** — this run's user field comes from the "
                        "spoofable `DOCKING_PRO_USER` environment variable, not a signed-in SSO "
                        "identity. Do not rely on this attribution for compliance purposes."
                    )
                hashes = audit.get("hashes") or {}
                if hashes:
                    with st.expander("Integrity hashes (SHA-256)", expanded=False):
                        st.caption(_AUDIT_HASHES_HELP)
                        st.json(hashes)
                pdf_bytes = export_audit_certificate_pdf_bytes(audit_run)
                if pdf_bytes:
                    st.download_button(
                        "Download audit certificate (PDF)",
                        data=pdf_bytes,
                        file_name=f"{audit_run}_audit.pdf",
                        mime="application/pdf",
                        use_container_width=True,
                    )
                st.download_button(
                    "Download audit certificate (text)",
                    data=export_audit_certificate_bytes(audit_run),
                    file_name=f"{audit_run}_audit.txt",
                    mime="text/plain",
                    use_container_width=True,
                )
        else:
            st.caption("Audit certificates appear after your first Enterprise docking run.")

    team_runs = list_team_runs(
        user_id=_scoped_user_id(),
        station_id=st.session_state.get("active_station"),
        limit=30,
    )
    if team_runs:
        _render_section_heading("Team runs", help_body=_TEAM_RUNS_HELP)
        _render_team_runs_table(team_runs)
    else:
        st.caption("Team run index populates after Enterprise docking jobs complete.")

    st.divider()
    _render_audit_export_section()


def _render_audit_export_section() -> None:
    """Task 2: SIEM-ready export of the central cross-run audit-event stream.
    Gated on Permission.VIEW_AUDIT_TRAIL (Admin + Manager by default) — an
    Admin/Manager can hand this file to their security team without needing
    shell access to the server."""
    _render_section_heading("Audit event export", help_body=_AUDIT_EXPORT_HELP)
    if not can(Permission.VIEW_AUDIT_TRAIL):
        st.caption("Exporting the central audit-event stream requires the Manager or Admin role.")
        return

    from docking_pro.compliance.audit_events import export_audit_events_bytes, summarize_audit_events_integrity
    from docking_pro.compliance.audit_trail import AuditIntegrityError

    today = datetime.now(timezone.utc).date()
    col_start, col_end, col_fmt = st.columns([2, 2, 1])
    with col_start:
        start_date = st.date_input("From", value=today.replace(day=1), key="audit_export_start")
    with col_end:
        end_date = st.date_input("To", value=today, key="audit_export_end")
    with col_fmt:
        export_fmt = st.selectbox(
            "Format",
            options=["jsonl", "csv"],
            index=0,
            help="JSONL is recommended for SIEM ingestion; CSV applies formula-injection hardening.",
            key="audit_export_fmt",
        )

    if st.button("Prepare audit event export", key="audit_export_prepare_btn"):
        start_iso = datetime.combine(start_date, time.min, tzinfo=timezone.utc).isoformat()
        end_iso = datetime.combine(end_date, time.max, tzinfo=timezone.utc).isoformat()
        verified, total, integrity_error = summarize_audit_events_integrity(start=start_iso, end=end_iso)
        if integrity_error is not None:
            st.error(
                f"**Audit integrity failure** — export blocked. "
                f"{verified} of {total} event(s) in range passed HMAC verification before "
                f"the first tampered row was detected: {integrity_error}. "
                "Investigate the ``audit_events`` table in ``_team.db`` before exporting."
            )
            return
        if total == 0:
            st.info("No audit events in the selected date range.")
            return
        st.success(f"Integrity check passed: {verified}/{total} event(s) HMAC-verified.")
        try:
            export_bytes = export_audit_events_bytes(start=start_iso, end=end_iso, fmt=export_fmt)
        except AuditIntegrityError as exc:
            st.error(f"Audit integrity failure during export: {exc}")
        except Exception as exc:
            st.error(f"Could not build audit event export: {exc}")
        else:
            extension = "jsonl" if export_fmt == "jsonl" else "csv"
            mime = "application/x-ndjson" if export_fmt == "jsonl" else "text/csv"
            st.download_button(
                f"Download audit events ({start_date} to {end_date})",
                data=export_bytes,
                file_name=f"audit_events_{start_date}_{end_date}.{extension}",
                mime=mime,
                use_container_width=True,
                key="audit_export_download_btn",
            )


def _team_runs_dataframe(team_runs: list[dict]) -> pd.DataFrame:
    """Compact team-runs table — manifest paths are desktop-only detail."""
    return pd.DataFrame(
        [
            {
                "run_id": item.get("run_id"),
                "station_id": item.get("station_id"),
                "user_id": item.get("user_id"),
                "manifest_path": item.get("manifest_path"),
            }
            for item in team_runs
        ]
    )


def _render_team_runs_table(team_runs: list[dict]) -> None:
    frame = _team_runs_dataframe(team_runs)
    st.markdown('<div class="admin-team-runs-table">', unsafe_allow_html=True)
    st.dataframe(
        frame,
        use_container_width=True,
        hide_index=True,
        column_config={
            "run_id": st.column_config.TextColumn("Run", width="small"),
            "station_id": st.column_config.TextColumn("Station", width="small"),
            "user_id": st.column_config.TextColumn("User", width="medium"),
            "manifest_path": st.column_config.TextColumn("Manifest path", width="large"),
        },
    )
    st.markdown("</div>", unsafe_allow_html=True)
    with st.expander("Manifest paths (full detail)", expanded=False):
        st.dataframe(
            frame[["run_id", "manifest_path"]],
            use_container_width=True,
            hide_index=True,
            column_config={
                "run_id": st.column_config.TextColumn("Run", width="small"),
                "manifest_path": st.column_config.TextColumn("Manifest path", width="large"),
            },
        )


def _format_bytes(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    if num_bytes < 1024 * 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} MB"
    return f"{num_bytes / (1024 * 1024 * 1024):.2f} GB"


def _load_esign_sidecar_rows(run_id: str, *, station_id: str | None = None, limit: int = 20) -> list[dict]:
    """Read recent electronic-signature envelopes from ``esign.jsonl`` (newest last)."""
    import json

    from docking_pro.compliance.pack.esign import resolve_run_dir

    path = resolve_run_dir(run_id, station_id=station_id) / "esign.jsonl"
    if not path.is_file():
        return []
    rows: list[dict] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        if not line.strip():
            continue
        try:
            envelope = json.loads(line)
        except json.JSONDecodeError:
            continue
        record = envelope.get("record") if isinstance(envelope, dict) else None
        if not isinstance(record, dict):
            continue
        rows.append(
            {
                "Signed at": record.get("signed_at", ""),
                "Signer": record.get("signer_display_name") or record.get("signer_user_id", ""),
                "Meaning": record.get("meaning", ""),
                "Artifact": record.get("artifact_kind", ""),
                "SHA-256": (record.get("artifact_sha256") or "")[:16] + "…",
            }
        )
    return rows[-limit:]


def _render_compliance_pack_section(active_station: str) -> None:
    """Compliance & validation pack: e-sign, legal hold, IQ/OQ (Feature.COMPLIANCE_PACK)."""
    _render_section_heading("Compliance & validation pack", help_body=_COMPLIANCE_PACK_HELP)
    if not get_tier_manager().is_feature_enabled(Feature.COMPLIANCE_PACK):
        st.info(enterprise_feature_label("Compliance & validation pack"))
        return

    st.warning(
        "This pack supports QA/procurement questionnaires and GLP-style traceability. "
        "It is **not** full 21 CFR Part 11 / GxP validation out of the box — your organization "
        "still owns CSV, IQ/OQ sign-off, and regulated-use acceptance. "
        "See `docs/COMPLIANCE_PACK.md` and `docs/SCIENTIFIC_LIMITATIONS.md`."
    )

    if not can(Permission.VIEW_AUDIT_TRAIL):
        st.caption(
            "E-sign, legal holds, and IQ/OQ tools require the Manager or Admin role."
        )
        return

    _render_esign_subsection(active_station)
    st.divider()
    _render_legal_hold_subsection(active_station)
    st.divider()
    _render_iqoq_subsection()


def _render_esign_subsection(active_station: str) -> None:
    from docking_pro.compliance.pack.esign import (
        ESIGN_REAUTH_SECRET_ENV,
        SignatureMeaning,
        esign_reauth_required,
        esign_reauth_secret_configured,
        sign_audit_certificate,
    )

    st.markdown("**Electronic signatures**")
    st.caption(
        "Signs a verified audit certificate (identity + meaning + timestamp bound to the "
        "artifact SHA-256 via HMAC). Requires SSO sign-in. When "
        f"`{ESIGN_REAUTH_SECRET_ENV}` is set, also requires the install signing PIN. "
        "Records append to `esign.jsonl`."
    )
    identity = current_identity()
    if identity is None:
        st.info("Sign in with SSO to apply electronic signatures (Manager or Admin).")
        return

    if esign_reauth_required() and not esign_reauth_secret_configured():
        st.warning(
            f"Production deploy detected but `{ESIGN_REAUTH_SECRET_ENV}` is unset. "
            "Add an install signing PIN to `.env` and restart before signing."
        )

    history = list_run_history(limit=20)
    run_ids = [item.get("run_id", "") for item in history if item.get("run_id")]
    if not run_ids:
        st.caption("E-sign appears after your first docking run on this station.")
        return

    esign_run = st.selectbox("E-sign run", run_ids, key="esign_run_sel")
    meaning_options = [m.value for m in SignatureMeaning]
    meaning = st.selectbox(
        "Signature meaning",
        options=meaning_options,
        format_func=lambda value: _ESIGN_MEANING_LABELS.get(value, value),
        key="esign_meaning_sel",
    )
    fmt = st.selectbox(
        "Certificate format",
        options=["pdf", "text"],
        index=0,
        key="esign_fmt_sel",
        help="PDF is preferred for binders; text embeds the same signature block.",
    )
    reauth_pin = ""
    if esign_reauth_secret_configured() or esign_reauth_required():
        reauth_pin = st.text_input(
            "Signing PIN (re-auth)",
            type="password",
            key="esign_reauth_pin",
            help=f"Must match `{ESIGN_REAUTH_SECRET_ENV}` from the server `.env`.",
        )

    if st.button("Sign audit certificate", key="esign_sign_btn", type="primary"):
        try:
            signed_bytes, record = sign_audit_certificate(
                esign_run,
                station_id=active_station,
                identity=identity,
                meaning=meaning,
                password_or_reauth_token=reauth_pin or None,
                fmt=fmt,
            )
        except PermissionError as exc:
            st.error(str(exc))
        except Exception as exc:
            st.error(f"Could not sign audit certificate: {exc}")
        else:
            st.session_state["_esign_download"] = {
                "run_id": esign_run,
                "fmt": fmt,
                "bytes": signed_bytes,
                "meaning": record.meaning,
            }
            st.success(
                f"Signed as {record.signer_display_name} "
                f"({record.meaning}) at {record.signed_at}."
            )

    download = st.session_state.get("_esign_download")
    if download and download.get("run_id") == esign_run:
        extension = "pdf" if download.get("fmt") == "pdf" else "txt"
        mime = "application/pdf" if extension == "pdf" else "text/plain"
        st.download_button(
            f"Download signed certificate ({extension})",
            data=download["bytes"],
            file_name=f"{esign_run}_audit_signed.{extension}",
            mime=mime,
            use_container_width=True,
            key="esign_download_btn",
        )

    prior = _load_esign_sidecar_rows(esign_run, station_id=active_station)
    if prior:
        st.markdown("**Recent signatures** (`esign.jsonl`)")
        st.dataframe(pd.DataFrame(prior), use_container_width=True, hide_index=True)
    else:
        st.caption("No electronic signatures recorded for this run yet.")


def _render_legal_hold_subsection(active_station: str) -> None:
    from docking_pro.compliance.pack.retention_policy import (
        LegalHoldStoreError,
        clear_legal_hold,
        list_holds,
        set_legal_hold,
    )

    st.markdown("**Legal hold**")
    st.caption(
        "Held runs (or an entire station) are skipped by retention purge. "
        "Holds are stored under `workspaces/_compliance/legal_holds.json`."
    )

    try:
        holds = list_holds()
    except LegalHoldStoreError as exc:
        st.error(f"Legal holds cannot be read, so retention purge is blocked: {exc}")
        return
    if holds:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Station": h.station_id,
                        "Run": h.run_id or "(entire station)",
                        "Reason": h.reason,
                        "Held by": h.user_id,
                        "Held at": h.held_at,
                    }
                    for h in holds
                ]
            ),
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.caption("No active legal holds.")

    if not can(Permission.DELETE_STATIONS):
        st.caption("Adding or clearing legal holds requires the Admin role.")
        return

    hold_scope = st.radio(
        "Hold scope",
        options=["Active station (all runs)", "Specific run"],
        horizontal=True,
        key="legal_hold_scope",
    )
    hold_run: str | None = None
    if hold_scope == "Specific run":
        history = list_run_history(limit=20)
        run_ids = [item.get("run_id", "") for item in history if item.get("run_id")]
        if run_ids:
            hold_run = st.selectbox("Run to hold", run_ids, key="legal_hold_run_sel")
        else:
            st.caption("No runs available on this station to hold.")
            return
    hold_reason = st.text_input("Hold reason", key="legal_hold_reason", placeholder="Litigation / investigation…")

    col_add, col_clear = st.columns(2)
    with col_add:
        if st.button("Add legal hold", key="legal_hold_add_btn"):
            try:
                hold = set_legal_hold(
                    active_station,
                    hold_run,
                    reason=hold_reason,
                    user_id=_scoped_user_id(),
                )
            except (PermissionError, ValueError) as exc:
                st.error(str(exc))
            except Exception as exc:
                st.error(f"Could not set legal hold: {exc}")
            else:
                target = hold.run_id or f"station {hold.station_id}"
                st.success(f"Legal hold set for {target}.")
                st.rerun()
    with col_clear:
        if st.button("Clear legal hold", key="legal_hold_clear_btn"):
            try:
                removed = clear_legal_hold(
                    active_station,
                    hold_run,
                    user_id=_scoped_user_id(),
                )
            except (PermissionError, ValueError) as exc:
                st.error(str(exc))
            except Exception as exc:
                st.error(f"Could not clear legal hold: {exc}")
            else:
                if removed:
                    st.success("Legal hold cleared.")
                    st.rerun()
                else:
                    st.info("No matching legal hold to clear.")


def _render_iqoq_subsection() -> None:
    from docking_pro.compliance.pack.evidence import build_evidence_bundle
    from docking_pro.compliance.pack.iqoq import run_iq_checks, run_oq_checks

    st.markdown("**IQ / OQ**")
    st.caption(
        "Installation and operational qualification checks for QA binders. "
        "See `docs/IQOQ_RUNBOOK.md`. Results are not a claim of validated GxP status."
    )

    col_iq, col_oq = st.columns(2)
    with col_iq:
        if st.button("Run IQ checks", key="iqoq_run_iq_btn"):
            st.session_state["_iqoq_iq_results"] = [
                {"ID": c.id, "Title": c.title, "Status": c.status, "Detail": c.detail}
                for c in run_iq_checks()
            ]
    with col_oq:
        if st.button("Run OQ checks", key="iqoq_run_oq_btn"):
            st.session_state["_iqoq_oq_results"] = [
                {"ID": c.id, "Title": c.title, "Status": c.status, "Detail": c.detail}
                for c in run_oq_checks()
            ]

    iq_rows = st.session_state.get("_iqoq_iq_results")
    if iq_rows:
        st.markdown("**IQ results**")
        st.dataframe(pd.DataFrame(iq_rows), use_container_width=True, hide_index=True)

    oq_rows = st.session_state.get("_iqoq_oq_results")
    if oq_rows:
        st.markdown("**OQ results**")
        st.dataframe(pd.DataFrame(oq_rows), use_container_width=True, hide_index=True)

    if st.button("Prepare evidence zip", key="iqoq_evidence_prepare_btn"):
        import tempfile
        from pathlib import Path

        try:
            out = Path(tempfile.mkdtemp(prefix="iqoq_evidence_")) / "evidence_bundle.zip"
            build_evidence_bundle(out)
            st.session_state["_iqoq_evidence_bytes"] = out.read_bytes()
            st.success("Evidence zip ready — download below.")
        except PermissionError as exc:
            st.error(str(exc))
        except Exception as exc:
            st.error(f"Could not build evidence zip: {exc}")

    evidence_bytes = st.session_state.get("_iqoq_evidence_bytes")
    if evidence_bytes:
        st.download_button(
            "Download evidence zip",
            data=evidence_bytes,
            file_name="compliance_evidence_bundle.zip",
            mime="application/zip",
            use_container_width=True,
            key="iqoq_evidence_download_btn",
        )


def _render_retention_section(active_station: str) -> None:
    """Task 1: admin-confirmed data retention with preview-before-confirm."""
    _render_section_heading("Data retention", help_body=_RETENTION_HELP)
    if not get_tier_manager().is_feature_enabled(Feature.AUDIT_TRAIL):
        st.info(enterprise_feature_label("Data retention policy"))
        return
    if not can(Permission.DELETE_STATIONS):
        st.caption("Applying the retention policy requires the Admin role (delete-stations permission).")
        return

    from docking_pro.compliance.retention import (
        LegalHoldCheckError,
        apply_retention_policy,
        get_retention_days,
        preview_retention,
    )

    st.caption(
        "Retention is **manual only** — there is no cron or startup auto-purge. "
        "Set `DOCKING_PRO_RETENTION_DAYS` to document policy, then use Preview / Apply below. "
        "Runs under a **legal hold** (Compliance & validation pack above) are skipped. "
        "Optional central audit-event retention: set `DOCKING_PRO_AUDIT_EVENT_RETENTION_DAYS` "
        "and schedule `apply_audit_event_retention()` externally (see `docs/COMPLIANCE_PACK.md`)."
    )
    configured_days = get_retention_days()
    default_days = configured_days if configured_days is not None else 90
    retention_days = st.number_input(
        "Retention threshold (days)",
        min_value=1,
        max_value=3650,
        value=default_days,
        key="retention_days_input",
        help="Runs at or beyond this age are eligible. Configure the default via DOCKING_PRO_RETENTION_DAYS.",
    )
    scope = st.radio(
        "Scope",
        options=["All stations", "Active station only"],
        horizontal=True,
        key="retention_scope",
    )
    station_scope = active_station if scope == "Active station only" else None

    if st.button("Preview retention purge", key="retention_preview_btn"):
        try:
            preview = preview_retention(int(retention_days), station_id=station_scope)
        except LegalHoldCheckError as exc:
            st.error(str(exc))
            return
        st.session_state["_retention_preview"] = {
            "retention_days": int(retention_days),
            "station_id": station_scope,
            "candidates": [
                {
                    "Station": item.station_id,
                    "Run": item.run_id,
                    "Age (days)": item.age_days,
                    "Status": item.status,
                    "User": item.user or "",
                    "Project": item.project_name or "",
                    "Reclaimable": _format_bytes(item.purgeable_bytes),
                }
                for item in preview.candidates
            ],
            "total_bytes": preview.total_purgeable_bytes,
        }

    preview_state = st.session_state.get("_retention_preview")
    if preview_state and preview_state.get("retention_days") == int(retention_days):
        candidates = preview_state.get("candidates") or []
        if candidates:
            st.caption(
                f"{len(candidates)} run(s) eligible — "
                f"{_format_bytes(int(preview_state.get('total_bytes', 0)))} reclaimable."
            )
            st.dataframe(pd.DataFrame(candidates), use_container_width=True, hide_index=True)
            if st.button("Confirm and apply retention purge", type="primary", key="retention_confirm_btn"):
                run_ids = frozenset(row["Run"] for row in candidates)
                try:
                    result = apply_retention_policy(
                        int(retention_days),
                        station_id=preview_state.get("station_id"),
                        run_ids=run_ids,
                        dry_run=False,
                    )
                except LegalHoldCheckError as exc:
                    st.error(str(exc))
                    return
                if get_tier_manager().is_feature_enabled(Feature.AUDIT_TRAIL):
                    from docking_pro.compliance.audit_events import (
                        record_audit_event_best_effort,
                    )

                    # Was ``except Exception: pass`` with no log line, directly
                    # above an st.success() telling the user "Audit envelopes and
                    # manifests were preserved." for a purge whose own audit
                    # record had just been lost without trace.
                    record_audit_event_best_effort(
                        "retention_purge_applied",
                        _scoped_user_id(),
                        {
                            "retention_days": result.retention_days,
                            "runs_purged": len(result.purged),
                            "bytes_freed": result.total_bytes_freed,
                            "station_scope": preview_state.get("station_id") or "all",
                        },
                        context="retention purge",
                    )
                st.session_state.pop("_retention_preview", None)
                st.success(
                    f"Purged bulk artifacts from {len(result.purged)} run(s) "
                    f"({_format_bytes(result.total_bytes_freed)} reclaimed). "
                    "Audit envelopes and manifests were preserved."
                )
        else:
            st.caption("No runs are eligible for purge at this threshold.")
    elif configured_days is None:
        st.caption(
            "Set DOCKING_PRO_RETENTION_DAYS in .env to document your organization's default policy. "
            "You can still preview with a custom threshold above."
        )


def _render_usage_dashboard_section() -> None:
    """Task 3: admin usage and cloud-queue visibility."""
    _render_section_heading("Usage & cloud queue", help_body=_USAGE_DASHBOARD_HELP)
    if not get_tier_manager().is_feature_enabled(Feature.CLOUD_BATCH):
        st.info(enterprise_feature_label("Cloud batch usage dashboard"))
        return
    if not can(Permission.VIEW_AUDIT_TRAIL):
        st.caption("The usage dashboard requires the Manager or Admin role.")
        return

    from docking_pro.cloud.usage_stats import build_usage_dashboard

    today = datetime.now(timezone.utc).date()
    col_start, col_end = st.columns(2)
    with col_start:
        start_date = st.date_input("Usage from", value=today.replace(day=1), key="usage_dashboard_start")
    with col_end:
        end_date = st.date_input("Usage to", value=today, key="usage_dashboard_end")

    start_iso = datetime.combine(start_date, time.min, tzinfo=timezone.utc).isoformat()
    end_iso = datetime.combine(end_date, time.max, tzinfo=timezone.utc).isoformat()
    if start_date > end_date:
        st.warning("Start date must be on or before end date.")
        return

    dashboard = build_usage_dashboard(start=start_iso, end=end_iso)
    st.metric("Total docking runs", dashboard["total_runs"])

    avg_seconds = dashboard.get("average_duration_seconds")
    if avg_seconds is not None:
        if avg_seconds >= 3600:
            st.metric("Average run duration", f"{avg_seconds / 3600:.1f} hours")
        elif avg_seconds >= 60:
            st.metric("Average run duration", f"{avg_seconds / 60:.1f} minutes")
        else:
            st.metric("Average run duration", f"{avg_seconds:.0f} seconds")
    else:
        st.caption("Average run duration appears after completed runs exist in the selected window.")

    queue = dashboard.get("cloud_queue") or {}
    st.metric("Cloud queue depth", int(queue.get("queue_depth", 0)))
    stale_count = int((queue.get("totals") or {}).get("stale", 0))
    if stale_count:
        st.caption(f"{stale_count} cloud job(s) have no poll within the last 24 hours (status unknown/stale).")

    if st.button("Refresh cloud status", key="usage_refresh_cloud_status"):
        from docking_pro.cloud.job_submitter import refresh_all_cloud_jobs

        refreshed = refresh_all_cloud_jobs()
        st.success(f"Refreshed {refreshed} cloud job(s).")
        st.rerun()

    runs_by_user = dashboard.get("runs_by_user") or []
    if runs_by_user:
        st.markdown("**Jobs per user**")
        st.dataframe(pd.DataFrame(runs_by_user), use_container_width=True, hide_index=True)
    else:
        st.caption("No team runs recorded in the selected window.")

    runs_by_station = dashboard.get("runs_by_station") or []
    if runs_by_station:
        st.markdown("**Jobs per station**")
        st.dataframe(pd.DataFrame(runs_by_station), use_container_width=True, hide_index=True)

    by_station = (queue.get("by_station") or {})
    if by_station:
        st.markdown("**Cloud jobs by station**")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "station_id": station_id,
                        "queued": counts.get("queued", 0),
                        "running": counts.get("running", 0),
                        "completed": counts.get("completed", 0),
                        "failed": counts.get("failed", 0),
                        "stale": counts.get("stale", 0),
                    }
                    for station_id, counts in sorted(by_station.items())
                ]
            ),
            use_container_width=True,
            hide_index=True,
        )

    job_rows = queue.get("jobs") or []
    if job_rows:
        st.markdown("**Cloud job poll timestamps**")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "job_id": row.get("job_id"),
                        "station_id": row.get("station_id"),
                        "backend": row.get("backend"),
                        "status": row.get("status"),
                        "last_polled_at": row.get("last_polled_at"),
                        "stale": row.get("stale"),
                    }
                    for row in job_rows
                ]
            ),
            use_container_width=True,
            hide_index=True,
        )

    st.caption(dashboard.get("cost_estimate_note", ""))
    st.caption(
        "License seat and monthly job quotas (when configured) are shown under "
        "**Identity & metering** below — complementary to this operational dashboard. "
        "See `docs/IDENTITY_METERING.md`."
    )


def _quota_soft_warning(used: int | None, limit: int | None) -> bool:
    """True when used/limit ≥ 80% (limit must be a positive int)."""
    if used is None or limit is None or limit <= 0:
        return False
    return (used / limit) >= 0.8


def _format_quota(used: int | None, limit: int | None, *, unknown: bool = False) -> str:
    """The metric tile's text. ``unknown`` is not ``limit is None``.

    A limit of None reads "unlimited", which is right when nothing was
    configured and wrong when a configured quota failed to load — the tile said
    "9 / unlimited" for a 25-seat licence whose entitlements file could not be
    read.
    """
    used_txt = "—" if used is None else str(used)
    if unknown:
        return f"{used_txt} / unknown"
    if limit is None:
        return f"{used_txt} / unlimited"
    return f"{used_txt} / {limit}"


def _render_identity_metering_section() -> None:
    """Identity & metering pack: SAML bridge, SCIM status, seat/job quotas."""
    _render_section_heading("Identity & metering", help_body=_IDENTITY_METERING_HELP)
    if not get_tier_manager().is_feature_enabled(Feature.IDENTITY_METERING):
        st.info(enterprise_feature_label("Identity & metering"))
        return
    if not can(Permission.VIEW_AUDIT_TRAIL):
        st.caption("Viewing Identity & metering requires the Manager or Admin role.")
        return

    from docking_pro.identity_gov.metering import metering_summary
    from docking_pro.identity_gov.saml_bridge import assess_saml_bridge_readiness
    from docking_pro.identity_gov.scim import scim_base_path, scim_enabled

    st.caption(
        "Arene Docking is an **OIDC client**. SAML (if used) terminates at the IdP via a "
        "SAML→OIDC bridge — there is **no** native SAML SP / ACS. "
        "See `docs/SAML_SSO_OPTIONS.md` Option B and `docs/IDENTITY_METERING.md`."
    )

    st.markdown("**SAML bridge readiness** (OIDC env checklist)")
    status = assess_saml_bridge_readiness()
    checks = [
        (
            status.oidc_configured,
            "OIDC provider configured"
            + (f" (`{status.provider}`)" if status.provider else ""),
        ),
        (status.redirect_uri_ok, "Redirect URI set (`…/oauth2callback`)"),
        (status.cookie_secret_ok, "Cookie secret ≥ 32 characters"),
        (status.bootstrap_admins_ok, "Bootstrap admins listed"),
    ]
    for ok, label in checks:
        st.markdown(f"- {'Pass' if ok else 'Fail'}: {label}")
    if status.ready:
        st.success("SAML→OIDC bridge env checklist: ready (SSO still requires `DOCKING_PRO_SSO_ENABLED=1`).")
    else:
        st.warning("SAML→OIDC bridge env checklist: not ready — fix Fail items above.")
    with st.expander("Readiness notes", expanded=False):
        for note in status.notes:
            st.markdown(f"- {note}")
    st.caption(
        "Docs: `docs/SAML_BRIDGES.md`, `docs/SAML_SSO_OPTIONS.md` (Option B), "
        "`docs/SSO_SETUP.md` § SAML federation via OIDC bridge."
    )

    st.divider()
    st.markdown("**SCIM provisioning**")
    token_configured = scim_enabled()
    st.markdown(f"- Token configured: **{'yes' if token_configured else 'no'}**")
    st.caption(
        f"SCIM base URL hint: `https://<api-host>:8000{scim_base_path()}` "
        "(same host/port as the REST API `/health`). "
        "Bearer token value is never shown here. Full setup: `docs/SCIM_SETUP.md`."
    )
    if not token_configured:
        st.info(
            "Set `DOCKING_PRO_SCIM_TOKEN` in `.env` and restart the API to enable SCIM. "
            "See `docs/SCIM_SETUP.md`."
        )

    st.divider()
    st.markdown("**License metering** (seats / jobs this UTC month)")
    summary = metering_summary()
    seats_used = summary.get("seats_used")
    seats_limit = summary.get("seats_limit")
    jobs_used = summary.get("jobs_used")
    jobs_limit = summary.get("jobs_limit")

    limits_unknown = bool(summary.get("limits_unknown"))

    col_seats, col_jobs = st.columns(2)
    with col_seats:
        st.metric(
            "Seats used / limit",
            _format_quota(seats_used, seats_limit, unknown=limits_unknown),
        )
    with col_jobs:
        st.metric(
            "Jobs used / limit (UTC month)",
            _format_quota(jobs_used, jobs_limit, unknown=limits_unknown),
        )

    if _quota_soft_warning(seats_used, seats_limit):
        st.warning(
            f"Seat usage is at or above 80% of the license limit "
            f"({seats_used}/{seats_limit}). Raise `DOCKING_PRO_LICENSE_SEATS` or free a billable seat."
        )
    if _quota_soft_warning(jobs_used, jobs_limit):
        st.warning(
            f"Job usage this UTC month is at or above 80% of the license limit "
            f"({jobs_used}/{jobs_limit}). Raise `DOCKING_PRO_LICENSE_JOBS_PER_MONTH` or wait for next month."
        )

    if summary.get("limits_unknown"):
        # A null limit is "unlimited" only when nothing was configured. A quota
        # that was configured and failed to load used to reach this block as two
        # Nones and render "unlimited for both dimensions" — on a 25-seat licence
        # whose entitlements file had a trailing comma.
        st.error(
            "Seat and job limits could not be read, so they are **unknown, not "
            f"unlimited**: {summary.get('limits_error')}. Approving a billable user "
            "is refused until this is fixed; pipeline runs are still allowed. Fix "
            "`DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON` / `DOCKING_PRO_LICENSE_SEATS` "
            "(see `docs/IDENTITY_METERING.md`), or unset them for a genuinely "
            "unlimited licence."
        )
    elif seats_limit is None and jobs_limit is None:
        st.caption(
            "No seat or job quotas configured — unlimited for both dimensions. "
            "Optional: `DOCKING_PRO_LICENSE_SEATS`, `DOCKING_PRO_LICENSE_JOBS_PER_MONTH`, "
            "or `DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON` (see `docs/IDENTITY_METERING.md`)."
        )
    elif not summary.get("enforcement_active"):
        st.caption("Quotas are visible but enforcement is inactive for this install.")
    else:
        st.caption(
            "Enforcement is active when limits are set: approving billable users consumes seats; "
            "pipeline starts consume monthly jobs. Operational run charts remain under "
            "**Usage & cloud queue** above."
        )


def _render_run_history_section() -> None:
    st.subheader("Run history")
    if not get_tier_manager().is_feature_enabled(Feature.RUN_HISTORY):
        st.info(pro_feature_label("Detailed run manifests and history"))
        return

    history = list_run_history()
    if not history:
        st.info("Run history folders appear here after your first docking job.")
        return

    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Run": item.get("run_id"),
                    "Project": item.get("project_name"),
                    "Status": item.get("status"),
                    "Config hash": item.get("config_hash"),
                }
                for item in history
            ]
        ),
        use_container_width=True,
        hide_index=True,
    )


def _yn(flag: bool) -> str:
    return "yes" if flag else "no"


def _render_eln_connectors_section() -> None:
    """Enterprise ELN/LIMS connector status (enabled vs configured; no secrets)."""
    _render_section_heading("ELN / LIMS connectors", help_body=_ELN_CONNECTORS_HELP)
    if not get_tier_manager().is_feature_enabled(Feature.ELN_CONNECTORS):
        st.info(enterprise_feature_label("ELN / LIMS connectors (Benchling / Dotmatics / CDD)"))
        return
    # Same Manager/Admin gate as audit export and usage dashboard.
    if not can(Permission.VIEW_AUDIT_TRAIL):
        st.caption("Viewing ELN connector status requires the Manager or Admin role.")
        return

    from docking_pro.integrations.eln.config import (
        ELN_ENABLED_ENV,
        list_connector_statuses,
        probe_connector_connection,
        setup_caption_for,
    )

    statuses = list_connector_statuses()
    enabled_keys = [row.key for row in statuses if row.enabled]
    if enabled_keys:
        st.caption(
            f"`{ELN_ENABLED_ENV}` = {', '.join(enabled_keys)}. "
            "Secret values are never shown here — only whether each connector is ready."
        )
    else:
        st.caption(
            f"No connectors enabled. Set `{ELN_ENABLED_ENV}=benchling` (comma list) in `.env` "
            "and restart. See `docs/ELN_CONNECTORS.md`."
        )

    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Connector": row.display_name,
                    "Key": row.key,
                    "Enabled": _yn(row.enabled),
                    "Registered": _yn(row.registered),
                    "Configured": _yn(row.configured),
                }
                for row in statuses
            ]
        ),
        use_container_width=True,
        hide_index=True,
    )

    for row in statuses:
        with st.expander(f"{row.display_name} setup", expanded=False):
            st.caption(setup_caption_for(row.key))
            if row.enabled and row.configured:
                st.success("Enabled and configured — hits will push after successful runs.")
            elif row.enabled and not row.configured:
                st.warning("Enabled but missing required env vars (or still using placeholders).")
            elif not row.enabled and row.configured:
                st.info(f"Configured but not listed in `{ELN_ENABLED_ENV}`.")

    testable = [row.key for row in statuses if row.enabled]
    if testable:
        choice = st.selectbox(
            "Test connection",
            options=testable,
            format_func=lambda key: next(
                (row.display_name for row in statuses if row.key == key), key
            ),
            key="eln_test_connector_sel",
        )
        if st.button("Test connection", key="eln_test_connection_btn"):
            result = probe_connector_connection(choice)
            if result.ok:
                st.success(result.message)
            else:
                st.error(result.message)

    _render_benchling_dry_run_wizard(statuses)


def _render_benchling_dry_run_wizard(statuses) -> None:
    """Short Admin wizard: readiness → preview → optional confirmed live sample push."""
    bench = next((row for row in statuses if row.key == "benchling"), None)
    if bench is None:
        return

    with st.expander("Benchling dry-run wizard", expanded=False):
        st.caption(
            "Prove Benchling wiring before a full docking run. "
            "The sample is for **integration testing only** — not a real docking result. "
            "A live sample push **writes assay result rows** to your Benchling tenant. "
            "See `docs/ELN_CONNECTORS.md` (Dry-run wizard). "
            "Unrelated to Run-tab pipeline dry-run validation."
        )

        st.markdown("**1. Readiness**")
        ready_bits = [
            f"Enabled: {_yn(bench.enabled)}",
            f"Registered: {_yn(bench.registered)}",
            f"Configured: {_yn(bench.configured)}",
        ]
        st.write(" · ".join(ready_bits))
        if not bench.enabled:
            st.warning(
                "Benchling is not in `DOCKING_PRO_ELN_ENABLED`. Add `benchling`, then restart."
            )
        elif not bench.configured:
            st.warning("Benchling is enabled but not fully configured (or still using placeholders).")

        if st.button("Check readiness (ping)", key="eln_benchling_dryrun_ping_btn"):
            from docking_pro.integrations.eln.config import probe_connector_connection

            probe = probe_connector_connection("benchling")
            if probe.ok:
                st.success(probe.message)
            else:
                st.error(probe.message)

        st.markdown("**2. Preview sample payload**")
        from docking_pro.integrations.eln.payload import build_eln_dry_run_payload

        sample = build_eln_dry_run_payload()
        st.caption(
            f"{len(sample.ligands)} synthetic ligand(s) · source=`{sample.source}` · "
            f"run_id=`{sample.run_id}` · names like `ELN_DRYRUN_01`."
        )
        preview_rows = [
            {
                "ligand_name": lig.ligand_name,
                "smiles": lig.smiles,
                "best_affinity": lig.best_affinity,
                "target": lig.target,
            }
            for lig in sample.ligands
        ]
        st.dataframe(pd.DataFrame(preview_rows), use_container_width=True, hide_index=True)
        with st.expander("JSON preview (fields that would POST)", expanded=False):
            st.json(sample.to_dict())

        st.markdown("**3. Live dry-run (optional)**")
        st.caption(
            "Ping only reads your configured schema. "
            "Push creates real Benchling assay-result rows labeled as dry-run demos."
        )
        confirmed = st.checkbox(
            "I understand this creates assay result rows in our Benchling tenant",
            key="eln_benchling_dryrun_confirm",
            value=False,
        )
        push_clicked = st.button(
            "Push dry-run sample (live)",
            key="eln_benchling_dryrun_push_btn",
            disabled=not confirmed,
        )
        if push_clicked:
            if not confirmed:
                st.error("Confirm the checkbox before pushing a live dry-run sample.")
            elif not bench.enabled or not bench.configured:
                st.error("Benchling must be enabled and configured before a live dry-run push.")
            else:
                from docking_pro.integrations.eln.dispatch import get_registered_connectors

                connector = get_registered_connectors().get("benchling")
                if connector is None:
                    st.error("Benchling connector is not registered.")
                else:
                    result = connector.push_hits(sample)
                    if result.ok:
                        msg = "Live dry-run push succeeded."
                        if result.external_id:
                            msg += f" Benchling id: `{result.external_id}`."
                        st.success(msg)
                    else:
                        st.error(f"Live dry-run push failed: {result.error or 'unknown error'}")


def render_admin_tab(*, active_station: str | None, sso_identity: UserIdentity | None) -> None:
    """Full Admin tab: compliance, optional user management, run history."""
    if not active_station:
        st.warning("Select a Docking Station to view admin tools.")
        return

    st.caption("Enterprise compliance, team workspace, user roles, and run audit history.")

    _render_compliance_section(active_station)

    st.divider()
    _render_compliance_pack_section(active_station)

    st.divider()
    _render_retention_section(active_station)

    st.divider()
    _render_usage_dashboard_section()

    st.divider()
    _render_identity_metering_section()

    st.divider()
    _render_eln_connectors_section()

    st.divider()
    if sso_identity is not None and can(Permission.MANAGE_USERS):
        render_user_management_panel()
        st.divider()
        render_station_access_panel()
        st.divider()
        render_api_keys_panel()
    elif sso_identity is not None:
        st.subheader("User management")
        st.info("User management requires the Admin role.")
    else:
        st.subheader("User management")
        st.caption("Sign in with SSO on an Enterprise install to manage users.")

    st.divider()
    _render_run_history_section()
