"""KNOWN-PROBLEMS #159 (owner-approved wording, 2027-01-01)."""

from pathlib import Path

TEXT = " ".join(
    (Path(__file__).resolve().parents[1] / "docs" / "VALIDATION_FOR_LABS.md")
    .read_text(encoding="utf-8")
    .split()
)


def test_the_repeat_check_is_not_called_the_strongest_claim() -> None:
    assert "the strongest claim the product makes" not in TEXT
    assert "On every code change" not in TEXT
    assert "it does not show it is accurate" in TEXT


def test_the_floors_note_says_they_are_not_currently_met() -> None:
    assert (
        "These floors are targets the current build does not meet (last measured: 52.6 % "
        "success, 1.65 Å median error)"
    ) in TEXT
