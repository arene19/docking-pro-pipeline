"""Validation for PDB residue names (09#1).

A residue name reaches ChimeraX as part of an atom-spec (``#3:LIG``) inside a
``.cxc`` script that a user is told to open, and ChimeraX treats a newline as a
command separator. There is no escape syntax for an atom-spec, so the only safe
handling is to reject a name that is not a residue name.

The legacy PDB format gives the residue name three columns (18-20), so a name
that can actually match a residue in a ``.pdb`` file is one to three
alphanumeric characters. Five-character chemical-component IDs exist in the
current PDB, but only for entries that have no legacy ``.pdb`` file at all, and
this pipeline reads ``.pdb``.
"""

from __future__ import annotations

import re

# PDB columns 18-20: one to three alphanumeric characters.
_PDB_RESNAME_RE = re.compile(r"^[A-Za-z0-9]{1,3}$")

MAX_PDB_RESNAME_LENGTH = 3

RESNAME_FORMAT_HELP = (
    "a residue name must be 1-3 letters or digits, as in the PDB residue-name "
    "columns (for example LIG, STI or MK1)"
)


def is_valid_pdb_resname(value: object) -> bool:
    """True when ``value`` is usable as a PDB residue name.

    Anything else - a newline, a space, a quote, a longer string, a non-string -
    is rejected rather than escaped.
    """
    return isinstance(value, str) and bool(_PDB_RESNAME_RE.match(value))
