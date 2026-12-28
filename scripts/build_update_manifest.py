#!/usr/bin/env python3
"""Build the signed ``latest.json`` that tells an install what to download.

    python3 scripts/build_update_manifest.py 1.0.6 \
        --channel stable \
        --base-url https://github.com/arene19/arene-docking-releases/releases/download/v1.0.6 \
        --payload code:release/arene-docking-1.0.6-code.areneupdate \
        --payload full:release/arene-docking-1.0.6-full.areneupdate \
        --since v1.0.5 \
        --output release/latest.json

Three payload kinds, one mechanism:

``code``
    The Python application and the web UI. Small, and the common case — most
    fixes are here. Gated on ``base_sha256``: it may only be applied to an
    install whose current code matches, because a diff-shaped update onto an
    unknown base is how you brick a customer.
``desktop``
    The Tauri shell. Shipped as the signed NSIS bundle, run silently.
``full``
    Everything, including the WSL rootfs. Big, and what an install takes when
    it is too far behind for a code update, or when the base does not match.

Announce-only
    No payload at all, only ``--download-url``: the manifest tells an install
    that a version exists and where to get it, and nothing is applied. This is
    how a Docker-pack release reaches the labs already running one - they take
    it with ``update-from-pack``, because a pack is not something an install
    swaps for itself. A manifest with neither a payload nor a link is still
    refused: it would announce a version nobody can get.

The ``fixes`` list is collected from ``Fixes: E2104`` trailers in the commits
since the previous tag, so an error view can say *Already fixed in 1.0.6*
without anybody maintaining a second list. A trailer naming a code the
catalogue does not define fails the build: the alternative is a release that
promises a fix for an error nobody can look up.

Exit status: 0 fine, 1 refused, 2 usage error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from update_signing import sign_manifest  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
CATALOGUE = REPO / "src" / "docking_pro" / "errors" / "catalogue.json"
KINDS = ("code", "desktop", "full")
TRAILER = re.compile(r"^\s*Fixes:\s*(.+?)\s*$", re.I | re.M)
CODE = re.compile(r"\b([A-Z]\d{4})\b")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ------------------------------------------------------------------ fixes


def fixes_since(ref: str) -> list[str]:
    """Error codes named by ``Fixes:`` trailers since ``ref``.

    Read from git rather than from a hand-kept list, because a hand-kept list
    is the thing that silently stops being true.
    """
    try:
        log = subprocess.run(
            ["git", "log", "--format=%B%x00", f"{ref}..HEAD"],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        sys.exit(f"Could not read the commits since {ref}: {exc}")
    found: list[str] = []
    for message in log.split("\x00"):
        for trailer in TRAILER.findall(message):
            for code in CODE.findall(trailer.upper()):
                if code not in found:
                    found.append(code)
    return sorted(found)


def known_codes() -> set[str] | None:
    """The catalogue's codes, or None when this checkout has no catalogue.

    Returns None rather than an empty set so "no catalogue here" and "a
    catalogue with nothing in it" stay different things: the first is a
    checkout predating the error catalogue, the second is a bug.
    """
    if not CATALOGUE.is_file():
        return None
    try:
        data = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit(f"The error catalogue is unreadable: {exc}")
    codes = data.get("codes") if isinstance(data, dict) else None
    if isinstance(codes, dict):
        return set(codes)
    if isinstance(data, dict):
        return {k for k in data if re.fullmatch(r"[A-Z]\d{4}", k)}
    return set()


def check_fixes(fixes: list[str], *, strict: bool) -> list[str]:
    known = known_codes()
    if known is None:
        if fixes:
            print(
                f"warning: this checkout has no error catalogue at {CATALOGUE}, so the "
                f"{len(fixes)} code(s) in Fixes: trailers could not be checked",
                file=sys.stderr,
            )
        return fixes
    unknown = [code for code in fixes if code not in known]
    if unknown:
        message = (
            f"Fixes: trailers name {len(unknown)} code(s) the catalogue does not define: "
            f"{', '.join(unknown)}.\n"
            "Add them to src/docking_pro/errors/catalogue.json, or correct the trailers. "
            "A release must not promise a fix for an error nobody can look up."
        )
        if strict:
            sys.exit(message)
        print(f"warning: {message}", file=sys.stderr)
    return fixes


# --------------------------------------------------- maintenance exemption
#
# A lapsed-maintenance install is still offered a release that only fixes a
# security or data-loss error. The release does not say so in a flag value:
# the builder derives it from the catalogue's per-code ``severity``, so the
# exemption can only ever name codes the catalogue already classes that way.
# The client re-checks the same rule (licence hardening, updates/client.py).

SEVERITIES = ("security", "data-loss")  # first wins when both appear
_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def catalogue_severities() -> dict[str, str]:
    """Code -> severity for every catalogue code that has a known one."""
    if not CATALOGUE.is_file():
        sys.exit(
            f"--maintenance-exempt needs the error catalogue at {CATALOGUE}, "
            "to see which fixed codes are security or data-loss fixes"
        )
    try:
        data = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit(f"The error catalogue is unreadable: {exc}")
    codes = data.get("codes") if isinstance(data, dict) and isinstance(data.get("codes"), dict) else data
    if not isinstance(codes, dict):
        return {}
    return {
        code: entry["severity"]
        for code, entry in codes.items()
        if isinstance(entry, dict) and entry.get("severity") in SEVERITIES
    }


def maintenance_exemption(version: str, since: str, fixes: list[str]) -> dict[str, Any]:
    """The signed ``maintenance_exempt`` block, or exit saying why there is none.

    "Fixes-only" is defined as a patch release over the ``--since`` tag (same
    major.minor), because that is the only kind the client exempts.
    """
    if not since:
        sys.exit("--maintenance-exempt needs --since: the exemption is built from the fixes since that tag")
    new, old = _VERSION.match(version), _VERSION.match(since)
    if not new or not old:
        sys.exit(
            f"--maintenance-exempt needs both versions as MAJOR.MINOR.PATCH, got {version!r} over --since {since!r}"
        )
    new_t, old_t = tuple(map(int, new.groups())), tuple(map(int, old.groups()))
    if new_t[:2] != old_t[:2] or new_t[2] <= old_t[2]:
        sys.exit(
            f"--maintenance-exempt is only for a patch release: {version} over {since} is not "
            f"{old_t[0]}.{old_t[1]}.x with a higher patch. A minor or major release is never exempt."
        )
    severity = catalogue_severities()
    if not severity:
        # A catalogue from before the severity field. Not "nothing is ever
        # exempt": the release that fixes the code is the one that tags it,
        # because the builder reads this checkout's catalogue, not an old one.
        sys.exit(
            f"--maintenance-exempt, but no code in {CATALOGUE.name} has a severity yet. "
            'Add "severity": "security" or "data-loss" to the entry of each code this release '
            "fixes, in this release's commits, then build again."
        )
    exempt = [code for code in fixes if code in severity]
    if not exempt:
        sys.exit(
            "--maintenance-exempt, but none of the fixes since "
            f"{since} ({', '.join(fixes) or 'none'}) is marked security or data-loss in the catalogue. "
            "Nothing in this release would justify reaching an install whose maintenance has lapsed."
        )
    reason = next(s for s in SEVERITIES if any(severity[c] == s for c in exempt))
    return {"reason": reason, "fixes": exempt}


# --------------------------------------------------------------- manifest


def parse_payload(spec: str) -> tuple[str, Path]:
    if ":" not in spec:
        sys.exit(f"--payload wants kind:path, got {spec!r}")
    kind, _, raw = spec.partition(":")
    kind = kind.strip().lower()
    if kind not in KINDS:
        sys.exit(f"Unknown payload kind {kind!r}. One of: {', '.join(KINDS)}")
    path = Path(raw.strip())
    if not path.is_file():
        sys.exit(f"{path} does not exist")
    return kind, path


def build(args: argparse.Namespace) -> dict[str, Any]:
    payloads: dict[str, Any] = {}
    for spec in args.payload:
        kind, path = parse_payload(spec)
        if kind in payloads:
            sys.exit(f"Two payloads given for kind {kind!r}")
        entry: dict[str, Any] = {
            "url": f"{args.base_url.rstrip('/')}/{path.name}",
            "filename": path.name,
            "size_bytes": path.stat().st_size,
            "sha256": sha256_of(path),
        }
        if kind == "code":
            if not args.base_sha256:
                sys.exit(
                    "A code payload needs --base-sha256: it may only be applied to an "
                    "install whose current code matches, and an unchecked one is how a "
                    "customer ends up with a half-updated install."
                )
            entry["base_sha256"] = args.base_sha256
        payloads[kind] = entry

    download_url = str(args.download_url or "").strip()
    if download_url and not re.match(r"^https://[^\s/?#]+[^\s]*$", download_url, re.IGNORECASE):
        sys.exit(f"--download-url must be an https:// address, got {download_url!r}")
    if not payloads and not download_url:
        sys.exit(
            "No payloads. A manifest with nothing to download is not a release. "
            "For a Docker-pack release that installs take with update-from-pack, "
            "give --download-url instead: an announce-only manifest."
        )
    if not payloads:
        print(f"announce-only: no payloads; installs are pointed at {download_url}", file=sys.stderr)
    elif "full" not in payloads:
        print(
            "warning: no full payload. An install too far behind for a code update, or "
            "whose base does not match, will have nothing it can apply.",
            file=sys.stderr,
        )

    fixes = check_fixes(fixes_since(args.since), strict=not args.allow_unknown_codes) if args.since else []

    manifest: dict[str, Any] = {
        "schema": "arene-update/1",
        "latest_version": args.version,
        "channel": args.channel,
        "released": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "payloads": payloads,
        "fixes": fixes,
        "notes_url": args.notes_url or None,
        "download_url": download_url or None,
        "message": args.message or None,
        "minimum_version": args.minimum_version or None,
    }
    if args.maintenance_exempt:
        # Inside the signed body (never in SIGNATURE_FIELDS), and absent rather
        # than null when the release is not exempt.
        manifest["maintenance_exempt"] = maintenance_exemption(args.version, args.since, fixes)
    if args.manifest_url:
        # The redirect that keeps a change of host possible. Inside the signed
        # body, so nobody who can answer one request can take over the rest.
        manifest["manifest_url"] = args.manifest_url
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build and sign latest.json.")
    parser.add_argument("version")
    parser.add_argument("--channel", default="stable", choices=["stable", "beta"])
    parser.add_argument("--base-url", default="", help="Where the payloads will be downloadable.")
    parser.add_argument(
        "--download-url",
        default="",
        help="https:// page or file a person downloads this release from. With no --payload "
        "this makes an announce-only manifest (Docker-pack releases).",
    )
    parser.add_argument(
        "--payload",
        action="append",
        default=[],
        metavar="KIND:PATH",
        help=f"One of {', '.join(KINDS)}, repeatable.",
    )
    parser.add_argument("--base-sha256", default="", help="Which install state a code payload applies to.")
    parser.add_argument("--since", default="", help="Previous tag, for the Fixes: trailers.")
    parser.add_argument(
        "--maintenance-exempt",
        action="store_true",
        help="This patch release is fixes-only: offer it to installs whose maintenance has lapsed. "
        "Which fixes qualify, and why, is read from the catalogue's severity field.",
    )
    parser.add_argument("--notes-url", default="")
    parser.add_argument("--message", default="", help="One line shown in the update prompt.")
    parser.add_argument(
        "--minimum-version",
        default="",
        help="Installs older than this must take a full update.",
    )
    parser.add_argument(
        "--manifest-url",
        default="",
        help="Move future checks to this address (signed; used to change hosts).",
    )
    parser.add_argument(
        "--allow-unknown-codes",
        action="store_true",
        help="Warn instead of failing when a Fixes: trailer names an undefined code.",
    )
    parser.add_argument("--private-key", default="", help="Sign with this instead of the environment.")
    parser.add_argument("--unsigned", action="store_true", help="Emit without signing (tests only).")
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)

    if not re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.\-]+)?", args.version):
        sys.exit(f"Not a version: {args.version!r}")

    if args.payload and not args.base_url:
        parser.error("--base-url is required when a --payload is given")
    manifest = build(args)
    if not args.unsigned:
        import os

        private = args.private_key or os.environ.get("DOCKING_PRO_UPDATE_PRIVATE_KEY", "")
        if not private:
            sys.exit(
                "No signing key. Set DOCKING_PRO_UPDATE_PRIVATE_KEY in vendor.env, or make "
                "one with: python3 scripts/update_signing.py keygen"
            )
        manifest = sign_manifest(manifest, private)

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{out}: {args.version} ({args.channel}), {len(manifest['payloads'])} payload(s), "
          f"{len(manifest['fixes'])} fix(es)"
          + ("" if args.unsigned else ", signed"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
