"""The docs must agree with the code that GNINA does not run on the standard CPU edition.

Why this file exists
--------------------
The CPU image carries no GNINA binary (``Dockerfile`` sets ``GNINA_GPU=0`` and never
runs ``scripts/install_gnina.sh``), ``is_gnina_available()`` needs ``GNINA_GPU=1``,
and a GNINA run on the CPU edition is refused with ``GNINA_GPU_ONLY_MESSAGE``; the
guided first run falls back to Vina there. ``README.md`` was corrected to say so
(see ``tests/test_doc_claims_match_code.py``), but three other documents kept the
old picture, where Pro on the CPU pack docks with GNINA:

* ``docs/BETA_SUPPORT.md`` promised "best signal on GNINA" from a beta whose
  recommended pack is the CPU one;
* ``docs/FIRST_PAID_HOUR.md`` told a Pro chemist that step 4 "uses GNINA CNN + PLIP";
* ``docs/INSTALL_OPTIONS.md`` listed GNINA binaries as "(CPU and CUDA)".

A lab deciding whether Pro is worth buying reads one of those and gets a different
answer from the README. The rule enforced here is the one the accurate documents
already follow: a sentence that says something about GNINA also says which edition
it is about.

This file reads text only. It imports nothing from ``docking_pro``, so a host run
can execute it; the code side of the claim (``is_gnina_available()`` and the two
Dockerfiles) is pinned in ``tests/test_gnina_gpu_only.py`` and
``tests/test_doc_claims_match_code.py``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# What makes a GNINA sentence edition-aware: it names the GPU edition or says the
# other one has no GNINA. Deliberately NOT edition words: "CUDA" ("GNINA ships Linux
# binaries (CPU and CUDA)" mentions CUDA and still implies a CPU build), and "standard
# edition" / "CPU edition" ("GNINA runs on the standard CPU edition" names an edition and
# is exactly the retired claim). A sentence may name the CPU edition only alongside one
# of the words below.
_EDITION_WORDS = re.compile(r"GPU|NVIDIA|no GNINA|without GNINA", re.IGNORECASE)


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


def _flat(text: str) -> str:
    """Collapse wrapping, so a phrase that crosses a line break can be matched."""
    return re.sub(r"\s+", " ", text)


def _units(text: str) -> list[str]:
    """Sentences: a table row is one unit, wrapped prose is joined, then split."""
    units: list[str] = []
    for block in re.split(r"\n\s*\n", text):
        pieces: list[str] = []
        prose: list[str] = []
        for line in block.split("\n"):
            if line.lstrip().startswith("|"):
                pieces.append(line)
            else:
                prose.append(line)
        if prose:
            pieces.append(" ".join(prose))
        for piece in pieces:
            units.extend(re.split(r"(?<=[.!?])\s+", _flat(piece)))
    return [u.strip() for u in units if u.strip()]


def gnina_sentences_without_an_edition(text: str) -> list[str]:
    """Sentences that mention GNINA and never say which edition they are about."""
    return [
        unit
        for unit in _units(text)
        if re.search(r"GNINA", unit, re.IGNORECASE) and not _EDITION_WORDS.search(unit)
    ]


def _between(text: str, start: str, end: str) -> str:
    """The span from ``start`` up to (not including) ``end``; fails if either is missing."""
    head = text.index(start)
    return text[head : text.index(end, head + len(start))]


# --------------------------------------------------------------------------
# The detector can fail and can pass (a probe that only passes proves nothing)
# --------------------------------------------------------------------------


def test_detector_flags_an_unqualified_gnina_claim_and_passes_a_qualified_one() -> None:
    bad = "Pro uses **GNINA CNN + PLIP** (slower).\n\nAcademic uses Vina only."
    assert gnina_sentences_without_an_edition(bad) == ["Pro uses **GNINA CNN + PLIP** (slower)."]
    good = "GNINA needs the GPU edition. The standard edition docks with Vina."
    assert gnina_sentences_without_an_edition(good) == []
    # A table row is its own unit, whatever follows it.
    row = "| 4 | Review & dock | Pro uses GNINA | \n| 5 | Download | figures |\n"
    assert gnina_sentences_without_an_edition(row) == ["| 4 | Review & dock | Pro uses GNINA |"]
    # "CUDA" is not an edition word on its own.
    assert gnina_sentences_without_an_edition("GNINA ships Linux binaries (CPU and CUDA).") != []
    # Naming the CPU edition is not enough: the retired claim in new words must be flagged.
    assert gnina_sentences_without_an_edition("GNINA runs on the standard CPU edition.") != []
    assert gnina_sentences_without_an_edition("Pro uses GNINA in the CPU edition.") != []
    # ... and the accurate way to name it must pass.
    ok = "The standard CPU edition carries no GNINA and docks with Vina."
    assert gnina_sentences_without_an_edition(ok) == []


# --------------------------------------------------------------------------
# The premise: what the code says, read from the files the claim rests on
# --------------------------------------------------------------------------


def test_premise_the_cpu_image_ships_no_gnina() -> None:
    """If this fails, GNINA now runs on CPU and every document below needs a second look.

    Same facts as ``test_doc_claims_match_code.py::test_dockerfile_still_ships_no_gnina_in_the_cpu_image``
    and ``test_gnina_gpu_only.py::test_cpu_dockerfile_does_not_install_gnina``, repeated so this
    file's premise is readable in one place. The behaviour (``is_gnina_available()`` needs
    ``GNINA_GPU=1`` and the binary) is pinned by ``test_gnina_gpu_only.py``, not here.
    """
    cpu = _read("Dockerfile")
    gpu = _read("Dockerfile.gpu")
    assert "ENV GNINA_GPU=0" in cpu
    assert "install_gnina" not in cpu
    assert "install_gnina" in gpu and "GNINA_GPU=1" in gpu


# --------------------------------------------------------------------------
# The accurate documents the three fixed ones are held to
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "phrase"),
    [
        ("README.md", "**GNINA does not run on CPU.**"),
        ("CUSTOMER_INSTALL.md", "GNINA runs only in the GPU edition."),
        ("docs/TIER_COMPARISON.md", "The standard CPU edition docks with Vina on every tier"),
        ("docs/START_HERE_PRO.md", "**GNINA + PLIP** in the GPU edition, or **Vina + PLIP** in the standard edition"),
    ],
)
def test_the_reference_documents_still_say_gpu_edition_only(path: str, phrase: str) -> None:
    assert phrase in _flat(_read(path)), f"{path} no longer carries {phrase!r}: the reference moved"


def test_the_pro_start_page_is_the_model_for_the_rule() -> None:
    """START_HERE_PRO.md already follows the rule; it is the control that the rule can pass."""
    assert not (bad := gnina_sentences_without_an_edition(_read("docs/START_HERE_PRO.md"))), bad


# --------------------------------------------------------------------------
# The three documents that contradicted them
# --------------------------------------------------------------------------


def test_beta_support_does_not_promise_gnina_signal_from_the_cpu_pack() -> None:
    text = _read("docs/BETA_SUPPORT.md")
    assert not (bad := gnina_sentences_without_an_edition(text)), bad
    assert "Best signal on GNINA," not in text, "retired: the recommended CPU pack has no GNINA"
    pro_item = _flat(_between(text, "1. **Pro**", "2. **Academic**"))
    # The whole clause, not fragments: "carries no GNINA binary but GNINA still runs
    # there" would keep both fragments and retire nothing.
    assert "GNINA (GPU edition only: the **CPU** pack carries no GNINA and docks with Vina)" in pro_item


def test_first_paid_hour_does_not_say_pro_docks_with_gnina_everywhere() -> None:
    text = _read("docs/FIRST_PAID_HOUR.md")
    assert not (bad := gnina_sentences_without_an_edition(text)), bad
    row = next(line for line in text.split("\n") if line.startswith("| 4 |"))
    assert "Pro uses **GNINA CNN + PLIP** (slower" not in row, "retired: that is the GPU edition only"
    # The standard-edition clause whole: the edition rule is already satisfied by "GPU
    # edition" earlier in the same row, so "..., where GNINA also runs" would pass it.
    # The standard edition docks with Vina; FirstRunPage.tsx guidedDocking.
    assert "in the GPU edition (slower)" in row
    assert "**Vina + PLIP** in the standard CPU edition (no GNINA there)" in row


def test_install_options_does_not_list_a_cpu_gnina_build() -> None:
    text = _read("docs/INSTALL_OPTIONS.md")
    bullet = _flat(_between(text, "- **Linux-only science tools.**", "- **Scientific parity.**"))
    assert "CPU and CUDA" not in bullet, "retired: no GNINA build runs without NVIDIA CUDA/cuDNN"
    assert not (bad := gnina_sentences_without_an_edition(bullet)), bad
    # The clause whole: "it runs in the GPU edition and on CPU too" contains "GPU edition".
    assert "so it runs only in the GPU edition" in bullet
