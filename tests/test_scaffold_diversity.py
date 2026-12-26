"""Scaffold assignment, fingerprint clustering, and diverse selection.

The headline test in this file is
``test_diverse_top_five_returns_three_chemotypes_instead_of_five_analogues`` —
it is the reason the feature exists. Everything else guards a specific way the
feature could lie to a chemist: a scaffold that silently groups unrelated rows,
a cluster ID that changes between two exports of the same compounds, or a
similarity to a reference ligand that is reported when no reference is known.

Expected Murcko SMILES are written out in the tests themselves rather than
computed, so a change in RDKit's ring perception shows up here as a diff a
human can read.
"""

from __future__ import annotations

import pandas as pd
import pytest

from docking_pro.chemistry.diversity import (
    CLUSTER_ID_COLUMN,
    CLUSTER_SIZE_COLUMN,
    DEFAULT_TANIMOTO_CUTOFF,
    SCAFFOLD_COLUMN,
    TANIMOTO_REFERENCE_COLUMN,
    annotate_rows,
    cluster_assignments,
    diverse_top_n,
    diversity_note,
    diversity_summary,
    summary_lines,
    tanimoto,
)
from docking_pro.chemistry.reference_ligands import (
    WARFARIN_S_SMILES,
    reference_smiles_by_target,
    reference_smiles_from_receptor,
)
from docking_pro.chemistry.scaffolds import (
    ACYCLIC_LABEL,
    assign_scaffold,
    generic_framework_smiles,
    normalise_for_scaffold,
    scaffold_smiles,
)

# --- Fixtures with scaffolds a chemist can check by eye ---------------------

# Diazepam. Murcko strips the N-methyl and the ring chlorine's side chains are
# none, leaving the benzodiazepinone fused to the pendant phenyl.
DIAZEPAM = "CN1c2ccc(Cl)cc2C(=NCC1=O)c1ccccc1"
DIAZEPAM_SCAFFOLD = "O=C1CN=C(c2ccccc2)c2ccccc2N1"

# 4-phenylbenzoic acid: the carboxylic acid is a terminal side chain and goes.
BIPHENYL_ACID = "OC(=O)c1ccc(-c2ccccc2)cc1"
BIPHENYL_SCAFFOLD = "c1ccc(-c2ccccc2)cc1"

# 5-ethoxyindole: a fused bicyclic, ether side chain removed.
INDOLE_ETHER = "CCOc1ccc2[nH]ccc2c1"
INDOLE_SCAFFOLD = "c1ccc2[nH]ccc2c1"

# Testosterone-like steroid: the fourth distinct chemotype in the headline set.
STEROID = "CC12CCC3C(CCC4=CC(=O)CCC34C)C1CCC2O"

ACYCLIC = "CCCCCC(=O)O"  # hexanoic acid: no ring at all
PHENOL = "c1ccc(O)cc1"  # scaffold is a single bare ring


def _analogue_series() -> list[str]:
    """Twenty analogues of one benzodiazepinone scaffold, wearing different hats."""
    ring_substituents = ["F", "Cl", "Br", "I", "C", "OC"]
    pendant_substituents = ["F", "Cl", "C", "OC", "CC"]
    series = [
        f"CN1c2ccc({x})cc2C(=NCC1=O)c1ccc({y})cc1"
        for x in ring_substituents
        for y in pendant_substituents
    ]
    return series[:20]


def _hit_list() -> list[dict]:
    """A ranked hit list: 20 analogues of one scaffold, then 3 other chemotypes.

    Scores descend monotonically, so the raw ranking puts every analogue above
    every distinct chemotype — the failure mode the feature addresses.
    """
    rows: list[dict] = []
    for index, smiles in enumerate(_analogue_series()):
        rows.append(
            {
                "Ligand_ID": f"analogue_{index:02d}",
                "Target": "T",
                "Docking_Score_kcal_mol": -11.0 + index * 0.05,
                "Scoring_Engine": "vina",
                "SMILES": smiles,
            }
        )
    for name, smiles in (
        ("biphenyl_acid", BIPHENYL_ACID),
        ("indole_ether", INDOLE_ETHER),
        ("steroid", STEROID),
    ):
        rows.append(
            {
                "Ligand_ID": name,
                "Target": "T",
                "Docking_Score_kcal_mol": -9.0,
                "Scoring_Engine": "vina",
                "SMILES": smiles,
            }
        )
    return annotate_rows(rows, references={})


# ---------------------------------------------------------------------------
# Scaffold assignment: exact output for known structures
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("smiles", "expected"),
    [
        (DIAZEPAM, DIAZEPAM_SCAFFOLD),
        (BIPHENYL_ACID, BIPHENYL_SCAFFOLD),
        (INDOLE_ETHER, INDOLE_SCAFFOLD),
    ],
    ids=["benzodiazepine", "biphenyl", "fused-bicyclic"],
)
def test_known_murcko_scaffolds_are_exact(smiles: str, expected: str) -> None:
    """RDKit's Bemis-Murcko scaffold, asserted as a string, not as a count."""
    assert scaffold_smiles(smiles) == expected


def test_an_acyclic_ligand_gets_a_defined_label_not_a_blank() -> None:
    """Acyclic compounds have no Murcko scaffold; they say so explicitly.

    The point is that they do not share a cell value with rows whose SMILES
    could not be read — those two facts are different and must not group.
    """
    assignment = assign_scaffold(ACYCLIC)
    assert assignment.kind == "acyclic"
    assert assignment.murcko == ACYCLIC_LABEL
    assert assignment.framework == ACYCLIC_LABEL
    assert scaffold_smiles(ACYCLIC) == ACYCLIC_LABEL
    assert scaffold_smiles(ACYCLIC) != ""


def test_a_single_ring_scaffold_is_defined_and_flagged_as_weak() -> None:
    """A bare ring is a real scaffold, and the assignment says it is only that."""
    assignment = assign_scaffold(PHENOL)
    assert assignment.murcko == "c1ccccc1"
    assert assignment.kind == "single_ring"
    assert assignment.ring_count == 1
    assert assign_scaffold(DIAZEPAM).kind == "murcko"


def test_an_unparseable_smiles_has_no_scaffold_at_all() -> None:
    """``None``, the registry's "undefined for this row" — never a label."""
    assert scaffold_smiles("not-a-smiles") is None
    assert scaffold_smiles("") is None
    assert scaffold_smiles(None) is None
    assert assign_scaffold("not-a-smiles").kind == "unparseable"
    # And it is NOT the acyclic label: an unreadable row must not be filed with
    # the compounds that genuinely have no ring.
    assert scaffold_smiles("not-a-smiles") != ACYCLIC_LABEL


def test_generic_framework_flattens_atoms_and_bonds() -> None:
    """Pyridine and benzene are one framework and two scaffolds."""
    assert scaffold_smiles("CCc1ccncc1") != scaffold_smiles("CCc1ccccc1")
    assert generic_framework_smiles("CCc1ccncc1") == generic_framework_smiles("CCc1ccccc1")
    assert generic_framework_smiles("CCc1ccccc1") == "C1CCCCC1"


# ---------------------------------------------------------------------------
# Enumerants inherit the parent's scaffold
# ---------------------------------------------------------------------------


def test_a_protomer_and_its_parent_share_one_scaffold() -> None:
    """Charge neutralisation, so ``lig_prot_1`` files under its parent."""
    parent = "CCc1ccncc1"
    protomer = "CCc1cc[nH+]cc1"
    assert scaffold_smiles(protomer) == scaffold_smiles(parent) == "c1ccncc1"


def test_stereoisomers_share_one_scaffold() -> None:
    """``_R`` and ``_S`` enumerants are one chemotype, not two."""
    r_isomer = "C[C@H](N)c1ccc2ccccc2c1"
    s_isomer = "C[C@@H](N)c1ccc2ccccc2c1"
    assert scaffold_smiles(r_isomer) == scaffold_smiles(s_isomer)


def test_a_salt_and_its_free_acid_share_one_scaffold() -> None:
    """Desalting is the pipeline's own, reused rather than reimplemented."""
    assert scaffold_smiles("CC(=O)Oc1ccccc1C(=O)[O-].[Na+]") == scaffold_smiles(
        "CC(=O)Oc1ccccc1C(=O)O"
    )


def test_an_enumerant_row_inherits_the_parent_compounds_scaffold() -> None:
    """A ring tautomer differs structurally; resolving the parent reconciles it.

    Normalisation cannot fix a keto/enol shift inside a ring — the bond orders
    genuinely differ — so the frame pass looks the parent compound up in the
    station library, which is the convention the pre-dock filters use.
    """
    keto = "O=C1CCCCC1"
    enol = "OC1=CCCCC1"
    # Left to themselves the two tautomers disagree, which is the honest result.
    assert scaffold_smiles(keto) != scaffold_smiles(enol)

    rows = [
        {"Ligand_ID": "lig", "Parent_Ligand_ID": "lig", "Target": "T", "SMILES": keto},
        {"Ligand_ID": "lig_taut_1", "Parent_Ligand_ID": "lig", "Target": "T", "SMILES": enol},
        {"Ligand_ID": "lig_prot_1", "Parent_Ligand_ID": "lig", "Target": "T", "SMILES": keto},
    ]
    annotated = annotate_rows(rows, smiles_lookup={"lig": keto}, references={})
    scaffolds = {row[SCAFFOLD_COLUMN] for row in annotated}
    assert scaffolds == {scaffold_smiles(keto)}
    # ...and therefore one cluster, not three.
    assert len({row[CLUSTER_ID_COLUMN] for row in annotated}) == 1


# ---------------------------------------------------------------------------
# Clustering: the assignment, not just the count
# ---------------------------------------------------------------------------


def test_three_chemotypes_cluster_into_three_groups_at_the_default_cutoff() -> None:
    """Three obvious chemotypes, three clusters — and the right members in each."""
    chemotypes = {
        "benzodiazepine": [
            "CN1c2ccc(Cl)cc2C(=NCC1=O)c1ccccc1",
            "CN1c2ccc(F)cc2C(=NCC1=O)c1ccccc1",
            "CN1c2ccc(Br)cc2C(=NCC1=O)c1ccccc1",
        ],
        "biphenyl": [
            "OC(=O)c1ccc(-c2ccccc2)cc1",
            "OC(=O)c1ccc(-c2ccc(C)cc2)cc1",
            "OC(=O)c1ccc(-c2ccc(F)cc2)cc1",
        ],
        "steroid": [
            "CC12CCC3C(CCC4=CC(=O)CCC34C)C1CCC2O",
            "CC12CCC3C(CCC4=CC(=O)CCC34C)C1CCC2=O",
            "CC12CCC3C(CCC4=CC(=O)CCC34C)C1CCC2OC(C)=O",
        ],
    }
    smiles = [s for group in chemotypes.values() for s in group]
    assignment = cluster_assignments(smiles)

    assert assignment.cluster_count == 3
    assert assignment.cutoff == DEFAULT_TANIMOTO_CUTOFF

    # Every member of a chemotype lands in one cluster, and no two chemotypes
    # share one: the assignment, not merely the number of groups.
    cluster_of_chemotype = {}
    for name, group in chemotypes.items():
        ids = {assignment.cluster_for_smiles(s) for s in group}
        assert len(ids) == 1, f"{name} was split across clusters {ids}"
        cluster_of_chemotype[name] = ids.pop()
    assert len(set(cluster_of_chemotype.values())) == 3
    for cluster_id in cluster_of_chemotype.values():
        assert assignment.size_of(cluster_id) == 3


def test_cluster_ids_are_deterministic_across_runs_and_input_order() -> None:
    """An ID in a cited export must mean the same thing when it is regenerated."""
    smiles = _analogue_series() + [BIPHENYL_ACID, INDOLE_ETHER, STEROID]
    first = cluster_assignments(smiles)
    second = cluster_assignments(smiles)
    reversed_order = cluster_assignments(list(reversed(smiles)))

    assert first.cluster_of == second.cluster_of
    assert first.members == second.members
    # Row order is not part of the answer either, so a re-sorted export does not
    # renumber the clusters.
    assert first.cluster_of == reversed_order.cluster_of
    # Cluster 1 is the largest, by construction.
    sizes = [len(members) for _, members in sorted(first.members.items())]
    assert sizes == sorted(sizes, reverse=True)


def test_a_looser_cutoff_merges_clusters() -> None:
    """The cutoff is a knob with an effect, and it is exposed for that reason."""
    smiles = _analogue_series()
    tight = cluster_assignments(smiles, cutoff=0.9)
    loose = cluster_assignments(smiles, cutoff=0.3)
    assert tight.cluster_count > loose.cluster_count
    assert loose.cluster_count == 1


def test_an_out_of_range_cutoff_falls_back_to_the_default() -> None:
    assert cluster_assignments([BIPHENYL_ACID], cutoff=0).cutoff == DEFAULT_TANIMOTO_CUTOFF
    assert cluster_assignments([BIPHENYL_ACID], cutoff=7).cutoff == DEFAULT_TANIMOTO_CUTOFF
    assert cluster_assignments([BIPHENYL_ACID], cutoff="x").cutoff == DEFAULT_TANIMOTO_CUTOFF  # type: ignore[arg-type]


def test_unparseable_smiles_are_reported_not_clustered() -> None:
    assignment = cluster_assignments([BIPHENYL_ACID, "not-a-smiles", None, ""])
    assert assignment.cluster_count == 1
    assert "not-a-smiles" in assignment.unparseable
    assert assignment.cluster_for_smiles("not-a-smiles") is None


# ---------------------------------------------------------------------------
# THE test: a diverse top-5 is five ideas, not one idea five times
# ---------------------------------------------------------------------------


def test_diverse_top_five_returns_three_chemotypes_instead_of_five_analogues() -> None:
    """Raw top-5 is five analogues of one scaffold; diverse top-5 is not.

    This is the whole feature. The hit list is twenty analogues of one
    benzodiazepinone, every one of them scoring better than three structurally
    distinct compounds — exactly the list a 5,000-compound screen hands back.
    """
    rows = _hit_list()

    raw_top5 = [row["Ligand_ID"] for row in rows[:5]]
    assert raw_top5 == [
        "analogue_00",
        "analogue_01",
        "analogue_02",
        "analogue_03",
        "analogue_04",
    ]
    # ...and all five are one scaffold.
    assert len({row[SCAFFOLD_COLUMN] for row in rows[:5]}) == 1

    diverse_top5 = [row["Ligand_ID"] for row in diverse_top_n(rows, 5, group_by="scaffold")]
    assert diverse_top5 == [
        "analogue_00",  # the best analogue still leads: the ranking is not touched
        "biphenyl_acid",
        "indole_ether",
        "steroid",
        "analogue_01",  # the shortfall is filled in rank order
    ]
    # Three distinct chemotypes plus two analogues: four scaffolds in five rows,
    # against one in five.
    chosen = diverse_top_n(rows, 5, group_by="scaffold")
    assert len({row[SCAFFOLD_COLUMN] for row in chosen}) == 4


def test_cluster_grouping_splits_the_analogue_series_further() -> None:
    """The two layers answer different questions, and the test says which.

    Scaffold grouping calls the twenty analogues one group. Butina at Tanimoto
    0.6 splits them into three, because halogen and methoxy variants are not
    within 0.6 of each other on a Morgan fingerprint — so a cluster-grouped
    diverse top-5 keeps more of the series than a scaffold-grouped one. Neither
    is "right"; the cutoff is a convention, and this is what choosing it costs.
    """
    rows = _hit_list()
    assert len({row[SCAFFOLD_COLUMN] for row in rows}) == 4
    assert len({row[CLUSTER_ID_COLUMN] for row in rows}) == 6

    by_cluster = [row["Ligand_ID"] for row in diverse_top_n(rows, 5, group_by="cluster")]
    assert by_cluster[:3] == ["analogue_00", "analogue_08", "analogue_09"]
    assert by_cluster[3:] == ["biphenyl_acid", "indole_ether"]
    # Still more diverse than the raw top 5, which was one chemotype.
    assert len({row["Ligand_ID"] for row in rows[:5]} & set(by_cluster)) == 1


def test_per_group_two_takes_two_from_each_group_before_a_third_from_any() -> None:
    rows = _hit_list()
    chosen = [row["Ligand_ID"] for row in diverse_top_n(rows, 6, group_by="scaffold", per_group=2)]
    assert chosen == [
        "analogue_00",
        "biphenyl_acid",
        "indole_ether",
        "steroid",
        "analogue_01",
        "analogue_02",
    ]


def test_a_diverse_view_thins_the_top_it_does_not_shorten_the_list() -> None:
    """Asking for more rows than there are groups still returns that many rows."""
    rows = _hit_list()
    chosen = diverse_top_n(rows, len(rows), group_by="scaffold")
    assert len(chosen) == len(rows)
    assert {row["Ligand_ID"] for row in chosen} == {row["Ligand_ID"] for row in rows}


def test_rows_with_no_group_are_never_promoted_but_are_not_dropped() -> None:
    """An unreadable SMILES is not knowably a duplicate, and not knowably novel."""
    rows = [
        {"Ligand_ID": "unknown", "Scaffold_Cluster_ID": None, "Murcko_Scaffold": None},
        {"Ligand_ID": "a1", "Scaffold_Cluster_ID": 1, "Murcko_Scaffold": "c1ccccc1"},
        {"Ligand_ID": "a2", "Scaffold_Cluster_ID": 1, "Murcko_Scaffold": "c1ccccc1"},
        {"Ligand_ID": "b1", "Scaffold_Cluster_ID": 2, "Murcko_Scaffold": "c1ccncc1"},
    ]
    chosen = [row["Ligand_ID"] for row in diverse_top_n(rows, 3)]
    assert chosen[:2] == ["a1", "b1"]  # groups first, in rank order
    assert "unknown" in chosen  # and the ungrouped row still reaches the list
    assert [row["Ligand_ID"] for row in diverse_top_n(rows, 4)] == ["a1", "b1", "unknown", "a2"]


# ---------------------------------------------------------------------------
# The run-level summary — one number worth more than the columns
# ---------------------------------------------------------------------------


def test_summary_counts_scaffolds_in_the_top_slices_and_the_largest_cluster() -> None:
    rows = _hit_list()
    summary = diversity_summary(rows)

    assert summary.rows == 23
    assert summary.scaffolds_total == 4
    assert summary.clusters_total == 6
    # 1% of 23 rows rounds up to one row; 5% to two. Both are analogues.
    assert (summary.top1pct_rows, summary.top1pct_scaffolds) == (1, 1)
    assert (summary.top5pct_rows, summary.top5pct_scaffolds) == (2, 1)
    assert (summary.top10_rows, summary.top10_scaffolds) == (10, 1)
    assert summary.largest_cluster_size == 14
    assert summary.largest_scaffold_size == 20
    assert summary.largest_scaffold == DIAZEPAM_SCAFFOLD


def test_the_summary_says_a_collapsed_top_ten_is_really_n_ideas() -> None:
    note = diversity_note(diversity_summary(_hit_list()))
    assert note is not None
    assert "really 1 idea" in note
    assert "structural grouping, not a med-chem series" in note


def test_a_genuinely_diverse_top_ten_gets_no_warning() -> None:
    """The note is a finding, not decoration: no collapse, nothing said."""
    rows = annotate_rows(
        [
            {
                "Ligand_ID": name,
                "Target": "T",
                "Docking_Score_kcal_mol": -9.0,
                "SMILES": smiles,
            }
            for name, smiles in [
                ("a", DIAZEPAM),
                ("b", BIPHENYL_ACID),
                ("c", INDOLE_ETHER),
                ("d", STEROID),
                ("e", PHENOL),
            ]
        ],
        references={},
    )
    summary = diversity_summary(rows)
    assert summary.top10_scaffolds == 5
    assert diversity_note(summary) is None


def test_summary_lines_name_the_cutoff_and_the_awkward_cases() -> None:
    rows = annotate_rows(
        [
            {"Ligand_ID": "x", "Target": "T", "SMILES": ACYCLIC},
            {"Ligand_ID": "y", "Target": "T", "SMILES": PHENOL},
            {"Ligand_ID": "z", "Target": "T", "SMILES": DIAZEPAM},
        ],
        references={},
    )
    text = " ".join(summary_lines(diversity_summary(rows)))
    assert "Butina on Morgan r2/2048 bits, Tanimoto 0.6" in text
    assert "single ring" in text
    assert ACYCLIC_LABEL in text


def test_summary_of_an_empty_list_says_so() -> None:
    summary = diversity_summary([])
    assert summary.rows == 0
    assert diversity_note(summary) is None
    assert summary_lines(summary) == ["Chemotype diversity: no ranked rows."]


# ---------------------------------------------------------------------------
# Similarity to the target's reference ligand
# ---------------------------------------------------------------------------


def test_the_reference_ligand_is_identical_to_itself() -> None:
    """Tanimoto 1.0 against itself — the property the column is read against."""
    assert tanimoto(WARFARIN_S_SMILES, WARFARIN_S_SMILES) == 1.0
    rows = annotate_rows(
        [{"Ligand_ID": "warfarin_S", "Target": "VKORC1", "SMILES": WARFARIN_S_SMILES}],
        references={"VKORC1": WARFARIN_S_SMILES},
    )
    assert rows[0][TANIMOTO_REFERENCE_COLUMN] == 1.0


def test_a_different_chemotype_is_far_from_the_reference() -> None:
    rows = annotate_rows(
        [
            {"Ligand_ID": "warfarin_S", "Target": "VKORC1", "SMILES": WARFARIN_S_SMILES},
            {"Ligand_ID": "steroid", "Target": "VKORC1", "SMILES": STEROID},
        ],
        references={"VKORC1": WARFARIN_S_SMILES},
    )
    assert rows[0][TANIMOTO_REFERENCE_COLUMN] == 1.0
    assert rows[1][TANIMOTO_REFERENCE_COLUMN] < 0.3


def test_no_reference_means_blank_not_zero() -> None:
    """A 0.0 would read as "nothing like the known binder"; blank means unknown."""
    rows = annotate_rows(
        [{"Ligand_ID": "lig", "Target": "SomeTarget", "SMILES": DIAZEPAM}],
        references={"OtherTarget": WARFARIN_S_SMILES},
    )
    assert rows[0][TANIMOTO_REFERENCE_COLUMN] is None


def test_reference_resolution_prefers_the_explicit_config_key() -> None:
    assert reference_smiles_from_receptor({"native_ligand_resname": "SWF"}) == WARFARIN_S_SMILES
    assert reference_smiles_from_receptor({"native_ligand_resname": "swf"}) == WARFARIN_S_SMILES
    assert (
        reference_smiles_from_receptor(
            {"native_ligand_resname": "SWF", "reference_ligand_smiles": BIPHENYL_ACID}
        )
        == BIPHENYL_ACID
    )
    # An unknown het code is not guessed from the structure.
    assert reference_smiles_from_receptor({"native_ligand_resname": "XYZ"}) is None
    assert reference_smiles_from_receptor({}) is None
    assert reference_smiles_from_receptor(None) is None


def test_reference_map_reads_the_receptor_section() -> None:
    config = {
        "receptors": {
            "A": {"native_ligand_resname": "SWF"},
            "B": {"reference_ligand_smiles": BIPHENYL_ACID},
            "C": {"native_ligand_resname": "XYZ"},
        }
    }
    assert reference_smiles_by_target(config) == {"A": WARFARIN_S_SMILES, "B": BIPHENYL_ACID}


# ---------------------------------------------------------------------------
# Frame annotation and the export columns
# ---------------------------------------------------------------------------


def test_cluster_size_counts_the_exported_rows_not_the_distinct_compounds() -> None:
    """The column is a property of the list on screen, and the caption says so."""
    rows = annotate_rows(
        [
            {"Ligand_ID": "a", "Target": "T", "SMILES": DIAZEPAM},
            {"Ligand_ID": "b", "Target": "T", "SMILES": DIAZEPAM},
            {"Ligand_ID": "c", "Target": "T", "SMILES": STEROID},
        ],
        references={},
    )
    assert [row[CLUSTER_SIZE_COLUMN] for row in rows] == [2, 2, 1]


def test_the_registry_columns_arrive_on_an_export_frame() -> None:
    from docking_pro.export.derived_columns import add_derived_columns

    frame = add_derived_columns(
        pd.DataFrame(
            [
                {
                    "Ligand_ID": "a",
                    "Target": "T",
                    "Docking_Score_kcal_mol": -9.0,
                    "Scoring_Engine": "vina",
                    "SMILES": DIAZEPAM,
                },
                {
                    "Ligand_ID": "b",
                    "Target": "T",
                    "Docking_Score_kcal_mol": -8.0,
                    "Scoring_Engine": "vina",
                    "SMILES": "not-a-smiles",
                },
            ]
        )
    )
    assert frame.loc[0, SCAFFOLD_COLUMN] == DIAZEPAM_SCAFFOLD
    assert frame.loc[0, CLUSTER_ID_COLUMN] == 1
    assert frame.loc[0, CLUSTER_SIZE_COLUMN] == 1
    # The unreadable row is blank in all three, never a sentinel.
    assert frame.loc[1, SCAFFOLD_COLUMN] is None
    assert frame.loc[1, CLUSTER_ID_COLUMN] is None
    assert frame.loc[1, CLUSTER_SIZE_COLUMN] is None


def test_cluster_ids_export_as_integers_not_floats() -> None:
    """A chemist cites "cluster 3", not "cluster 3.0"."""
    from docking_pro.export.derived_columns import add_derived_columns

    frame = add_derived_columns(
        pd.DataFrame(
            [
                {"Ligand_ID": "a", "Target": "T", "SMILES": DIAZEPAM},
                {"Ligand_ID": "b", "Target": "T", "SMILES": "not-a-smiles"},
            ]
        )
    )
    assert isinstance(frame.loc[0, CLUSTER_ID_COLUMN], int)
    csv_text = frame.to_csv(index=False)
    assert ",1,1," in csv_text or csv_text.rstrip().endswith(",1,1,")


def test_normalisation_is_reused_not_reimplemented() -> None:
    """The desalting path is the pipeline's own, so the two cannot drift."""
    from docking_pro.pipeline.ligand_prep import extract_largest_organic_fragment

    parent, desalted = extract_largest_organic_fragment("CC(=O)Oc1ccccc1C(=O)[O-].[Na+]")
    assert desalted
    assert normalise_for_scaffold("CC(=O)Oc1ccccc1C(=O)[O-].[Na+]") == normalise_for_scaffold(parent)


# ---------------------------------------------------------------------------
# The cluster-aware export
# ---------------------------------------------------------------------------


def _export_frame() -> pd.DataFrame:
    return pd.DataFrame(_hit_list())


def test_select_diverse_frame_thins_the_list_and_says_what_it_dropped() -> None:
    from docking_pro.export.report_export import select_diverse_frame

    frame = _export_frame()
    selected, note = select_diverse_frame(frame, mode="per_scaffold", per_group=1, top_n=5)
    assert list(selected["Ligand_ID"]) == [
        "analogue_00",
        "biphenyl_acid",
        "indole_ether",
        "steroid",
        "analogue_01",
    ]
    assert note is not None
    assert "5 of 23 rows kept" in note
    assert "per Murcko scaffold" in note
    assert "ranking itself is unchanged" in note
    assert list(selected.columns) == list(frame.columns)


def test_diversity_mode_off_returns_the_frame_untouched() -> None:
    from docking_pro.export.report_export import select_diverse_frame

    frame = _export_frame()
    selected, note = select_diverse_frame(frame, mode="off")
    assert note is None
    assert selected is frame


def test_an_unknown_diversity_mode_is_refused() -> None:
    from docking_pro.export.report_export import select_diverse_frame

    with pytest.raises(ValueError):
        select_diverse_frame(_export_frame(), mode="per_whatever")


def test_the_csv_carries_the_diversity_summary_and_the_selection_note(monkeypatch, tmp_path) -> None:
    """A reader opening the file months later cannot recompute either."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    from docking_pro.export.report_export import export_csv_bytes, select_diverse_frame

    frame = _export_frame()
    selected, note = select_diverse_frame(frame, mode="per_cluster", per_group=1, top_n=5)
    text = export_csv_bytes(df=selected, diversity_selection=note).decode("utf-8")
    comments = " ".join(line for line in text.splitlines() if line.startswith("#"))
    assert "Chemotype diversity over 5 ranked rows" in comments
    assert "Tanimoto 0.6" in comments
    assert "5 of 23 rows kept" in comments
    assert "Murcko_Scaffold is a STRUCTURAL GROUPING" in comments


def test_the_plain_csv_still_carries_the_summary(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    from docking_pro.export.report_export import export_csv_bytes

    text = export_csv_bytes(df=_export_frame()).decode("utf-8")
    comments = " ".join(line for line in text.splitlines() if line.startswith("#"))
    assert "Chemotype diversity over 23 ranked rows" in comments
    assert "really 1 idea" in comments
    assert "rows kept" not in comments  # nothing was dropped, so nothing claims it was


# ---------------------------------------------------------------------------
# Tier gating
# ---------------------------------------------------------------------------


def test_cluster_aware_export_is_pro_plus_and_the_columns_are_not() -> None:
    from docking_pro.licensing.tier_manager import Feature, ProductTier, TierManager

    assert Feature.DIVERSITY_EXPORT.value == "diversity_export"
    assert not TierManager(ProductTier.ACADEMIC).is_feature_enabled(Feature.DIVERSITY_EXPORT)
    assert TierManager(ProductTier.PRO).is_feature_enabled(Feature.DIVERSITY_EXPORT)
    assert TierManager(ProductTier.ENTERPRISE).is_feature_enabled(Feature.DIVERSITY_EXPORT)

    # The columns themselves are computed with no tier check anywhere near them:
    # an Academic export still says how many ideas its hit list contains.
    rows = annotate_rows([{"Ligand_ID": "a", "Target": "T", "SMILES": DIAZEPAM}], references={})
    assert rows[0][SCAFFOLD_COLUMN] == DIAZEPAM_SCAFFOLD


def test_the_feature_is_documented_in_the_tier_table() -> None:
    from docking_pro.licensing.tier_manager import Feature
    from docking_pro.shared.upgrade import TIER_COMPARISON_ROWS

    gated = [row for row in TIER_COMPARISON_ROWS if row[4] is Feature.DIVERSITY_EXPORT]
    assert len(gated) == 1
    label, academic, pro, enterprise, _ = gated[0]
    assert (academic, pro, enterprise) == ("—", "✓", "✓")
    assert "cluster-aware" in label.lower()


def test_limitations_bullets_cover_the_grouping_caveats() -> None:
    """``LIMITATIONS_BULLETS`` and docs/SCIENTIFIC_LIMITATIONS.md must agree."""
    from pathlib import Path

    from docking_pro.export.limitations import LIMITATIONS_BULLETS

    blob = " ".join(" ".join(bullet.split()) for bullet in LIMITATIONS_BULLETS)
    assert "STRUCTURAL GROUPING" in blob
    assert "FINGERPRINT-DEPENDENT" in blob
    assert "CONVENTION, not a threshold of biological meaning" in blob
    assert "Tanimoto_To_Reference" in blob

    doc = " ".join(
        (Path(__file__).resolve().parents[1] / "docs" / "SCIENTIFIC_LIMITATIONS.md")
        .read_text(encoding="utf-8")
        .split()
    )
    assert "not a medicinal-chemistry series definition" in doc
    assert "Tanimoto similarity is fingerprint-dependent" in doc
    assert "ACYCLIC (no ring system)" in doc

# ---------------------------------------------------------------------------
# The API route and the figure
# ---------------------------------------------------------------------------


def _diversity_client(monkeypatch, tmp_path, tier: str):
    """A workspace API client at *tier*, as tests/test_results_export_routes.py builds one."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.api.workspace_routes import create_workspace_router

    from docking_pro.api.error_handlers import register_error_handlers

    app = FastAPI()
    # The real server installs these; without them a tier refusal surfaces as an
    # exception rather than the coded response a caller would see.
    register_error_handlers(app)
    app.include_router(create_workspace_router())
    return TestClient(app)


def _station(client) -> str:
    created = client.post(
        "/stations", json={"name": "Diversity", "description": "t"}, headers={"X-API-Key": "test-workspace-key"}
    )
    assert created.status_code == 201, created.text
    return created.json()["id"]


def test_the_export_route_rejects_an_unknown_diversity_mode(monkeypatch, tmp_path) -> None:
    client = _diversity_client(monkeypatch, tmp_path, "pro")
    station_id = _station(client)
    response = client.get(
        f"/stations/{station_id}/exports/report.csv",
        params={"view_scope": "all", "diversity_mode": "per_whatever"},
        headers={"X-API-Key": "test-workspace-key"},
    )
    assert response.status_code == 400
    assert "diversity_mode must be" in response.text


def test_the_export_route_gates_the_diverse_mode_on_pro(monkeypatch, tmp_path) -> None:
    """Academic is refused the *selection*; its ordinary export still works."""
    client = _diversity_client(monkeypatch, tmp_path, "academic")
    station_id = _station(client)
    headers = {"X-API-Key": "test-workspace-key"}
    refused = client.get(
        f"/stations/{station_id}/exports/report.csv",
        params={"view_scope": "all", "diversity_mode": "per_cluster"},
        headers=headers,
    )
    assert refused.status_code == 403
    assert "E5003" in refused.text
    plain = client.get(
        f"/stations/{station_id}/exports/report.csv",
        params={"view_scope": "all"},
        headers=headers,
    )
    assert plain.status_code == 200


def test_the_capabilities_payload_reports_the_gate(monkeypatch, tmp_path) -> None:
    client = _diversity_client(monkeypatch, tmp_path, "pro")
    station_id = _station(client)
    caps = client.get(
        f"/stations/{station_id}/results/capabilities", headers={"X-API-Key": "test-workspace-key"}
    )
    assert caps.status_code == 200, caps.text
    assert caps.json()["features"]["diversity_export"] is True


def test_the_chemical_space_map_gets_a_scaffold_coloured_companion(tmp_path) -> None:
    """The affinity map keeps its meaning; the cluster colouring is a second file."""
    pytest.importorskip("sklearn")
    pytest.importorskip("matplotlib")
    import matplotlib

    matplotlib.use("Agg")
    from docking_pro.pipeline.analysis import generate_chemical_space_map

    smiles = {
        "b1": "CN1c2ccc(Cl)cc2C(=NCC1=O)c1ccccc1",
        "b2": "CN1c2ccc(F)cc2C(=NCC1=O)c1ccccc1",
        "b3": "CN1c2ccc(Br)cc2C(=NCC1=O)c1ccccc1",
        "p1": BIPHENYL_ACID,
        "p2": "OC(=O)c1ccc(-c2ccc(C)cc2)cc1",
        "s1": STEROID,
    }
    frame = pd.DataFrame({"Ligand": list(smiles), "T": [-9.0, -8.8, -8.6, -7.9, -7.5, -7.2]})
    generate_chemical_space_map(frame, smiles, tmp_path, affinity_column="T")

    assert (tmp_path / "publication_chemical_space.png").is_file()
    scaffold_map = tmp_path / "publication_chemical_space_scaffolds.png"
    assert scaffold_map.is_file()
    assert scaffold_map.stat().st_size > 0
