"""KNOWN-PROBLEMS #3: the PDF names PLIP's distance-detected contacts "H-bond contact"."""

from docking_pro.export.pdf_export import _PLIP_TYPE_COLUMNS


def test_the_pdf_plip_table_says_h_bond_contact() -> None:
    labels = {column: label for column, _short, label in _PLIP_TYPE_COLUMNS}
    assert labels["H_Bond_Residues"] == "H-bond contact"
