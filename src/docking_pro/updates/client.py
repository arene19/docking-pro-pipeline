"""Apply an update: take what a verified manifest names, check it, install it.

:mod:`docking_pro.updates.signing` says whether a manifest is ours;
:mod:`docking_pro.updates.source` says which address to ask and how a signed
manifest moves it. This module is the other half of plan step 10: given a
manifest that verified, work out what this install may take, fetch it, prove
the bytes are the ones the manifest named, and put them in place.

    verified manifest -> decide() -> download_payload() -> apply_payload()
                           |              |                     |
                      base hash,     sha256 and host       stage, swap,
                      minimum        checked before        restart, roll
                      version        anything is applied    back on failure

The order is the point. **The hash is checked before a payload is applied, never
after**, and only a payload the manifest itself named may be fetched at all:

* **Only a verified manifest is acted on.** :func:`update_from_manifest` and
  :func:`apply_from_file` verify the signature themselves and refuse the
  manifest whole if it does not check out, exactly as
  ``check_for_update`` in :mod:`docking_pro.api.product_routes` does. A
  manifest we cannot place is not a weaker manifest; it is one somebody else
  may have written.
* **HTTPS only, for ever.** A payload URL that is not ``https://`` is refused,
  and so is a redirect to one. An update that could serve its own successor
  over plain http would be a downgrade an install could never recover from,
  because the next update would come from whoever was on the wire.
* **Only hosts the manifest named.** The set of acceptable download hosts is
  derived from the payload URLs inside the signed body (:func:`payload_hosts`),
  and HTTP redirects are followed only while they stay inside it. Otherwise one
  redirect at the CDN would be enough to hand an install somebody else's bytes,
  and the hash check alone would not help: a manifest's own hash of its own
  file says nothing about where the file came from. One hop is added by owner
  decision: a named ``github.com`` host may redirect to GitHub's own download
  hosts (``*.githubusercontent.com``) over HTTPS, because that is how GitHub
  serves every release asset.
* **A code payload is gated on the base hash.** ``payloads.code.base_sha256``
  must equal this install's recorded base hash (``/opt/arene/base.sha256``).
  A code update carries the app layer only, so landing one on a base it was
  never tested against - different Vina, different Python packages - is how a
  customer ends up with an install that starts and then fails in the middle of
  a docking run. When the base does not match, the code payload is refused and
  the full payload, if the release has one, is taken instead.

Offline labs
------------

An air-gapped lab cannot ask anything. For them a release also ships as one
``.areneupdate`` file: the signed manifest **and** the payload in a single
file, which Settings -> *Install update from file* hands to
:func:`apply_from_file`. It goes through the same signature check, the same
``decide()`` and the same hash check; the only thing it skips is the download,
because the bytes are already here.

The container is a zip holding ``manifest.json`` and ``payload/<filename>``,
where ``<filename>`` is the ``filename`` the manifest gives that payload.
:func:`write_offline_bundle` and :func:`read_offline_bundle` are both here so
the two sides cannot drift, the same reason signer and verifier share
``canonical_bytes``. The manifest inside is the one
``scripts/build_update_manifest.py`` produced, byte for byte - a bundle is a
wrapper around a release, never a second format for describing one.

What this module does not do
----------------------------

It does not decide *when* to check (that is the desktop shell, on launch and
every 24 h), and it has no HTTP route. Applying a code update means swapping
the app layer inside the installed distro and restarting ``serve``, and the
distro layout it swaps - plan steps 2 to 9 - is not built yet. The applier is
written against that layout, with every path and command injectable so it can
be tested without it, and the UI that calls it arrives with the installer.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from docking_pro.logging_config import get_logger
from docking_pro.paths import get_project_root
from docking_pro.updates.signing import verify_manifest
from docking_pro.updates.source import SHIPPED_PUBLIC_KEY, https_url

logger = get_logger(__name__)

KINDS = ("code", "desktop", "full")
# What an install applies for itself. The Tauri shell asks for ("desktop",):
# a running API cannot replace the window it is displayed in.
DEFAULT_KINDS = ("code", "full")
# A full payload is the WSL rootfs, so the cap is generous; it exists to stop a
# server streaming for ever, not to second-guess a release.
MAX_PAYLOAD_BYTES = 8 * 1024 * 1024 * 1024
CHUNK = 1024 * 1024
ARENE_ROOT = Path("/opt/arene")
BASE_HASH_NAME = "base.sha256"
BUNDLE_MANIFEST = "manifest.json"
BUNDLE_PAYLOAD_DIR = "payload"
RECORD_NAME = "update_applied.json"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
# The app layer, as the plan splits the rootfs: everything here is replaced by
# a code update, and nothing else is.
LAYER_MEMBERS = ("src", "web/dist", "VERSION", "pyproject.toml")
# All of them, not some: /app symlinks each one into the layer in use, so a
# payload missing one would leave that link pointing into the previous layer -
# and dangling as soon as the previous layer is pruned.
LAYER_REQUIRED = LAYER_MEMBERS


class UpdateRefused(RuntimeError):
    """This update was not applied, and the install is untouched.

    Every refusal in this module is one of these, so a caller never has to tell
    "we decided not to" apart from "it broke half way".
    """


# ------------------------------------------------------------------ helpers


def version_tuple(text: str) -> tuple[int, ...]:
    """``"1.0.6"`` -> ``(1, 0, 6)``. Same reading as the update check's."""
    nums = re.findall(r"\d+", str(text or ""))
    return tuple(int(n) for n in nums[:4]) or (0,)


def installed_version() -> str:
    try:
        return (get_project_root() / "VERSION").read_text(encoding="utf-8").strip() or "0.0.0"
    except OSError:
        return "0.0.0"


def installed_base_sha256(arene_root: Path | None = None) -> str:
    """The base hash this install records, or ``""`` when it records none.

    Written by the build into ``/opt/arene/base.sha256``;
    ``DOCKING_PRO_UPDATE_BASE_SHA256`` overrides it, which is how a test
    install, or a developer checkout that has no distro at all, states what it
    is. Empty is not "anything goes": :func:`decide` refuses a code update
    outright when it cannot establish the base, because the whole purpose of
    the gate is that an unknown base is the dangerous case.
    """
    override = str(os.environ.get("DOCKING_PRO_UPDATE_BASE_SHA256") or "").strip().lower()
    if override:
        return override if SHA256_RE.match(override) else ""
    root = ARENE_ROOT if arene_root is None else Path(arene_root)
    try:
        text = (root / BASE_HASH_NAME).read_text(encoding="utf-8").strip().lower()
    except OSError:
        return ""
    first = text.split()[0] if text.split() else ""
    return first if SHA256_RE.match(first) else ""


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_filename(value: Any) -> str:
    """A download's name is a name, not a path: the server does not pick where it lands."""
    name = Path(str(value or "").strip()).name
    return name if re.fullmatch(r"[A-Za-z0-9._\-+]{1,120}", name or "") else ""


# ------------------------------------------------------------------ payloads


@dataclass(frozen=True)
class Payload:
    """One downloadable file, as the signed manifest describes it."""

    kind: str
    url: str
    filename: str
    sha256: str
    size_bytes: int = 0
    base_sha256: str = ""

    @property
    def host(self) -> str:
        return (urllib.parse.urlsplit(self.url).hostname or "").lower()


@dataclass(frozen=True)
class Decision:
    """What this install may take from a manifest, and why not the rest."""

    status: str  # "ready" | "up_to_date" | "refused"
    version: str = ""
    payload: Payload | None = None
    reason: str = ""
    refused: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == "ready" and self.payload is not None


def payload_hosts(manifest: Any) -> set[str]:
    """Every host the signed manifest names a payload on.

    This is the allow-list a download is held to. It comes from the manifest
    body - which the signature covers - and from nothing else, so no answer on
    the wire can widen it.
    """
    hosts: set[str] = set()
    payloads = manifest.get("payloads") if isinstance(manifest, dict) else None
    if isinstance(payloads, dict):
        for entry in payloads.values():
            url = https_url(entry.get("url")) if isinstance(entry, dict) else None
            host = (urllib.parse.urlsplit(url).hostname or "").lower() if url else ""
            if host:
                hosts.add(host)
    return hosts


def _read_payload(kind: str, entry: Any) -> tuple[Payload | None, str]:
    if not isinstance(entry, dict):
        return None, "the manifest does not describe it"
    url = https_url(entry.get("url"))
    if not url:
        # Not merely malformed: an http download is a downgrade we never accept,
        # because the next update would come from whoever was on the wire.
        return None, "its download URL is not an HTTPS address"
    digest = str(entry.get("sha256") or "").strip().lower()
    if not SHA256_RE.match(digest):
        return None, "it names no SHA-256, so the bytes could not be checked"
    filename = _safe_filename(entry.get("filename")) or _safe_filename(
        Path(urllib.parse.urlsplit(url).path).name
    )
    if not filename:
        return None, "it names no usable filename"
    try:
        size = int(entry.get("size_bytes") or 0)
    except (TypeError, ValueError):
        return None, "its size is not a number"
    if size < 0 or size > MAX_PAYLOAD_BYTES:
        return None, "its stated size is not plausible"
    base = str(entry.get("base_sha256") or "").strip().lower()
    return (
        Payload(
            kind=kind,
            url=url,
            filename=filename,
            sha256=digest,
            size_bytes=size,
            base_sha256=base if SHA256_RE.match(base) else "",
        ),
        "",
    )


def decide(
    manifest: Any,
    *,
    current_version: str,
    base_sha256: str | None = None,
    kinds: Sequence[str] = DEFAULT_KINDS,
) -> Decision:
    """Which payload this install may take, in the caller's order of preference.

    Call this only with a manifest whose signature has verified. ``kinds`` is
    preference, not permission: a kind that is refused records its reason and
    the next one is tried, so a base-hash mismatch on the code payload reads as
    *take the full one instead* rather than as a dead end.
    """
    if not isinstance(manifest, dict):
        return Decision(status="refused", reason="the manifest is not a JSON object")
    latest = str(manifest.get("latest_version") or "").strip()[:40]
    if not latest:
        return Decision(status="refused", reason="the manifest has no latest_version")
    if version_tuple(latest) <= version_tuple(current_version):
        return Decision(
            status="up_to_date",
            version=latest,
            reason=f"this install is {current_version}; the release is {latest}",
        )
    payloads = manifest.get("payloads")
    if not isinstance(payloads, dict) or not payloads:
        return Decision(
            status="refused",
            version=latest,
            reason="the manifest names nothing to download",
        )
    minimum = str(manifest.get("minimum_version") or "").strip()
    too_old = bool(minimum) and version_tuple(current_version) < version_tuple(minimum)
    installed_base = installed_base_sha256() if base_sha256 is None else str(base_sha256 or "").strip().lower()

    refused: dict[str, str] = {}
    for kind in kinds:
        if kind not in KINDS:
            continue
        if kind not in payloads:
            refused[kind] = "this release has no payload of that kind"
            continue
        payload, why = _read_payload(kind, payloads.get(kind))
        if payload is None:
            refused[kind] = why
            continue
        if kind == "code":
            if too_old:
                refused[kind] = (
                    f"this install is {current_version}, older than the {minimum} a code "
                    "update of this release needs"
                )
                continue
            if not payload.base_sha256:
                refused[kind] = "the manifest states no base hash for it"
                continue
            if not installed_base:
                refused[kind] = (
                    "this install records no base hash, so there is no way to tell whether "
                    "its code payload fits"
                )
                continue
            if payload.base_sha256 != installed_base:
                refused[kind] = (
                    "it was built for a different base than this install has "
                    f"({payload.base_sha256[:12]}... against {installed_base[:12]}...)"
                )
                continue
        return Decision(status="ready", version=latest, payload=payload, refused=refused)

    detail = "; ".join(f"{kind}: {why}" for kind, why in refused.items()) or "no payload fits this install"
    return Decision(
        status="refused",
        version=latest,
        reason=f"nothing in {latest} can be applied to this install ({detail})",
        refused=refused,
    )


# ------------------------------------------------------------------ fetching


def _is_github_host(host: str) -> bool:
    return host == "github.com" or host == "githubusercontent.com" or host.endswith(".githubusercontent.com")


class _RedirectWithinHosts(urllib.request.HTTPRedirectHandler):
    """Follow redirects, but never off the hosts the manifest named.

    A CDN redirect is ordinary and has to work. A redirect to somewhere the
    manifest never mentioned is the interesting case, and the hash alone would
    not catch it: it would only tell us the bytes we were handed are not the
    ones we were promised, after we had already asked a stranger for them.
    """

    def __init__(self, allowed: Iterable[str]) -> None:
        super().__init__()
        self.allowed = {str(host).lower() for host in allowed}

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        target = https_url(newurl)
        host = (urllib.parse.urlsplit(target).hostname or "").lower() if target else ""
        source = (urllib.parse.urlsplit(str(req.full_url)).hostname or "").lower() if req else ""
        # GitHub answers a release-download URL with a redirect to its own download
        # hosts. That one hop, GitHub to GitHub over HTTPS, is allowed when the
        # manifest named the GitHub host it started from; the payload is still
        # checked against the signed SHA-256 (owner decision, KNOWN-PROBLEMS #87).
        github_hop = (
            bool(target)
            and source in self.allowed
            and _is_github_host(source)
            and _is_github_host(host)
        )
        if not target or (host not in self.allowed and not github_hop):
            raise UpdateRefused(
                f"the download was redirected to {str(newurl)[:120]!r}, which the manifest "
                "does not name over HTTPS"
            )
        return super().redirect_request(req, fp, code, msg, headers, target)


def _default_fetcher(allowed_hosts: Iterable[str]) -> Callable[[str, float], Any]:
    opener = urllib.request.build_opener(_RedirectWithinHosts(allowed_hosts))

    def fetch(url: str, timeout_s: float) -> Any:
        request = urllib.request.Request(
            url,
            headers={"Accept": "application/octet-stream", "User-Agent": f"AreneDocking/{installed_version()}"},
            method="GET",
        )
        return opener.open(request, timeout=timeout_s)  # noqa: S310 - https only, checked by the caller

    return fetch


def download_payload(
    payload: Payload,
    dest_dir: Path,
    *,
    allowed_hosts: Iterable[str],
    timeout_s: float = 120.0,
    fetcher: Callable[[str, float], Any] | None = None,
) -> Path:
    """Fetch ``payload`` into ``dest_dir`` and return it, or raise :class:`UpdateRefused`.

    The file that comes back has already had its SHA-256 checked against the
    manifest. One that does not match is deleted here rather than returned,
    because a payload nobody can vouch for should not outlive the attempt to
    fetch it.
    """
    allowed = {str(host).lower() for host in allowed_hosts}
    if not payload.url.lower().startswith("https://"):
        raise UpdateRefused("the payload URL is not an HTTPS address")
    if payload.host not in allowed:
        raise UpdateRefused(
            f"the payload is hosted on {payload.host or '(no host)'}, which the manifest does not name"
        )
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / payload.filename
    cap = payload.size_bytes or MAX_PAYLOAD_BYTES
    fetch = _default_fetcher(allowed) if fetcher is None else fetcher

    digest = hashlib.sha256()
    written = 0
    try:
        with fetch(payload.url, timeout_s) as response, target.open("wb") as handle:
            while True:
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                written += len(chunk)
                if written > cap:
                    raise UpdateRefused(
                        f"the download is larger than the {cap} bytes the manifest promised"
                    )
                digest.update(chunk)
                handle.write(chunk)
    except UpdateRefused:
        target.unlink(missing_ok=True)
        raise
    except urllib.error.HTTPError as exc:
        target.unlink(missing_ok=True)
        raise UpdateRefused(f"the update host answered HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
        target.unlink(missing_ok=True)
        raise UpdateRefused(f"the payload could not be downloaded ({getattr(exc, 'reason', exc)})") from exc

    if payload.size_bytes and written != payload.size_bytes:
        target.unlink(missing_ok=True)
        raise UpdateRefused(
            f"the download is {written} bytes, not the {payload.size_bytes} the manifest promised"
        )
    actual = digest.hexdigest()
    if actual != payload.sha256:
        # Checked here, before the file is handed on, so there is no path on
        # which unverified bytes reach the applier at all.
        target.unlink(missing_ok=True)
        raise UpdateRefused(
            f"the payload does not match the manifest: its SHA-256 is {actual[:12]}..., "
            f"not {payload.sha256[:12]}..."
        )
    logger.info("Update payload %s verified (%s bytes, sha256 %s...).", payload.filename, written, actual[:12])
    return target


# ------------------------------------------------------------------ applying


def _safe_members(archive: tarfile.TarFile, root: Path) -> list[tarfile.TarInfo]:
    """Members that stay inside ``root``, with no links pointing out of it.

    The payload is the vendor's own signed file, so this is belt and braces -
    but an archive that writes outside the directory it is unpacked into is the
    one bug in an updater you cannot recover from, so it is checked anyway.
    """
    root = root.resolve()
    members: list[tarfile.TarInfo] = []
    for member in archive.getmembers():
        name = member.name.replace("\\", "/").lstrip("/")
        if not name or name.startswith("../") or "/../" in name or name.endswith("/.."):
            raise UpdateRefused(f"the payload contains a path outside the app layer: {member.name!r}")
        if member.isdev():
            raise UpdateRefused(f"the payload contains a device file: {member.name!r}")
        if member.issym() or member.islnk():
            link = (root / Path(name).parent / member.linkname).resolve()
            if root not in link.parents and link != root:
                raise UpdateRefused(f"the payload links outside the app layer: {member.name!r}")
        if not (root / name).resolve().is_relative_to(root):
            raise UpdateRefused(f"the payload contains a path outside the app layer: {member.name!r}")
        member.name = name
        members.append(member)
    return members


def _unpack_layer(payload_path: Path, into: Path) -> None:
    into.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(payload_path, "r:*") as archive:
            members = _safe_members(archive, into)
            try:
                # Python's own extraction filter as well as ours, where it exists.
                archive.extractall(into, members=members, filter="data")  # noqa: S202 - members are checked
            except TypeError:  # pragma: no cover - Python older than 3.11.4
                archive.extractall(into, members=members)  # noqa: S202 - members are checked
    except tarfile.TarError as exc:
        raise UpdateRefused(f"the code payload is not a readable archive ({exc})") from exc
    missing = [name for name in LAYER_REQUIRED if not (into / name).exists()]
    if missing:
        raise UpdateRefused(
            f"the code payload has no {', '.join(missing)}, so it is not a whole app layer"
        )


def _run(command: Sequence[str], *, runner: Callable[[Sequence[str]], Any] | None) -> None:
    if runner is not None:
        runner(list(command))
        return
    subprocess.run(list(command), check=True, timeout=600)  # noqa: S603 - fixed commands from this module


@dataclass
class CodeLayerApplier:
    """Swap the installed app layer for a verified one, and be able to undo it.

    The plan's order, and the reason for each step:

    1. unpack beside the live layer, never over it, so a bad archive cannot
       half-replace a working install;
    2. back the projects up - new code may migrate SQLite schemas, and a
       customer who loses a project to an update never installs another one;
    3. stop ``serve``, point the app symlinks at the new layer, start it again;
    4. if health does not come back, point them at the old layer and start
       that. The user is never left without a working app;
    5. keep the previous layer for *Start previous version*, drop older ones.

    Every path and command is a field because the distro this swaps inside is
    plan steps 2 to 9 and does not exist yet: the tests drive it against a
    directory tree in ``tmp_path``.
    """

    arene_root: Path = ARENE_ROOT
    app_root: Path = Path("/app")
    runner: Callable[[Sequence[str]], Any] | None = None
    restart: Callable[[], None] | None = None
    health_check: Callable[[], bool] | None = None
    keep_layers: int = 2
    backup: Callable[[], Path | None] | None = None
    members: Sequence[str] = LAYER_MEMBERS

    @property
    def layers_dir(self) -> Path:
        return Path(self.arene_root) / "app"

    def _link_targets(self, layer: Path) -> list[tuple[Path, Path]]:
        return [(Path(self.app_root) / name, layer / name) for name in self.members]

    def current_layer(self) -> Path | None:
        link = Path(self.app_root) / LAYER_REQUIRED[0]
        try:
            resolved = link.resolve()
        except OSError:
            return None
        return resolved.parent if link.is_symlink() else None

    def _point_at(self, layer: Path) -> None:
        for link, target in self._link_targets(layer):
            if not target.exists():
                continue
            link.parent.mkdir(parents=True, exist_ok=True)
            tmp = link.with_name(link.name + ".updating")
            if tmp.is_symlink() or tmp.exists():
                tmp.unlink()
            tmp.symlink_to(target, target_is_directory=target.is_dir())
            os.replace(tmp, link)

    def _prune(self, keep: Iterable[Path]) -> None:
        keep_resolved = {Path(p).resolve() for p in keep}
        layers = sorted(
            (p for p in self.layers_dir.iterdir() if p.is_dir()),
            key=lambda p: (p.stat().st_mtime, p.name),
            reverse=True,
        )
        for layer in layers[max(self.keep_layers, len(keep_resolved)) :]:
            if layer.resolve() in keep_resolved:
                continue
            shutil.rmtree(layer, ignore_errors=True)

    def apply(self, payload_path: Path, *, version: str) -> dict[str, Any]:
        new_layer = self.layers_dir / str(version)
        previous = self.current_layer()
        if new_layer.exists() and new_layer.resolve() == (previous.resolve() if previous else None):
            raise UpdateRefused(f"version {version} is already the layer in use")
        staging = Path(tempfile.mkdtemp(prefix=f".{version}.", dir=_ensure_dir(self.layers_dir)))
        try:
            _unpack_layer(Path(payload_path), staging)
            shipped = (staging / "VERSION").read_text(encoding="utf-8").strip()
            if shipped and version_tuple(shipped) != version_tuple(version):
                raise UpdateRefused(
                    f"the payload carries version {shipped}, but the manifest promised {version}"
                )
            if self.backup is not None:
                self.backup()
            if new_layer.exists():
                shutil.rmtree(new_layer)
            os.replace(staging, new_layer)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        logger.info("Unpacked the %s app layer into %s.", version, new_layer)

        self._point_at(new_layer)
        healthy = False
        try:
            if self.restart is not None:
                self.restart()
            healthy = True if self.health_check is None else bool(self.health_check())
        except Exception as exc:  # noqa: BLE001 - a failed start is an unhealthy start (#87)
            logger.error("Starting version %s raised %s; treating it as unhealthy.", version, exc)
        if not healthy:
            if previous is not None and previous.exists():
                logger.error("Version %s did not come back healthy; returning to %s.", version, previous.name)
                self._point_at(previous)
                if self.restart is not None:
                    self.restart()
                raise UpdateRefused(
                    f"version {version} did not start, so this install was returned to {previous.name}"
                )
            raise UpdateRefused(
                f"version {version} did not start, and there is no previous version to return to"
            )
        self._prune(keep=[p for p in (new_layer, previous) if p is not None])
        return {
            "kind": "code",
            "version": version,
            "layer": str(new_layer),
            "previous_layer": str(previous) if previous else None,
            "restart_required": self.restart is None,
        }


def _ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def _apply_installer(
    payload: Payload,
    payload_path: Path,
    *,
    version: str,
    runner: Callable[[Sequence[str]], Any] | None,
    silent_args: Sequence[str] = ("/S",),
) -> dict[str, Any]:
    """Desktop and full updates: run the signed bundle, silently.

    Both are an installer the release already signed with the platform's own
    certificate; there is nothing to swap by hand. The window or the whole
    distro is replaced by the installer itself, so the app does not come back
    on this process.
    """
    try:
        _run([str(payload_path), *silent_args], runner=runner)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
        raise UpdateRefused(f"the {payload.kind} installer did not finish ({exc})") from exc
    return {"kind": payload.kind, "version": version, "installer": str(payload_path), "restart_required": True}


def apply_payload(
    payload: Payload,
    payload_path: Path,
    *,
    version: str,
    applier: CodeLayerApplier | None = None,
    runner: Callable[[Sequence[str]], Any] | None = None,
) -> dict[str, Any]:
    """Install a payload whose hash has already been checked.

    ``payload_path`` must be a file that came from :func:`download_payload` or
    :func:`read_offline_bundle`; both check the SHA-256 the manifest names
    before they hand anything over, and this function does not download, so
    there is no way in here for bytes nobody verified.
    """
    if payload.kind == "code":
        return (applier or CodeLayerApplier(runner=runner)).apply(payload_path, version=version)
    if payload.kind in ("desktop", "full"):
        return _apply_installer(payload, payload_path, version=version, runner=runner)
    raise UpdateRefused(f"unknown payload kind {payload.kind!r}")


def record_applied(result: dict[str, Any]) -> Path | None:
    """Leave a note of what was applied, next to the install's other product state."""
    path = get_project_root() / "data" / "product" / RECORD_NAME
    entry = {**result, "applied": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        history = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        if not isinstance(history, dict):
            history = {}
        applied = [e for e in (history.get("applied") or []) if isinstance(e, dict)][-19:]
        path.write_text(
            json.dumps({"latest": entry, "applied": [*applied, entry]}, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    except OSError as exc:  # pragma: no cover - a note is not worth failing an update over
        logger.warning("Could not record the applied update: %s", exc)
        return None
    return path


# ------------------------------------------------------------- offline files


def write_offline_bundle(
    destination: Path,
    *,
    manifest: dict[str, Any],
    payloads: dict[str, Path],
) -> Path:
    """Write one ``.areneupdate``: the signed manifest and the payload files.

    The manifest goes in exactly as it was signed. Each payload is stored under
    the ``filename`` its manifest entry gives, which is what
    :func:`read_offline_bundle` looks for, and the hash in the manifest is the
    one checked on the way in - so a bundle cannot promise anything the online
    release did not.
    """
    entries = manifest.get("payloads") if isinstance(manifest, dict) else None
    if not isinstance(entries, dict):
        raise ValueError("that manifest names no payloads")
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_STORED) as bundle:
        bundle.writestr(
            BUNDLE_MANIFEST,
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        )
        for kind, source in payloads.items():
            entry = entries.get(kind)
            if not isinstance(entry, dict):
                raise ValueError(f"the manifest has no {kind} payload to bundle")
            name = _safe_filename(entry.get("filename")) or Path(source).name
            bundle.write(Path(source), f"{BUNDLE_PAYLOAD_DIR}/{name}")
    return destination


def read_offline_bundle(path: Path) -> tuple[dict[str, Any], set[str]]:
    """``(manifest, the kinds this file actually carries)``. No signature check here."""
    try:
        with zipfile.ZipFile(Path(path)) as bundle:
            names = set(bundle.namelist())
            if BUNDLE_MANIFEST not in names:
                raise UpdateRefused("that file carries no manifest, so it is not an update file")
            with bundle.open(BUNDLE_MANIFEST) as handle:
                manifest = json.loads(handle.read(1_000_000).decode("utf-8"))
    except (zipfile.BadZipFile, OSError) as exc:
        raise UpdateRefused(f"that file is not an Arene update file ({exc})") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpdateRefused(f"the manifest in that file is not valid JSON ({exc})") from exc
    if not isinstance(manifest, dict):
        raise UpdateRefused("the manifest in that file is not a JSON object")
    held: set[str] = set()
    entries = manifest.get("payloads")
    if isinstance(entries, dict):
        for kind, entry in entries.items():
            name = _safe_filename(entry.get("filename")) if isinstance(entry, dict) else ""
            if name and f"{BUNDLE_PAYLOAD_DIR}/{name}" in names:
                held.add(str(kind))
    return manifest, held


def _extract_from_bundle(path: Path, payload: Payload, into: Path) -> Path:
    """Copy one payload out of a bundle and check it against the manifest."""
    target = _ensure_dir(Path(into)) / payload.filename
    digest = hashlib.sha256()
    try:
        with zipfile.ZipFile(Path(path)) as bundle:
            with bundle.open(f"{BUNDLE_PAYLOAD_DIR}/{payload.filename}") as source, target.open("wb") as handle:
                written = 0
                while True:
                    chunk = source.read(CHUNK)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > MAX_PAYLOAD_BYTES:
                        raise UpdateRefused("the payload in that file is implausibly large")
                    digest.update(chunk)
                    handle.write(chunk)
    except KeyError as exc:
        target.unlink(missing_ok=True)
        raise UpdateRefused(f"that file does not contain {payload.filename}") from exc
    except (zipfile.BadZipFile, OSError) as exc:
        target.unlink(missing_ok=True)
        raise UpdateRefused(f"the payload could not be read from that file ({exc})") from exc
    actual = digest.hexdigest()
    if actual != payload.sha256:
        target.unlink(missing_ok=True)
        raise UpdateRefused(
            f"the payload in that file does not match its manifest: its SHA-256 is "
            f"{actual[:12]}..., not {payload.sha256[:12]}..."
        )
    return target


# -------------------------------------------------------------- entry points


def _refusal(message: str, **extra: Any) -> dict[str, Any]:
    logger.warning("Update refused: %s", message)
    return {"status": "refused", "applied": False, "message": message, **extra}


def _verified_or_refusal(manifest: Any, public_key: str | None) -> tuple[bool, str]:
    key = SHIPPED_PUBLIC_KEY if public_key is None else str(public_key or "")
    if not str(key).strip():
        # An install with no key cannot tell our release from anyone else's, so
        # it applies nothing. check_for_update() still reports a version in that
        # state; acting on one is a different matter entirely.
        return False, "this install has no update public key, so no update can be verified or applied"
    ok, reason = verify_manifest(manifest, key)
    if not ok:
        return False, f"the update manifest was refused: {reason}"
    return True, ""


def _maintenance_gate(manifest: Any, current: str) -> tuple[Any, dict[str, Any] | None]:
    """The licence's update entitlement for this release: ``(verdict, refusal or None)``.

    See :mod:`docking_pro.updates.maintenance`. Run after the signature check and
    after ``decide()`` found something to take, before anything is downloaded.
    """
    from docking_pro.updates.maintenance import evaluate

    verdict = evaluate(manifest, current_version=current)
    if verdict.allowed:
        return verdict, None
    return verdict, _refusal(
        f"Not installed: {verdict.reason}.",
        verified=True,
        current_version=current,
        code=verdict.code,
        maintenance=verdict.as_dict(),
    )


def update_from_manifest(
    manifest: Any,
    *,
    current_version: str | None = None,
    public_key: str | None = None,
    base_sha256: str | None = None,
    kinds: Sequence[str] = DEFAULT_KINDS,
    download_dir: Path | None = None,
    timeout_s: float = 120.0,
    fetcher: Callable[[str, float], Any] | None = None,
    applier: CodeLayerApplier | None = None,
    runner: Callable[[Sequence[str]], Any] | None = None,
    keep_download: bool = False,
) -> dict[str, Any]:
    """Verify, download, check and apply - and say what happened.

    Returns a result rather than raising: an install asks a server for this, so
    every outcome, including a hostile answer, has to be reportable. ``status``
    is ``applied``, ``up_to_date``, or ``refused``; a refusal never touched the
    install.
    """
    current = installed_version() if current_version is None else str(current_version)
    verified, why = _verified_or_refusal(manifest, public_key)
    if not verified:
        return _refusal(why, verified=False, current_version=current)

    decision = decide(manifest, current_version=current, base_sha256=base_sha256, kinds=kinds)
    if decision.status == "up_to_date":
        return {
            "status": "up_to_date",
            "applied": False,
            "verified": True,
            "current_version": current,
            "latest_version": decision.version,
            "message": f"This install is already {current}.",
        }
    # Entitlement before payload: a release outside the update period is refused
    # as that, whichever payload kind would or would not have fitted.
    verdict, refused_by_gate = _maintenance_gate(manifest, current)
    if refused_by_gate is not None:
        return refused_by_gate
    if not decision.ok or decision.payload is None:
        return _refusal(decision.reason, verified=True, current_version=current, refused=decision.refused)

    payload = decision.payload
    temporary = download_dir is None
    staging = Path(tempfile.mkdtemp(prefix="arene-update-")) if temporary else _ensure_dir(Path(download_dir))
    try:
        path = download_payload(
            payload,
            staging,
            allowed_hosts=payload_hosts(manifest),
            timeout_s=timeout_s,
            fetcher=fetcher,
        )
        result = apply_payload(
            payload,
            path,
            version=decision.version,
            applier=applier,
            runner=runner,
        )
    except UpdateRefused as exc:
        return _refusal(str(exc), verified=True, current_version=current, kind=payload.kind)
    finally:
        if temporary and not keep_download:
            shutil.rmtree(staging, ignore_errors=True)

    record_applied({**result, "maintenance": verdict.as_dict()})
    from docking_pro.updates.maintenance import record_exempt_delivery

    record_exempt_delivery(verdict, version=decision.version, kind=payload.kind)
    logger.warning("Applied the %s update to %s.", payload.kind, decision.version)
    return {
        "status": "applied",
        "applied": True,
        "verified": True,
        "current_version": current,
        "latest_version": decision.version,
        "message": f"Arene Docking {decision.version} was installed ({payload.kind} update).",
        "refused": decision.refused,
        **result,
    }


def apply_from_file(
    path: Path,
    *,
    current_version: str | None = None,
    public_key: str | None = None,
    base_sha256: str | None = None,
    kinds: Sequence[str] = DEFAULT_KINDS,
    applier: CodeLayerApplier | None = None,
    runner: Callable[[Sequence[str]], Any] | None = None,
) -> dict[str, Any]:
    """Install from a ``.areneupdate`` file - the air-gapped path.

    Same signature check, same ``decide()``, same hash check as an online
    update; a lab with no internet is not a lab with weaker guarantees. The
    manifest in the file is only believed if it was signed by the key this
    install trusts, so a file that arrives by email is worth exactly as much as
    one that arrives over HTTPS, which is the point.
    """
    current = installed_version() if current_version is None else str(current_version)
    try:
        manifest, held = read_offline_bundle(Path(path))
    except UpdateRefused as exc:
        return _refusal(str(exc), verified=False, current_version=current)

    verified, why = _verified_or_refusal(manifest, public_key)
    if not verified:
        return _refusal(why, verified=False, current_version=current)

    wanted = [kind for kind in kinds if kind in held]
    if not wanted:
        return _refusal(
            "that update file carries nothing this install can apply "
            f"(it holds {', '.join(sorted(held)) or 'no payload'})",
            verified=True,
            current_version=current,
        )
    decision = decide(manifest, current_version=current, base_sha256=base_sha256, kinds=wanted)
    if decision.status == "up_to_date":
        return {
            "status": "up_to_date",
            "applied": False,
            "verified": True,
            "current_version": current,
            "latest_version": decision.version,
            "message": f"This install is already {current}.",
        }
    # Entitlement before payload: a release outside the update period is refused
    # as that, whichever payload kind would or would not have fitted.
    verdict, refused_by_gate = _maintenance_gate(manifest, current)
    if refused_by_gate is not None:
        return refused_by_gate
    if not decision.ok or decision.payload is None:
        return _refusal(decision.reason, verified=True, current_version=current, refused=decision.refused)

    payload = decision.payload
    staging = Path(tempfile.mkdtemp(prefix="arene-update-file-"))
    try:
        extracted = _extract_from_bundle(Path(path), payload, staging)
        result = apply_payload(payload, extracted, version=decision.version, applier=applier, runner=runner)
    except UpdateRefused as exc:
        return _refusal(str(exc), verified=True, current_version=current, kind=payload.kind)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    record_applied({**result, "source": "file", "maintenance": verdict.as_dict()})
    from docking_pro.updates.maintenance import record_exempt_delivery

    record_exempt_delivery(verdict, version=decision.version, kind=payload.kind)
    logger.warning("Applied the %s update to %s from %s.", payload.kind, decision.version, path)
    return {
        "status": "applied",
        "applied": True,
        "verified": True,
        "current_version": current,
        "latest_version": decision.version,
        "message": f"Arene Docking {decision.version} was installed from a file ({payload.kind} update).",
        "refused": decision.refused,
        **result,
    }
