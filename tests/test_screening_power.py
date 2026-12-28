"""Screening-power harness: set loading, engine-agnostic scoring, honest summaries.

No docking happens here. The parts that need an engine are driven with
fabricated result frames, which is also how the engine-agnostic claim is
tested: the same harness must read a frame from any engine, under any column
name, without knowing which one produced it.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd
import pytest

from docking_pro.validation.screening_power import (
    CompoundOutcome,
    ScreeningCompound,
    ScreeningSet,
    ScreeningTarget,
    _implausible_runtimes,
    _receptor_prep_record,
    _scores_from_frames,
    _select_compounds,
    list_screening_sets,
    load_screening_set,
    outcomes_to_csv,
    render_markdown_report,
    require_benchmark_pack,
    resolve_id_column,
    resolve_score_column,
    summarize_screening,
    summarize_target,
    write_screening_outputs,
)

SHIPPED_SET = "pdb_ccd_screen_v1"


@pytest.fixture(autouse=True)
def _licensed_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test here declares its own tier instead of inheriting one.

    summarize_target computes its metrics with the product's build_benchmark_report,
    which is gated on Feature.BENCHMARK_PACK. Without this these tests pass on a
    machine whose shell happens to carry DOCKING_PRO_TIER=pro and fail on an
    academic default -- which is exactly what happened: they were green on the
    container that produced the published run, and twelve of them failed on the
    first neutral environment to see them. A test whose verdict depends on who
    ran it is not a test, so the tier is set here rather than assumed.

    The academic path is not left uncovered: see
    test_the_benchmark_refuses_up_front_without_the_enrichment_pack, which clears
    this and asserts the refusal.
    """
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")


def _target(key: str = "t1", n_actives: int = 10, n_decoys: int = 90) -> ScreeningTarget:
    compounds = [
        ScreeningCompound(compound_id=f"{key}_A_{i}", label=1, smiles="c1ccccc1")
        for i in range(n_actives)
    ] + [
        ScreeningCompound(compound_id=f"{key}_D_{i}", label=0, smiles="CCO")
        for i in range(n_decoys)
    ]
    return ScreeningTarget(key=key, label=key.upper(), pdb_id="1ABC", compounds=compounds)


def _outcomes(
    target: ScreeningTarget,
    *,
    engine: str = "vina",
    perfect: bool = True,
    unscored: set[str] | None = None,
) -> list[CompoundOutcome]:
    """Perfect ranking (actives best) or reversed, with optional failures."""
    unscored = unscored or set()
    rows: list[CompoundOutcome] = []
    actives = [c for c in target.compounds if c.label == 1]
    decoys = [c for c in target.compounds if c.label == 0]
    ordered = (actives + decoys) if perfect else (decoys + actives)
    for rank, compound in enumerate(ordered):
        if compound.compound_id in unscored:
            rows.append(
                CompoundOutcome(
                    target=target.key,
                    engine=engine,
                    compound_id=compound.compound_id,
                    label=compound.label,
                    status="not_scored",
                    seconds=1.0,
                )
            )
            continue
        rows.append(
            CompoundOutcome(
                target=target.key,
                engine=engine,
                compound_id=compound.compound_id,
                label=compound.label,
                status="scored",
                score=-12.0 + rank * 0.05,
                seconds=1.0,
            )
        )
    return rows


# --------------------------------------------------------------------------
# the shipped set
# --------------------------------------------------------------------------


def test_shipped_screening_set_is_listed_and_loads() -> None:
    assert SHIPPED_SET in list_screening_sets()
    screening_set = load_screening_set(SHIPPED_SET)
    assert screening_set.name == SHIPPED_SET
    assert len(screening_set.targets) >= 3


def test_shipped_set_records_its_licence_and_what_a_label_means() -> None:
    """A vendored dataset with no stated licence or definition is not usable."""
    screening_set = load_screening_set(SHIPPED_SET)
    assert "CC0" in screening_set.licence
    assert screening_set.source_url
    for key in ("active", "decoy", "property_matching", "not_dude"):
        assert screening_set.definitions.get(key), f"set does not define {key!r}"
    assert "NOT DUD-E" in screening_set.definitions["not_dude"]


def test_every_shipped_target_has_both_classes_and_a_receptor() -> None:
    for target in load_screening_set(SHIPPED_SET).targets:
        assert target.n_actives >= 5, target.key
        assert target.n_decoys >= target.n_actives, target.key
        assert target.pdb_id and target.native_ligand_resname, target.key
        assert target.uniprot, target.key


def test_shipped_decoys_are_property_matched_and_dissimilar() -> None:
    """The matching procedure is the whole claim; check the data obeys it."""
    screening_set = load_screening_set(SHIPPED_SET)
    tolerances = screening_set.parameters["property_tolerances"]
    max_tanimoto = screening_set.parameters["max_decoy_tanimoto_to_actives"]
    for target in screening_set.targets:
        actives = {c.ccd_id: c for c in target.compounds if c.label == 1}
        for decoy in (c for c in target.compounds if c.label == 0):
            assert decoy.properties["max_tanimoto_to_actives"] < max_tanimoto
            active = actives.get(decoy.properties["matched_active"])
            assert active is not None, decoy.compound_id
            assert abs(active.properties["mw"] - decoy.properties["mw"]) <= tolerances["mw"]
            assert (
                abs(active.properties["logp"] - decoy.properties["logp"])
                <= tolerances["logp"] + 1e-9
            )
            assert active.properties["formal_charge"] == decoy.properties["formal_charge"]


def test_no_compound_appears_on_both_sides_of_a_target() -> None:
    for target in load_screening_set(SHIPPED_SET).targets:
        actives = {c.ccd_id for c in target.compounds if c.label == 1}
        decoys = {c.ccd_id for c in target.compounds if c.label == 0}
        assert not (actives & decoys), f"{target.key}: {actives & decoys}"


def test_duplicate_compound_ids_are_rejected_at_load(tmp_path: Path) -> None:
    """Two rows with one id would make the label ambiguous — refuse to load."""
    payload = {
        "name": "dupes",
        "targets": [
            {
                "key": "t",
                "pdb_id": "1ABC",
                "compounds": [
                    {"compound_id": "X", "label": 1, "smiles": "c1ccccc1"},
                    {"compound_id": "X", "label": 0, "smiles": "CCO"},
                ],
            }
        ],
    }
    path = tmp_path / "dupes.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate compound_id"):
        load_screening_set(path)


def test_a_missing_set_names_what_is_available() -> None:
    with pytest.raises(FileNotFoundError, match="Available sets"):
        load_screening_set("no_such_set_at_all")


# --------------------------------------------------------------------------
# engine-agnostic column resolution
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "column",
    ["best_affinity", "score", "Docking_Score_kcal_mol", "consensus_score", "best_cnn_affinity"],
)
def test_score_column_is_resolved_by_name_for_any_engine(column: str) -> None:
    assert resolve_score_column(["ligand_name", column]) == column


def test_an_explicit_score_column_wins_over_the_default_order() -> None:
    columns = ["ligand_name", "best_affinity", "consensus_score"]
    assert resolve_score_column(columns) == "best_affinity"
    assert resolve_score_column(columns, "consensus_score") == "consensus_score"


def test_an_unknown_explicit_score_column_is_an_error_not_a_silent_fallback() -> None:
    with pytest.raises(ValueError, match="not in the result frame"):
        resolve_score_column(["ligand_name", "best_affinity"], "vinardo_score")


def test_a_frame_with_no_known_score_column_says_so() -> None:
    with pytest.raises(ValueError, match="No known score column"):
        resolve_score_column(["ligand_name", "mystery"])


@pytest.mark.parametrize("column", ["ligand_name", "ligand_id", "Ligand_ID", "Name"])
def test_id_column_is_resolved_by_name(column: str) -> None:
    assert resolve_id_column([column, "best_affinity"]) == column


def test_scores_are_read_from_a_frame_produced_by_an_unknown_engine() -> None:
    """A future engine's frame, with its own label, must still be read."""
    frame = pd.DataFrame(
        {
            "ligand_name": ["a", "b", "c"],
            "consensus_score": [-9.5, -4.0, float("nan")],
            "runtime_seconds": [3.0, 4.0, 5.0],
            "error": ["", "", "docking failed"],
        }
    )
    scores, seconds, errors = _scores_from_frames({"anything": frame}, score_column=None)
    assert scores == {"a": -9.5, "b": -4.0}
    assert "c" not in scores
    assert seconds["b"] == 4.0
    assert "docking failed" in errors["c"]


def test_higher_is_better_scores_are_oriented_before_the_metrics() -> None:
    """A CNN-style score where bigger is better must not invert the AUC."""
    target = _target("t", n_actives=5, n_decoys=15)
    rows = []
    for rank, compound in enumerate(
        [c for c in target.compounds if c.label == 1]
        + [c for c in target.compounds if c.label == 0]
    ):
        rows.append(
            CompoundOutcome(
                target="t",
                engine="cnn",
                compound_id=compound.compound_id,
                label=compound.label,
                status="scored",
                score=10.0 - rank * 0.1,  # actives score HIGHEST
                seconds=1.0,
            )
        )
    good = summarize_target(
        rows, target=target, engine="cnn", score_direction="higher_is_better"
    )
    bad = summarize_target(
        rows, target=target, engine="cnn", score_direction="lower_is_better"
    )
    assert good["roc_auc"] == pytest.approx(1.0)
    assert bad["roc_auc"] == pytest.approx(0.0)


def test_an_invalid_score_direction_is_rejected() -> None:
    target = _target("t", n_actives=2, n_decoys=2)
    with pytest.raises(ValueError, match="score_direction"):
        summarize_target(
            _outcomes(target), target=target, engine="vina", score_direction="sideways"
        )


# --------------------------------------------------------------------------
# summaries
# --------------------------------------------------------------------------


def test_a_perfect_screen_reports_a_perfect_auc_and_its_bedroc_baseline() -> None:
    target = _target("t", n_actives=10, n_decoys=90)
    summary = summarize_target(_outcomes(target), target=target, engine="vina")
    assert summary["roc_auc"] == pytest.approx(1.0)
    assert summary["ef_1pct"] == pytest.approx(10.0)
    assert summary["bedroc_alpha20"] == pytest.approx(1.0, abs=1e-4)
    # The baseline must travel with the metric, and must not be 0.5.
    assert summary["bedroc_random_baseline"] < 0.2


def test_unscored_compounds_are_counted_by_class_not_dropped() -> None:
    """If actives fail to prepare more often than decoys, that has to be visible."""
    target = _target("t", n_actives=10, n_decoys=90)
    failed = {f"t_A_{i}" for i in range(4)} | {"t_D_0"}
    summary = summarize_target(
        _outcomes(target, unscored=failed), target=target, engine="vina"
    )
    assert summary["n_scored"] == 95
    assert summary["n_unscored"] == 5
    assert summary["n_actives_unscored"] == 4
    assert summary["n_decoys_unscored"] == 1
    assert "t_A_0" in summary["unscored_compound_ids"]
    # The metric is over what was scored, and says so by reporting both counts.
    assert summary["n_actives_in_set"] == 10
    assert summary["n_actives_scored"] == 6


def test_a_target_with_no_scored_active_reports_not_computable_not_a_crash() -> None:
    target = _target("t", n_actives=3, n_decoys=20)
    failed = {c.compound_id for c in target.compounds if c.label == 1}
    summary = summarize_target(
        _outcomes(target, unscored=failed), target=target, engine="vina"
    )
    assert summary["metrics_computable"] is False
    assert summary["roc_auc"] is None
    assert "undefined" in summary["detail"]


def test_a_target_where_nothing_scored_at_all_is_still_summarised() -> None:
    target = _target("t", n_actives=3, n_decoys=5)
    failed = {c.compound_id for c in target.compounds}
    summary = summarize_target(
        _outcomes(target, unscored=failed), target=target, engine="vina"
    )
    assert summary["metrics_computable"] is False
    assert summary["n_scored"] == 0
    assert summary["seconds_per_compound"] is None


def test_the_ef_1pct_ceiling_is_reported_so_a_small_set_cannot_mislead() -> None:
    """EF@1% on 100 compounds can only take integer steps; publish the step."""
    target = _target("t", n_actives=10, n_decoys=90)
    summary = summarize_target(_outcomes(target), target=target, engine="vina")
    assert summary["ef_1pct_cut_size"] == 1
    assert summary["ef_1pct_ceiling"] == pytest.approx(10.0)


def test_the_across_target_rollup_names_a_target_at_chance() -> None:
    """A good mean must not hide a target below random — the roll-up says which."""
    good = _target("good", n_actives=10, n_decoys=90)
    bad = _target("bad", n_actives=10, n_decoys=90)
    screening_set = ScreeningSet(name="s", targets=[good, bad])
    outcomes = _outcomes(good) + _outcomes(bad, perfect=False)
    summary = summarize_screening(
        outcomes, screening_set=screening_set, engines=["vina"]
    )
    overall = summary["overall"]["vina"]
    assert overall["n_targets_measured"] == 2
    assert overall["best_roc_auc"] == pytest.approx(1.0)
    assert overall["worst_roc_auc"] == pytest.approx(0.0)
    assert overall["targets_below_random_auc"] == ["bad"]
    assert "no pooled across-target AUC" in overall["note"]


def test_the_rollup_skips_targets_whose_metrics_were_not_computable() -> None:
    good = _target("good", n_actives=10, n_decoys=90)
    broken = _target("broken", n_actives=3, n_decoys=10)
    screening_set = ScreeningSet(name="s", targets=[good, broken])
    outcomes = _outcomes(good) + _outcomes(
        broken, unscored={c.compound_id for c in broken.compounds if c.label == 1}
    )
    summary = summarize_screening(outcomes, screening_set=screening_set, engines=["vina"])
    assert summary["overall"]["vina"]["n_targets_measured"] == 1
    assert summary["overall"]["vina"]["n_targets_in_set"] == 2


# --------------------------------------------------------------------------
# --limit, output
# --------------------------------------------------------------------------


def test_a_limited_run_keeps_actives_so_a_metric_is_still_possible() -> None:
    """A naive head() could take only decoys and leave nothing to measure."""
    target = _target("t", n_actives=20, n_decoys=480)
    kept = _select_compounds(target, 40)
    assert len(kept) == 40
    assert sum(1 for c in kept if c.label == 1) == 20
    assert sum(1 for c in kept if c.label == 0) == 20


def test_a_limit_smaller_than_the_actives_still_keeps_some_of_each() -> None:
    target = _target("t", n_actives=20, n_decoys=480)
    kept = _select_compounds(target, 4)
    assert len(kept) == 4
    assert sum(1 for c in kept if c.label == 1) >= 1
    assert sum(1 for c in kept if c.label == 0) >= 1


def test_no_limit_keeps_the_whole_library() -> None:
    target = _target("t", n_actives=5, n_decoys=10)
    assert len(_select_compounds(target, None)) == 15
    assert len(_select_compounds(target, 999)) == 15


def test_csv_has_one_row_per_compound_including_the_unscored_ones() -> None:
    target = _target("t", n_actives=2, n_decoys=3)
    outcomes = _outcomes(target, unscored={"t_D_2"})
    payload = {"outcomes": [o.as_dict() for o in outcomes]}
    lines = outcomes_to_csv(payload).strip().splitlines()
    assert len(lines) == 6  # header + 5 compounds
    assert lines[0].startswith("target,engine,compound_id")
    assert any(",not_scored," in line for line in lines)


def test_the_markdown_report_marks_a_cut_down_run_as_unpublishable(tmp_path: Path) -> None:
    target = _target("t", n_actives=5, n_decoys=15)
    screening_set = ScreeningSet(name="s", targets=[target])
    outcomes = _outcomes(target)
    payload = {
        "screening_set": screening_set.as_dict(),
        "settings": {"engines": ["vina"], "compounds_per_target_limit": 20},
        "outcomes": [o.as_dict() for o in outcomes],
        "summary": summarize_screening(
            outcomes, screening_set=screening_set, engines=["vina"]
        ),
    }
    report = render_markdown_report(payload)
    assert "Cut-down run" in report
    assert "Not a publishable number" in report

    paths = write_screening_outputs(payload, tmp_path / "out")
    for key in ("json", "csv", "markdown"):
        assert Path(paths[key]).is_file()
    assert json.loads(Path(paths["json"]).read_text(encoding="utf-8"))["settings"]


def test_the_report_lists_targets_that_failed_outright() -> None:
    target = _target("t", n_actives=2, n_decoys=2)
    payload = {
        "screening_set": ScreeningSet(name="s", targets=[target]).as_dict(),
        "settings": {"engines": ["vina"]},
        "outcomes": [],
        "summary": {"per_target": [], "overall": {}},
        "target_failures": [
            {"target": "t", "engine": "vina", "error": "receptor download failed"}
        ],
    }
    report = render_markdown_report(payload)
    assert "failed outright" in report
    assert "receptor download failed" in report


def test_outcome_scored_flag_rejects_nan() -> None:
    row = CompoundOutcome(
        target="t", engine="vina", compound_id="x", label=1, status="scored",
        score=float("nan"),
    )
    assert row.scored is False
    assert math.isnan(row.score)


# --------------------------------------------------------------------------
# chunking (the 128 KiB argv limit)
# --------------------------------------------------------------------------


def test_default_chunk_size_follows_the_products_own_batch_constant() -> None:
    """The benchmark must not invent its own number for a product limit."""
    from docking_pro.batch.queue_runner import BATCH_CHUNK_SIZE
    from docking_pro.validation.screening_power import _default_chunk_size

    assert _default_chunk_size() == BATCH_CHUNK_SIZE


@pytest.fixture
def isolated_root(tmp_path, monkeypatch):
    """Run the harness under a throwaway DOCKING_PRO_ROOT.

    ``run_screening_benchmark`` writes a config next to the workspace root and
    seeds a config template under it. Without this the tests drop both into the
    repository checkout, so a test run leaves ``config.yaml`` in ``git status``.
    The root is deliberately left empty so ``_ensure_config_template`` has to do
    its job.
    """
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    yield tmp_path
    get_project_root.cache_clear()
    clear_paths_cache()


def test_chunk_size_must_be_at_least_one(isolated_root) -> None:
    from docking_pro.validation.screening_power import run_screening_benchmark

    screening_set = ScreeningSet(name="s", targets=[_target("t", 2, 2)])
    with pytest.raises(ValueError, match="chunk_size"):
        run_screening_benchmark(screening_set, chunk_size=0)


def test_a_library_is_split_into_chunks_no_larger_than_the_limit(isolated_root, monkeypatch) -> None:
    """Every run_pipeline call must stay under the size that breaks execve."""
    import docking_pro.validation.screening_power as module

    target = _target("t", n_actives=20, n_decoys=480)
    screening_set = ScreeningSet(name="s", targets=[target])
    seen: list[int] = []

    def fake_run_pipeline(*, config_path, **_kwargs):
        import yaml

        config = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
        names = list(config["ligands"])
        seen.append(len(names))
        return {
            "t": pd.DataFrame(
                {"ligand_name": names, "best_affinity": [-7.0] * len(names)}
            )
        }

    monkeypatch.setattr(
        "docking_pro.pipeline.orchestrator.run_pipeline", fake_run_pipeline
    )
    monkeypatch.setattr(
        "docking_pro.workflow.run_manager.snapshot_environment_versions", lambda: {}
    )

    payload = module.run_screening_benchmark(screening_set, chunk_size=50)

    assert seen, "run_pipeline was never called"
    assert max(seen) <= 50
    assert sum(seen) == 500
    assert payload["settings"]["chunk_size"] == 50
    assert (isolated_root / "config" / "default.yaml").is_file(), (
        "the harness must seed its own config template, not require one"
    )
    note = payload["settings"]["chunk_size_note"]
    # The note has to say where the size came from and why chunking is there,
    # so a reader of the results file does not have to guess at either.
    assert "BATCH_CHUNK_SIZE" in note
    assert "progress" in note
    assert "argv" in note

    summary = payload["summary"]["per_target"][0]
    assert summary["n_scored"] == 500
    assert summary["n_unscored"] == 0


def test_one_failing_chunk_does_not_lose_the_rest_of_the_target(isolated_root, monkeypatch) -> None:
    """A mid-library failure costs those compounds, not the whole measurement."""
    import docking_pro.validation.screening_power as module

    target = _target("t", n_actives=20, n_decoys=80)
    screening_set = ScreeningSet(name="s", targets=[target])
    calls = {"n": 0}

    def flaky_run_pipeline(*, config_path, **_kwargs):
        import yaml

        calls["n"] += 1
        config = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
        names = list(config["ligands"])
        if calls["n"] == 2:
            raise OSError(7, "Argument list too long")
        return {
            "t": pd.DataFrame(
                {"ligand_name": names, "best_affinity": [-7.0] * len(names)}
            )
        }

    monkeypatch.setattr(
        "docking_pro.pipeline.orchestrator.run_pipeline", flaky_run_pipeline
    )
    monkeypatch.setattr(
        "docking_pro.workflow.run_manager.snapshot_environment_versions", lambda: {}
    )

    payload = module.run_screening_benchmark(screening_set, chunk_size=50)
    summary = payload["summary"]["per_target"][0]
    assert summary["n_scored"] == 50
    assert summary["n_unscored"] == 50
    failures = payload["target_failures"]
    assert failures and failures[0]["partial"] is True
    assert "Argument list too long" in failures[0]["error"]


def test_a_licence_refusal_stops_instead_of_repeating_on_every_chunk(isolated_root, monkeypatch) -> None:
    import docking_pro.validation.screening_power as module

    target = _target("t", n_actives=10, n_decoys=190)
    screening_set = ScreeningSet(name="s", targets=[target])
    calls = {"n": 0}

    def refusing_run_pipeline(**_kwargs):
        calls["n"] += 1
        raise PermissionError("Monthly job limit reached (100/100 jobs this UTC month).")

    monkeypatch.setattr(
        "docking_pro.pipeline.orchestrator.run_pipeline", refusing_run_pipeline
    )
    monkeypatch.setattr(
        "docking_pro.workflow.run_manager.snapshot_environment_versions", lambda: {}
    )

    payload = module.run_screening_benchmark(screening_set, chunk_size=50)
    assert calls["n"] == 1, "a quota refusal was retried on every chunk"
    assert payload["target_failures"][0]["error"].startswith("Monthly job limit")
    summary = payload["summary"]["per_target"][0]
    assert summary["metrics_computable"] is False


# --------------------------------------------------------------------------
# The shipped set must hold to the matching rules it claims
# --------------------------------------------------------------------------


def test_the_shipped_set_obeys_its_own_property_matching_rules() -> None:
    """Re-derive the matching from the SMILES and check every decoy.

    This is the claim the whole enrichment number rests on. Unmatched decoys
    are trivially separable on size and greasiness alone, so a set that
    quietly drifted out of its windows would report a flattering AUC that
    measured nothing but molecular weight. The set file states the windows;
    this recomputes them from scratch rather than trusting the builder that
    wrote the file.

    Property-matching also cuts the other way: a 'decoy' that is a near-copy
    of an active may well be a real binder, and counting it as a negative
    deflates the number. Hence the Tanimoto floor as well.
    """
    rdkit_chem = pytest.importorskip("rdkit.Chem")
    from rdkit import DataStructs, RDLogger
    from rdkit.Chem import Crippen, Descriptors, rdFingerprintGenerator, rdMolDescriptors

    RDLogger.DisableLog("rdApp.*")
    screening_set = load_screening_set("pdb_ccd_screen_v1")
    generator = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)

    # The windows the set file claims, and the decoy-similarity ceiling.
    max_mw, max_logp, max_rot, max_hbd, max_hba, max_tanimoto = 25.0, 1.0, 2, 1, 2, 0.35

    def profile(smiles: str):
        mol = rdkit_chem.MolFromSmiles(smiles)
        assert mol is not None, f"the set ships a SMILES RDKit cannot parse: {smiles}"
        return mol, (
            Descriptors.MolWt(mol),
            Crippen.MolLogP(mol),
            rdMolDescriptors.CalcNumRotatableBonds(mol),
            rdMolDescriptors.CalcNumHBD(mol),
            rdMolDescriptors.CalcNumHBA(mol),
            rdkit_chem.GetFormalCharge(mol),
        )

    for target in screening_set.targets:
        actives, decoys = [], []
        for compound in target.compounds:
            bucket = actives if compound.label == 1 else decoys
            bucket.append((compound.compound_id, profile(compound.smiles)))

        assert actives and decoys, f"{target.key} needs both actives and decoys"
        active_fingerprints = [
            generator.GetFingerprint(mol) for _, (mol, _) in actives
        ]
        active_properties = [props for _, (_, props) in actives]

        unmatched, too_similar = [], []
        for compound_id, (mol, props) in decoys:
            matches_an_active = any(
                abs(props[0] - ref[0]) <= max_mw
                and abs(props[1] - ref[1]) <= max_logp
                and abs(props[2] - ref[2]) <= max_rot
                and abs(props[3] - ref[3]) <= max_hbd
                and abs(props[4] - ref[4]) <= max_hba
                and props[5] == ref[5]
                for ref in active_properties
            )
            if not matches_an_active:
                unmatched.append(compound_id)
            similarity = max(
                DataStructs.BulkTanimotoSimilarity(
                    generator.GetFingerprint(mol), active_fingerprints
                )
            )
            if similarity >= max_tanimoto:
                too_similar.append((compound_id, round(similarity, 3)))

        assert not unmatched, (
            f"{target.key}: {len(unmatched)} decoys match no active on properties "
            f"(first few: {unmatched[:5]}) — the enrichment would be inflated"
        )
        assert not too_similar, (
            f"{target.key}: {len(too_similar)} decoys are ECFP4-similar to an active "
            f"(first few: {too_similar[:5]}) — they may be real binders"
        )


def test_a_workspace_root_that_does_not_exist_is_an_error_not_a_new_tree(
    tmp_path, monkeypatch
) -> None:
    """A wrong DOCKING_PRO_ROOT must not be papered over with fresh directories.

    A Windows path that reaches a POSIX tool unconverted, or a plain typo,
    used to produce a tree of empty directories at the bad location and a
    benchmark that ran into the void. One legible error is better.
    """
    from docking_pro.validation.screening_power import _ensure_config_template

    missing = tmp_path / "not-created"
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(missing))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    try:
        with pytest.raises(FileNotFoundError, match="DOCKING_PRO_ROOT"):
            _ensure_config_template()
        assert not missing.exists(), "a bad root must not be created"
    finally:
        get_project_root.cache_clear()
        clear_paths_cache()


# --------------------------------------------------------------------------
# Throughput spread
# --------------------------------------------------------------------------


def test_throughput_spread_reports_the_range_and_points_at_the_evidence() -> None:
    """The spread must be reported, with the reader pointed at what settles it.

    This assertion used to require the note to name no cause at all, which was
    right while nothing had been measured. The first full run measured it:
    per-chunk throughput tracks the chunk's mean heavy-atom count at r = +0.92,
    and effective_workers held steady at about 0.6 throughout, so the run's own
    parallelism did not vary and cannot be the explanation. The note now says
    that, and tells the reader which field to check rather than leaving them to
    pick a cause by instinct.
    """
    from docking_pro.validation.screening_power import _throughput_spread

    timings = [
        {"seconds_per_compound": 11.5, "effective_workers": 6.8},
        {"seconds_per_compound": 63.7, "effective_workers": 1.4},
        {"seconds_per_compound": 24.0, "effective_workers": 4.1},
    ]
    spread = _throughput_spread(timings)
    assert spread is not None
    assert spread["min_seconds_per_compound"] == 11.5
    assert spread["max_seconds_per_compound"] == 63.7
    assert spread["median_seconds_per_compound"] == 24.0
    assert spread["spread_factor"] == round(63.7 / 11.5, 2)
    assert spread["min_effective_workers"] == 1.4
    assert spread["max_effective_workers"] == 6.8
    note = spread["note"].lower()
    # Names the dominant cause, which is measured, ...
    assert "size and flexibility" in note
    # ... points at the field that rules the other one in or out, ...
    assert "effective_workers" in note
    # ... and still refuses to let a mean stand in for the range.
    assert "never as a single mean" in note


def test_throughput_spread_is_absent_rather_than_fabricated_from_one_chunk() -> None:
    """One chunk is not a spread, and a limit run has nothing to compare."""
    from docking_pro.validation.screening_power import _throughput_spread

    assert _throughput_spread(None) is None
    assert _throughput_spread([]) is None
    assert _throughput_spread([{"seconds_per_compound": 12.0}]) is None


def test_throughput_spread_ignores_chunks_that_scored_nothing() -> None:
    """A failed chunk has no rate; it must not become a zero that skews the range."""
    from docking_pro.validation.screening_power import _throughput_spread

    spread = _throughput_spread(
        [
            {"seconds_per_compound": 20.0, "effective_workers": 5.0},
            {"seconds_per_compound": None, "effective_workers": None},
            {"seconds_per_compound": 30.0, "effective_workers": 3.0},
        ]
    )
    assert spread is not None
    assert spread["n_chunks"] == 2
    assert spread["min_seconds_per_compound"] == 20.0
    assert spread["max_seconds_per_compound"] == 30.0


# --------------------------------------------------------------------------
# which toolchain actually prepared each receptor
# --------------------------------------------------------------------------


def _write_prep_sidecar(root, pdb_id: str, tool: str) -> None:
    directory = root / "pdbqt_receptors"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"ca2_{pdb_id}_allchains_protonated.prep_tool.json").write_text(
        json.dumps(
            {
                "tool": tool,
                "heterogens_stripped": ["F2B"],
                "preparation": {
                    "ions_kept": ["HG", "ZN"],
                    "ions_removed": [],
                    "cofactors_removed": ["F2B"],
                    "waters_removed": 83,
                },
            }
        ),
        encoding="utf-8",
    )


def test_the_tool_that_prepared_a_receptor_is_read_from_its_own_sidecar(
    isolated_root,
) -> None:
    """Meeko cannot type every element; when it fails the pipeline uses ADFR.

    That happened for real: 1G52 carries mercury, Meeko raised on the covalent
    radius, and ca2 alone was prepared by ADFR while the other two targets were
    prepared by Meeko. A cross-target enrichment table that does not say so is
    inviting the reader to compare two toolchains as if they were one.
    """
    target = ScreeningTarget(key="ca2", pdb_id="1G52")
    assert _receptor_prep_record(target) is None, (
        "with no sidecar on disk the harness must report nothing, not guess a tool"
    )

    _write_prep_sidecar(isolated_root, "1G52", "adfr")
    record = _receptor_prep_record(target)

    assert record is not None
    assert record["tool"] == "adfr"
    assert record["heterogens_stripped"] == ["F2B"]
    # The catalytic zinc of a zinc metalloenzyme is not an incidental detail.
    assert "ZN" in record["ions_kept"]


def test_the_prep_record_reaches_the_per_target_summary(isolated_root) -> None:
    """It has to be in the results file, not only in a log line nobody reads."""
    _write_prep_sidecar(isolated_root, "1G52", "adfr")
    target = ScreeningTarget(key="ca2", pdb_id="1G52")
    outcomes = [
        CompoundOutcome(
            target="ca2",
            engine="vina",
            compound_id=f"c{i}",
            label=1 if i < 3 else 0,
            status="scored",
            score=-9.0 + i,
        )
        for i in range(10)
    ]

    summary = summarize_target(
        outcomes,
        target=target,
        engine="vina",
        receptor_prep=_receptor_prep_record(target),
    )

    assert summary["receptor_prep"]["tool"] == "adfr"


# --------------------------------------------------------------------------
# a runtime longer than the window it was measured in
# --------------------------------------------------------------------------


def test_a_runtime_longer_than_its_own_chunk_is_rejected_as_a_clock_artefact() -> None:
    """The real case, with the real numbers.

    The host slept for eleven and a half hours during cdk2 chunk 6. The
    pipeline times a compound on a clock that keeps running through a VM
    suspend; the harness times a chunk with time.monotonic(), which does not.
    So one ligand came back claiming 41 583 s inside a chunk the harness
    measured at 1 198 s. No number of cores makes that possible: the chunk's
    elapsed time is the whole window.
    """
    chunk_seconds = {
        "cdk2_D_YZV": 41583.04,
        "cdk2_D_4QB": 49.91,
        "cdk2_D_C24": 47.71,
    }

    bad = _implausible_runtimes(chunk_seconds, 1198.0)

    assert set(bad) == {"cdk2_D_YZV"}
    assert _implausible_runtimes(chunk_seconds, 50000.0) == {}, (
        "a long chunk makes the same runtime possible; the test is relative"
    )
    assert _implausible_runtimes(chunk_seconds, 0.0) == {}, (
        "with no measured window there is nothing to judge against"
    )


def test_an_implausible_runtime_is_excluded_from_the_rate_but_still_reported() -> None:
    """Excluded from the aggregate, never deleted from the record.

    An eleven-hour artefact left in the numerator turns cdk2's 14 s a compound
    into 100 s. Silently dropping it instead would leave no trace that the
    machine had slept at all.
    """
    target = _target("t", n_actives=2, n_decoys=3)
    outcomes = []
    for index, compound in enumerate(target.compounds):
        outcomes.append(
            CompoundOutcome(
                target="t",
                engine="vina",
                compound_id=compound.compound_id,
                label=compound.label,
                status="scored",
                score=-9.0 + index,
                seconds=41583.0 if index == 0 else 10.0,
                seconds_implausible=index == 0,
            )
        )

    summary = summarize_target(outcomes, target=target, engine="vina")

    assert summary["engine_seconds"] == 40.0
    assert summary["seconds_per_compound"] == 10.0
    assert summary["n_runtimes_excluded_as_implausible"] == 1
    assert summary["implausible_runtime_compound_ids"] == [
        target.compounds[0].compound_id
    ]
    # The raw figure survives on the outcome itself.
    assert outcomes[0].as_dict()["seconds"] == 41583.0
    assert outcomes[0].as_dict()["seconds_implausible"] is True


def test_enrichment_is_untouched_by_a_timing_artefact() -> None:
    """Scores do not come from the clock, so the metrics must not move."""
    target = _target("t", n_actives=5, n_decoys=15)
    clean = _outcomes(target)
    dirty = [
        CompoundOutcome(
            target=o.target,
            engine=o.engine,
            compound_id=o.compound_id,
            label=o.label,
            status=o.status,
            score=o.score,
            seconds=99999.0 if i == 0 else o.seconds,
            seconds_implausible=i == 0,
        )
        for i, o in enumerate(clean)
    ]

    before = summarize_target(clean, target=target, engine="vina")
    after = summarize_target(dirty, target=target, engine="vina")

    assert before["roc_auc"] == after["roc_auc"]
    assert before["ef_1pct"] == after["ef_1pct"]
    assert before["bedroc_alpha20"] == after["bedroc_alpha20"]


# --------------------------------------------------------------------------
# the licensed feature the metrics depend on
# --------------------------------------------------------------------------


def test_the_benchmark_refuses_up_front_without_the_enrichment_pack(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """And refuses BEFORE docking, not after.

    The metrics come from build_benchmark_report, which needs
    Feature.BENCHMARK_PACK. On an academic tier that gate used to fire at the
    summarise step -- roughly 24 hours into a full run, with every pose already
    computed and thrown away. The check now runs first.
    """
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")

    with pytest.raises(PermissionError) as caught:
        require_benchmark_pack()

    message = str(caught.value)
    # DOCKING_PRO_TIER grants nothing since the licence hardening; the remedy
    # the message names is the signed key.
    assert "DOCKING_PRO_LICENSE_KEY" in message, "the message must name the variable to set"
    assert "before any docking" in message


def test_the_preflight_runs_before_a_single_compound_is_docked(
    isolated_root, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The guarantee is about ordering, so assert the ordering."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    called: list[str] = []

    def fail_if_called(**_kwargs):
        called.append("run_pipeline")
        raise AssertionError("docking started despite a missing feature")

    monkeypatch.setattr(
        "docking_pro.pipeline.orchestrator.run_pipeline", fail_if_called
    )

    import docking_pro.validation.screening_power as module

    target = _target("t", n_actives=2, n_decoys=3)
    screening_set = ScreeningSet(name="s", targets=[target])

    with pytest.raises(PermissionError):
        module.run_screening_benchmark(screening_set, engines=["vina"])

    assert called == [], "nothing may be docked before the feature check passes"


def test_summarize_target_itself_refuses_on_an_academic_tier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pin the contract at the gate, not only at the preflight.

    The preflight protects anyone who enters through
    ``run_screening_benchmark``. ``summarize_target`` is reachable without it --
    the publisher and any future caller can hold outcomes and ask for a summary
    -- and it is the function that actually crosses the
    ``Feature.BENCHMARK_PACK`` boundary, because it computes its metrics with
    the product's own ``build_benchmark_report``.

    So the intended academic behaviour is asserted here directly: a refusal,
    with a message, and NOT a quietly degraded number. A metric that silently
    becomes None or zero on an unlicensed tier would be far worse than an error,
    because it would be published.
    """
    target = _target("t", n_actives=5, n_decoys=15)
    outcomes = _outcomes(target)

    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    with pytest.raises(PermissionError) as caught:
        summarize_target(outcomes, target=target, engine="vina")
    assert "BENCHMARK_PACK" in str(caught.value)

    # And the same call succeeds once the feature is there, so the test is
    # pinning the gate rather than a broken summariser.
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    summary = summarize_target(outcomes, target=target, engine="vina")
    assert summary["roc_auc"] is not None
