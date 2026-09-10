"""Tests for multi-chain receptor preparation."""

from pathlib import Path

from docking_pro.pipeline.protein_prep import (
    ChainSelect,
    chain_suffix,
    clean_protein,
    normalize_chain_selection,
    receptor_basename,
)


def test_chain_suffix():
    assert chain_suffix("single", ["A"]) == "chainA"
    assert chain_suffix("multi", ["A", "B"]) == "chainsAB"
    assert chain_suffix("all", []) == "allchains"


def test_receptor_basename():
    assert receptor_basename("VKORC1", "single", ["A"]) == "VKORC1_chainA_protonated"
    assert receptor_basename("VKORC1", "multi", ["A", "B"]) == "VKORC1_chainsAB_protonated"
    assert receptor_basename("VKORC1", "all", []) == "VKORC1_allchains_protonated"


def test_normalize_chain_selection_legacy():
    mode, chains = normalize_chain_selection({"chain": "B"})
    assert mode == "single"
    assert chains == ["B"]


def test_normalize_chain_selection_all():
    mode, chains = normalize_chain_selection({"chain_mode": "all"})
    assert mode == "all"
    assert chains == []


def test_chain_select_all_chains():
    selector = ChainSelect(chain_ids=None)
    assert selector.chain_ids is None


def test_clean_protein_single_chain(tmp_path):
    pdb_content = "\n".join(
        [
            "ATOM      1  N   ALA A   1      11.104   6.134  -6.504  1.00  0.00           N",
            "ATOM      2  CA  ALA A   1      11.639   6.086  -5.143  1.00  0.00           C",
            "ATOM      3  N   ALA B   1      21.104   6.134  -6.504  1.00  0.00           N",
            "END",
        ]
    )
    pdb_path = tmp_path / "test.pdb"
    pdb_path.write_text(pdb_content, encoding="utf-8")

    cleaned = clean_protein(pdb_path, chain_ids=["A"], output_dir=tmp_path)
    text = Path(cleaned).read_text(encoding="utf-8")
    assert " ALA A " in text
    assert " ALA B " not in text


def test_clean_protein_all_chains(tmp_path):
    pdb_content = "\n".join(
        [
            "ATOM      1  N   ALA A   1      11.104   6.134  -6.504  1.00  0.00           N",
            "ATOM      2  N   ALA B   1      21.104   6.134  -6.504  1.00  0.00           N",
            "END",
        ]
    )
    pdb_path = tmp_path / "test.pdb"
    pdb_path.write_text(pdb_content, encoding="utf-8")

    cleaned = clean_protein(pdb_path, chain_ids=None, output_dir=tmp_path)
    text = Path(cleaned).read_text(encoding="utf-8")
    assert " ALA A " in text
    assert " ALA B " in text
