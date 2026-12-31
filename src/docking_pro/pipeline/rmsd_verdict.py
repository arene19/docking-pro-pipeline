"""Why a reference ligand has no RMSD — one wording per reason, on every surface.

A professor's first sanity check is to dock a molecule whose crystal pose they
already know and look at the RMSD.  When that number cannot be produced the
honest answer is a stated reason, not an empty cell: a blank is the one output
a sceptical reader cannot distinguish from a broken tool.

:func:`docking_pro.pipeline.analysis.calculate_docking_rmsd` answers ``None``
for several unrelated situations and cannot be asked which one it hit — its
source hash is recorded in every published accuracy figure (see
:func:`docking_pro.validation.pose_levers.rmsd_metric_identity`), so it is
deliberately not edited here.  The caller classifies instead, from facts it
already holds, and this module owns the wording so the manifest warning, the
summary report and the receptor checklist cannot drift apart.

Three reasons, kept apart on purpose, because they are different claims about
the run:

``NO_REFERENCE_POSE_REASON``
    There was nothing to compare against.  Correct behaviour, not a failure:
    the receptor names no crystal ligand, its structure is not on disk, or the
    crystal ligand's chemistry could not be resolved (a CCD mismatch, say).
    The run did what it could.

``POSE_UNREADABLE_REASON``
    There was a reference, and the *docked* pose could not be read back.  The
    pose-validity check has already recorded this as ``pose_parsed: False``
    with a plain-English note, and that note is quoted rather than reworded.

``UNMEASURABLE_UNCHECKED_REASON``
    As above, but with no validity verdict on the pose, so the claim that both
    sides were readable is not made.

``POSE_MISSING_REASON``
    No docked pose was written at all — the docking of the reference ligand
    itself did not produce a file.  Kept apart from the one below because
    "unreadable" and "never written" are not the same report.

``UNMEASURABLE_REASON``
    Both structures were readable and the measurement still did not come out.
    Said plainly instead of being folded into either of the other two: on the
    58-complex held-out set of 2026-12-30 this is one complex of the five with
    no RMSD (2IWX, whose poses all recorded ``pose_parsed: True``), and
    reporting it as a missing reference would have been false.
"""

from __future__ import annotations

#: Opens every line this module produces, so one grep finds them all.
RMSD_NOT_COMPUTED_PREFIX = "RMSD not computed"

#: Nothing to compare against. The wording is the user-facing one; the detail
#: that follows says which of the three ways it happened.
NO_REFERENCE_POSE_REASON = "no reference pose to compare against"

#: There was a reference pose; the docked pose could not be read back.
POSE_UNREADABLE_REASON = "the docked pose could not be read back"

#: No docked pose file at all, so nothing was or could be measured.
POSE_MISSING_REASON = (
    "no docked pose was written for this ligand, so there was nothing to measure"
)

#: Neither of the above — said rather than guessed at.
UNMEASURABLE_REASON = (
    "the crystal ligand and the docked pose were both readable, but no RMSD "
    "path could measure one against the other"
)

#: As above, but the pose-validity check never ran, so "both readable" is not
#: something this run established. Separate wording rather than a softer one,
#: because the difference is whether a claim about the pose has any evidence
#: behind it at all.
UNMEASURABLE_UNCHECKED_REASON = (
    "no RMSD path could measure this pose against the crystal ligand, and the "
    "pose-validity check did not run on it, so which side could not be read is "
    "not recorded"
)

#: Details for :data:`NO_REFERENCE_POSE_REASON`, so the three ways of having no
#: reference are distinguishable too. Formatted with the names involved.
NO_NATIVE_RESNAME_DETAIL = "this receptor names no crystal ligand to compare with"
NO_NATIVE_STRUCTURE_DETAIL = "this receptor's crystal structure is not on disk"
NO_NATIVE_CHEMISTRY_DETAIL = (
    "the crystal ligand {resname}'s chemistry could not be resolved, so there "
    "is no reference structure to measure against"
)


def rmsd_unavailable_reason(
    *,
    pose_parsed: bool | None,
    reference_resolved: bool,
    pose_present: bool = True,
    recorded_note: str | None = None,
    reference_detail: str | None = None,
) -> str:
    """One sentence saying why a reference ligand has no RMSD.

    Args:
        pose_present: Whether a docked pose file exists for this ligand.
        pose_parsed: What the pose-validity check recorded for this pose —
            ``False`` when it could not read the pose back, ``None`` when
            nothing was recorded.  ``None`` is not ``False``: an unchecked pose
            must not be reported as an unreadable one.
        reference_resolved: Whether there was a reference pose at all.
        recorded_note: The validity check's own note, quoted verbatim when the
            pose could not be read back.
        reference_detail: Which way the reference was missing.

    The docked pose is tested first.  The two cannot both apply at the point
    the pipeline asks: with no reference the measurement is never attempted,
    so a pose that was read back *and* a reference that resolved leaves only
    :data:`UNMEASURABLE_REASON`.
    """
    if not pose_present:
        return POSE_MISSING_REASON
    if pose_parsed is False:
        note = (recorded_note or "").strip()
        if note:
            return (
                f"{POSE_UNREADABLE_REASON} — the pose-validity check recorded: {note}"
            )
        return POSE_UNREADABLE_REASON
    if not reference_resolved:
        detail = (reference_detail or "").strip()
        return f"{NO_REFERENCE_POSE_REASON} ({detail})" if detail else NO_REFERENCE_POSE_REASON
    if pose_parsed is None:
        return UNMEASURABLE_UNCHECKED_REASON
    return UNMEASURABLE_REASON


def rmsd_unavailable_warning(*, target_name: str, ligand_name: str, reason: str) -> str:
    """The run-warning line, which reaches the manifest, the run-notes panel and the PDF."""
    return f"{RMSD_NOT_COMPUTED_PREFIX} for {ligand_name} on {target_name}: {reason}"


def rmsd_summary_suffix(reason: str) -> str:
    """The suffix printed where the summary report would print the RMSD number."""
    return f" | {RMSD_NOT_COMPUTED_PREFIX}: {reason}"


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
    report a sound pose as unreadable.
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
