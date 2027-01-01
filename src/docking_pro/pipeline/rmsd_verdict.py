"""Why a reference ligand has no RMSD — one wording per situation, every surface.

A professor's first sanity check is to dock a molecule whose crystal pose they
already know and look at the RMSD.  When that number cannot be produced the
honest answer is a stated reason, not an empty cell: a blank is the one output
a sceptical reader cannot distinguish from a broken tool.

:func:`docking_pro.pipeline.analysis.calculate_docking_rmsd` answers ``None``
for several unrelated situations and cannot be asked which one it hit — its
source hash is recorded in every published accuracy figure (see
:func:`docking_pro.validation.pose_levers.rmsd_metric_identity`), so it is
deliberately not edited.  The caller therefore has to say what it can, from
facts it already holds.

**Every argument here is an evidenced fact, never an inference.**  That is the
whole design, and it was not the first one: a draft keyed "no reference pose to
compare against" to whether a *bond-order template* resolved, and keyed "both
structures were readable" to a validity verdict produced by a different reader.
Both printed confident sentences the run had no evidence for.  Measured:

* ``_resolve_native_template`` returns ``None`` when ``native_ligand_chain`` or
  ``native_ligand_resnum`` is absent, without looking anything up, and the RMSD
  is still attempted with ``ref_smiles=None`` — so an unresolved template is no
  evidence that there was nothing to compare against.
* With a 3-atom crystal ligand the comparison returns ``None`` for a resname,
  chain or resnum that selects no residue (control: 0.100 Å when it selects
  one), while ``pose_mol_from_pdbqt`` reads the same pose back without
  complaint — so a pose that "parsed" is no evidence that the crystal side did.

So the only claims made here are ones the config, the filesystem or a stored
record supports.  Where the failing side is not recorded, the sentence says
that, which is less satisfying and true.

The wordings live in one module so the manifest warning, the summary report
and the receptor checklist cannot drift apart, and so a test can assert the
exact set rather than "some reason came back".
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

#: Opens every line this module produces, so one grep finds them all.
RMSD_NOT_COMPUTED_PREFIX = "RMSD not computed"

# -- Situations the config or the filesystem settles outright ----------------

#: There is nothing to compare against. Correct behaviour, not a failure.
NO_REFERENCE_POSE_REASON = "no reference pose to compare against"

#: Details for it. Both are read off the config or the disk, never inferred.
NO_NATIVE_RESNAME_DETAIL = "this receptor names no crystal ligand to compare with"
NO_NATIVE_STRUCTURE_DETAIL = "this receptor's crystal structure is not on disk"

#: No docked pose file at all, so nothing was or could be measured.
POSE_MISSING_REASON = (
    "no docked pose was written for this ligand, so there was nothing to measure"
)

# -- What a stored pose-validity verdict settles -----------------------------

#: ``pose_parsed: False`` was recorded for this pose; the note is quoted.
POSE_UNREADABLE_REASON = "the docked pose could not be read back"

# -- Everything else: the comparison ran and did not come out ----------------

#: Said of the pair, because which half failed is genuinely not recorded.
NOT_MATCHED_REASON = "the crystal ligand {resname} and the docked pose could not be matched up"

#: Why the failing half cannot be named, when the pose has a stored verdict.
#: It does NOT say the crystal ligand was readable — nothing recorded that.
WHICH_SIDE_UNRECORDED_CHECKED = (
    "which of the two could not be read is not recorded: the pose-validity check read "
    "the pose back, but the RMSD comparison uses a different reader"
)

#: The same, when no verdict was stored for the pose either.
WHICH_SIDE_UNRECORDED_UNCHECKED = (
    "which of the two could not be read is not recorded, and no pose-validity verdict "
    "was stored for this pose either"
)

#: The stored verdict says the pose was unreadable and a fresh read of the same
#: file with the same SMILES says it was not. Neither is asserted: a sentence
#: that picked one would be the stale-artefact mistake this module exists to
#: avoid, one layer down.
#: Deliberately does not contain :data:`POSE_UNREADABLE_REASON` as a substring:
#: a marker embedded in another sentence makes every "does this surface say X"
#: check answer yes for the wrong reason. A property test caught exactly that.
POSE_VERDICT_DISAGREEMENT_REASON = (
    "the stored pose-validity verdict and a fresh read of the same file disagree — the "
    "stored one rejected this pose and reading it again now succeeds, so neither is "
    "reported as the reason"
)

#: The same, when the pose could not be checked for want of its own SMILES.
WHICH_SIDE_UNRECORDED_NO_SMILES = (
    "which of the two could not be read is not recorded, and with no SMILES stored for "
    "this compound the pose could not be checked either"
)

#: What is known about the bond-order template, which is a fact about a lookup
#: and is reported as one — never as a fact about the crystal pose's existence.
TEMPLATE_RESOLVED_CLAUSE = "a bond-order template for {resname} was available"
TEMPLATE_UNRESOLVED_CLAUSE = (
    "no bond-order template for {resname} was resolved, so the comparison had to "
    "perceive bond orders from coordinates alone"
)
TEMPLATE_NOT_LOOKED_UP_CLAUSE = (
    "no bond-order template was looked up, because the receptor does not say which copy "
    "of {resname} is the reference (native_ligand_chain / native_ligand_resnum)"
)

#: Accepted values for ``template``.
TEMPLATE_STATES = ("resolved", "unresolved", "not_looked_up", "unknown")

#: Meeko writes ring-closure pseudo-atoms for a macrocycle it does not keep
#: rigid (``ligand_prep`` passes ``rigid_macrocycles=False``), typed ``G0``-``G9``
#: and ``CG0``-``CG9``. ``viz/pose_interactions`` already maps them to carbon for
#: the same reason: nothing else knows what they are.
GLUE_ATOM_TYPE_PATTERN = re.compile(r"^C?G[0-9]$")

# A reference ligand the pre-dock filter removes never reaches the comparison at
# all: no pose, no row in the screening frame, no key in ``rmsd_unavailable``.
# It is still a reference ligand with no verdict, so it belongs here with the
# others rather than in a wording of its own somewhere else.
PRE_DOCK_SKIP_REASON = (
    "the pre-dock filter skipped this ligand before docking, so no pose was ever "
    "produced to measure"
)
PRE_DOCK_SKIP_REFERENCE_NOTE = (
    "this is a reference ligand, so its sanity-check RMSD was not measured"
)


#: Named on the pose rather than blamed for the failure. Measured on a
#: synthetic pose: one ``CG0`` atom takes ``calculate_docking_rmsd`` from
#: 0.100 A (control, the same pose without it) to ``None``, RDKit raising
#: *Element 'Cg' not found*; one ``G0`` alone does the same with *Element 'G'
#: not found*, so handling only ``CG0`` would not be enough.
#:
#: Do not read a ``pose_parsed: True`` into this. That holds on the synthetic
#: pose and on one of the four held-out complexes; on the other three the
#: benchmark's stored validity record says ``False``, read before the validity
#: reader stopped reading ``G0`` dummies as carbons. "Carries" is therefore the
#: whole claim, not "failed because of": which reader failed, and why, differs
#: per pose.
#: The four are diagnosed in ``docs/validation/2026-12-31-heldout-rmsd-blank-cause/``.
GLUE_ATOMS_CLAUSE = (
    "the docked pose carries macrocycle ring-closure pseudo-atoms ({types}), which the "
    "RMSD comparison's reader cannot interpret"
)


def rmsd_unavailable_reason(
    *,
    pose_parsed: bool | None,
    resname: str | None = None,
    crystal_ligand_named: bool = True,
    crystal_structure_present: bool = True,
    pose_present: bool = True,
    pose_check_possible: bool = True,
    pose_reread_parsed: bool | None = None,
    pose_glue_atoms: Sequence[str] = (),
    recorded_note: str | None = None,
    template: str = "unknown",
) -> str:
    """One sentence saying why a reference ligand has no RMSD.

    Args:
        pose_parsed: What the pose-validity check **recorded** for this pose:
            ``False`` when it could not read the pose back, ``True`` when it
            could, ``None`` when nothing was recorded.  ``None`` is not
            ``False``: an unchecked pose must not be reported as a broken one.
        resname: The crystal ligand's residue name, for the clauses that name it.
        crystal_ligand_named: Whether the receptor config names a crystal ligand.
        crystal_structure_present: Whether its structure file is on disk.
        pose_present: Whether a docked pose file exists for this ligand.
        pose_reread_parsed: What a fresh read of the same pose file with the same
            SMILES says, when one was made. When it contradicts *pose_parsed*
            neither is reported: picking the stored one would assert a pose is
            unreadable in a run whose only live read succeeded.
        pose_glue_atoms: Ring-closure pseudo-atom types found in the pose file,
            from :func:`pose_glue_atom_types`. A text fact about the file.
        pose_check_possible: Whether the pose could be checked at all — ``False``
            when no SMILES is stored for the compound, which leaves the validity
            reader with no template and is not a fact about the pose.
        recorded_note: The validity check's own note, quoted verbatim.
        template: One of :data:`TEMPLATE_STATES`, describing the bond-order
            template **lookup** — not whether a reference pose exists.

    Situations that hold together are reported together, joined by ``"; "``: an
    unreadable pose on a receptor that also names no crystal ligand is two
    findings, and an earlier draft printed only the first.
    """
    if template not in TEMPLATE_STATES:
        raise ValueError(f"template must be one of {TEMPLATE_STATES}, not {template!r}")
    name = (resname or "the crystal ligand").strip() or "the crystal ligand"

    settled: list[str] = []
    if not crystal_ligand_named:
        settled.append(f"{NO_REFERENCE_POSE_REASON} ({NO_NATIVE_RESNAME_DETAIL})")
    elif not crystal_structure_present:
        settled.append(f"{NO_REFERENCE_POSE_REASON} ({NO_NATIVE_STRUCTURE_DETAIL})")

    if not pose_present:
        settled.append(POSE_MISSING_REASON)
    elif pose_parsed is False and pose_reread_parsed is True:
        settled.append(POSE_VERDICT_DISAGREEMENT_REASON)
    elif pose_parsed is False:
        note = (recorded_note or "").strip()
        settled.append(
            f"{POSE_UNREADABLE_REASON} — the pose-validity check recorded: {note}"
            if note
            else POSE_UNREADABLE_REASON
        )

    glue = (
        GLUE_ATOMS_CLAUSE.format(types=", ".join(sorted(set(pose_glue_atoms))))
        if pose_glue_atoms and pose_present
        else ""
    )

    if settled:
        # A pose file's atom types are a fact about the file, true alongside
        # whatever else is wrong, so it is reported as its own finding rather
        # than as an explanation of the others. Do not phrase it as the cause
        # of the validity reader's verdict either, and do not phrase it as
        # unrelated to it: that reader reads ``CG`` as a carbon and leaves the
        # ``G`` dummies out, but a STORED verdict may predate that (it read
        # them as carbons, sometimes the same cause reaching it by a different
        # route, sometimes not). Only the RMSD comparison's reader is known to
        # choke on them by name, which is all this clause says.
        # See ``docs/validation/2026-12-31-heldout-rmsd-blank-cause/``.
        return "; ".join([*settled, glue] if glue else settled)

    # The comparison was attempted and produced nothing. Report the pair, not a
    # guess about which half, and add only what was actually recorded.
    if glue:
        # The only thing that can be pointed at here, and it is read off the
        # pose file rather than inferred from another reader's verdict.
        which = glue
    elif pose_parsed is True:
        which = WHICH_SIDE_UNRECORDED_CHECKED
    elif not pose_check_possible:
        which = WHICH_SIDE_UNRECORDED_NO_SMILES
    else:
        which = WHICH_SIDE_UNRECORDED_UNCHECKED

    parts = [NOT_MATCHED_REASON.format(resname=name), which]
    if template == "resolved":
        parts.append(TEMPLATE_RESOLVED_CLAUSE.format(resname=name))
    elif template == "unresolved":
        parts.append(TEMPLATE_UNRESOLVED_CLAUSE.format(resname=name))
    elif template == "not_looked_up":
        parts.append(TEMPLATE_NOT_LOOKED_UP_CLAUSE.format(resname=name))
    return f"{parts[0]} — {'; '.join(parts[1:])}"


def rmsd_unavailable_warning(*, target_name: str, ligand_name: str, reason: str) -> str:
    """The run-warning line, which reaches the manifest, the run-notes panel and the PDF."""
    return f"{RMSD_NOT_COMPUTED_PREFIX} for {ligand_name} on {target_name}: {reason}"


def rmsd_summary_suffix(reason: str) -> str:
    """The suffix printed where the summary report would print the RMSD number."""
    return f" | {RMSD_NOT_COMPUTED_PREFIX}: {reason}"


def pre_dock_skip_warning(*, ligand_name: str, message: str) -> str:
    """The run-warning line for a reference ligand the pre-dock filter removed.

    *message* is the filter's own sentence, which already carries the numbers
    that justify the decision (``"SA score 7.14 exceeds max 6.0"``). It is
    quoted rather than reworded: a professor deciding whether to lower the
    threshold needs the score and the threshold, not a paraphrase of them. The
    leading ``"<name>: "`` the filter prefixes is dropped, because this line
    names the ligand itself.
    """
    detail = (message or "").strip()
    prefix = f"{ligand_name}:"
    if detail.startswith(prefix):
        detail = detail[len(prefix) :].strip()
    reason = PRE_DOCK_SKIP_REASON
    if detail:
        reason = f"{reason} — the filter recorded: {detail}"
    return f"{RMSD_NOT_COMPUTED_PREFIX} for {ligand_name}: {reason}"


def pre_dock_skip_summary_line(message: str) -> str:
    """The filter's own skip line, marked as a reference ligand's.

    The summary report already prints every skip; what it could not say is that
    one of them was the sanity check. Appending to the filter's sentence keeps
    both facts on the line a reader is already looking at.
    """
    return f"{(message or '').strip()} — {PRE_DOCK_SKIP_REFERENCE_NOTE}"


def pose_read_back(
    pose_path: object, reference_smiles: str | None
) -> tuple[bool | None, str | None]:
    """Whether the docked pose can be read back, and the reader's own sentence.

    Asks :func:`docking_pro.pipeline.pose_validity.pose_mol_from_pdbqt` — the
    call whose answer the pose-validity record's note quotes — rather than
    writing a second opinion here.

    ``(None, None)`` when the question cannot be put: with no docked SMILES
    there is no template to match the pose against, and the reader says so
    instead of judging the pose.  That is the same distinction
    :func:`check_pose_from_pdbqt` draws between "we could not read this pose"
    and "we had nothing to read it against", and collapsing the two would
    report a sound pose as unreadable.  Callers pass that case on as
    ``pose_check_possible=False``, which has its own wording.
    """
    if not reference_smiles:
        return None, None
    try:
        from docking_pro.pipeline.pose_validity import pose_mol_from_pdbqt

        mol, reason = pose_mol_from_pdbqt(str(pose_path), str(reference_smiles))
    except Exception as exc:  # pragma: no cover - defensive
        from docking_pro.logging_config import get_logger

        get_logger(__name__).warning(
            "Could not ask the pose reader about %s: %s", pose_path, exc
        )
        return None, None
    if mol is not None:
        return True, None
    note = str(reason).strip()
    return False, (note or None)


def pose_glue_atom_types(pose_path: object) -> list[str]:
    """Ring-closure pseudo-atom types present in a docked PDBQT, from its text.

    No chemistry and no second reader: the AutoDock type is the last field of
    an ``ATOM``/``HETATM`` line, and :data:`GLUE_ATOM_TYPE_PATTERN` says which
    of those are Meeko's macrocycle glue.  Returns ``[]`` for a pose with none
    and for a file that cannot be read, so a caller gets "not present" rather
    than an exception on a path that is already reporting a failure.
    """
    found: set[str] = set()
    try:
        with Path(str(pose_path)).open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if not line.startswith(("ATOM", "HETATM")):
                    continue
                fields = line.split()
                if fields and GLUE_ATOM_TYPE_PATTERN.match(fields[-1].strip()):
                    found.add(fields[-1].strip())
    except OSError:
        return []
    return sorted(found)
