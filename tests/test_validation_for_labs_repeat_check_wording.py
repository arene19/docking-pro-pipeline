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


def test_the_selection_levers_summary_does_not_say_neither_lever_gains() -> None:
    """KNOWN-PROBLEMS #298 (owner-approved wording, 2027-01-01): consensus does recover 1H23."""
    text = " ".join(
        (
            Path(__file__).resolve().parents[1]
            / "docs"
            / "validation"
            / "2026-12-30-selection-levers"
            / "README.md"
        )
        .read_text(encoding="utf-8")
        .split()
    )
    assert "Neither lever gains a complex on any arm" not in text
    assert "neither lever ever gains" not in text
    assert "Neither lever raises the top-1 count on any arm" in text
    assert "repeat is pose-for-pose identical to baseline, so two are independent" in text


def test_the_tuning_directory_readme_warns_about_its_unlabelled_json_files() -> None:
    """KNOWN-PROBLEMS #155 (owner-approved sentence, 2027-01-01)."""
    text = " ".join(
        (
            Path(__file__).resolve().parents[1]
            / "docs"
            / "validation"
            / "2026-12-28-levers-tuning"
            / "README.md"
        )
        .read_text(encoding="utf-8")
        .split()
    )
    assert "are not labelled in the files themselves" in text
    assert "must not be quoted" in text


def test_validation_md_says_the_tuning_numbers_are_not_the_products_accuracy() -> None:
    """KNOWN-PROBLEMS #305 (owner-approved wording, 2027-01-01)."""
    text = " ".join(
        (Path(__file__).resolve().parents[1] / "docs" / "VALIDATION.md")
        .read_text(encoding="utf-8")
        .split()
    )
    assert "numbers shown only to illustrate spread; they are not the product's accuracy" in text
