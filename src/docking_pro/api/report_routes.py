"""Report a problem: the one bundle a user can send us, and the routes for it.

Today reporting a fault is four manual steps — read the log, download the
diagnostics file, write an email, attach it — and what arrives is a description
to match against a log by hand. This is the other end of the error catalogue:
the user presses **Report this problem**, sees *exactly* what will be sent, and
sends it; we get the code, the reference, and the lines around the failure.

The promise this module has to keep, because it is the reason labs refuse cloud
tools at all:

    No structure, no SMILES and no compound or target name leaves the PC
    unless the user ticks "Attach this job's input files", which is off.

That is not a matter of the user reading the preview carefully. Three things
enforce it, and ``tests/test_report_bundle.py`` tests each:

1. ``scrub`` from :mod:`docking_pro.api.product_routes` removes emails, keys,
   bearer tokens, Windows and POSIX user names, IP addresses and query strings.
2. ``redact_log_text`` from :mod:`docking_pro.shared.diagnostics` drops lines
   holding credentials and replaces absolute paths and SMILES.
3. **Pseudonymisation**: the names this install actually uses — its stations,
   its ligands, its receptors, its runs — are replaced by stable tokens
   (``<ligand-1>``, ``<receptor-2>``). A log line keeps its shape and its
   timing, so it is still worth reading, while the identity of the molecule
   stays on the lab's machine. The preview shows the user the mapping, which
   is never sent, so they can read our answer back onto their own names.

Nothing here sends anything by itself. The preview route posts nothing, and the
send route refuses unless the user asked and an endpoint is configured.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import re
import sys
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from docking_pro.api.product_routes import (
    current_tier_name,
    http_url,
    post_json,
    product_config,
    product_version,
    scrub,
)
from docking_pro.logging_config import get_logger
from docking_pro.paths import get_project_root, rel
from docking_pro.shared.diagnostics import redact_diagnostics_text, redact_log_text

logger = get_logger(__name__)

#: Shape of what we post. Bumped only when a field's meaning changes, so the
#: endpoint can keep accepting older clients (which is why it redacts again).
REPORT_SCHEMA = "arene-report/1"

#: How much of the log goes with a report. A few hundred lines is what the plan
#: promises and what is useful; more is a diagnostics download, not a report.
LOG_TAIL_LINES = 400
MAX_USER_TEXT = 4000
#: The endpoint caps a report at 5 MB; stop well inside that.
MAX_PAYLOAD_BYTES = 2 * 1024 * 1024


# --------------------------------------------------------------- the facts


def _read_text(path: Path, limit: int = 400) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit].strip()
    except OSError:
        return ""


def _wsl_facts() -> dict[str, Any]:
    """What can be seen about WSL *from inside* it.

    The Windows build and the WSL version are not visible here; the desktop
    shell knows them and passes them in as ``host`` (scrubbed like everything
    else), so a report from a WSL install still names both.
    """
    proc_version = _read_text(Path("/proc/version"))
    return {
        "kernel": platform.release(),
        "is_wsl": "microsoft" in proc_version.lower(),
        "proc_version": scrub(proc_version, 200),
    }


def _gpu_facts() -> dict[str, Any]:
    """GPU facts without running anything.

    No subprocess: a report is raised when something is already wrong, and
    shelling out to ``nvidia-smi`` on a broken driver is a good way to hang the
    one request whose job is to tell us the app is broken. Under WSL the
    Windows driver projects ``libcuda.so.1`` into ``/usr/lib/wsl/lib``, so its
    presence is the signal that matters.
    """
    return {
        "gnina_gpu_env": os.environ.get("GNINA_GPU", ""),
        "wsl_libcuda": Path("/usr/lib/wsl/lib/libcuda.so.1").exists(),
        "nvidia_dev": Path("/dev/nvidia0").exists() or Path("/dev/nvidiactl").exists(),
        "dxg_dev": Path("/dev/dxg").exists(),
    }


def _machine_facts() -> dict[str, Any]:
    mem_kb = 0
    for line in _read_text(Path("/proc/meminfo"), 200).splitlines():
        if line.startswith("MemTotal:"):
            digits = re.sub(r"\D", "", line)
            mem_kb = int(digits) if digits else 0
            break
    try:
        usage = os.statvfs(str(get_project_root()))
        free_gb = round(usage.f_bavail * usage.f_frsize / (1024**3), 1)
    except (OSError, AttributeError, ValueError):
        free_gb = None
    return {
        "os": f"{platform.system()} {platform.release()}",
        "python": sys.version.split()[0],
        "cpus": os.cpu_count(),
        "memory_gb": round(mem_kb / (1024**2), 1) if mem_kb else None,
        "data_free_gb": free_gb,
    }


def _update_facts() -> dict[str, Any]:
    """Which update address this install asks, and whether it checks at all.

    The address actually asked is the payload's own ``update_manifest_url``
    field; what is here is the rest of the picture - what this install was
    configured with, and whether it checks, verifies and follows a redirect
    at all. An install that is not asking, or cannot verify, will never take
    a new address, and during a host move those are the ones to chase
    (``docs/decisions/UPDATE_HOSTING_AND_AWS_ACCOUNTS.md``). Vendor
    configuration only: no lab data is involved.
    """
    from docking_pro.api.product_routes import (
        update_checks_enabled,
        update_public_key,
        update_redirect_allowed,
    )

    cfg = product_config()
    configured = http_url(cfg.get("update_manifest_url"))
    return {
        "configured_manifest_url": scrub(configured, 300) if configured else None,
        "checks_enabled": update_checks_enabled(),
        "signature_checked": bool(update_public_key(cfg)),
        "follows_manifest_url": update_redirect_allowed(cfg),
    }


def collect_facts(host: dict[str, Any] | None = None) -> dict[str, Any]:
    """Everything about the machine that goes with a report, and nothing else."""
    facts: dict[str, Any] = {
        "machine": _machine_facts(),
        "wsl": _wsl_facts(),
        "gpu": _gpu_facts(),
        "deploy": os.environ.get("DOCKING_PRO_DEPLOY", ""),
        "updates": _update_facts(),
    }
    if host:
        # Supplied by the desktop shell: Windows build, WSL version, distro name.
        facts["host"] = {
            str(k)[:40]: scrub(v, 200) for k, v in list(host.items())[:20]
        }
    return facts


def licence_fingerprint() -> str | None:
    """SHA-256 of the licence key, first 16 hex characters — never the key.

    Enough to say which customer a report came from without the report holding
    a secret, and enough for the endpoint to rate-limit per customer.
    """
    key = os.environ.get("DOCKING_PRO_LICENSE_KEY", "").strip()
    if not key:
        return None
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def update_channel() -> str:
    raw = str(os.environ.get("DOCKING_PRO_UPDATE_CHANNEL", "") or "").strip().lower()
    return raw if raw in {"stable", "beta"} else "stable"


def update_manifest_url() -> str | None:
    """Where this install looks for updates, scrubbed, or None.

    The channel alone does not say *which host* an install updates from, and
    that is the question we cannot answer any other way. Updates ship from
    GitHub Releases today and move to our own origin later
    (``docs/decisions/UPDATE_HOSTING_AND_AWS_ACCOUNTS.md``); the installs that
    have not moved are otherwise invisible to us, and a migration you cannot
    see the end of is a migration you cannot finish.

    This is the address the install *asks*, which is the configured one
    unless a signed manifest moved it to another host
    (:mod:`docking_pro.updates.source`). Reporting the configured address
    instead would answer the wrong question precisely when it matters: during
    a host move, the installs that have taken the new address and those that
    have not would look identical. The configured address is in
    ``facts["updates"]`` beside it.

    ``http_url`` first, so a mistyped or non-http value is reported as absent
    rather than as a URL; ``scrub`` after, like every other fact, which also
    drops a query string — a manifest URL has no business carrying one, and if
    one ever did it would be the last thing we would want in a report.
    """
    from docking_pro.updates.source import resolve_manifest_url

    url, _recorded = resolve_manifest_url(http_url(product_config().get("update_manifest_url")))
    return scrub(url, 300) if url else None


# ------------------------------------------------------- free-text SMILES

#: A token that *might* be a SMILES. Deliberately loose: it only selects
#: candidates, and RDKit decides. Eight characters minimum so ordinary short
#: words ("No", "Co", "CNS") are never candidates, and at least one character
#: that prose does not use inside a word.
_SMILES_CANDIDATE_RE = re.compile(r"(?<![\w])([A-Za-z0-9@+\-\[\]\(\)=#$%/\\.]{8,200})(?![\w])")
_SMILES_MARKER_RE = re.compile(r"[=#\[\]()0-9]")


def _is_smiles(token: str) -> bool:
    """True when ``token`` really is a molecule, as RDKit reads it.

    RDKit is the arbiter rather than a regex because the alternative is either
    missing a pasted structure or redacting ordinary English. "Caffeine" looks
    like a SMILES to a character class and is not one; RDKit says so.
    """
    if not _SMILES_MARKER_RE.search(token):
        return False
    try:
        from rdkit import Chem
        from rdkit import RDLogger

        RDLogger.DisableLog("rdApp.*")
        return Chem.MolFromSmiles(token) is not None
    except Exception:
        # No RDKit, or it refused to load: redact the candidate rather than
        # risk sending a structure. Over-redacting free text is recoverable;
        # sending a lab's compound is not.
        return True


def redact_free_text_smiles(text: str) -> str:
    """Replace any structure a user pasted into their own words.

    ``redact_diagnostics_text`` catches ``smiles="..."`` and ``SMILES: ...``.
    This catches the other case, which is the common one: somebody pastes the
    structure bare into "what were you doing".
    """
    if not text:
        return text

    def _sub(match: re.Match[str]) -> str:
        token = match.group(1)
        return "[structure redacted]" if _is_smiles(token) else token

    return _SMILES_CANDIDATE_RE.sub(_sub, text)


# ------------------------------------------------------- pseudonymisation


def _stems(directory: Path, suffixes: tuple[str, ...]) -> list[str]:
    try:
        return [
            p.stem
            for p in directory.iterdir()
            if p.is_file() and p.suffix.lower() in suffixes
        ]
    except OSError:
        return []


def _config_ligands() -> list[str]:
    """Ligand names the active station's own config holds.

    A ligand can be named in the config with no artefact left on disk (its file
    tidied away, or never written), and its name then reached the bundle
    verbatim. Only the station's own file is read: never the product default,
    whose demo names are not this lab's.
    """
    try:
        import yaml

        from docking_pro.paths import get_active_station, station_root

        sid = get_active_station()
        if not sid:
            return []
        root = station_root(sid)
        for name in ("config_master.yaml", "config.yaml"):
            path = root / name
            if path.exists():
                data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
                ligands = data.get("ligands") if isinstance(data, dict) else None
                return [str(k) for k in ligands] if isinstance(ligands, dict) else []
    except Exception:  # noqa: BLE001 - a names helper must never break a report
        return []
    return []


def _station_names() -> list[str]:
    root = get_project_root() / "workspaces"
    try:
        return [p.name for p in root.iterdir() if p.is_dir()]
    except OSError:
        return []


# Pose output outlives its input. A ligand whose .sdf/.pdbqt has been deleted,
# archived or tidied after a run is invisible to _stems(), so its name was never
# mapped and went into the bundle verbatim. These read the names back off the
# output tree, which persists: results/docked_poses is the live one and
# runs/<run_id>/docked_poses the copy each run leaves behind.
_ENGINE_DIRS = ("gnina_out", "vina_out", "cxfigs", "plip_out")
_POSE_SUFFIXES = (
    "_cpx_protonated",
    "_protonated",
    "_gnina",
    "_cpx","_screening_results", "_results", "_docked", "_poses", "_pose", "_out")


def _pose_dirs() -> list[Path]:
    dirs: list[Path] = []
    live = rel("results", "docked_poses")
    if live.is_dir():
        dirs.append(live)
    try:
        for run in rel("runs").iterdir():
            archived = run / "docked_poses"
            if archived.is_dir():
                dirs.append(archived)
    except OSError:
        pass
    return dirs


def _reduce_pose_stem(stem: str, target: str) -> list[str]:
    """Every name a pose file's stem could be referring to, longest first.

    Measured on the live install, a pose file is
    ``docked_poses/CA_IX/<name>_ref_prot_1_CA_IX_docked.pdbqt`` while the log
    writes ``<name>_ref_prot_1``. So ONE strip is not enough -- the target
    segment sits between the name and the pipeline suffix, and stripping only
    ``_docked`` leaves ``<name>_ref_prot_1_CA_IX``, which matches nothing in a
    log line. Strip repeatedly, and strip the target by its own directory name
    rather than by guessing where it starts. Every intermediate form is kept:
    over-collecting costs a token that never matches, under-collecting leaks.
    """
    out = [stem]
    current = stem
    for _ in range(4):
        lowered = current.lower()
        for suffix in _POSE_SUFFIXES:
            if lowered.endswith(suffix) and len(current) > len(suffix):
                current = current[: -len(suffix)]
                break
        else:
            tail = "_" + target.lower()
            if target and lowered.endswith(tail) and len(current) > len(tail):
                current = current[: -len(tail)]
            else:
                break
        out.append(current)
    return out


def _pose_target_names() -> list[str]:
    out: list[str] = []
    for directory in _pose_dirs():
        try:
            out += [p.name for p in directory.iterdir() if p.is_dir()]
        except OSError:
            continue
    return out


def _pose_ligand_stems() -> list[str]:
    """Ligand names under every pose directory, with pipeline suffixes stripped.

    Both the full stem and its stripped form are returned. _POSE_SUFFIXES is
    drawn from the naming this repo actually writes, so a suffix we have not
    seen degrades to the full stem -- still more than globbing inputs alone.
    """
    out: list[str] = []
    for directory in _pose_dirs():
        try:
            targets = [p for p in directory.iterdir() if p.is_dir()]
        except OSError:
            continue
        for target in targets:
            try:
                stems = [p.stem for p in target.iterdir() if p.is_file()]
            except OSError:
                continue
            for stem in stems:
                out += _reduce_pose_stem(stem, target.name)
    return out


def _engine_output_stems() -> list[str]:
    """Ligand names under flat engine-output directories.

    Measured on the live install, one of four stations (WJ_Gnina) has an EMPTY
    ligand discovery set under every other source -- no ligands/, no
    pdbqt_ligands/, no poses, no results CSV -- while 73 compound-named files sit
    in gnina_out/. Its names exist on disk ONLY here. These directories are flat,
    not nested under a target the way docked_poses/ is, so they get their own
    walk; the stem reduction is the same, with "" as the target.
    """
    out: list[str] = []
    for name in _ENGINE_DIRS:
        directory = rel(name)
        try:
            entries = [p for p in directory.iterdir() if p.is_file()]
        except OSError:
            continue
        for entry in entries:
            out += _reduce_pose_stem(entry.stem, "")
    return out


def _result_csv_ligands(max_rows: int = 5000) -> list[str]:
    """Column 1 of every ``docking_results.csv`` this install has written.

    The run's record of record, and the on-disk form of the run manifest
    ``local_names``' docstring rejected: it survives when every artefact is
    tidied. NOT universal -- measured on the live install it is present in two of
    four stations -- so this is an additional source, never a replacement.
    """
    out: list[str] = []
    paths = [rel("results", "docking_results.csv")]
    try:
        paths += [run / "docking_results.csv" for run in rel("runs").iterdir() if run.is_dir()]
    except OSError:
        pass
    for path in paths:
        try:
            with path.open(encoding="utf-8", errors="replace", newline="") as handle:
                for index, row in enumerate(csv.reader(handle)):
                    if index > max_rows:
                        break
                    if row and row[0].strip() and row[0].strip().lower() != "ligand":
                        out.append(row[0].strip())
        except (OSError, csv.Error):
            continue
    return out


def local_names() -> dict[str, list[str]]:
    """The names this install uses, by kind, longest first.

    Read from the workspace rather than from a run manifest on purpose: a log
    tail can mention a ligand from an earlier run, and the promise is about the
    whole tail, not about one job.
    """
    names: dict[str, list[str]] = {
        "ligand": sorted(
            set(
                _stems(rel("pdbqt_ligands"), (".pdbqt",))
                + _stems(rel("ligands"), (".sdf", ".mol", ".mol2", ".smi"))
                + _pose_ligand_stems()
                + _result_csv_ligands()
                + _engine_output_stems()
                + _config_ligands()
            )
        ),
        "receptor": sorted(
            set(
                _stems(rel("proteins", "raw"), (".pdb", ".cif"))
                + _stems(rel("pdbqt_receptors"), (".pdbqt",))
                + _pose_target_names()
            )
        ),
        "station": sorted(set(_station_names())),
    }
    for kind in names:
        # Longest first, so "aspirin_tautomer_2" is replaced before "aspirin"
        # and no fragment of a longer name survives as a token.
        names[kind] = sorted({n for n in names[kind] if len(n) >= 3}, key=len, reverse=True)
    return names


def build_name_map(names: dict[str, Iterable[str]]) -> dict[str, str]:
    """``{real name: <kind-n>}``, stable within one report.

    Stays on this machine. It is shown in the preview so the user can read our
    answer back onto their own names, and it is never part of the payload.
    """
    mapping: dict[str, str] = {}
    for kind, values in names.items():
        for index, name in enumerate(values, start=1):
            mapping[name] = f"<{kind}-{index}>"
    return mapping


def visible_name_map(name_map: dict[str, str], payload: dict[str, Any]) -> dict[str, str]:
    """The entries of ``name_map`` whose placeholder appears in ``payload``."""
    text = json.dumps(payload, ensure_ascii=False)
    return {real: alias for real, alias in name_map.items() if alias in text}


def pseudonymise(text: str, name_map: dict[str, str]) -> str:
    """Replace every known local name in ``text`` with its token."""
    if not text or not name_map:
        return text
    # Longest first so a name that contains another is replaced whole.
    for name in sorted(name_map, key=len, reverse=True):
        if not name:
            continue
        # Plain substring, deliberately: the name is frequently a PREFIX of a
        # longer token in the real log ("<name>_prot_2"), so anchoring here would
        # stop redacting the shapes that actually leak. The >= 3 floor above is
        # what keeps this from replacing blind; see F2 in
        # docs/reviews/sec-isolation-2026-12-29/FINDINGS.md for why the floor
        # stays and what closing it would cost.
        text = re.sub(re.escape(name), name_map[name], text, flags=re.IGNORECASE)
    return text


# ----------------------------------------------------------- the log tail


def _log_file() -> Path | None:
    for candidate in (rel("logs", "docking_pro.log"), get_project_root() / "logs" / "docking_pro.log"):
        if candidate.is_file():
            return candidate
    return None


def log_tail(name_map: dict[str, str], lines: int = LOG_TAIL_LINES) -> list[str]:
    """The last log lines, credential-stripped, path- and SMILES-redacted, and
    pseudonymised — in that order, because each step assumes the previous one."""
    path = _log_file()
    if path is None:
        return []
    try:
        raw = path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
    except OSError:
        return []
    redacted = redact_log_text("\n".join(raw)).splitlines()
    return [pseudonymise(scrub(line, 2000), name_map) for line in redacted]


# --------------------------------------------------------------- payload


class ReportIn(BaseModel):
    """What the UI sends us. Every field optional but the consent to send."""

    code: str = Field(default="", max_length=10)
    ref: str = Field(default="", max_length=20)
    user_text: str = Field(default="", max_length=MAX_USER_TEXT)
    reply_to: str = Field(default="", max_length=200)
    run_id: str = Field(default="", max_length=120)
    job_id: str = Field(default="", max_length=120)
    #: Off by default, and the only way a structure can ever be attached.
    include_inputs: bool = False
    #: Facts only the desktop shell can see (Windows build, WSL version).
    host: dict[str, Any] | None = None


def _clean_email(value: str) -> str:
    text = str(value or "").strip()
    return text if re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", text) else ""


# -------------------------------------------------- the endpoint's answer

#: A ticket is short and quotable down a phone line (``AR-1042``), and a
#: version is shorter still. These are caps on what we will show, not on what
#: the endpoint may say.
MAX_TICKET = 32
MAX_FIXED_IN = 32


def _clean_scalar(value: Any, allowed: str, limit: int) -> str | None:
    """``value`` reduced to ``allowed`` characters and ``limit``, or None.

    Anything that is not a plain scalar — an object, a list, null — is not a
    ticket number, and is dropped rather than stringified into one.
    """
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return None
    text = re.sub(f"[^{allowed}]", "", str(value))[:limit]
    return text or None


def answer_fields(answer: Any) -> dict[str, Any]:
    """``ticket`` and ``fixed_in`` from the endpoint's answer, safe to show.

    The endpoint is ours, but this route posts to whatever ``report_url`` says,
    across the open internet, and the answer goes straight into a dialog the
    user is already reading. So it gets the same treatment as the ``code`` and
    ``ref`` the UI sends us — a character class and a length — and nothing else
    in the answer is carried across at all.
    """
    if not isinstance(answer, dict):
        return {}
    fields: dict[str, Any] = {}
    ticket = _clean_scalar(answer.get("ticket"), "A-Za-z0-9-", MAX_TICKET)
    if ticket:
        fields["ticket"] = ticket
    fixed_in = _clean_scalar(answer.get("fixed_in"), r"A-Za-z0-9.+\-", MAX_FIXED_IN)
    if fixed_in:
        fields["fixed_in"] = fixed_in
    return fields


def build_report_payload(report: ReportIn) -> tuple[dict[str, Any], dict[str, str]]:
    """The exact JSON a report sends, and the name map that stays here.

    Preview and send both call this, so the preview cannot drift from what is
    actually posted — the same rule ``build_crash_payload`` already follows.
    """
    name_map = build_name_map(local_names())
    code = re.sub(r"[^A-Za-z0-9]", "", report.code)[:10]
    ref = re.sub(r"[^A-Za-z0-9-]", "", report.ref)[:20]
    payload: dict[str, Any] = {
        "schema": REPORT_SCHEMA,
        "code": code,
        "ref": ref,
        "app_version": product_version(),
        "channel": update_channel(),
        # Which update host this install actually uses, not just which channel.
        "update_manifest_url": update_manifest_url(),
        "tier": current_tier_name(),
        "licence_fingerprint": licence_fingerprint(),
        "facts": collect_facts(report.host),
        # The user's own words, through every layer: credentials and paths
        # (scrub), labelled SMILES (redact_diagnostics_text), a bare pasted
        # structure (redact_free_text_smiles), then local names. People do put
        # all four in "what were you doing".
        "user_text": pseudonymise(
            redact_free_text_smiles(
                redact_diagnostics_text(scrub(report.user_text, MAX_USER_TEXT))
            ),
            name_map,
        ),
        "reply_to": _clean_email(report.reply_to),
        # Pseudonymised too: a run id can carry a target name.
        "run_id": pseudonymise(scrub(report.run_id, 120), name_map),
        "job_id": scrub(report.job_id, 120),
        "log_tail": log_tail(name_map),
        "inputs_attached": bool(report.include_inputs),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    return payload, name_map


def payload_size(payload: dict[str, Any]) -> int:
    return len(json.dumps(payload).encode("utf-8"))


def trim_to_size(payload: dict[str, Any], limit: int = MAX_PAYLOAD_BYTES) -> dict[str, Any]:
    """Drop log lines from the top until the payload fits.

    From the top, because the failure is at the end: a report that arrives
    without its oldest context is still useful, one that is rejected for size
    is not.
    """
    while payload_size(payload) > limit and payload.get("log_tail"):
        payload["log_tail"] = payload["log_tail"][len(payload["log_tail"]) // 4 + 1 :]
        payload["log_truncated"] = True
    return payload


# ---------------------------------------------------------------- routes


def report_endpoint() -> str | None:
    cfg = product_config()
    return http_url(cfg.get("report_url")) or http_url(cfg.get("crash_report_url"))


def support_email() -> str | None:
    return _clean_email(str(product_config().get("support_email") or "")) or None


def register_report_routes(router: APIRouter, *, auth_fn) -> None:
    @router.post("/ui/product/report/preview")
    def preview_report(
        body: ReportIn, x_api_key: str | None = Header(default=None, alias="X-API-Key")
    ) -> dict[str, Any]:
        """Byte-for-byte what pressing Send would post, plus the local name map.

        Posts nothing itself.
        """
        auth_fn(x_api_key)
        payload, name_map = build_report_payload(body)
        payload = trim_to_size(payload)
        return {
            "payload": payload,
            "size_bytes": payload_size(payload),
            # Stays on this machine; shown so the user can read our answer back
            # onto their own names. Only names that were actually replaced in
            # this payload: the full map lists every station folder, which
            # another station's user must not be shown (KNOWN-PROBLEMS #292).
            "name_map": visible_name_map(name_map, payload),
            "endpoint": report_endpoint(),
            "support_email": support_email(),
        }

    @router.post("/ui/product/report")
    def send_report(
        body: ReportIn, x_api_key: str | None = Header(default=None, alias="X-API-Key")
    ) -> dict[str, Any]:
        """Send one report, because the user pressed Send.

        Never called on its own: there is no timer, no retry queue and no
        send-on-crash path here. ``POST /ui/product/crash-reports`` is the
        separate, opt-in, off-by-default one.
        """
        auth_fn(x_api_key)
        endpoint = report_endpoint()
        payload, _ = build_report_payload(body)
        payload = trim_to_size(payload)
        if not endpoint:
            return {
                "sent": False,
                "reason": "No report address is configured on this install. Save the report instead and email it.",
                "support_email": support_email(),
            }
        try:
            status, answer = post_json(endpoint, payload)
        except (urllib.error.HTTPError,) as exc:
            logger.info("Report refused by the endpoint: %s", exc)
            return {
                "sent": False,
                "reason": f"The report service refused it (HTTP {exc.code}). Save the report instead and email it.",
                "support_email": support_email(),
            }
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.info("Report not delivered: %s", exc)
            return {
                "sent": False,
                "reason": "The report service could not be reached — this PC may be offline or behind a proxy. "
                "Save the report instead and email it.",
                "support_email": support_email(),
            }
        if not 200 <= status < 300:
            return {
                "sent": False,
                "reason": f"The report service answered HTTP {status}. Save the report instead and email it.",
                "support_email": support_email(),
            }
        # The ticket the endpoint allocated is the whole point of sending:
        # without it the user has nothing to quote back when they follow up.
        return {"sent": True, "status": status, **answer_fields(answer)}

    @router.post("/ui/product/report/file")
    def report_file(
        body: ReportIn, x_api_key: str | None = Header(default=None, alias="X-API-Key")
    ) -> dict[str, Any]:
        """The same report as a file the user can attach to an email.

        This is the offline and blocked-by-policy path, and the reason a lab
        with no outbound access is not left without a way to report anything.
        """
        auth_fn(x_api_key)
        payload, name_map = build_report_payload(body)
        payload = trim_to_size(payload)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        code = payload["code"] or "report"
        return {
            "filename": f"arene-report-{code}-{stamp}.json",
            "content": json.dumps(payload, indent=2),
            "name_map": visible_name_map(name_map, payload),
            "support_email": support_email(),
        }

    @router.get("/ui/product/report/fixed/{code}")
    def fixed_in(
        code: str, x_api_key: str | None = Header(default=None, alias="X-API-Key")
    ) -> dict[str, Any]:
        """Whether a released version already fixes ``code``.

        Reads the ``fixes`` list the release manifest carries, so an error can
        offer **Fixed in 1.0.6 · Update now** before anybody writes a report at
        all. Until the manifest exists this answers ``{"fixed_in": null}``,
        which the UI treats as "say nothing".

        The UI asks this as soon as the report form opens, so it asks no server
        unless an update address was configured on purpose: the build's shipped
        default is asked only when the user clicks "Check for updates"
        (:mod:`docking_pro.updates.source`). ``DOCKING_PRO_UPDATE_CHECK=0``
        stops it either way.
        """
        auth_fn(x_api_key)
        clean = re.sub(r"[^A-Za-z0-9]", "", code)[:10]
        url = http_url(product_config().get("update_manifest_url"))
        if not clean or not url:
            return {"code": clean, "fixed_in": None}
        from docking_pro.api.product_routes import (
            check_for_update,
            manifest_url_is_shipped_default,
            update_checks_enabled,
        )

        if not update_checks_enabled() or manifest_url_is_shipped_default(url):
            return {"code": clean, "fixed_in": None}
        try:
            info = check_for_update(url, product_version())
        except Exception as exc:  # a version check must never break an error view
            logger.info("Fixed-in lookup failed for %s: %s", clean, exc)
            return {"code": clean, "fixed_in": None}
        fixes = info.get("fixes") if isinstance(info, dict) else None
        if isinstance(fixes, list) and clean in {str(f).strip() for f in fixes}:
            return {
                "code": clean,
                "fixed_in": info.get("latest_version") or info.get("version"),
                "update_available": bool(info.get("update_available")),
            }
        return {"code": clean, "fixed_in": None}


__all__ = [
    "LOG_TAIL_LINES",
    "MAX_FIXED_IN",
    "MAX_PAYLOAD_BYTES",
    "MAX_TICKET",
    "REPORT_SCHEMA",
    "ReportIn",
    "answer_fields",
    "build_name_map",
    "build_report_payload",
    "collect_facts",
    "licence_fingerprint",
    "local_names",
    "log_tail",
    "payload_size",
    "pseudonymise",
    "redact_free_text_smiles",
    "register_report_routes",
    "report_endpoint",
    "trim_to_size",
    "update_channel",
    "update_manifest_url",
]
