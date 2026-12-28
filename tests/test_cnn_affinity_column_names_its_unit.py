"""No exported column may name GNINA's CNN affinity as an energy in kcal/mol.

GNINA's CNN affinity is a predicted **pK**: larger is better. An energy in
kcal/mol is the opposite, more negative is better. So a column carrying a CNN
affinity under a ``_kcal_mol`` name is wrong in the sign as well as the unit, and
a reader who sorts the exported CSV the way the header implies reads the bottom
of their hit list as the top. ``CNN_Affinity_kcal_mol`` and
``GNINA_Ranking_Score_kcal_mol`` did exactly that, in the exported schema, and are
now ``CNN_Affinity_pK`` and ``GNINA_Ranking_Score_pK``.

**These tests are about the assignment, never about a mention of the old name.**
``docs/UPDATES.md`` and ``docs/decisions/DERIVED_COLUMN_SURFACES.md`` both print
the old names on purpose — a lab whose script breaks has to be able to find them
— so a bare ``grep CNN_Affinity_kcal_mol`` matches this change's own
documentation and proves nothing. What is asserted here is that no column **fed
from** ``best_cnn_affinity`` is named for an energy, which stays true however the
old name is discussed, and which would have failed on the tree before the rename.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPORT_EXPORT = ROOT / "src" / "docking_pro" / "export" / "report_export.py"
DERIVED_COLUMNS_TS = ROOT / "web" / "src" / "derivedColumns.ts"
HIT_SORT_TS = ROOT / "web" / "src" / "hitSort.ts"

#: The value every CNN-affinity column is assigned from, in ``report_export``.
CNN_SOURCE = "best_cnn_affinity"


def _module_constants(tree: ast.Module, source: str) -> dict[str, str]:
    """Module-level ``NAME = "literal"`` assignments, so a key given as a name resolves."""
    constants: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            if isinstance(node.value.value, str):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        constants[target.id] = node.value.value
    return constants


def _columns_fed_from_cnn(path: Path) -> set[str]:
    """Every dict key in *path* whose value reads ``best_cnn_affinity``.

    Resolved through the AST rather than by reading lines, so a key written as
    ``CNN_AFFINITY_COLUMN`` counts exactly as one written as a string literal,
    and a value wrapped in a conditional (``... if gnina_enabled else None``)
    still counts.
    """
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    constants = _module_constants(tree, source)
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values):
            if key is None:
                continue
            segment = ast.get_source_segment(source, value) or ""
            if CNN_SOURCE not in segment:
                continue
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                found.add(key.value)
            elif isinstance(key, ast.Name) and key.id in constants:
                found.add(constants[key.id])
            else:  # pragma: no cover - a key shape this probe cannot name
                raise AssertionError(
                    f"{path.name}: a column fed from {CNN_SOURCE} has a key this test "
                    f"cannot resolve: {ast.dump(key)}. Resolve it rather than skipping it."
                )
    return found


def _set_members(source: str, name: str) -> set[str]:
    """The string literals of a ``const <name> = new Set([...])`` declaration."""
    match = re.search(rf"const\s+{re.escape(name)}\s*=\s*new Set\(\[(.*?)\]\)", source, re.S)
    assert match, f"{name} is not declared as a `new Set([...])` in this file"
    return set(re.findall(r'"([^"]+)"', match.group(1)))


# --- the instrument, before the findings ----------------------------------------


def test_the_probe_can_find_a_column_fed_from_the_cnn_affinity(tmp_path) -> None:
    """Control. An empty answer below must mean "no such column", not "broken probe"."""
    planted = tmp_path / "planted.py"
    planted.write_text(
        'CNN_AFFINITY_COLUMN = "CNN_Affinity_kcal_mol"\n'
        "def rows(row, gnina_enabled):\n"
        "    return {\n"
        '        "Ligand_ID": row.get("ligand_id"),\n'
        '        "GNINA_Ranking_Score_kcal_mol": row.get("best_cnn_affinity") if gnina_enabled else None,\n'
        '        CNN_AFFINITY_COLUMN: row.get("best_cnn_affinity"),\n'
        '        "Docking_Score_kcal_mol": row.get("best_affinity"),\n'
        "    }\n",
        encoding="utf-8",
    )
    # The exact set: a membership check would not notice the probe picking up
    # Docking_Score_kcal_mol, which is a genuine energy and must not be flagged.
    assert _columns_fed_from_cnn(planted) == {
        "CNN_Affinity_kcal_mol",
        "GNINA_Ranking_Score_kcal_mol",
    }


def test_the_probe_resolves_a_key_given_as_a_constant(tmp_path) -> None:
    """The half that breaks silently: a key written as a name, not a literal."""
    planted = tmp_path / "named.py"
    planted.write_text(
        'COL = "CNN_Affinity_kcal_mol"\n'
        'd = {COL: row.get("best_cnn_affinity")}\n',
        encoding="utf-8",
    )
    assert _columns_fed_from_cnn(planted) == {"CNN_Affinity_kcal_mol"}


def test_the_probe_is_silent_on_a_module_with_no_cnn_column(tmp_path) -> None:
    """And it can return empty, so the real assertion is not green by construction."""
    planted = tmp_path / "clean.py"
    planted.write_text('d = {"Docking_Score_kcal_mol": row.get("best_affinity")}\n', encoding="utf-8")
    assert _columns_fed_from_cnn(planted) == set()


# --- the findings ---------------------------------------------------------------


def test_no_exported_column_names_a_cnn_affinity_as_an_energy() -> None:
    """The rename, asserted where it matters: the schema the customer receives.

    This is what failed before the rename — both columns were
    ``*_kcal_mol`` and both are assigned ``row.get("best_cnn_affinity")``.
    """
    columns = _columns_fed_from_cnn(REPORT_EXPORT)
    assert columns, "no column is fed from best_cnn_affinity -- the probe is aimed wrong"
    misnamed = sorted(c for c in columns if c.endswith("_kcal_mol"))
    assert misnamed == [], (
        f"{misnamed} carry a predicted pK under a kcal/mol name. A pK is "
        "larger-is-better and kcal/mol more-negative-is-better, so the header "
        "tells a reader to sort the file backwards."
    )


def test_the_two_columns_are_named_for_the_pk_they_hold() -> None:
    """The exact set, so a third CNN-fed column cannot appear unnoticed."""
    assert _columns_fed_from_cnn(REPORT_EXPORT) == {
        "CNN_Affinity_pK",
        "GNINA_Ranking_Score_pK",
    }


def test_the_typescript_mirror_carries_the_same_name() -> None:
    """A renamed column that the web UI still spells the old way reads nothing."""
    source = DERIVED_COLUMNS_TS.read_text(encoding="utf-8")
    match = re.search(r'export const CNN_AFFINITY_COLUMN\s*=\s*"([^"]+)"', source)
    assert match, "web/src/derivedColumns.ts no longer declares CNN_AFFINITY_COLUMN"
    assert match.group(1) == "CNN_Affinity_pK"


def test_the_hit_table_sorts_a_predicted_pk_larger_first() -> None:
    """The sign half of the same defect, in the surface that had it wrong.

    Both columns sat in ``LOWER_IS_BETTER`` while they were named ``_kcal_mol``,
    which is where the wrong unit had put them. Neither is reachable from the hit
    table today (``ResultsPage``'s ``hitColumns`` never offers them), so this
    pins a latent answer rather than a live sort -- which is exactly why a test
    has to hold it.
    """
    source = HIT_SORT_TS.read_text(encoding="utf-8")
    higher = _set_members(source, "HIGHER_IS_BETTER")
    lower = _set_members(source, "LOWER_IS_BETTER")
    assert higher == {"CNN_Affinity_pK", "GNINA_Ranking_Score_pK"}
    assert not (higher & lower), "a column cannot be better in both directions"
    assert "CNN_Affinity_pK" not in lower
    assert "GNINA_Ranking_Score_pK" not in lower


@pytest.mark.parametrize("path", [REPORT_EXPORT, DERIVED_COLUMNS_TS, HIT_SORT_TS])
def test_the_old_names_are_gone_from_the_code_that_builds_the_schema(path: Path) -> None:
    """Scoped to the three files that *define* the schema, deliberately.

    Not a repo-wide grep: ``docs/UPDATES.md`` and the decision record print the
    old names on purpose, and ``docs/reviews/`` records the defect under its old
    name as history. A sweep that flagged those would be a test of the
    documentation, which is the mention-versus-value trap.
    """
    source = path.read_text(encoding="utf-8")
    for old in ("CNN_Affinity_kcal_mol", "GNINA_Ranking_Score_kcal_mol"):
        assert old not in source, f"{path.name} still spells {old}"
