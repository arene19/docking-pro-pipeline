"""KNOWN-PROBLEMS #3 (owner decision, 2027-01-01): the PDF does not call a
distance-detected contact a plain "H-bond"; it names the cutoff PLIP applies."""

import pandas as pd

from docking_pro.export.pdf_export import _plip_detail_line, _plip_compact_counts

LABEL = "H-bond candidate (donor-acceptor <= 4.1 A)"


def test_the_detail_line_prints_the_candidate_label() -> None:
    row = pd.Series({"H_Bond_Residues": "SER16(2.9 A), HIS35(3.3 A)"})
    line = _plip_detail_line(row)
    assert line is not None and line.startswith(f"{LABEL}: SER16")
    assert "H-bond:" not in line


def test_the_printed_label_is_latin_1_so_the_core_font_does_not_garble_it() -> None:
    LABEL.encode("latin-1")


def test_old_saved_text_written_with_the_plain_marker_is_still_read() -> None:
    """The pipeline writes "H-bond: ..." into Key_Interactions_PLIP; that must still parse."""
    row = pd.Series({"H_Bond_Residues": "", "Key_Interactions_PLIP": "H-bond: SER16(2.9 A); Hydrophobic: LEU4(3.8 A)"})
    assert _plip_compact_counts(row).startswith("Hb:1")
    assert "SER16" in (_plip_detail_line(row) or "")


def test_a_later_run_writing_the_printed_label_is_read_too() -> None:
    row = pd.Series({"H_Bond_Residues": "", "Key_Interactions_PLIP": f"{LABEL}: SER16(2.9 A)"})
    assert _plip_compact_counts(row).startswith("Hb:1")
