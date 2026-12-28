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
# Stereocentres a name promises: warfarin_S is (S)-warfarin. ``?`` means the
# name promises *no* stereochemistry -- ibuprofen ships as the racemate, and
# pinning that is what makes a silent switch to one enantiomer fail.
EXPECTED_CIP = {"warfarin_S": "S", "ibuprofen": "?"}

# Full standard InChIKeys. A formula cannot tell two isomers apart: aspirin's
# para and meta isomers, and methyl 2-(formyloxy)benzoate, are all C9H8O4 at
# 180.16 Da, so they pass both the formula table above and the MW scan below
# while being different compounds. The InChIKey's first block fixes the
# connectivity, its second the stereochemistry and isotopes, its last character
# the protonation -- which is why ``docking_pro.registry.identity`` already keys
# every registered compound on exactly this string. The guard over the data we
# ship should not use a weaker notion of identity than the registry does.
#
# Provenance, because it decides what a failure here means:
#   aspirin    -- PubChem CID 2244, and independently already present in this
#                 repo at tests/test_compound_registry_migration.py.
#   ibuprofen  -- PubChem CID 3672, the racemate (no stereo layer).
#   ethanol    -- PubChem CID 702.
#   warfarin_S -- skeleton from PubChem CID 54678486; its stereo layer is
#                 corroborated here by RDKit's own CIP assignment reading 'S'
#                 (see EXPECTED_CIP), not by a second external lookup.
EXPECTED_INCHIKEY = {
    "aspirin": "BSYNRYMUTXBXSQ-UHFFFAOYSA-N",
    "ibuprofen": "HEFNNWSXXWATRW-UHFFFAOYSA-N",
    "warfarin_S": "PJVWKTKQMONHTI-HNNXBMFYSA-N",
    "ethanol": "LFQSCWFLJHTTHZ-UHFFFAOYSA-N",
}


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
        # includeUnassigned, or a centre drawn flat reports as no centre at all
        # and "ibuprofen: ?" could never be checked.
        centres = [
            label
            for _, label in Chem.FindMolChiralCenters(
                mol, useLegacyImplementation=False, includeUnassigned=True
            )
        ]
        assert centres == [EXPECTED_CIP[name]], f"{source}: {name} stereocentres are {centres}"


@pytest.mark.parametrize("source,name,smiles", SHIPPED, ids=lambda v: str(v)[:40])
def test_each_ligand_is_the_exact_structure_not_merely_the_right_formula(
    source: str, name: str, smiles: str
) -> None:
    """Pin the full standard InChIKey, the key the registry itself uses.

    This is what closes the isomer hole the formula table leaves open, and it
    also makes the five shipped sources agree *structurally* rather than merely
    weighing the same: every source carrying a given name must now resolve to
    one key.
    """
    assert name in EXPECTED_INCHIKEY, (
        f"{source}: {name!r} has no expected InChIKey in EXPECTED_INCHIKEY; "
        "look the compound up and add it"
    )
    mol = Chem.MolFromSmiles(smiles)
    assert mol is not None, f"{source}: {name} SMILES {smiles!r} does not parse"
    parent = rdMolStandardize.Uncharger().uncharge(mol)
    key = Chem.MolToInchiKey(parent)
    assert key == EXPECTED_INCHIKEY[name], (
        f"{source}: {name!r} is {key} ({smiles}), but {name} is "
        f"{EXPECTED_INCHIKEY[name]}"
    )


# Molecules that pass the formula table and the MW scan and are still not the
# compound. Measured, not supposed: every one is C9H8O4 at 180.16 Da.
FORMULA_BLIND_SPOTS = {
    "para isomer (4-acetoxybenzoic acid)": "CC(=O)OC1=CC=C(C=C1)C(=O)O",
    "meta isomer (3-acetoxybenzoic acid)": "CC(=O)OC1=CC=CC(=C1)C(=O)O",
    "methyl 2-(formyloxy)benzoate": "COC(=O)C1=CC=CC=C1OC=O",
}


@pytest.mark.parametrize("label,smiles", sorted(FORMULA_BLIND_SPOTS.items()))
def test_a_formula_match_is_not_an_identity_match(label: str, smiles: str) -> None:
    """The gap this file closes, stated as a test rather than as a comment.

    Each of these would have passed the formula check for aspirin, and the
    printed-MW scan too, because it genuinely has aspirin's formula and mass.
    Only the InChIKey separates them.
    """
    from rdkit.Chem import Descriptors

    mol = Chem.MolFromSmiles(smiles)
    assert mol is not None, f"{label} does not parse"
    parent = rdMolStandardize.Uncharger().uncharge(mol)

    assert CalcMolFormula(parent) == EXPECTED["aspirin"], f"{label} is not C9H8O4"
    assert Descriptors.MolWt(parent) == pytest.approx(180.16, abs=0.01)
    assert Chem.MolToInchiKey(parent) != EXPECTED_INCHIKEY["aspirin"]


def test_the_wrong_enantiomer_is_refused() -> None:
    """A stereo swap keeps the formula, the mass and the InChIKey skeleton."""
    from rdkit.Chem import Descriptors

    shipped = dict((n, s) for _, n, s in SHIPPED)["warfarin_S"]
    flipped = shipped.replace("[C@@H]", "[C@H]")
    assert flipped != shipped, "the stereo marker moved; update this test"

    mol = Chem.MolFromSmiles(flipped)
    parent = rdMolStandardize.Uncharger().uncharge(mol)
    key = Chem.MolToInchiKey(parent)

    assert CalcMolFormula(parent) == EXPECTED["warfarin_S"]
    assert Descriptors.MolWt(parent) == pytest.approx(308.33, abs=0.01)
    assert key.split("-")[0] == EXPECTED_INCHIKEY["warfarin_S"].split("-")[0]
    assert key != EXPECTED_INCHIKEY["warfarin_S"]


def test_the_registry_resolves_every_demo_ligand_to_the_same_compound() -> None:
    """The product's own normalisation must agree with the table above.

    ``compound_identity`` is what the registry keys compounds on, and nothing
    else checks it against a real drug. If its desalting, uncharging or
    canonicalisation ever changes behaviour, the demo ligands are where a lab
    would see it first.
    """
    from docking_pro.registry.identity import compound_identity

    for name, expected in EXPECTED_INCHIKEY.items():
        smiles = dict((n, s) for _, n, s in SHIPPED).get(name)
        if smiles is None:
            continue
        identity = compound_identity(smiles)
        assert identity.inchikey == expected, (
            f"registry resolves {name!r} to {identity.inchikey}, table says {expected}"
        )
        assert identity.skeleton == expected.split("-")[0]


def test_the_old_wrong_aspirin_is_refused() -> None:
    """The guard would have caught the string that shipped for three weeks."""
    mol = Chem.MolFromSmiles("CC(=C)OC(=O)C1=CC=CC=C1C(=O)O")
    assert CalcMolFormula(mol) == "C11H10O4" != EXPECTED["aspirin"]


# --- Printed numbers must come from the SMILES beside them -----------------
#
# The removed sample_report_pack printed MW 180.2 for "aspirin" and 308.3 for
# "warfarin_S": the correct masses of the real drugs. The SMILES in the same
# rows were other molecules (206.20 and 218.21 Da), so the numbers were never
# computed from them. A formula table cannot catch that, so every shipped CSV
# that prints a molecular weight next to a SMILES is recomputed here.

_SMILES_COLUMNS = {"smiles", "canonical_smiles"}
_MW_COLUMNS = {"mw", "molwt", "mol_wt", "molecular_weight", "molecularweight"}


def _shipped_csvs() -> list[Path]:
    found: list[Path] = []
    for top in ("data", "src"):
        found.extend(p for p in (ROOT / top).rglob("*.csv") if "tests" not in p.parts)
    return sorted(found)


def _columns(header: list[str], wanted: set[str]) -> str | None:
    for name in header:
        if name.strip().lower() in wanted:
            return name
    return None


def _tolerance(printed: str) -> float:
    """Half a unit in the last printed digit, plus RDKit/PubChem atomic-weight slack."""
    decimals = len(printed.split(".", 1)[1]) if "." in printed else 0
    return 0.5 * 10 ** (-decimals) + 0.02


def _mw_mismatches(rows: list[dict[str, str]], smiles_col: str, mw_col: str) -> list[str]:
    from rdkit.Chem import Descriptors

    bad = []
    for i, row in enumerate(rows, start=2):
        printed = (row.get(mw_col) or "").strip()
        smiles = (row.get(smiles_col) or "").strip()
        if not printed or not smiles:
            continue
        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            bad.append(f"line {i}: SMILES {smiles!r} does not parse")
            continue
        # Descriptors may be reported on the neutral parent of a shipped ion.
        candidates = {Descriptors.MolWt(mol), Descriptors.MolWt(rdMolStandardize.Uncharger().uncharge(mol))}
        if not any(abs(float(printed) - mw) <= _tolerance(printed) for mw in candidates):
            bad.append(f"line {i}: prints MW {printed} but {smiles} is {min(candidates):.2f}")
    return bad


def _csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with open(path, encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def test_the_csv_scan_sees_the_shipped_ligand_files() -> None:
    """The scan must reach the shipped SMILES files, or it checks nothing."""
    with_smiles = [p for p in _shipped_csvs() if _columns(_csv_rows(p)[0], _SMILES_COLUMNS)]
    names = {p.name for p in with_smiles}
    assert {"demo_ligands.csv", "batch_ligand_template.csv", "drug_like_mini.csv"} <= names


@pytest.mark.parametrize("path", _shipped_csvs(), ids=lambda p: str(p.relative_to(ROOT)))
def test_a_printed_molecular_weight_matches_its_own_smiles(path: Path) -> None:
    header, rows = _csv_rows(path)
    smiles_col, mw_col = _columns(header, _SMILES_COLUMNS), _columns(header, _MW_COLUMNS)
    if not (smiles_col and mw_col):
        pytest.skip("no SMILES and MW columns together")
    bad = _mw_mismatches(rows, smiles_col, mw_col)
    assert not bad, f"{path.relative_to(ROOT)}: numbers not computed from the SMILES beside them: {bad}"


def test_the_removed_sample_pack_would_have_failed() -> None:
    """The rows shipped from 2026-12-06 to 2026-12-28 are refused, both of them."""
    rows = [
        {"Name": "warfarin_S", "SMILES": "CC(=O)O[C@H]1CC(=O)c2ccccc2C1=O", "MW": "308.3"},
        {"Name": "aspirin", "SMILES": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O", "MW": "180.2"},
    ]
    assert len(_mw_mismatches(rows, "SMILES", "MW")) == 2
    fixed = [{"SMILES": "CC(=O)OC1=CC=CC=C1C(=O)O", "MW": "180.2"}]
    assert _mw_mismatches(fixed, "SMILES", "MW") == []
