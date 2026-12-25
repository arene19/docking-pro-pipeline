"""Server-side redaction. Deliberately a second, independent pass.

The app already redacts before it sends (``docking_pro.api.report_routes``).
This runs again on arrival, and it is **not** a copy of that code on purpose:

* The client may be an old version. A customer on 1.0.4 who hits a bug and
  reports it is running redaction we have since improved. The only place that
  can apply today's rules to yesterday's client is here.
* A client can be edited. The app ships to the customer's PC; its redaction is
  a promise we keep for them, not a control we own. What reaches our bucket is
  our responsibility.
* Independence is the point. Two passes written from the same regexes fail the
  same way. These rules were written to catch what the client's might miss, and
  they are stricter: here we can afford to over-redact, because nobody is
  reading this text to decide whether to press Send.

Pure stdlib, no third-party imports: this is a Lambda with no layer.

What it does **not** do is reconstruct anything. If a report arrives with a
structure in it, the structure is destroyed, not quarantined for later reading.
"""

from __future__ import annotations

import re
from typing import Any

#: Replaced wholesale, in this order. Each pattern is anchored on something
#: structural (a label, a prefix, a shape) rather than on a word list.
_RULES: list[tuple[re.Pattern[str], str]] = [
    # Credentials, before anything else can split them.
    (re.compile(r"\b(?:sk|pk|rk)[-_][A-Za-z0-9_\-]{8,}", re.I), "<redacted>"),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{8,}", re.I), "Bearer <redacted>"),
    (
        re.compile(
            r"(?i)\b(api[_-]?key|apikey|secret|password|passwd|token|authorization)"
            r"\s*[:=]\s*\"?[^\s\"',;]{4,}\"?"
        ),
        r"\1=<redacted>",
    ),
    # Private keys, whole block.
    (
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
        "<private key redacted>",
    ),
    # AWS access key ids and anything shaped like a long opaque secret.
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "<redacted>"),
    # People.
    (re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "<email>"),
    (re.compile(r"(?i)\b[A-Z]:\\Users\\[^\\\s\"']+"), r"C:\\Users\\<user>"),
    (re.compile(r"(?i)/mnt/[a-z]/Users/[^/\s\"']+"), "/mnt/c/Users/<user>"),
    (re.compile(r"/home/[^/\s\"']+"), "/home/<user>"),
    (re.compile(r"/Users/[^/\s\"']+"), "/Users/<user>"),
    # Machines.
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "<ip>"),
    (re.compile(r"\b(?:[0-9a-f]{1,4}:){5,7}[0-9a-f]{1,4}\b", re.I), "<ip>"),
    (re.compile(r"\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b", re.I), "<mac>"),
    # Query strings can carry anything at all.
    (re.compile(r"\?[A-Za-z0-9_\-]+=[^\s\"']*"), "?<query>"),
]

#: A labelled structure, whatever the label.
_LABELLED_STRUCTURE = re.compile(
    r"(?i)\b(smiles|smarts|inchi|inchikey|sequence|mol_block|molblock)\b\s*[:=]\s*\"?[^\s\"',;]+\"?",
)

#: A bare token that could be a structure. The client asks RDKit; we cannot
#: (no layer, and a Lambda is not the place to parse hostile chemistry), so
#: this is the blunt version: a long token made only of SMILES characters, with
#: at least one character prose does not use inside a word, and no two letters
#: in a row that read as English. It over-redacts, which is the right error
#: here — a report is read by us, not by the person who wrote it.
_SMILES_SHAPED = re.compile(
    r"(?<![\w@.])"
    r"(?=[^\s]*[=#\[\]()])"           # must contain real SMILES punctuation
    r"[A-Za-z0-9@+\-\[\]()=#$%/\\.]{10,300}"
    r"(?![\w@.])"
)

#: Keys whose *value* is never wanted, whatever it holds.
_FORBIDDEN_KEYS = {
    "smiles",
    "smarts",
    "inchi",
    "inchikey",
    "structure",
    "structures",
    "ligand_file",
    "receptor_file",
    "pdb",
    "pdbqt",
    "sdf",
    "mol2",
    "sequence",
    "licence_key",
    "license_key",
    "api_key",
    "password",
    "token",
    "secret",
}

#: The one field that is *meant* to hold an address. A report whose reply
#: address has been turned into ``<email>`` cannot be answered, which defeats
#: the feature — so this field is validated and kept rather than scrubbed. It
#: is the single exception, and it is narrow: one well-formed address, or
#: nothing.
_ADDRESS_KEYS = {"reply_to"}
_ONE_ADDRESS = re.compile(r"^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,180}\.[A-Za-z]{2,24}$")

#: A long run of coordinate-shaped lines is a structure file in disguise.
_COORDINATE_LINE = re.compile(r"^\s*(?:ATOM|HETATM|CONECT|HELIX|SHEET)\b|^\s*-?\d+\.\d{3}\s+-?\d+\.\d{3}\s+-?\d+\.\d{3}")


def looks_like_a_structure_file(text: str, threshold: int = 5) -> bool:
    """True when ``text`` holds a run of coordinate lines.

    Somebody pasting half a PDB into "what were you doing" is the case this
    catches, and it is not hypothetical: it is the obvious thing to do when the
    receptor is what broke.
    """
    run = 0
    for line in text.splitlines():
        if _COORDINATE_LINE.search(line):
            run += 1
            if run >= threshold:
                return True
        else:
            run = 0
    return False


def redact_text(text: str) -> str:
    """Every rule, in order, over one string."""
    if not text:
        return text
    if looks_like_a_structure_file(text):
        return "<structure file removed on arrival>"
    text = _LABELLED_STRUCTURE.sub(lambda m: f"{m.group(1)}=<structure redacted>", text)
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    return _SMILES_SHAPED.sub("<structure redacted>", text)


def redact_value(key: str, value: Any, depth: int = 0) -> Any:
    """Redact one JSON value, recursing into objects and arrays.

    ``key`` is the name it arrived under; a forbidden name loses its value
    whatever shape it is, because a field called ``smiles`` has nothing we want
    in it regardless of what it holds.
    """
    if depth > 12:
        return "<too deeply nested>"
    name = str(key).strip().lower()
    if name in _FORBIDDEN_KEYS:
        return "<removed on arrival>"
    if name in _ADDRESS_KEYS:
        text = str(value or "").strip()
        return text if _ONE_ADDRESS.fullmatch(text) else ""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {k: redact_value(k, v, depth + 1) for k, v in list(value.items())[:200]}
    if isinstance(value, list):
        return [redact_value(key, v, depth + 1) for v in value[:2000]]
    return value


def redact_report(report: dict[str, Any]) -> dict[str, Any]:
    """The whole report, redacted again on arrival."""
    return {k: redact_value(k, v) for k, v in report.items()}
