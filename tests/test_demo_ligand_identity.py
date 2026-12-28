"""Every demo and template ligand is the molecule its name says.

From the first commit (2026-12-06) until this test, the shipped demo's
"aspirin" was ``CC(=C)OC(=O)C1=CC=CC=C1C(=O)O``: C11H10O4, 206.20 Da, an
isopropenyl phthalate, not aspirin (C9H8O4, 180.16 Da). It was a plausible-
looking string, so a string comparison would not have caught it, and the next
wrong one will look plausible too. These checks go through RDKit: each named
ligand must parse, and its molecular formula, taken on the neutral parent so a
shipped ion (warfarin's enolate) is judged as the drug it is, must match the
table below.

A new ligand in any of these files fails until its expected formula is added
to ``EXPECTED``: adding one should mean somebody looked it up.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest
import yaml

Chem = pytest.importorskip("rdkit.Chem")
from rdkit.Chem.MolStandardize import rdMolStandardize  # noqa: E402
from rdkit.Chem.rdMolDescriptors import CalcMolFormula  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

# Neutral molecular formulas, from PubChem: aspirin CID 2244, ibuprofen CID
# 3672, warfarin CID 54678486, ethanol CID 702.
EXPECTED = {
    "aspirin": "C9H8O4",
    "ibuprofen": "C13H18O2",
    "warfarin_S": "C19H16O4",
    "ethanol": "C2H6O",
}
# Stereocentres a name promises: warfarin_S is (S)-warfarin.
EXPECTED_CIP = {"warfarin_S": "S"}


def _from_default_yaml() -> list[tuple[str, str, str]]:
    config = yaml.safe_load((ROOT / "config" / "default.yaml").read_text(encoding="utf-8")) or {}
    return [
        ("config/default.yaml", name, str((entry or {}).get("smiles") or ""))
        for name, entry in (config.get("ligands") or {}).items()
    ]


def _from_csv_text(label: str, text: str) -> list[tuple[str, str, str]]:
    return [(label, row["ligand_id"], row["smiles"]) for row in csv.DictReader(io.StringIO(text))]


def _from_csv(rel: str) -> list[tuple[str, str, str]]:
    return _from_csv_text(rel, (ROOT / rel).read_text(encoding="utf-8"))


def _shipped_ligands() -> list[tuple[str, str, str]]:
    from docking_pro.shared.ligands import BATCH_CSV_TEMPLATE

    found = [
        *_from_default_yaml(),
        *_from_csv("data/examples/demo_ligands.csv"),
        *_from_csv("data/templates/batch_ligand_template.csv"),
        *_from_csv_text("docking_pro.shared.ligands.BATCH_CSV_TEMPLATE", BATCH_CSV_TEMPLATE),
    ]
    sdf = ROOT / "test_data" / "smoke_test" / "aspirin.sdf"
    if sdf.is_file():
        for mol in Chem.SDMolSupplier(str(sdf)):
            assert mol is not None, f"{sdf.relative_to(ROOT)} does not parse"
            found.append((str(sdf.relative_to(ROOT)), "aspirin", Chem.MolToSmiles(mol)))
    return found


SHIPPED = _shipped_ligands()


def test_the_sources_are_not_empty() -> None:
    """If a file moves, the guard must notice rather than check nothing."""
    sources = {source for source, _, _ in SHIPPED}
    assert "config/default.yaml" in sources
    assert "data/examples/demo_ligands.csv" in sources
    assert any(name == "aspirin" for _, name, _ in SHIPPED)


@pytest.mark.parametrize("source,name,smiles", SHIPPED, ids=lambda v: str(v)[:40])
def test_each_ligand_is_the_molecule_its_name_says(source: str, name: str, smiles: str) -> None:
    assert name in EXPECTED, f"{source}: {name!r} has no expected formula in EXPECTED; look it up and add it"
    mol = Chem.MolFromSmiles(smiles)
    assert mol is not None, f"{source}: {name} SMILES {smiles!r} does not parse"
    parent = rdMolStandardize.Uncharger().uncharge(mol)
    formula = CalcMolFormula(parent)
    assert formula == EXPECTED[name], (
        f"{source}: {name!r} is {formula} ({smiles}), but {name} is {EXPECTED[name]}"
    )
    if name in EXPECTED_CIP:
        centres = [label for _, label in Chem.FindMolChiralCenters(mol, useLegacyImplementation=False)]
        assert centres == [EXPECTED_CIP[name]], f"{source}: {name} stereocentres are {centres}"


def test_the_old_wrong_aspirin_is_refused() -> None:
    """The guard would have caught the string that shipped for three weeks."""
    mol = Chem.MolFromSmiles("CC(=C)OC(=O)C1=CC=CC=C1C(=O)O")
    assert CalcMolFormula(mol) == "C11H10O4" != EXPECTED["aspirin"]
