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


def _local_constants(tree: ast.Module) -> dict[str, str]:
    """Module-level ``NAME = "literal"`` assignments in one parsed module."""
    constants: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            if isinstance(node.value.value, str):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        constants[target.id] = node.value.value
    return constants


def _import_source_file(node: ast.ImportFrom, path: Path) -> Path | None:
    """The file ``from ... import ...`` reads a name from, by path arithmetic."""
    parts = (node.module or "").split(".") if node.module else []
    if node.level:                      # from .derived_columns import X
        base = path.parent
        for _ in range(node.level - 1):
            base = base.parent
        return base.joinpath(*parts).with_suffix(".py") if parts else None
    if not parts:                       # pragma: no cover - `from . import x`
        return None
    for ancestor in path.parents:       # from docking_pro.export.derived_columns import X
        if ancestor.name == parts[0]:
            return ancestor.joinpath(*parts[1:]).with_suffix(".py")
    return None


def _module_constants(tree: ast.Module, path: Path) -> dict[str, str]:
    """String constants a key in *path* can name: local, plus ONE import hop.

    The import hop is the half that was missing, and the gap was invisible
    because the control that was meant to cover it planted the constant in the
    file under test. ``report_export.py`` does not define
    ``CNN_AFFINITY_COLUMN`` -- it imports it from ``derived_columns`` -- so the
    resolver reached its "cannot resolve" branch on the real module while every
    control passed. Sound instrument, narrower than the sentence it supported.

    One hop only, and no recursion: a constant re-exported through a chain would
    still raise below rather than be skipped, which is the direction to fail in.
    """
    constants = _local_constants(tree)
    for node in tree.body:
        if not isinstance(node, ast.ImportFrom):
            continue
        source_file = _import_source_file(node, path)
        if source_file is None or not source_file.is_file():
            continue
        imported = _local_constants(ast.parse(source_file.read_text(encoding="utf-8")))
        for alias in node.names:
            if alias.name in imported:
                constants.setdefault(alias.asname or alias.name, imported[alias.name])
    return constants


def _columns_touching_cnn(path: Path) -> dict[str, str]:
    """Every dict key in *path* whose value mentions ``best_cnn_affinity``, classified.

    ``"fed"``   -- the column's value IS the CNN affinity, so its name states the
                  unit of what the customer reads in that cell.
    ``"gated"`` -- the CNN affinity appears inside a nested record passed to a
                  helper, so the column is *decided with* it but does not hold
                  it. ``Heuristic_Binder_Band`` is the one such column:
                  ``_binder_band`` is handed a record containing the CNN
                  affinity only so ``_row_is_on_the_vina_band_scale`` can decide
                  whether the row's ``score`` is on the kcal/mol scale at all;
                  the bands themselves threshold ``score`` at ``<= -8.0`` and
                  ``<= -6.0``, correctly more-negative-is-better for an energy.
                  Its name is not a unit claim and the rename does not touch it.

    The distinction exists because the exact-set assertion below found that third
    column, which this change's author did not know was there. That is the
    assertion doing its job, and the finding is about the probe's reach and not
    about the product: nothing is misnamed in the gated case.
    """
    classified: dict[str, str] = {}
    for key, value_node, name in _cnn_valued_keys(path):
        nested = any(isinstance(sub, ast.Dict) for sub in ast.walk(value_node))
        classified[name] = "gated" if nested else "fed"
    return classified


def _columns_fed_from_cnn(path: Path) -> set[str]:
    """The columns whose value IS the CNN affinity -- see ``_columns_touching_cnn``."""
    return {name for name, kind in _columns_touching_cnn(path).items() if kind == "fed"}


def _cnn_valued_keys(path: Path):
    """Every dict key in *path* whose value mentions ``best_cnn_affinity``.

    Resolved through the AST rather than by reading lines, so a key written as
    ``CNN_AFFINITY_COLUMN`` counts exactly as one written as a string literal,
    and a value wrapped in a conditional (``... if gnina_enabled else None``)
    still counts.
    """
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    constants = _module_constants(tree, path)
    # A dict sitting inside another dict's value is a record passed to a helper,
    # not a row of exported columns, so its keys are not columns. Without this
    # the nested ``record={...}`` in the binder-band call contributed its own
    # keys: on the real module that was invisible, because the nested key
    # ``CNN_AFFINITY_COLUMN`` resolves to a name the top level already has, so
    # the two collapsed in the dict and the exact set still read correctly --
    # right by coincidence. A record keyed differently would have added a
    # column that does not exist. Found by the planted control below, which is
    # the only place the two shapes are separable.
    nested = {
        id(sub)
        for node in ast.walk(tree)
        if isinstance(node, ast.Dict)
        for value in node.values
        for sub in ast.walk(value)
        if isinstance(sub, ast.Dict)
    }
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict) or id(node) in nested:
            continue
        for key, value in zip(node.keys, node.values):
            if key is None:
                continue
            segment = ast.get_source_segment(source, value) or ""
            if CNN_SOURCE not in segment:
                continue
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                yield key, value, key.value
            elif isinstance(key, ast.Name) and key.id in constants:
                yield key, value, constants[key.id]
            else:  # pragma: no cover - a key shape this probe cannot name
                raise AssertionError(
                    f"{path.name}: a column fed from {CNN_SOURCE} has a key this test "
                    f"cannot resolve: {ast.dump(key)}. Local assignments and one "
                    f"`from ... import` hop were both tried. Resolve it rather than "
                    f"skipping it -- a skipped key leaves the exact-set assertion "
                    f"passing while it names one column fewer than the module has."
                )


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


def test_the_probe_resolves_a_key_imported_from_another_module(tmp_path) -> None:
    """The shape the control above does NOT cover, and the one the real code uses.

    ``report_export.py`` imports ``CNN_AFFINITY_COLUMN`` from ``derived_columns``
    rather than assigning it, so a resolver that reads only local assignments
    raises on the real module while the local-constant control passes. That is
    how this test first failed: instrument sound, control narrower than the
    sentence. Both forms are planted here, so neither half can rot unnoticed.
    """
    (tmp_path / "sibling.py").write_text(
        'CNN_AFFINITY_COLUMN = "CNN_Affinity_kcal_mol"\n', encoding="utf-8"
    )
    relative = tmp_path / "relative.py"
    relative.write_text(
        "from .sibling import CNN_AFFINITY_COLUMN\n"
        'd = {CNN_AFFINITY_COLUMN: row.get("best_cnn_affinity")}\n',
        encoding="utf-8",
    )
    assert _columns_fed_from_cnn(relative) == {"CNN_Affinity_kcal_mol"}

    package = tmp_path / "pkgroot" / "export"
    package.mkdir(parents=True)
    (package / "derived.py").write_text(
        'GNINA_COLUMN = "GNINA_Ranking_Score_kcal_mol"\n', encoding="utf-8"
    )
    absolute = package / "absolute.py"
    absolute.write_text(
        "from pkgroot.export.derived import GNINA_COLUMN\n"
        'd = {GNINA_COLUMN: row.get("best_cnn_affinity")}\n',
        encoding="utf-8",
    )
    assert _columns_fed_from_cnn(absolute) == {"GNINA_Ranking_Score_kcal_mol"}


def test_the_probe_still_refuses_a_key_it_cannot_name(tmp_path) -> None:
    """The resolver must fail loudly, not skip -- including after the import hop.

    A silent skip is the whole hazard: an unresolvable key would drop out of the
    set and the exact-set assertion below would pass while naming one column
    fewer than the module really has.
    """
    planted = tmp_path / "opaque.py"
    planted.write_text(
        'd = {prefix + "_pK": row.get("best_cnn_affinity")}\n', encoding="utf-8"
    )
    with pytest.raises(AssertionError, match="cannot resolve"):
        _columns_fed_from_cnn(planted)

    missing = tmp_path / "missing.py"
    missing.write_text(
        "from .nowhere import ABSENT_COLUMN\n"
        'd = {ABSENT_COLUMN: row.get("best_cnn_affinity")}\n',
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match="cannot resolve"):
        _columns_fed_from_cnn(missing)


def test_the_probe_tells_a_cnn_valued_column_from_a_cnn_gated_one(tmp_path) -> None:
    """The split the real module needs, planted in both directions.

    Without this control the classifier could call everything "fed" (and the
    gated column would read as a misnamed value) or everything "gated" (and a
    genuinely misnamed value column would stop being checked at all).
    """
    planted = tmp_path / "split.py"
    planted.write_text(
        "d = {\n"
        '    "Holds_It": row.get("best_cnn_affinity"),\n'
        '    "Decided_With_It": band(score, record={"CNN": row.get("best_cnn_affinity")}),\n'
        "}\n",
        encoding="utf-8",
    )
    assert _columns_touching_cnn(planted) == {
        "Holds_It": "fed",
        "Decided_With_It": "gated",
    }
    # Not a membership check: the point is that "CNN", the nested record's own
    # key, is absent. This control is what caught the probe counting it.
    assert "CNN" not in _columns_touching_cnn(planted)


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
    """Both sets exact: what holds a CNN affinity, and what merely reads one.

    The narrow set is the unit claim -- a column whose cell contains the CNN
    affinity. The broad set exists because asserting it is how the third column
    was found: ``Heuristic_Binder_Band`` passes the CNN affinity to
    ``_binder_band`` inside a nested record, purely so the helper can tell
    whether the row's score is on the kcal/mol scale. Membership would have said
    "the instrument can see something"; the exact set said "there is a column
    here you had not accounted for", which is the whole reason for the rule.
    Asserting both means a new CNN-valued column must be named for a pK, and a
    new CNN-gated one cannot be added silently either.
    """
    assert _columns_fed_from_cnn(REPORT_EXPORT) == {
        "CNN_Affinity_pK",
        "GNINA_Ranking_Score_pK",
    }
    assert _columns_touching_cnn(REPORT_EXPORT) == {
        "CNN_Affinity_pK": "fed",
        "GNINA_Ranking_Score_pK": "fed",
        "Heuristic_Binder_Band": "gated",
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
