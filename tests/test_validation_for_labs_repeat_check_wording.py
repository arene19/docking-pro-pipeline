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
    assert "These floors are targets" not in TEXT, "the old sentence did not name its set"
    assert "The redocking floors above (at least 70 % success, median error at most 1.6 Å) are not met" in TEXT
    assert "`casf2013_core_subset20`, 2026-12-30" in TEXT
    assert "10 of the 19 evaluated complexes within 2 Å (52.6 %)" in TEXT
    assert "It is a different measurement, on a different set, from the held-out figure" in TEXT
    assert "confidence interval" not in TEXT.split("The redocking floors above")[1].split("**What it is good for")[0]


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


def test_the_levers_sentence_about_1h23_is_true_of_the_committed_data() -> None:
    """KNOWN-PROBLEMS #298: "what consensus recovers (1H23, on baseline and repeat) it gives
    back elsewhere" is checked against summary.json, not recalled from the README."""
    import json

    folder = Path(__file__).resolve().parents[1] / "docs" / "validation" / "2026-12-30-selection-levers"
    arms = {a["arm"]: a for a in json.loads((folder / "summary.json").read_text(encoding="utf-8"))}

    def passes(arm: str, policy: str) -> dict[str, bool]:
        return {r["pdb_id"]: bool(r.get("success")) for r in arms[arm]["policies"][policy]["per_complex"]}

    for arm in ("baseline", "repeat", "seed7"):
        base = passes(arm, "vina_top")
        for policy in ("consensus", "valid_vina_top"):
            now = passes(arm, policy)
            gained = {k for k in now if now[k] and not base.get(k)}
            lost = {k for k in now if base.get(k) and not now[k]}
            assert len(gained) - len(lost) <= 0, (arm, policy, "a lever raised the top-1 count")
            if policy == "consensus" and arm in ("baseline", "repeat"):
                assert "1H23" in gained and lost, (arm, "consensus recovers 1H23 and gives something back")
            if policy == "consensus" and arm == "seed7":
                assert not gained
            if policy == "valid_vina_top":
                assert not gained and not lost

