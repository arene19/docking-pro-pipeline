"""Shared subprocess and CPU helpers."""

from __future__ import annotations

import multiprocessing
import os
import shutil
import subprocess
import sys
from pathlib import Path

_POLLUTING_ENV_VARS = ["BABEL_LIBDIR", "BABEL_DATADIR", "LD_LIBRARY_PATH", "PYTHONPATH"]


def _package_src_root() -> Path | None:
    """Return mounted or baked-in src root when docking_pro is present."""
    root = Path(os.environ.get("DOCKING_PRO_ROOT", "/app"))
    src = root / "src"
    if (src / "docking_pro").is_dir():
        return src
    return None


def python_worker_env() -> dict[str, str]:
    """Environment for in-repo Python worker subprocesses (Vina/PLIP isolation).

    The workers call ``paths.rel()`` themselves (for example
    ``results/vina_maps`` and the PLIP temp files), so they need the caller's
    station. A child cannot see the parent's ContextVar, so the active station
    is resolved here and passed explicitly in ``DOCKING_PRO_STATION`` instead of
    being inherited from a mutated process-wide environment (P3-019).
    """
    env = os.environ.copy()
    src = _package_src_root()
    if src is not None:
        prefix = str(src)
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = prefix if not existing else f"{prefix}{os.pathsep}{existing}"

    from docking_pro.paths import get_active_station

    station = get_active_station()
    if station:
        env["DOCKING_PRO_STATION"] = station
    else:
        env.pop("DOCKING_PRO_STATION", None)
    return env


def _cleaned_path(
    path_prefixes: list[str],
    *,
    posix: bool,
    inherited: str,
    sep: str,
) -> str:
    """Build :func:`clean_subprocess_env`'s PATH. Split out so the POSIX branch
    is testable from a non-POSIX host: patching ``os.name`` is not an option,
    because ``pathlib`` reads the same attribute and refuses to instantiate a
    ``PosixPath`` on Windows. Taking ``posix``, ``inherited`` and ``sep`` as
    arguments makes both branches measurable on either host instead of one of
    them resting on an argument about what ``os.pathsep`` equals.
    """
    if posix:
        entries = path_prefixes + ["/usr/local/bin", "/usr/bin", "/bin"]
    else:
        existing = [p for p in inherited.split(sep) if p]
        entries = path_prefixes + [p for p in existing if p not in path_prefixes]
    return sep.join(entries)


def clean_subprocess_env() -> dict[str, str]:
    """Return environment with venv/conda pollution removed for native tools.

    On POSIX the PATH is pinned to the virtualenv's ``bin`` (plus the image's
    ``/opt/venv/bin`` when present) ahead of the system directories, which is
    what keeps a conda install from supplying ``obabel`` instead of the
    container's. That is unchanged, byte for byte: ``os.pathsep`` *is* ``":"``
    there, and :func:`_cleaned_path`'s POSIX branch is pinned by a test that
    runs on either host.

    Off POSIX those three absolute directories exist on no host, and joining
    with a literal ``":"`` glued the drive letter onto the first of them, so the
    whole value was a single entry that was not a directory — not even the
    virtualenv's own ``Scripts``/``bin`` survived. A PATH with no usable entry
    made :func:`resolve_tool_path` return ``None`` for every tool, which is
    where the real damage was: the preference helpers that have no fallback
    (``protein_prep.preferred_receptor_prep_tool``) then reported the
    lowest-fidelity toolchain while the exec sites, which fall back to the bare
    program name, still ran whatever the OS found on the *real* PATH. The two
    could therefore disagree — the one thing :func:`resolve_tool_path` exists to
    prevent.

    So off POSIX the virtualenv still goes first and the inherited PATH follows.
    That resolves to the same binaries the bare-name fallback was already
    reaching, which is why this is not a loosening: it picks the same tool, but
    names it as an absolute path, so what gets reported and what gets executed
    are the same thing. The virtualenv taking precedence over an inherited conda
    entry is a strict improvement on the previous behaviour there.
    """
    env = os.environ.copy()
    for var in _POLLUTING_ENV_VARS:
        env.pop(var, None)
    path_prefixes: list[str] = []
    venv_bin = Path(sys.executable).resolve().parent
    path_prefixes.append(str(venv_bin))
    docker_venv = Path("/opt/venv/bin")
    if docker_venv.is_dir() and str(docker_venv) not in path_prefixes:
        path_prefixes.append(str(docker_venv))
    env["PATH"] = _cleaned_path(
        path_prefixes,
        posix=os.name == "posix",
        inherited=os.environ.get("PATH", ""),
        sep=os.pathsep,
    )
    return env


def resolve_tool_path(name: str) -> str | None:
    """Resolve an external tool against the same PATH the tools are run with.

    ``subprocess`` resolves a bare program name using the *parent* process's
    ``PATH``, not the ``env=`` handed to the child, while
    :func:`clean_subprocess_env` deliberately prepends the virtualenv and
    ``/opt/venv/bin``. The two can disagree — notably inside the container,
    where ``docker exec`` may inject a host ``PATH`` — so the same code could
    find Meeko on one invocation and silently fall back to OpenBabel on the
    next. Resolving here, against the cleaned PATH, and then invoking the
    absolute path makes the chosen toolchain deterministic.
    """
    return shutil.which(str(name), path=clean_subprocess_env().get("PATH"))


def run_external_command(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    """Run an external tool as an argument list, never with ``shell=True``.

    Multi-tier prep pipelines (Meeko -> ADFR -> OpenBabel, etc.) branch on
    ``result.returncode`` to decide whether to fall back to the next tool.
    Previously those commands ran with ``shell=True``, so a missing binary
    surfaced as a normal nonzero exit code from the shell. Argument-list
    subprocess calls instead raise ``FileNotFoundError`` *before* a
    ``CompletedProcess`` exists when the binary isn't on PATH, which would
    otherwise crash the whole prep step instead of advancing to the next
    fallback tier. This wraps that case back into a failed
    ``CompletedProcess`` (unless ``check=True`` was requested, in which case
    the caller wants a hard failure and the exception is re-raised).
    """
    try:
        return subprocess.run(cmd, **kwargs)
    except FileNotFoundError as exc:
        if kwargs.get("check"):
            raise
        return subprocess.CompletedProcess(cmd, returncode=127, stdout="", stderr=str(exc))


def resolve_cpu_count(requested: int | None = None) -> int:
    """Resolve CPU count for Vina, clamped to system cores."""
    system_cpus = multiprocessing.cpu_count()
    try:
        requested_int = int(requested) if requested is not None else 0
    except (TypeError, ValueError):
        requested_int = 0
    if requested_int > 0:
        return max(1, min(system_cpus, requested_int))
    return max(1, system_cpus)
