"""Measure what actually raises pose-prediction accuracy, one lever at a time.

Why this is not part of :mod:`benchmark_redocking`
--------------------------------------------------
That harness answers the published question - *what does the shipped
configuration score?* - and answers it with one number per complex: the
top-ranked pose's RMSD.  Choosing between levers needs two more things from
the same docking run:

* **every pose, not just the top one.**  Consensus rescoring and pose-validity
  filtering do not generate poses, they *re-select* among the poses a run
  already produced.  Measured properly, they cost one docking pass for the
  whole family of selection policies, and the per-pose RMSDs also give the
  oracle ceiling - the accuracy a perfect selector would reach on the poses
  the search already found.  Without that ceiling there is no way to tell
  whether a selection lever has stopped short or whether the search simply
  never found a right pose to select.
* **the runtime cost of each arm**, recorded beside its accuracy, because a
  lever that costs an hour per compound is not usable on a lab's laptop.

So this module drives the same production code path -
:func:`validate_target_redocking` - and then mines the artefacts that run left
behind.  It never re-implements prep, box derivation, docking or RMSD; in
particular the per-pose RMSD comes from the shipped, symmetry-aware
:func:`docking_pro.pipeline.analysis.calculate_docking_rmsd`, so a lever
number is comparable with the published one by construction.

Tuning only
-----------
Every number this produces is a **tuning** number.  The split file
(``casf2013_pose_v1_split.json``) names the subset these runs may touch, and
:func:`assert_tuning_only` refuses any id outside it.  A held-out complex
measured during tuning stops being held out, and no later disclaimer repairs
that, so the guard is mechanical rather than a convention.
"""

from __future__ import annotations

import json
import os
import re
import statistics
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

BENCHMARK_SETS_DIR = Path(__file__).resolve().parent / "benchmark_sets"

#: Pose is "recovered" below this RMSD - the CASF docking-power criterion, the
#: same constant the published figure uses.
SUCCESS_RMSD_ANGSTROM = 2.0

_VINA_RESULT = re.compile(r"^REMARK\s+VINA\s+RESULT:\s*([-\d.]+)")


# ---------------------------------------------------------------------------
# The split guard
# ---------------------------------------------------------------------------


def atomic_write_text(path: str | Path, text: str) -> Path:
    """Write *text* to *path* so that an interrupted write cannot destroy it.

    :meth:`pathlib.Path.write_text` opens the destination with ``"w"``, which
    **truncates it before writing a single byte**.  Kill the process inside
    that gap - a stopped background task, a closed terminal, a full disk - and
    the file is left empty, with nothing in any traceback to say that the old
    contents are gone.  The checkpoint this module rewrites after *every*
    complex is precisely the file that makes an interrupted machine window
    recoverable, so truncating it loses the whole window rather than its last
    complex, and the loss is silent.

    Writing a sibling temp file and renaming it over the destination moves the
    dangerous instant to :func:`os.replace`, which is atomic on POSIX and on
    Windows for two paths on one volume: a reader sees either the old file
    whole or the new file whole, never a partial one.  The temp name carries
    the pid so two arms writing into one directory cannot collide.
    """
    path = Path(path)
    tmp = path.with_name(f"{path.name}.tmp{os.getpid()}")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    return path


def load_split(name: str = "casf2013_pose_v1_split") -> dict[str, Any]:
    path = Path(name)
    if not path.is_file():
        path = BENCHMARK_SETS_DIR / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


HELD_OUT_MEASURED_PREFIX = "MEASURED"


def held_out_status_text(token: str, date: str, commit: str) -> str:
    """The one sentence that closes the docking gate, built in one place.

    The rate gate matches the ``by arm <token> at commit `` phrase out of this,
    so the format is not decoration: a status written by hand in some other
    wording leaves the authorised arm unable to summarise its own figure, which
    is the failure that looks like the seal working.
    """
    return (f"{HELD_OUT_MEASURED_PREFIX} {date} by arm {token} at commit {commit}")


def validate_held_out_token(token: str) -> str:
    """Reject a token that could drift between the status and the gate.

    The gate used to ``.strip()`` what it was given while the sealing script
    did not, so a token carrying a trailing space - one shell-quoting slip on
    ``--held-out-authorisation``, which the runner passes through unstripped -
    produced a status with a double space in it.  The gate, stripping, then
    looked for a phrase the status did not contain, and **refused the
    authorised arm its own figure** while the docking gate stayed shut: the
    figure unre-derivable and the set unmeasurable, at exit 0 with no warning.
    That is the exact failure the sealing script's docstring names.

    So a malformed token is refused at the earliest point instead of being
    quietly repaired at one of two, which is also why this rejects rather than
    strips: a token that needed stripping is a token whose two copies have
    already diverged somewhere.
    """
    raw = str(token)
    stripped = raw.strip()
    if not stripped:
        raise ValueError(
            "An empty authorisation is not an authorisation; it is the shape a "
            "missing one arrives in."
        )
    problems = []
    if raw != stripped:
        problems.append("leading or trailing whitespace")
    if any(ch.isspace() for ch in stripped):
        problems.append("inner whitespace")
    for delimiter in ("by arm", "at commit"):
        if delimiter in stripped:
            # A token containing a delimiter re-opens the prefix attack the
            # phrase match closes: for token "run at commit zz" the status
            # reads "... by arm run at commit zz at commit <sha>", in which the
            # bare token "run" matches.
            problems.append(f"the status delimiter {delimiter!r}")
    if problems:
        raise ValueError(
            f"Malformed authorisation token {raw!r}: it carries "
            + ", ".join(problems)
            + ". The token appears in the committed status and in the arm "
            "payload, and the gate matches it between fixed delimiters, so a "
            "token that is not byte-identical in all three places locks the "
            "authorised arm out of its own figure."
        )
    return stripped


def _held_out_authorisation_phrase(token: str) -> str:
    """What the rate gate looks for: the token in its delimited context.

    A bare ``token in status`` substring test was the first version of this and
    it was far too loose - ``e``, ``2026`` and ``MEASURED`` all satisfied it, so
    almost any status string opened the gate for almost any claimed token.
    """
    return f"by arm {token} at commit "


def _authorise_held_out(
    authorisation: str,
    split: dict[str, Any],
    leaked: Sequence[str],
    *,
    require_unmeasured: bool,
) -> None:
    """Let the single authorised benchmark through, and nothing else.

    There are two gates on the held-out subset and they must not permit the
    same thing, because they spend different quantities.

    ``require_unmeasured=True`` is the **docking** gate, in :func:`run_arm`.
    It is what spends the irreplaceable thing - the set's independence - and
    it opens only while ``held_out_status`` reads ``UNMEASURED``.  Once this
    run records its date and commit there, that status is no longer
    ``UNMEASURED`` and this gate refuses **for good, token or no token**.  So
    "run it once" is a property of the committed tree rather than of anybody's
    memory: a second docking run cannot be authorised by passing the same
    string again, which is exactly the mistake a later chat would make in good
    faith.

    ``require_unmeasured=False`` is the **rate** gate, in
    :func:`score_policy` and :func:`summarize_arm`.  Recomputing the published
    figure from the committed arm file has to stay possible forever - a number
    nobody can re-derive is worse than one nobody checked - so after the flip
    this gate asks a different question: does the payload name itself the way
    the committed status names the authorised arm?

    Be precise about what that is worth, because the first version of this
    docstring was not.  It is a **phrase match on the committed status**, so it
    stops a payload that claims a *different* arm and it stops one that carries
    no authorisation at all.  It does **not** authenticate anything: whoever can
    write ``held_out_authorisation`` into a payload can write the authorised
    arm's own token.  What protects the set is the docking gate above, which no
    token re-opens; this gate protects the *published figure's* provenance, and
    only that.
    """
    status = str(split.get("held_out_status") or "").strip()
    named = ", ".join(leaked)
    try:
        token = validate_held_out_token(authorisation)
    except ValueError as exc:
        raise ValueError(
            f"Refusing to touch the HELD-OUT subset: {named}. {exc}"
        ) from exc
    if status.upper() == "UNMEASURED":
        return
    if require_unmeasured:
        raise ValueError(
            "Refusing to DOCK the HELD-OUT subset a second time: "
            f"{named}. held_out_status already reads {status!r}, so this set "
            "has had its one authorised run. Docking it again would turn the "
            "only independence-clean subset into a tuning set - which is "
            "precisely what measuring it twice means - and no authorisation "
            "string re-opens this gate, including the one that opened it. "
            "Measure a lever on the tuning subset instead."
        )
    if _held_out_authorisation_phrase(token) not in status:
        raise ValueError(
            "Refusing to compute a rate over the HELD-OUT subset: "
            f"{named}. This payload carries authorisation {token!r}, and the "
            f"committed held_out_status ({status!r}) does not name that arm in "
            "the form this gate matches "
            f"({_held_out_authorisation_phrase(token)!r} - see "
            "held_out_status_text). The committed status names the one arm "
            "authorised to measure this set."
        )


def refuse_held_out(
    pdb_ids: Iterable[str],
    split: dict[str, Any] | None = None,
    *,
    authorisation: str | None = None,
    require_unmeasured: bool = False,
) -> list[str]:
    """Raise if any id belongs to the held-out subset.  Never skippable.

    Separate from :func:`assert_tuning_only` because the two checks protect
    different things and only one of them is ever safe to bypass.  "Is this id
    in the tuning list?" is bookkeeping, and a caller with a stub or a
    hand-built payload has honest reasons to skip it.  "Is this id held out?" is
    the seal on the only subset that can carry a published number, and there is
    no legitimate reason to skip it - so it is enforced on its own, including on
    the paths that skip the other check.

    The held-out 58 are 58 complexes across 58 proteins, one per system, which
    makes them the one part of this set where a binomial interval is defensible
    (see the decision document, section 4.1).  That property is destroyed
    quietly: one exploratory run, or one lever chosen because it looked better
    there, and the subset stops being held out while still being called held
    out.  Nobody sees that from the outside, which is exactly why it is checked
    here rather than remembered.

    ``authorisation`` is the one way through, and it is not a bypass: the
    benchmark itself has to run once, or the seal protects a number that never
    gets measured.  What makes it safe is that the gate closes behind it
    mechanically rather than by anybody remembering.  See
    :func:`_authorise_held_out` for which of the two gates permits what.
    """
    split = split or load_split()
    held_out = {str(p).upper() for p in split["held_out"]}
    wanted = [str(p).upper() for p in pdb_ids]
    leaked = sorted({p for p in wanted if p in held_out})
    if leaked:
        if authorisation is not None:
            _authorise_held_out(
                authorisation, split, leaked, require_unmeasured=require_unmeasured
            )
            return wanted
        raise ValueError(
            "Refusing to touch the HELD-OUT subset: "
            f"{', '.join(leaked)}. These complexes must stay unmeasured until "
            "that benchmark is authorised and its configuration frozen in "
            "advance; measuring them here would turn the only "
            "independence-clean subset into a second tuning set while it was "
            "still being called held out."
        )
    return wanted


def assert_tuning_only(pdb_ids: Iterable[str], split: dict[str, Any] | None = None) -> list[str]:
    """Refuse any id that is not in the tuning subset.

    Raises rather than warning.  The held-out subset is the benchmark itself;
    touching it here would quietly convert it into a second tuning set, and
    that is not something a caller should be able to do by passing the wrong
    list.
    """
    split = split or load_split()
    tuning = {str(p).upper() for p in split["tuning"]}
    wanted = refuse_held_out(pdb_ids, split)
    unknown = sorted({p for p in wanted if p not in tuning})
    if unknown:
        raise ValueError(
            f"Not in the tuning subset of {split['set']}: {', '.join(unknown)}"
        )
    return wanted


# ---------------------------------------------------------------------------
# Pose records
# ---------------------------------------------------------------------------


@dataclass
class PoseRecord:
    """One docked mode of one complex."""

    mode_index: int
    vina_affinity: float | None = None
    rmsd_angstrom: float | None = None
    #: engine name -> rescored total energy, filled by :func:`rescore_arm`
    rescores: dict[str, float | None] = field(default_factory=dict)
    #: pose-validity verdict, filled by :func:`validate_arm`
    validity: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ComplexRun:
    """Everything one complex's docking run produced, poses included."""

    pdb_id: str
    status: str
    detail: str = ""
    native_ligand_resname: str | None = None
    native_ligand_chain: str | None = None
    #: Which copy of the ligand the RMSD was measured against.  ``run_arm``
    #: has always passed this to the RMSD call and never stored it, so arms
    #: written before 2026-12-30 need :func:`recover_native_ligand_resnum`.
    native_ligand_resnum: int | None = None
    ligand_heavy_atoms: int | None = None
    ligand_chemistry_source: str = ""
    top_rmsd_angstrom: float | None = None
    seconds: float | None = None
    box_center: list[float] | None = None
    box_size: list[float] | None = None
    docked_pdbqt: str | None = None
    receptor_pdbqt: str | None = None
    receptor_prep_tool: str | None = None
    raw_pdb: str | None = None
    native_smiles: str | None = None
    poses: list[PoseRecord] = field(default_factory=list)

    @property
    def evaluated(self) -> bool:
        return self.top_rmsd_angstrom is not None

    def as_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["evaluated"] = self.evaluated
        payload["n_poses"] = len(self.poses)
        return payload


# ---------------------------------------------------------------------------
# Reading what a run left behind
# ---------------------------------------------------------------------------


def split_pdbqt_models(pdbqt_path: str | Path) -> list[str]:
    """Split a multi-model docked PDBQT into one text block per model."""
    models: list[str] = []
    current: list[str] = []
    seen_model_record = False
    for line in Path(pdbqt_path).read_text(encoding="utf-8", errors="replace").splitlines(True):
        if line.startswith("MODEL"):
            seen_model_record = True
            current = []
            continue
        if line.startswith("ENDMDL"):
            models.append("".join(current))
            current = []
            continue
        current.append(line)
    if not seen_model_record and current:
        # Single-pose file with no MODEL/ENDMDL wrapper.
        models.append("".join(current))
    elif current and any(ln.startswith(("ATOM", "HETATM")) for ln in current):
        models.append("".join(current))
    return models


def mode_affinities(pdbqt_path: str | Path) -> list[float | None]:
    """The ``REMARK VINA RESULT`` affinity of each model, in file order."""
    out: list[float | None] = []
    for block in split_pdbqt_models(pdbqt_path):
        value: float | None = None
        for line in block.splitlines():
            match = _VINA_RESULT.match(line)
            if match:
                value = float(match.group(1))
                break
        out.append(value)
    return out


def per_mode_rmsds(
    docked_pdbqt: str | Path,
    raw_pdb: str | Path,
    resname: str,
    *,
    ref_smiles: str | None,
    native_chain: str | None,
    native_resnum: int | None,
) -> list[float | None]:
    """Symmetry-aware RMSD of every docked mode against the crystal pose.

    Each model is written out as a one-model PDBQT and handed to the shipped
    :func:`calculate_docking_rmsd`, which reads the first model of whatever it
    is given.  Reusing it, rather than writing a second RMSD routine here,
    is what makes these numbers comparable with the published ones.
    """
    from docking_pro.pipeline.analysis import calculate_docking_rmsd

    results: list[float | None] = []
    for block in split_pdbqt_models(docked_pdbqt):
        handle = tempfile.NamedTemporaryFile(
            prefix="lever_mode_", suffix=".pdbqt", delete=False, mode="w", encoding="utf-8"
        )
        try:
            handle.write(block)
            handle.close()
            value = calculate_docking_rmsd(
                handle.name,
                raw_pdb,
                resname,
                ref_smiles=ref_smiles,
                native_chain=native_chain,
                native_resnum=native_resnum,
            )
            results.append(round(float(value), 3) if value is not None else None)
        finally:
            try:
                Path(handle.name).unlink()
            except OSError:
                pass
    return results


#: Where the shipped pipeline writes a prepared receptor.  ``orchestrator`` and
#: ``dry_run`` both build their expected path as ``rel("pdbqt_receptors", ...)``,
#: so that directory - not ``proteins/``, which holds the *input* PDB files - is
#: the one to search.  Searching the wrong one cost the 2026-12-28 baseline arm
#: its whole rescore leg: see :func:`_find_receptor_pdbqt`.
RECEPTOR_DIRS: tuple[tuple[str, ...], ...] = (
    ("pdbqt_receptors",),
    ("results", "pdbqt_receptors"),
)


def _find_receptor_pdbqt(target_name: str) -> str | None:
    """Locate the prepared receptor PDBQT for one lever target.

    Returns ``None`` only when there genuinely is no such file.  The earlier
    version searched ``rel("proteins")``, which holds downloaded PDB input and
    never contains a prepared receptor, so it returned ``None`` for every
    complex of every arm - silently, because ``None`` is also the legitimate
    answer for a complex whose preparation failed.

    The cost of that silence was the whole point.  ``rescore_arm`` skips a run
    with no receptor, so the Vinardo leg scored nothing while reporting
    "rescored 36 complexes"; and ``validate_arm`` passes the receptor to
    PoseBusters, so every pose was checked with ``receptor_clash`` disabled -
    the one check that needs it.  Two selection levers came back looking like
    "no effect" when they had not been measured at all, which is precisely the
    conclusion this whole exercise exists to avoid drawing.
    """
    from docking_pro.paths import rel

    for parts in RECEPTOR_DIRS:
        try:
            root = rel(*parts)
        except Exception:  # noqa: BLE001
            continue
        if not root.is_dir():
            continue
        matches = [
            path
            for path in root.rglob("*.pdbqt")
            if target_name in path.name and "flex" not in path.name.lower()
        ]
        if matches:
            return str(max(matches, key=lambda p: p.stat().st_mtime))
    return None


# ---------------------------------------------------------------------------
# One generation arm
# ---------------------------------------------------------------------------


def run_arm(
    pdb_ids: Sequence[str],
    *,
    arm: str,
    padding: float = 6.0,
    box_offset_angstrom: float = 0.0,
    box_offset_axis: str = "x",
    force_cubic_size: float | None = None,
    dock_overrides: dict[str, Any] | None = None,
    prep_overrides: dict[str, Any] | None = None,
    workflow: dict[str, Any] | None = None,
    set_name: str = "casf2013_pose_v1",
    progress: Callable[[str], None] | None = None,
    skip_split_guard: bool = False,
    checkpoint_path: str | Path | None = None,
    fail_fast: bool = True,
    held_out_authorisation: str | None = None,
) -> dict[str, Any]:
    """Redock each complex once and keep every pose it produced.

    ``box_offset_angstrom`` displaces the grid-box centre away from the
    co-crystal ligand along ``box_offset_axis``, which is how a box "derived
    from the wrong site" is reproduced deterministically - a real mis-centred
    box is not a setting a user can dial, so it has to be simulated, and the
    displacement is recorded in the payload.

    The machine this runs on is shared and an arm gets one window on it, so
    two things guard the window rather than the run:

    * ``checkpoint_path`` is rewritten after **every** complex. An arm that is
      interrupted at complex 30 leaves 29 usable results instead of nothing,
      and a window that ends early still buys something.
    * ``fail_fast`` stops the arm when the **first** complex produces no pose
      at all. A harness that cannot dock one complex cannot dock 36, and
      finding that out at complex 36 costs the whole window.
    """
    from docking_pro.pipeline.grid_box import auto_box_from_native_ligand
    from docking_pro.pipeline.protein_prep import download_pdb
    from docking_pro.pipeline.run_defaults import DEFAULT_DOCKING_PARAMS, DEFAULT_WORKFLOW
    from docking_pro.paths import rel
    from docking_pro.validation.benchmark_redocking import (
        discover_native_ligand,
        load_benchmark_set,
    )
    from docking_pro.validation.receptor_validation import validate_target_redocking
    from docking_pro.workflow.run_manager import snapshot_environment_versions

    # The held-out refusal runs whatever skip_split_guard says: that flag
    # exists so a stubbed or hand-built run can skip the tuning-membership
    # bookkeeping, not so anything can reach the sealed subset.
    #
    # held_out_authorisation is the benchmark run itself, and it is the only
    # caller that may name held-out ids. It cannot ride in on skip_split_guard:
    # it is its own argument, it is recorded in the payload, and the gate it
    # opens shuts permanently once this run's date and commit land in the split
    # file (see _authorise_held_out).
    if held_out_authorisation is not None:
        wanted = refuse_held_out(
            pdb_ids, authorisation=held_out_authorisation, require_unmeasured=True
        )
        subset = "held_out"
    else:
        wanted = refuse_held_out(pdb_ids)
        subset = "tuning"
        if not skip_split_guard:
            wanted = assert_tuning_only(wanted)
    benchmark_set = load_benchmark_set(set_name)
    by_id = {c.pdb_id.upper(): c for c in benchmark_set.complexes}
    missing = [p for p in wanted if p not in by_id]
    if missing:
        raise ValueError(f"Not in set {set_name}: {', '.join(missing)}")

    merged_workflow = {**DEFAULT_WORKFLOW, **(workflow or {})}
    started = datetime.now(timezone.utc)
    started_monotonic = time.monotonic()
    runs: list[ComplexRun] = []

    def _say(message: str) -> None:
        logger.info("%s", message)
        if progress is not None:
            progress(message)

    for index, pdb_id in enumerate(wanted, start=1):
        entry = by_id[pdb_id]
        _say(f"[{index}/{len(wanted)}] {pdb_id}: fetching")
        try:
            raw_pdb = Path(download_pdb(pdb_id, rel("proteins", "raw")))
        except Exception as exc:  # noqa: BLE001
            runs.append(ComplexRun(pdb_id=pdb_id, status="error",
                                   detail=f"Could not download {pdb_id}: {exc}"))
            continue

        ligand = discover_native_ligand(raw_pdb)
        if ligand is None:
            runs.append(ComplexRun(pdb_id=pdb_id, status="no_native_ligand",
                                   detail="No drug-like co-crystal ligand"))
            continue

        receptor_info: dict[str, Any] = {
            "pdb_id": pdb_id,
            "chain_mode": entry.chain_mode,
            "chains": list(entry.chains),
            "padding": float(padding),
            "active": True,
            "native_ligand_resname": ligand["resname"],
            "native_ligand_chain": ligand["chain"],
        }
        receptor_info.update(prep_overrides or {})

        if box_offset_angstrom or force_cubic_size is not None:
            try:
                base = auto_box_from_native_ligand(
                    str(raw_pdb), ligand["resname"], padding=float(padding),
                    ligand_chain=ligand["chain"], log_result=False,
                )
            except Exception as exc:  # noqa: BLE001
                runs.append(ComplexRun(pdb_id=pdb_id, status="error",
                                       detail=f"Could not derive the base box: {exc}"))
                continue
            center = list(base["center"])
            size = list(base["size"])
            if force_cubic_size is not None:
                size = [float(force_cubic_size)] * 3
            axis = {"x": 0, "y": 1, "z": 2}[box_offset_axis.lower()]
            center[axis] += float(box_offset_angstrom)
            receptor_info["force_center"] = [round(v, 3) for v in center]
            receptor_info["force_size"] = [round(v, 3) for v in size]
            receptor_info["forced_grid_confirmed"] = True

        dock_cfg = {**DEFAULT_DOCKING_PARAMS, **(dock_overrides or {})}
        target_name = f"lever_{arm}_{pdb_id}"
        _say(f"[{index}/{len(wanted)}] {pdb_id}: redocking {ligand['resname']} ({arm})")
        clock = time.monotonic()
        try:
            result = validate_target_redocking(
                target_name,
                receptor_info,
                dock_cfg=dock_cfg,
                download_if_missing=True,
                workflow=merged_workflow,
                library_ligands={},
            )
            run = ComplexRun(
                pdb_id=pdb_id,
                status=result.status,
                detail=result.detail,
                native_ligand_resname=result.native_ligand_resname or ligand["resname"],
                native_ligand_chain=result.native_ligand_chain or ligand.get("chain"),
                native_ligand_resnum=ligand.get("resnum"),
                ligand_heavy_atoms=ligand.get("n_heavy"),
                ligand_chemistry_source=result.ligand_chemistry_source,
                top_rmsd_angstrom=result.rmsd_angstrom,
            )
        except Exception as exc:  # noqa: BLE001 - one bad complex must not abort an arm
            run = ComplexRun(pdb_id=pdb_id, status="error",
                             native_ligand_resname=ligand["resname"],
                             ligand_heavy_atoms=ligand.get("n_heavy"),
                             detail=f"Unhandled error: {exc}")
        run.seconds = round(time.monotonic() - clock, 1)
        run.raw_pdb = str(raw_pdb)

        # Mine the artefacts the production path left behind.
        validation_dir = rel("validation", "redocking", target_name)
        docked = (validation_dir / "docked_poses"
                  / f"__redock_native_{run.native_ligand_resname}_{target_name}_docked.pdbqt")
        if docked.is_file():
            run.docked_pdbqt = str(docked)
            run.receptor_pdbqt = _find_receptor_pdbqt(target_name)
            run.receptor_prep_tool = read_prep_tool(run.receptor_pdbqt)
            try:
                from docking_pro.validation.receptor_validation import (
                    resolve_native_ligand_chemistry,
                )

                smiles, _source = resolve_native_ligand_chemistry(
                    raw_pdb, run.native_ligand_resname, ligand["chain"], ligand["resnum"],
                    library_ligands={},
                )
                run.native_smiles = smiles
            except Exception:  # noqa: BLE001
                run.native_smiles = None
            affinities = mode_affinities(docked)
            rmsds = per_mode_rmsds(
                docked, raw_pdb, run.native_ligand_resname,
                ref_smiles=run.native_smiles,
                native_chain=ligand["chain"], native_resnum=ligand["resnum"],
            )
            run.poses = [
                PoseRecord(mode_index=i + 1,
                           vina_affinity=affinities[i] if i < len(affinities) else None,
                           rmsd_angstrom=rmsds[i] if i < len(rmsds) else None)
                for i in range(max(len(affinities), len(rmsds)))
            ]
            try:
                box = auto_box_from_native_ligand(
                    str(raw_pdb), run.native_ligand_resname, padding=float(padding),
                    ligand_chain=ligand["chain"], log_result=False,
                )
                run.box_center = list(receptor_info.get("force_center") or box["center"])
                run.box_size = list(receptor_info.get("force_size") or box["size"])
            except Exception:  # noqa: BLE001
                pass
        _say(
            f"[{index}/{len(wanted)}] {pdb_id}/{arm}: {run.status}"
            + (f" top RMSD {run.top_rmsd_angstrom:.2f} A" if run.top_rmsd_angstrom is not None else "")
            + f" ({run.seconds:.0f}s, {len(run.poses)} poses)"
        )
        runs.append(run)

        if checkpoint_path is not None:
            payload = _arm_payload(
                arm, set_name, wanted, runs, started, started_monotonic,
                padding, box_offset_angstrom, box_offset_axis, force_cubic_size,
                dock_overrides, prep_overrides, workflow, complete=False,
                subset=subset, held_out_authorisation=held_out_authorisation,
            )
            Path(checkpoint_path).parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(
                checkpoint_path, json.dumps(payload, indent=1) + "\n"
            )

        if fail_fast and index == 1 and not run.poses:
            raise RuntimeError(
                f"Stopping arm {arm!r} at the first complex: {pdb_id} produced no pose "
                f"(status={run.status}). {run.detail[:300]} -- a harness that cannot dock "
                "one complex will not dock the rest, and finding that out at the end costs "
                "the whole machine window. Fix it and re-run; pass fail_fast=False to "
                "override."
            )

    return _arm_payload(
        arm, set_name, wanted, runs, started, started_monotonic,
        padding, box_offset_angstrom, box_offset_axis, force_cubic_size,
        dock_overrides, prep_overrides, workflow, complete=True,
        subset=subset, held_out_authorisation=held_out_authorisation,
    )


def _arm_payload(
    arm: str,
    set_name: str,
    wanted: Sequence[str],
    runs: Sequence[ComplexRun],
    started: datetime,
    started_monotonic: float,
    padding: float,
    box_offset_angstrom: float,
    box_offset_axis: str,
    force_cubic_size: float | None,
    dock_overrides: dict[str, Any] | None,
    prep_overrides: dict[str, Any] | None,
    workflow: dict[str, Any] | None,
    *,
    complete: bool,
    subset: str = "tuning",
    held_out_authorisation: str | None = None,
) -> dict[str, Any]:
    from docking_pro.pipeline.run_defaults import DEFAULT_DOCKING_PARAMS, DEFAULT_WORKFLOW
    from docking_pro.workflow.run_manager import snapshot_environment_versions

    completed = datetime.now(timezone.utc)
    payload = {
        "schema_version": 1,
        "arm": arm,
        "set": set_name,
        # Not hardcoded: an arm that measured the held-out subset and labelled
        # itself "tuning" would be a published figure wearing the one label
        # that says it must never be published.
        "subset": subset,
        # Present only on the authorised benchmark, and the rate gate in
        # summarize_arm reads it: see _authorise_held_out.
        "held_out_authorisation": held_out_authorisation,
        "complete": bool(complete),
        "pdb_ids": list(wanted),
        "n_done": len(runs),
        "started_at": started.isoformat(),
        "completed_at": completed.isoformat(),
        "wall_clock_seconds": round((completed - started).total_seconds(), 1),
        "monotonic_seconds": round(time.monotonic() - started_monotonic, 1),
        "settings": {
            "padding_angstrom": float(padding),
            "box_offset_angstrom": float(box_offset_angstrom),
            "box_offset_axis": box_offset_axis,
            "force_cubic_size": force_cubic_size,
            "docking_params": {**DEFAULT_DOCKING_PARAMS, **(dock_overrides or {})},
            "receptor_prep_overrides": dict(prep_overrides or {}),
            "workflow_overrides": dict(workflow or {}),
            "default_workflow": dict(DEFAULT_WORKFLOW),
            "success_rmsd_angstrom": SUCCESS_RMSD_ANGSTROM,
        },
        "environment": snapshot_environment_versions(),
        # Beside the snapshot and agreeing with it: the arm's provenance keeps
        # its own key and its own names, and takes its values from the product's
        # snapshot, so the two can never state one fact two ways.
        "prep_path_versions": prep_path_versions(),
        "run_location": run_location(),
        # The thread count Vina actually got.  DEFAULT_DOCKING_PARAMS ships
        # n_cpu: null, which Vina reads as "every core I can see", so the
        # effective number is a property of the box and the container's cpu
        # allocation and not of the configuration - two runs with byte-identical
        # settings can differ here.  Vina seeds its random stream per thread, so
        # this is the one unrecorded input that can move a pose while every
        # version string stays equal.  Recorded, not inferred.
        "effective_n_cpu": effective_n_cpu(
            {**DEFAULT_DOCKING_PARAMS, **(dock_overrides or {})}.get("n_cpu")
        ),
        "prep_tool_tally": None,  # filled below, once every run is in
        "runs": [r.as_dict() if isinstance(r, ComplexRun) else r for r in runs],
    }
    payload["prep_tool_tally"] = prep_tool_tally(payload)
    return payload


# ---------------------------------------------------------------------------
# Re-selection levers: no re-docking
# ---------------------------------------------------------------------------


def _phase_checkpoint(
    payload: dict[str, Any],
    phase: str,
    index: int,
    total: int,
    run: dict[str, Any],
    progress: Callable[[str], None] | None,
    checkpoint_path: str | Path | None,
) -> None:
    """Report and persist after each complex of a post-docking pass.

    The docking pass was given progress output and a per-complex checkpoint
    early, because losing a 30-minute window hurts.  The rescore and validity
    passes were not, and that turned out to be the worse omission: on
    2026-12-28 the validity pass spent 17 minutes inside PoseBusters' conformer
    generation for one ligand while printing nothing and writing nothing, so
    from outside it was **indistinguishable from a hang** - not in the log, not
    in TMPDIR, not in the process's open files.  A master chat sequencing four
    jobs behind it had to be told "running, position unknown", which is not an
    answer anyone can plan on.

    A silent pass is therefore a reporting defect, not merely an inconvenience,
    and the remedy is the same one the docking pass already had: say which
    complex finished, and leave the partial result on disk so stopping the pass
    costs the current complex rather than all of them.
    """
    payload[f"{phase}_n_done"] = index
    # Disk first, then the log line.  A reader who sees "[2/3] done" and opens
    # the checkpoint must find two complexes in it; reporting first would put
    # the log ahead of the data, which is the same mismatch in miniature.
    if checkpoint_path is not None:
        Path(checkpoint_path).parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(checkpoint_path, json.dumps(payload, indent=1) + "\n")
    if progress is not None:
        progress(f"[{index}/{total}] {run.get('pdb_id', '?')}/{phase}: done")


def rmsd_metric_identity() -> dict[str, Any]:
    """Which RMSD metric is in force, derived from the shipped source.

    A re-measurement that records *"CalcRMS"* as a hand-written string records
    the author's belief, and the metric is exactly the thing that turned out not
    to be what everyone believed: until 2026-12-30 this project published
    docking accuracy measured with a *superimposing* metric and nothing in any
    artefact said so.  So the identity is read off the function that will do the
    measuring - its source hash, and which RDKit RMSD call appears in it - and a
    payload carries that, not a label.

    The hash changes if anyone edits the function, including in ways the name
    list cannot see, which is the point: an arm re-measured under one revision
    and compared with one re-measured under another is detectable afterwards.
    """
    import hashlib
    import inspect

    from docking_pro.pipeline import analysis

    return rmsd_metric_identity_of(analysis.calculate_docking_rmsd)


def rmsd_metric_identity_of(func: Callable[..., Any]) -> dict[str, Any]:
    """:func:`rmsd_metric_identity` over any function, so the probe is testable.

    Split out for one reason: a probe that reads a function's source and reports
    which RMSD calls it contains has to be shown able to report *nothing* for a
    function that contains none, or an empty answer is indistinguishable from a
    broken reader.  That control needs a second function to point it at.
    """
    import hashlib
    import inspect

    source = inspect.getsource(func)
    calls = sorted(
        name
        for name in ("CalcRMS", "GetBestRMS", "CalcBestRMS", "AlignMol", "GetO3A")
        if re.search(rf"\b{name}\s*\(", source)
    )
    return {
        "function": f"{func.__module__}.{func.__qualname__}",
        "source_sha256_12": hashlib.sha256(source.encode("utf-8")).hexdigest()[:12],
        # Plural and sorted: the shipped function has three fall-back paths and
        # a reader needs to know which calls are reachable, not just the first.
        "rdkit_rmsd_calls": calls or ["none found in source"],
    }


def recover_native_ligand_resnum(run: dict[str, Any]) -> tuple[int | None, str]:
    """The crystal ligand's residue number for a stored run, and where it came from.

    ``run_arm`` passes ``discover_native_ligand``'s ``resnum`` to the RMSD call
    but never stored it on :class:`ComplexRun`, so arms written before that was
    fixed cannot say which copy of the ligand they measured against.  Passing
    ``None`` instead would not fail - :func:`native_ligand_selector` would
    simply select on resname and chain alone - so the quantity would silently
    change in a receptor with two copies of the ligand in one chain.

    It is recoverable rather than lost: ``discover_native_ligand`` is a function
    of the raw PDB, which is still on disk, so re-deriving it reproduces what
    the run passed rather than guessing it.  The resname and chain it returns
    are checked against the ones the run recorded, and a disagreement is
    reported instead of used - that is the control that this recovery is
    looking at the same ligand the run did.
    """
    stored = run.get("native_ligand_resnum")
    if stored is not None:
        return int(stored), "recorded by the run"
    raw = run.get("raw_pdb")
    if not raw or not Path(raw).is_file():
        return None, f"not recoverable: raw PDB absent ({raw})"
    from docking_pro.validation.benchmark_redocking import discover_native_ligand

    ligand = discover_native_ligand(Path(raw))
    if not ligand:
        return None, "not recoverable: discover_native_ligand found no ligand"
    disagreements = [
        f"{field}: run says {run.get(key)!r}, re-derived {ligand.get(field)!r}"
        for field, key in (("resname", "native_ligand_resname"),
                           ("chain", "native_ligand_chain"))
        if run.get(key) is not None and ligand.get(field) != run.get(key)
    ]
    if disagreements:
        return None, "not recoverable: " + "; ".join(disagreements)
    value = ligand.get("resnum")
    return (int(value) if value is not None else None), (
        "re-derived from the raw PDB by discover_native_ligand"
    )


def remeasure_arm(
    payload: dict[str, Any],
    *,
    repair_receptors: bool = True,
    progress: Callable[[str], None] | None = None,
    checkpoint_path: str | Path | None = None,
) -> dict[str, Any]:
    """Re-measure every stored pose's RMSD with the metric in force now.

    An arm keeps its poses on disk, so the RMSD column can be recomputed
    without re-docking.  That is what makes an arm measured under a withdrawn
    metric salvageable: the poses are the expensive part and they are still the
    poses the search produced, while the RMSD is a measurement *over* them and
    can be redone for the cost of reading the files.

    Three rules this follows, because a re-measurement is where a record
    quietly becomes a different record:

    * **The previous value is kept, once.**  Each pose's prior
      ``rmsd_angstrom`` moves to ``rmsd_angstrom_before_remeasure`` the first
      time only, so re-running this does not shift a real measurement out of
      reach behind the one it just wrote.  The payload says what metric
      produced the kept value only if the payload already said so; where it did
      not, it says ``"unrecorded"`` rather than guessing.
    * **The reference ligand is the one the run measured against**, recovered
      by :func:`recover_native_ligand_resnum` and checked, not defaulted to
      ``None``.  A re-measurement against a different copy of the ligand would
      be a different quantity wearing the same column name.
    * **It repairs ``receptor_pdbqt``, and says that it did.**  The 2026-12-28
      arm recorded ``None`` for every complex because the finder searched the
      wrong directory, which cost that arm both of its selection levers.  The
      prepared receptors are still on disk, so the field can be refilled - but
      a refilled field is not the same fact as one recorded at docking time,
      and ``receptor_pdbqt_repaired`` marks which complexes carry which.
    """
    identity = rmsd_metric_identity()
    arm = str(payload.get("arm") or "")
    total = len(payload["runs"])
    changed = kept = repaired = failed = 0

    for index, run in enumerate(payload["runs"], start=1):
        try:
            if repair_receptors and not run.get("receptor_pdbqt"):
                found = _find_receptor_pdbqt(f"lever_{arm}_{run['pdb_id']}")
                if found:
                    run["receptor_pdbqt"] = found
                    run["receptor_pdbqt_repaired"] = True
                    run["receptor_prep_tool"] = read_prep_tool(found)
                    repaired += 1
            poses = run.get("poses") or []
            if not poses or not run.get("docked_pdbqt"):
                continue
            if not Path(run["docked_pdbqt"]).is_file():
                run["remeasure_skipped"] = f"docked PDBQT absent: {run['docked_pdbqt']}"
                failed += 1
                continue
            resnum, resnum_source = recover_native_ligand_resnum(run)
            run["native_ligand_resnum"] = resnum
            run["native_ligand_resnum_source"] = resnum_source
            if resnum is None and resnum_source.startswith("not recoverable"):
                run["remeasure_skipped"] = (
                    f"reference ligand not identified: {resnum_source}"
                )
                failed += 1
                continue
            values = per_mode_rmsds(
                run["docked_pdbqt"],
                run["raw_pdb"],
                str(run.get("native_ligand_resname") or ""),
                ref_smiles=run.get("native_smiles"),
                native_chain=run.get("native_ligand_chain"),
                native_resnum=resnum,
            )
            if len(values) != len(poses):
                # Not a silent truncation: the stored poses and the file have to
                # agree about how many models there are, or neither column means
                # what its index says.
                run["remeasure_skipped"] = (
                    f"{len(values)} models on disk vs {len(poses)} recorded"
                )
                failed += 1
                continue
            for pose, value in zip(poses, values):
                if "rmsd_angstrom_before_remeasure" not in pose:
                    pose["rmsd_angstrom_before_remeasure"] = pose.get("rmsd_angstrom")
                    kept += 1
                if pose.get("rmsd_angstrom") != value:
                    changed += 1
                pose["rmsd_angstrom"] = value
            if "top_rmsd_angstrom_before_remeasure" not in run:
                run["top_rmsd_angstrom_before_remeasure"] = run.get("top_rmsd_angstrom")
            run["top_rmsd_angstrom"] = values[0] if values else None
        finally:
            _phase_checkpoint(payload, "remeasure", index, total, run,
                              progress, checkpoint_path)

    payload.setdefault("rmsd_metric_before_remeasure",
                       payload.get("rmsd_metric") or "unrecorded")
    payload["rmsd_metric"] = identity
    payload.setdefault("remeasurements", []).append({
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "metric": identity,
        "poses_whose_value_changed": changed,
        "poses_whose_prior_value_was_kept": kept,
        "receptors_repaired": repaired,
        "complexes_not_remeasured": failed,
    })
    payload["remeasure_complexes_failed"] = sorted(
        run["pdb_id"] for run in payload["runs"] if run.get("remeasure_skipped")
    )
    return payload


def rescore_arm(
    payload: dict[str, Any],
    engines: Sequence[str] = ("vinardo",),
    *,
    progress: Callable[[str], None] | None = None,
    checkpoint_path: str | Path | None = None,
) -> dict[str, Any]:
    """Score every stored pose with one or more Vina-family functions.

    This is rescoring, not re-docking and not minimisation: each pose's
    coordinates are left exactly as the search produced them and only the
    energy function changes.  The maps are computed once per complex and
    reused across that complex's poses, which is what makes the whole lever
    cost seconds per complex rather than another docking run.
    """
    from vina import Vina

    total = len(payload["runs"])
    for index, run in enumerate(payload["runs"], start=1):
        # ``continue`` inside the try still runs the finally, so a complex that
        # is skipped for want of poses or a box is still reported and still
        # advances the checkpoint - a pass that goes quiet on the skips looks
        # exactly like one that has stopped.
        try:
            missing = [
                name
                for name in ("poses", "receptor_pdbqt", "docked_pdbqt",
                             "box_center", "box_size")
                if not run.get(name)
            ]
            if missing:
                # Named, not silent.  A pass that skips every complex for the
                # same missing key and still reports success is worse than one
                # that fails: it produces a number that reads as "no effect".
                run["rescore_skipped"] = "missing " + ", ".join(missing)
                continue
            blocks = split_pdbqt_models(run["docked_pdbqt"])
            center = run["box_center"]
            size = run["box_size"]
            for engine in engines:
                started = time.monotonic()
                try:
                    vina = Vina(sf_name=str(engine), cpu=1, seed=42, verbosity=0)
                    vina.set_receptor(run["receptor_pdbqt"])
                    vina.compute_vina_maps(center=[float(c) for c in center],
                                           box_size=[float(s) for s in size])
                except Exception as exc:  # noqa: BLE001
                    run.setdefault("rescore_errors", {})[engine] = str(exc)
                    continue
                for pose, block in zip(run["poses"], blocks):
                    handle = tempfile.NamedTemporaryFile(
                        prefix="rescore_", suffix=".pdbqt", delete=False, mode="w", encoding="utf-8"
                    )
                    try:
                        handle.write(block)
                        handle.close()
                        vina.set_ligand_from_file(handle.name)
                        pose.setdefault("rescores", {})[engine] = round(float(vina.score()[0]), 3)
                    except Exception as exc:  # noqa: BLE001
                        pose.setdefault("rescores", {})[engine] = None
                        run.setdefault("rescore_errors", {})[engine] = str(exc)
                    finally:
                        try:
                            Path(handle.name).unlink()
                        except OSError:
                            pass
                run.setdefault("rescore_seconds", {})[engine] = round(time.monotonic() - started, 2)
        finally:
            _phase_checkpoint(payload, "rescore", index, total, run,
                              progress, checkpoint_path)
    scored = sum(
        1
        for run in payload["runs"]
        if any((pose.get("rescores") or {}) for pose in run.get("poses", []))
    )
    payload["rescore_complexes_scored"] = scored
    payload["rescore_complexes_skipped"] = sorted(
        run["pdb_id"] for run in payload["runs"] if run.get("rescore_skipped")
    )
    if scored:
        payload.setdefault("rescored_with", []).extend(
            e for e in engines if e not in payload.get("rescored_with", [])
        )
    return payload


def validate_arm(
    payload: dict[str, Any],
    *,
    compute_strain: bool = True,
    progress: Callable[[str], None] | None = None,
    checkpoint_path: str | Path | None = None,
) -> dict[str, Any]:
    """Run the shipped pose-validity checks on every stored pose.

    This is the slowest pass in the harness and the least predictable: its cost
    is set by RDKit's willingness to embed each ligand, not by the number of
    poses, so one awkward molecule can cost more than the other thirty-five
    complexes together.  Hence the per-complex progress and checkpoint.
    """
    from docking_pro.pipeline.pose_validity import check_pose_from_pdbqt, posebusters_available

    payload["pose_validity_checker"] = "posebusters" if posebusters_available() else "builtin"
    total = len(payload["runs"])
    for index, run in enumerate(payload["runs"], start=1):
        # ``continue`` inside the try still runs the finally, so a complex
        # skipped for want of poses is reported too: a pass that goes quiet on
        # the skips looks exactly like one that has stopped.
        try:
            if not run.get("poses") or not run.get("docked_pdbqt"):
                continue
            started = time.monotonic()
            for pose in run["poses"]:
                try:
                    verdict = check_pose_from_pdbqt(
                        run["docked_pdbqt"],
                        reference_smiles=run.get("native_smiles"),
                        receptor_path=run.get("receptor_pdbqt"),
                        box_center=run.get("box_center"),
                        box_size=run.get("box_size"),
                        model_index=int(pose["mode_index"]) - 1,
                        compute_strain=compute_strain,
                    )
                    pose["validity"] = verdict.as_dict()
                except Exception as exc:  # noqa: BLE001
                    pose["validity"] = {"valid": None, "error": str(exc)}
            run["validity_seconds"] = round(time.monotonic() - started, 2)
        finally:
            _phase_checkpoint(payload, "validity", index, total, run,
                              progress, checkpoint_path)
    return payload


# ---------------------------------------------------------------------------
# Selection policies and scoring
# ---------------------------------------------------------------------------


def _ranks(values: Sequence[float | None], *, ascending: bool) -> list[float | None]:
    """Competition ranks, ties sharing the best rank; ``None`` stays ``None``."""
    present = [(i, v) for i, v in enumerate(values) if v is not None]
    if not present:
        return [None] * len(values)
    order = sorted(present, key=lambda iv: iv[1], reverse=not ascending)
    out: list[float | None] = [None] * len(values)
    rank = 0
    last: float | None = None
    for position, (index, value) in enumerate(order, start=1):
        if last is None or value != last:
            rank = position
            last = value
        out[index] = float(rank)
    return out


def select_pose(run: dict[str, Any], policy: str) -> int | None:
    """Index into ``run['poses']`` chosen by ``policy``, or ``None``.

    Policies
    --------
    ``vina_top``
        The shipped behaviour: the first mode, which is Vina's own best.
    ``vinardo_top``
        Best Vinardo rescore, poses unchanged.
    ``consensus``
        Mean of the Vina and Vinardo ranks over this complex's poses -
        rank-based, never an average of two incompatible energy scales, the
        same principle :mod:`docking_pro.pipeline.consensus` applies to
        ligands.  Ties fall back to the Vina order.
    ``valid_vina_top``
        First mode (Vina order) whose pose-validity verdict is not ``False``.
    ``valid_consensus``
        Consensus restricted to poses whose validity verdict is not ``False``.
    ``oracle``
        The lowest-RMSD pose in the ensemble.  **Not a usable policy** - it
        reads the answer - but it is the ceiling every selection lever is
        working towards, and the gap to it says whether selection or search is
        the binding constraint.
    """
    poses = run.get("poses") or []
    if not poses:
        return None

    def is_invalid(pose: dict[str, Any]) -> bool:
        verdict = pose.get("validity") or {}
        return verdict.get("valid") is False

    if policy == "vina_top":
        return 0
    if policy == "oracle":
        scored = [(i, p["rmsd_angstrom"]) for i, p in enumerate(poses)
                  if p.get("rmsd_angstrom") is not None]
        return min(scored, key=lambda ip: ip[1])[0] if scored else None
    if policy == "vinardo_top":
        scored = [(i, (p.get("rescores") or {}).get("vinardo")) for i, p in enumerate(poses)]
        scored = [(i, v) for i, v in scored if v is not None]
        return min(scored, key=lambda ip: ip[1])[0] if scored else None
    if policy in ("consensus", "valid_consensus"):
        candidates = list(range(len(poses)))
        if policy == "valid_consensus":
            kept = [i for i in candidates if not is_invalid(poses[i])]
            candidates = kept or candidates
        vina_vals = [poses[i].get("vina_affinity") for i in candidates]
        vinardo_vals = [(poses[i].get("rescores") or {}).get("vinardo") for i in candidates]
        if all(v is None for v in vinardo_vals):
            return candidates[0] if candidates else None
        vina_ranks = _ranks(vina_vals, ascending=True)
        vinardo_ranks = _ranks(vinardo_vals, ascending=True)
        best_index: int | None = None
        best_key: tuple[float, int] | None = None
        for slot, pose_index in enumerate(candidates):
            parts = [r for r in (vina_ranks[slot], vinardo_ranks[slot]) if r is not None]
            if not parts:
                continue
            key = (statistics.fmean(parts), pose_index)
            if best_key is None or key < best_key:
                best_key, best_index = key, pose_index
        return best_index
    if policy == "valid_vina_top":
        for index, pose in enumerate(poses):
            if not is_invalid(pose):
                return index
        return 0
    raise ValueError(f"Unknown selection policy {policy!r}")


POLICIES = (
    "vina_top", "vinardo_top", "consensus", "valid_vina_top", "valid_consensus", "oracle",
)


def run_location() -> dict[str, str]:
    """Whether two arms ran in the same place, without saying where that is.

    ``build_run_manifest`` records ``artifact_dir``, so the app's own runs say
    where their artefacts are - but its only caller is ``run_manager`` itself.
    The validation path never reaches it: neither ``receptor_validation`` nor
    ``benchmark_redocking`` writes a manifest, and nor did this module.  So the
    runs that produce the **published accuracy figures** are the ones with no
    recorded location, which is how the 2026-12-06 receptors became
    unfindable - and criticising that while recording nothing here would have
    been the easier half of the job.

    **Fingerprints, not paths.** The question these arms need answered is "did
    these two runs happen on the same machine, in the same tree?", and a hash
    answers it exactly.  The literal answer would put the owner's hostname and
    home directory into a file committed to a Git remote, which is a
    disclosure, not provenance - and ``artifact_dir`` alone would not even
    settle the question, because a path says where in a filesystem and not
    which filesystem.  Equal fingerprints mean the same place; unequal mean a
    different one; neither says whose.
    """
    import hashlib
    import socket

    from docking_pro.paths import rel

    def fp(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]

    try:
        root = str(rel())
    except Exception:
        root = "unresolved"
    try:
        host = socket.gethostname()
    except Exception:
        host = "unknown"
    return {
        "root_fingerprint": fp(root),
        "host_fingerprint": fp(host),
        "in_container": str(Path("/.dockerenv").exists()),
        "note": "sha256[:12] of the root path and hostname: equal means the "
                "same place, and nothing identifies the machine",
    }


#: What a prep-toolchain entry says when the product's snapshot did not report
#: the fact at all -- a snapshot predating these fields, or one that dropped a
#: key. Never an empty string and never "absent": the arm would then assert a
#: tool's absence on the strength of a key it never managed to read.
PREP_FACT_UNREPORTED = "not reported by the environment snapshot"


def prep_path_versions() -> dict[str, str]:
    """The receptor-prep toolchain, read from the product's own snapshot.

    A *view* over :func:`snapshot_environment_versions`, not a second
    derivation of the same three facts. It was a second derivation until
    2026-12-28, and an arm payload then carried PDBFixer twice: this function
    said ``"absent"`` where the snapshot said ``"not importable"``, and it
    called the ADFR binary ``prepare_receptor`` where the snapshot calls it
    ``adfr_prepare_receptor``. One fact, two vocabularies, two names, inside a
    single JSON file -- a reader diffing two arm files could not tell which
    entry was authoritative, and that is worse than either placement of the
    fact was.

    The keys stay as this arm has always written them, so arm files already on
    disk stay readable; only the source of the values moves.

    Reading the snapshot also repairs a defect this function had on its own. It
    resolved ADFR with a bare PATH search, while the pipeline dispatches on
    :func:`resolve_tool_path` and therefore on the PATH
    :func:`clean_subprocess_env` builds -- and ``_cleaned_path``'s POSIX branch
    never reads its ``inherited`` argument, so inside a container those are
    different sets rather than one extending the other. A binary installed
    outside the prep PATH was reported here as a usable absolute path while the
    pipeline could not reach it, which would have recorded the middle tier as
    present on a run that never had it. The direction matters: the failure is a
    false *positive* on tier availability, not a false absence.

    That gap has already cost an answer. ``VALIDATION.md:443-460`` records
    Meeko failing on five receptors in the 2026-12-06 run with RDKit valence
    exceptions "after PDBFixer prep"; on 2026-12-28 one of those five (1BCU)
    succeeded under Meeko with an identical prep policy (26 of 26 workflow
    fields equal) and an identical RDKit. Whether PDBFixer changed between the
    two runs is not knowable from either run's records, because neither run
    recorded it. An arm that measures receptor preparation and does not record
    the preparers cannot answer its own question later.
    """
    from docking_pro.workflow.run_manager import snapshot_environment_versions

    env = snapshot_environment_versions()
    return {
        "pdbfixer": str(env.get("pdbfixer") or PREP_FACT_UNREPORTED),
        "openmm": str(env.get("openmm") or PREP_FACT_UNREPORTED),
        "prepare_receptor": str(
            env.get("adfr_prepare_receptor") or PREP_FACT_UNREPORTED
        ),
    }


def visible_cpu_count() -> int | None:
    """Cores this process may actually run on, affinity included."""
    try:
        return len(os.sched_getaffinity(0))  # type: ignore[attr-defined]
    except AttributeError:
        return os.cpu_count()


def effective_n_cpu(configured: int | None) -> dict[str, Any]:
    """What Vina will really use, beside what the configuration asked for."""
    visible = visible_cpu_count()
    return {
        "configured": configured,
        "visible_to_process": visible,
        "effective": int(configured) if configured else visible,
        "source": "config" if configured else "cpu_count",
    }


#: Sidecar the receptor-prep step writes beside every ``.pdbqt`` it produces,
#: REPLACING that extension (``orchestrator.py``: ``with_suffix``).
PREP_TOOL_SIDECAR_SUFFIX = ".prep_tool.json"


def read_prep_tool(receptor_pdbqt: str | None) -> str | None:
    """Which tool actually prepared this receptor, from the pipeline's own record.

    Not inferred and not assumed: ``protein_prep`` writes
    ``<receptor>.prep_tool.json`` beside each PDBQT with a ``tool`` key, because
    the three-tier fallback (Meeko -> ADFR -> OpenBabel) picks per receptor at
    run time from what is on PATH.  Two runs of the same arm on the same box can
    therefore use different tools for the same receptor, and nothing in an RMSD
    says which.

    This is recorded per complex in every arm because the alternative is
    reconstructing it afterwards from file mtimes and image history, which is
    what made the 2026-12-06 comparison expensive.  ``None`` when there is no
    sidecar - never a guess, and never "meeko" as a default, since defaulting to
    the best tier is exactly the error that would hide a silent fallback.
    """
    if not receptor_pdbqt:
        return None
    # ``with_suffix``, not ``path + suffix``: ``orchestrator`` writes
    # ``expected_pdbqt.with_suffix(".prep_tool.json")``, so the sidecar REPLACES
    # the ``.pdbqt`` extension.  Appending instead looks right, matches a
    # hand-made fixture, and silently finds nothing on a real workspace - which
    # is how the first version of this function reported 36 unrecorded
    # receptors next to 36 sidecars that were sitting right there.
    side = Path(receptor_pdbqt).with_suffix(PREP_TOOL_SIDECAR_SUFFIX)
    if not side.is_file():
        return None
    try:
        tool = json.loads(side.read_text(encoding="utf-8")).get("tool")
    except (OSError, ValueError):
        return None
    return str(tool) if tool else None


def prep_tool_tally(payload: dict[str, Any]) -> dict[str, int]:
    """How many receptors each tool prepared in this arm, unknowns included."""
    tally: dict[str, int] = {}
    for run in payload.get("runs", []):
        key = run.get("receptor_prep_tool") or "unrecorded"
        tally[key] = tally.get(key, 0) + 1
    return dict(sorted(tally.items()))


def count_protein_systems(
    pdb_ids: Sequence[str], set_name: str = "casf2013_pose_v1"
) -> int | None:
    """How many distinct proteins these complexes actually test.

    A binomial interval over *n* complexes assumes *n* independent trials.  The
    same binding site with a different ligand is substantially the same test, so
    repeated proteins break that assumption and the true interval is wider than
    any correctly computed one over the complex count.  Reporting the protein
    count beside the complex count is what stops a reader taking the interval at
    face value; computing a cluster-corrected interval instead would be a
    statistics decision with its own assumptions, and is deliberately not made
    here.

    The grouping is the set file's ``protein_system``, built by connected
    components over shared UniProt accessions - so two entries are one protein if
    they share *any* accession, which merges multi-chain complexes that grouping
    by the exact accession set would split (thrombin's 1BCU and 1OYT were split
    that way during construction).  It is therefore the *looser* grouping and
    gives the lower, more conservative protein count.  ``None`` when the set file
    cannot be read, never a guess.
    """
    try:
        payload = json.loads(
            (BENCHMARK_SETS_DIR / f"{set_name}.json").read_text(encoding="utf-8")
        )
    except Exception:  # noqa: BLE001
        return None
    system_of = {
        complex_["pdb_id"]: complex_.get("protein_system")
        for complex_ in payload.get("complexes", [])
    }
    systems = {system_of.get(pdb_id) for pdb_id in pdb_ids}
    systems.discard(None)
    return len(systems) or None


def score_policy(payload: dict[str, Any], policy: str) -> dict[str, Any]:
    """Success rate and RMSD distribution for one selection policy.

    The denominator is the number of complexes that produced an RMSD at all,
    exactly as :mod:`benchmark_redocking` defines it, so these percentages sit
    on the same base as the published one.  Complexes that errored or had no
    usable ligand are counted and named separately, never dropped.
    """
    # Gated here as well as in summarize_arm, because this function is public
    # and is the EARLIER point: render_per_complex_table and any caller with a
    # payload reach a success rate through score_policy without going anywhere
    # near summarize_arm.  Saying "summarize_arm is the last point before a
    # published-looking number" was simply false while this was open.
    refuse_held_out(
        [str(run.get("pdb_id", "")) for run in payload.get("runs", [])
         if run.get("pdb_id")],
        authorisation=payload.get("held_out_authorisation"),
    )
    rmsds: list[float] = []
    per_complex: list[dict[str, Any]] = []
    errors: list[str] = []
    no_ligand: list[str] = []
    for run in payload["runs"]:
        if run["status"] == "no_native_ligand":
            no_ligand.append(run["pdb_id"])
            continue
        index = select_pose(run, policy)
        poses = run.get("poses") or []
        chosen = poses[index] if index is not None and 0 <= index < len(poses) else None
        value = chosen.get("rmsd_angstrom") if chosen else None
        if value is None:
            errors.append(run["pdb_id"])
            per_complex.append({"pdb_id": run["pdb_id"], "rmsd_angstrom": None,
                                "mode_index": None, "status": run["status"],
                                "detail": run.get("detail", "")[:160]})
            continue
        rmsds.append(float(value))
        per_complex.append({
            "pdb_id": run["pdb_id"],
            "rmsd_angstrom": float(value),
            "mode_index": chosen["mode_index"],
            "success": float(value) < SUCCESS_RMSD_ANGSTROM,
            "status": run["status"],
        })
    evaluated = len(rmsds)
    passed = sum(1 for v in rmsds if v < SUCCESS_RMSD_ANGSTROM)
    return {
        "policy": policy,
        "n_complexes": len(payload["pdb_ids"]),
        "n_evaluated": evaluated,
        # Beside the denominator, never instead of it: the interval below
        # assumes one independent trial per complex, and the set provides at
        # most this many independent protein systems.
        "n_protein_systems": count_protein_systems(
            [row["pdb_id"] for row in per_complex],
            str(payload.get("set") or "casf2013_pose_v1"),
        ),
        "n_pass": passed,
        "success_rate_pct": round(100.0 * passed / evaluated, 1) if evaluated else None,
        "median_rmsd_angstrom": round(statistics.median(rmsds), 2) if rmsds else None,
        "mean_rmsd_angstrom": round(statistics.fmean(rmsds), 2) if rmsds else None,
        "best_rmsd_angstrom": round(min(rmsds), 2) if rmsds else None,
        "worst_rmsd_angstrom": round(max(rmsds), 2) if rmsds else None,
        "n_errors": len(errors),
        "errors": errors,
        "n_no_ligand": len(no_ligand),
        "no_ligand": no_ligand,
        "per_complex": per_complex,
    }


def wilson_interval(passed: int, total: int, z: float = 1.959963985) -> tuple[float, float]:
    """95 % Wilson score interval, in percent.

    Reported with every success rate because on these set sizes the interval
    is wide enough to decide whether a difference means anything, and a bare
    percentage invites a reader to believe it does.

    **Name the estimator wherever the interval is printed.** Wilson and
    Clopper-Pearson disagree by several points at n = 19 (56.7-91.5 against
    54.4-93.9 for 15/19), so an unlabelled interval invites a reader to
    recompute, get the other one, and conclude the narrower was chosen on
    purpose. :func:`clopper_pearson_interval` is the other one.
    """
    if total == 0:
        return (0.0, 0.0)
    phat = passed / total
    denom = 1 + z * z / total
    centre = (phat + z * z / (2 * total)) / denom
    half = (z * ((phat * (1 - phat) / total + z * z / (4 * total * total)) ** 0.5)) / denom
    return (round(100 * max(0.0, centre - half), 1), round(100 * min(1.0, centre + half), 1))


def _binomial_cdf(k: int, n: int, p: float) -> float:
    """P(X <= k) for X ~ Binomial(n, p)."""
    import math

    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    return math.fsum(
        math.comb(n, i) * (p ** i) * ((1.0 - p) ** (n - i)) for i in range(0, k + 1)
    )


def clopper_pearson_interval(
    passed: int, total: int, alpha: float = 0.05
) -> tuple[float, float]:
    """95 % Clopper-Pearson ("exact") interval, in percent.

    Wider than Wilson, and guaranteed never to under-cover.  Its extra width
    comes from the discreteness of the binomial, **not** from any allowance
    for correlated complexes - so it is not a clustering correction and must
    not be presented as one.  It is offered because on a published product
    claim the conservative bound is the one that cannot be argued with: a
    reader who recomputes Wilson lands inside it.

    Solved by bisection on the binomial CDF rather than through an incomplete
    beta, so this needs no SciPy; the values agree with
    ``scipy.stats.beta.ppf`` to the precision anything here prints.
    """
    if total <= 0:
        return (0.0, 0.0)

    def _bisect(func: Callable[[float], float]) -> float:
        low, high = 1e-12, 1.0 - 1e-12
        for _ in range(200):
            mid = (low + high) / 2.0
            if func(low) * func(mid) <= 0:
                high = mid
            else:
                low = mid
        return (low + high) / 2.0

    lower = 0.0
    if passed > 0:
        lower = _bisect(lambda p: (1.0 - _binomial_cdf(passed - 1, total, p)) - alpha / 2.0)
    upper = 1.0
    if passed < total:
        upper = _bisect(lambda p: _binomial_cdf(passed, total, p) - alpha / 2.0)
    return (round(100 * lower, 1), round(100 * upper, 1))


def summarize_arm(payload: dict[str, Any], policies: Sequence[str] = POLICIES) -> dict[str, Any]:
    """Every selection policy scored against one arm's poses.

    Checked here as well as in :func:`run_arm`, because a *rate* is what leaks.
    An arm file can arrive from anywhere - another machine, an older harness, a
    hand edit - and the guard at docking time cannot see it.  This is the last
    point before a held-out complex would become a published-looking number.
    """
    # Kept here as well as in score_policy: this stays the gate on a payload
    # that reaches summarize_arm with no runs score_policy would look at.
    refuse_held_out(
        [str(run.get("pdb_id", "")) for run in payload.get("runs", [])
         if run.get("pdb_id")],
        authorisation=payload.get("held_out_authorisation"),
    )
    results = {}
    for policy in policies:
        scored = score_policy(payload, policy)
        if scored["n_evaluated"]:
            # Both, each named. Printing one unlabelled is what invites a
            # reader to recompute the other and read the difference as a
            # thumb on the scale.
            scored["success_rate_ci95_wilson_pct"] = list(
                wilson_interval(scored["n_pass"], scored["n_evaluated"])
            )
            scored["success_rate_ci95_clopper_pearson_pct"] = list(
                clopper_pearson_interval(scored["n_pass"], scored["n_evaluated"])
            )
            # Clopper-Pearson is the house estimator for every published rate
            # (master chat, 2026-12-28): the conservative bound is the one a
            # reader's own recompute confirms rather than catches out, and at
            # the held-out set's size the two differ by under a point.
            scored["success_rate_ci95_pct"] = scored[
                "success_rate_ci95_clopper_pearson_pct"
            ]
            scored["success_rate_ci95_estimator"] = "Clopper-Pearson"
        results[policy] = scored
    timings = [r["seconds"] for r in payload["runs"] if r.get("seconds") is not None]
    rescore_seconds = [
        sum((r.get("rescore_seconds") or {}).values()) for r in payload["runs"]
    ]
    validity_seconds = [r.get("validity_seconds") or 0.0 for r in payload["runs"]]
    pose_counts = [len(r.get("poses") or []) for r in payload["runs"] if r.get("poses")]
    return {
        "arm": payload["arm"],
        "set": payload["set"],
        "subset": payload.get("subset", "tuning"),
        "complete": payload.get("complete", True),
        "n_done": payload.get("n_done", len(payload["runs"])),
        "settings": payload["settings"],
        "cost": {
            "dock_seconds_total": round(sum(timings), 1),
            "dock_seconds_median_per_complex": round(statistics.median(timings), 1) if timings else None,
            "rescore_seconds_total": round(sum(rescore_seconds), 1),
            "validity_seconds_total": round(sum(validity_seconds), 1),
            "wall_clock_seconds": payload.get("wall_clock_seconds"),
            "monotonic_seconds": payload.get("monotonic_seconds"),
            "median_poses_per_complex": statistics.median(pose_counts) if pose_counts else None,
        },
        "policies": results,
    }


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

#: What each arm changed, in the words a reader needs, keyed by arm name.
ARM_LABELS: dict[str, str] = {
    "baseline": "shipped defaults (6.0 A padding, exhaustiveness 16, 9 modes, 20 conformers)",
    # Not a lever. A pure repeat of `baseline` - same settings, same seed - run
    # to find out whether a lever's net effect is bigger than the run-to-run
    # variance section 4.3 of POSE_ACCURACY_LEVERS.md measured. On 2026-12-30 it
    # reproduced `baseline` byte for byte, which is a fact about reproducibility
    # rather than about any lever.
    "repeat": "a pure repeat of the shipped defaults - nothing changed, including the seed",
    "seed7": "shipped defaults with random_seed 7 - a different search trajectory, nothing else",
    "pad4": "box padding 4.0 A",
    "pad10": "box padding 10.0 A",
    "offset4": "box centre displaced 4 A off the co-crystal ligand",
    "offset8": "box centre displaced 8 A off the co-crystal ligand",
    "cubic25": "forced 25 A cubic box on the ligand centre",
    "keepions": "receptor prep keeps ions",
    "exh8": "exhaustiveness 8",
    "exh32": "exhaustiveness 32",
    "conf5": "5 input conformers",
    "conf50": "50 input conformers",
    "modes20": "num_modes 20",
    "erange6": "energy_range 6.0 kcal/mol",
    "modes20e6": "num_modes 20, energy_range 6.0 kcal/mol",
}


def render_lever_table(summaries: Sequence[dict[str, Any]], baseline_arm: str = "baseline") -> str:
    """A Markdown table of arms x selection policies, with cost beside benefit.

    Every cell is ``pass/evaluated`` as well as a percentage, because a
    percentage over a denominator this small is not a number a reader should
    be asked to take at face value.  The baseline row's success rate carries
    its 95 % interval; every other row's delta is quoted against it, in
    complexes, so a one-complex difference reads as a one-complex difference
    and not as "+2.8 %".
    """
    by_arm = {s["arm"]: s for s in summaries}
    base = by_arm.get(baseline_arm)
    lines: list[str] = []
    lines.append("| Arm | What changed | Top-1 (Vina) | Consensus | Validity-filtered | "
                 "Oracle ceiling | Median RMSD | Dock s/complex |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for summary in summaries:
        policies = summary["policies"]

        def cell(policy: str) -> str:
            scored = policies.get(policy) or {}
            rate = scored.get("success_rate_pct")
            if rate is None:
                return "—"
            text = f"{rate:.1f} % ({scored['n_pass']}/{scored['n_evaluated']})"
            systems = scored.get("n_protein_systems")
            if systems is not None and systems < scored["n_evaluated"]:
                # The complex count is not the number of independent trials.
                text += f"<br>{systems} proteins"
            if summary["arm"] == baseline_arm and scored.get("success_rate_ci95_pct"):
                low, high = scored["success_rate_ci95_pct"]
                estimator = scored.get("success_rate_ci95_estimator", "wilson")
                text += f"<br>95 % CI {low:.1f}–{high:.1f} ({estimator})"
            elif base is not None and policy in base["policies"]:
                reference = base["policies"][policy].get("n_pass")
                if reference is not None and scored.get("n_pass") is not None:
                    delta = scored["n_pass"] - reference
                    if delta:
                        text += f"<br>{delta:+d} complexes"
                    else:
                        text += "<br>no change"
            return text

        cost = summary["cost"].get("dock_seconds_median_per_complex")
        lines.append(
            "| `{arm}` | {label} | {top} | {cons} | {valid} | {oracle} | {median} | {cost} |".format(
                arm=summary["arm"],
                label=ARM_LABELS.get(summary["arm"], summary["arm"]),
                top=cell("vina_top"),
                cons=cell("consensus"),
                valid=cell("valid_vina_top"),
                oracle=cell("oracle"),
                median=(f"{policies['vina_top']['median_rmsd_angstrom']:.2f} A"
                        if policies.get("vina_top", {}).get("median_rmsd_angstrom") is not None
                        else "—"),
                cost=f"{cost:.0f}" if cost is not None else "—",
            )
        )
    return "\n".join(lines) + "\n"


def render_per_complex_table(
    payload: dict[str, Any],
    policies: Sequence[str] = ("vina_top", "consensus", "valid_consensus", "oracle"),
) -> str:
    """One row per complex: what each policy picked, and what it cost.

    The distribution is what says whether a lever helps everywhere or rescues
    two outliers, and a success rate cannot show that.  Each cell is the RMSD
    of the pose that policy selected, with the mode it selected in brackets,
    so a policy that "improved" by picking mode 4 is visible as such.  The
    oracle column is the ensemble's best, and ``oracle gap`` is what a perfect
    selector would still add on top of the shipped one.
    """
    chosen: dict[str, dict[str, Any]] = {}
    for policy in policies:
        for row in score_policy(payload, policy)["per_complex"]:
            chosen.setdefault(row["pdb_id"], {})[policy] = row

    header = ["PDB", "Ligand", "Heavy", "Metal", "Poses"]
    header += [f"{p} RMSD (mode)" for p in policies]
    header += ["oracle gap", "s"]
    lines = ["| " + " | ".join(header) + " |",
             "|" + "---|" * len(header)]

    set_meta: dict[str, dict[str, Any]] = {}
    try:
        path = BENCHMARK_SETS_DIR / f"{payload['set']}.json"
        set_meta = {c["pdb_id"]: c
                    for c in json.loads(path.read_text(encoding="utf-8"))["complexes"]}
    except Exception:  # noqa: BLE001 - the table is still useful without it
        set_meta = {}

    for run in payload["runs"]:
        pdb_id = run["pdb_id"]
        meta = set_meta.get(pdb_id, {})
        rows = chosen.get(pdb_id, {})
        cells = [
            f"`{pdb_id}`",
            run.get("native_ligand_resname") or "—",
            str(meta.get("ligand_heavy_atoms") or "—"),
            "yes" if meta.get("metal_coordinated") else "",
            str(len(run.get("poses") or [])),
        ]
        for policy in policies:
            row = rows.get(policy) or {}
            value = row.get("rmsd_angstrom")
            if value is None:
                cells.append(f"— ({run['status']})")
            else:
                cells.append(f"{value:.2f} ({row.get('mode_index')})")
        top = (rows.get("vina_top") or {}).get("rmsd_angstrom")
        best = (rows.get("oracle") or {}).get("rmsd_angstrom")
        cells.append(f"{top - best:.2f}" if top is not None and best is not None else "—")
        cells.append(f"{run['seconds']:.0f}" if run.get("seconds") is not None else "—")
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"
