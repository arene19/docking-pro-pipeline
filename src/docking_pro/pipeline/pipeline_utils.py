"""Shared subprocess and CPU helpers."""

from __future__ import annotations

import multiprocessing
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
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


# --- Screening concurrency -------------------------------------------------
#
# Docking several compounds at once, each with fewer threads, instead of giving
# one docking every core. **Off by default, because it was measured and it
# lost.** 24 compounds at exhaustiveness 16, fixed seed, in the 8-core
# container on 2026-12-27, every arm run alone:
#
#     1 worker x 8 threads   244.3 s   (= main)
#     2 workers x 4 threads  265.6 s   0.92x -- slower
#     4 workers x 2 threads  299.9 s   0.81x -- slower
#
# Scores were bit-identical at every split (240 affinities, 5805 pose
# coordinates, max abs difference 0), so the split is a pure throughput knob
# and nothing else. It simply does not pay here, for two measured reasons:
#
#  1. Concurrent workers contend on something that is not cores. One process
#     alone needs only 1.36x as long per docking on 4 threads as on 8, so the
#     thread curve says a 2-way split should win 1.47x. Run as two concurrent
#     *processes* the same docking took 1.44x longer than that curve predicts,
#     and a 4-way split 1.69x longer -- each worker holds its own copy of the
#     receptor grid, and four copies do not fit the machine the way one does.
#  2. Each extra worker costs ~27 s of fixed setup (its own interpreter, its
#     own imports, its own map build). The map build is only 2.6 s of that, so
#     hoisting the grid out of the workers would not have rescued it.
#
# The mechanism is kept and left reachable, because the defect it was written
# for was measured on a 16-core *host* at 281-799% CPU of a possible 1600% --
# idle capacity that an 8-core container cannot reproduce, and that the
# contention above may not consume. Turning it on there is one setting. Until
# a measurement on such a machine earns it, the default is what main did:
# one worker, every core.
#
# Raising DEFAULT_SCREENING_WORKERS above 1 without re-running the arms above
# would be shipping a 19% regression.
DEFAULT_SCREENING_WORKERS = 1

# Each worker is its own Vina process holding its own copy of the receptor
# maps, so the worker count is capped independently of the core count.
MAX_SCREENING_WORKERS = 8
SCREENING_WORKERS_ENV = "DOCKING_PRO_SCREENING_WORKERS"


@dataclass(frozen=True)
class ScreeningConcurrency:
    """How one screening batch is spread over the machine.

    ``workers`` concurrent Vina worker processes, each told to use
    ``threads_per_worker`` CPU threads. ``source`` records which input decided
    it, so the run manifest can say not just what the split was but why.
    """

    workers: int
    threads_per_worker: int
    cpu_cores: int
    source: str

    def as_manifest_entry(self) -> dict[str, int | str]:
        return {
            "screening_workers": self.workers,
            "threads_per_worker": self.threads_per_worker,
            "cpu_cores": self.cpu_cores,
            "source": self.source,
        }


def _positive_int(value: object) -> int | None:
    """Coerce to a positive int, or None. Never raises: a bad setting must not
    fail a run that would otherwise have been fine, it must fall back to auto."""
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError, AttributeError):
        return None
    return parsed if parsed > 0 else None


def resolve_screening_concurrency(
    requested_workers: object = None,
    *,
    n_cpu: object = None,
    job_count: int | None = None,
    cpu_cores: int | None = None,
) -> ScreeningConcurrency:
    """Resolve the worker/thread split for one screening batch.

    Precedence, highest first:

    1. ``DOCKING_PRO_SCREENING_WORKERS`` in the environment -- the operator
       override, so a box doing other work can be told to hold back without
       editing any config.
    2. ``requested_workers`` -- the ``screening_workers`` workflow setting.
    3. Automatic: :data:`DEFAULT_SCREENING_WORKERS`, which is one -- main's
       behaviour, one docking at a time with every core. See the note above
       this function for the measurement that keeps it there.

    ``n_cpu``, when a caller pinned it, always wins for the *thread* count: it
    has always meant "this many CPU threads for Vina" and keeps meaning that.
    It also pins the worker count to one unless a worker count was asked for
    separately. A caller that set ``n_cpu=1`` was capping what the run may take
    of the machine, and deriving eight workers from that cap would hand it
    eight times the CPU it asked for -- the opposite of what it said. So a
    pinned ``n_cpu`` keeps the old single-worker behaviour exactly, and only
    the default (``n_cpu`` unset) gains the split.

    ``job_count`` caps the workers at the number of compounds in the batch --
    an eight-worker split over three ligands would compute eight sets of
    receptor maps to leave five workers idle.
    """
    cores = _positive_int(cpu_cores) or max(1, multiprocessing.cpu_count())
    pinned_threads = _positive_int(n_cpu)

    env_workers = _positive_int(os.environ.get(SCREENING_WORKERS_ENV))
    config_workers = _positive_int(requested_workers)

    if env_workers is not None:
        workers, source = env_workers, f"env:{SCREENING_WORKERS_ENV}"
    elif config_workers is not None:
        workers, source = config_workers, "config:screening_workers"
    elif pinned_threads is not None:
        workers, source = 1, "auto:n_cpu"
    else:
        workers, source = max(1, DEFAULT_SCREENING_WORKERS), "auto"

    # The cap applies to an override too, not just to the automatic path. Each
    # worker is a whole interpreter holding its own copy of the receptor grid,
    # and that is what the measured contention is made of, whoever asked for
    # the split.
    workers = max(1, min(cores, MAX_SCREENING_WORKERS, workers))
    if job_count is not None:
        workers = max(1, min(workers, max(1, int(job_count))))

    if pinned_threads is not None:
        threads = max(1, min(cores, pinned_threads))
    else:
        threads = max(1, cores // workers)

    return ScreeningConcurrency(
        workers=workers,
        threads_per_worker=threads,
        cpu_cores=cores,
        source=source,
    )
