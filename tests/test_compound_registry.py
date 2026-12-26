"""Compound registry: identity, the append-only decision log, aggregation,
the upload-time "seen before" signal, backfill, export and the tier split."""

from __future__ import annotations

import sqlite3

import pytest

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
ASPIRIN_KEKULE = "CC(=O)OC1=CC=CC=C1C(=O)O"
ASPIRIN_REORDERED = "O=C(O)c1ccccc1OC(C)=O"
ASPIRIN_SODIUM_SALT = "CC(=O)Oc1ccccc1C(=O)[O-].[Na+]"
L_ALANINE = "C[C@@H](N)C(=O)O"
D_ALANINE = "C[C@H](N)C(=O)O"
CAFFEINE = "Cn1cnc2c1c(=O)n(C)c(=O)n2C"


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "workspaces" / "demo").mkdir(parents=True, exist_ok=True)
    yield "demo", tmp_path
    get_project_root.cache_clear()
    clear_paths_cache()


# --------------------------------------------------------------------------
# Identity
# --------------------------------------------------------------------------


def test_same_compound_written_four_ways_registers_once(station):
    station_id, _ = station
    from docking_pro.registry.store import record_observation, search_compounds

    for index, smiles in enumerate(
        (ASPIRIN, ASPIRIN_KEKULE, ASPIRIN_REORDERED, ASPIRIN_SODIUM_SALT)
    ):
        record_observation(
            station_id,
            smiles=smiles,
            run_id=f"run-{index}",
            target="COX1",
            ligand_name=f"lig{index}",
            score=-7.0 - index,
        )

    found = search_compounds(station_id)
    assert found["total"] == 1
    row = found["compounds"][0]
    assert row["run_count"] == 4
    assert row["best_score"] == pytest.approx(-10.0)


def test_salt_form_records_the_normalisation_it_applied(station):
    from docking_pro.registry.identity import (
        NORMALISATION_BASE,
        NORMALISATION_DESALTED,
        compound_identity,
    )

    plain = compound_identity(ASPIRIN)
    salt = compound_identity(ASPIRIN_SODIUM_SALT)
    assert plain.inchikey == salt.inchikey
    assert plain.normalisation == NORMALISATION_BASE
    assert salt.normalisation == NORMALISATION_DESALTED
    assert salt.desalted is True


def test_stereoisomers_are_separate_compounds_that_share_a_skeleton(station):
    station_id, _ = station
    from docking_pro.registry.store import compound_detail, record_observation, search_compounds
    from docking_pro.registry.identity import compound_identity

    left = compound_identity(L_ALANINE)
    right = compound_identity(D_ALANINE)
    assert left.inchikey != right.inchikey
    assert left.skeleton == right.skeleton

    for identity, name in ((left, "L-Ala"), (right, "D-Ala")):
        record_observation(
            station_id, identity=identity, run_id="run-1", target="T", ligand_name=name, score=-5.0
        )

    assert search_compounds(station_id)["total"] == 2
    detail = compound_detail(station_id, left.inchikey)
    assert [item["inchikey"] for item in detail["related_by_skeleton"]] == [right.inchikey]


def test_unparseable_smiles_is_refused_rather_than_guessed(station):
    from docking_pro.registry.identity import CompoundIdentityError, compound_identity

    with pytest.raises(CompoundIdentityError):
        compound_identity("not a molecule (((")
    with pytest.raises(CompoundIdentityError):
        compound_identity("")


# --------------------------------------------------------------------------
# Decisions: append-only
# --------------------------------------------------------------------------


def test_a_second_decision_does_not_destroy_the_first(station):
    station_id, _ = station
    from docking_pro.registry.identity import compound_identity
    from docking_pro.registry.store import add_decision, decision_history, register_compound

    key = register_compound(station_id, ASPIRIN).inchikey
    add_decision(
        station_id, key, state="shortlisted", reason="clean pose", decided_by="march@lab.test"
    )
    add_decision(
        station_id, key, state="rejected", reason="PAINS alert", decided_by="april@lab.test"
    )
    add_decision(station_id, key, state="ordered", reason="re-reviewed", decided_by="may@lab.test")

    history = decision_history(station_id, key)
    assert [entry["state"] for entry in history] == ["shortlisted", "rejected", "ordered"]
    assert [entry["reason"] for entry in history] == ["clean pose", "PAINS alert", "re-reviewed"]
    assert [entry["decided_by"] for entry in history] == [
        "march@lab.test",
        "april@lab.test",
        "may@lab.test",
    ]
    # ids ascend, so "in order" is a property of the log, not of the query only
    assert [entry["id"] for entry in history] == sorted(entry["id"] for entry in history)


def test_the_decision_log_refuses_update_and_delete_in_sql(station):
    station_id, _ = station
    from docking_pro.db.workspace_db import station_registry_connection
    from docking_pro.registry.store import add_decision, register_compound

    key = register_compound(station_id, ASPIRIN).inchikey
    add_decision(station_id, key, state="rejected", reason="too greasy", decided_by="a@b.c")

    with station_registry_connection(station_id) as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE decisions SET reason = 'nicer reason'")
    with station_registry_connection(station_id) as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM decisions")
    with station_registry_connection(station_id) as conn:
        rows = conn.execute("SELECT reason FROM decisions").fetchall()
    assert [row["reason"] for row in rows] == ["too greasy"]


def test_current_decision_is_the_latest_appended_one(station):
    station_id, _ = station
    from docking_pro.registry.store import add_decision, compound_detail, register_compound

    key = register_compound(station_id, ASPIRIN).inchikey
    add_decision(station_id, key, state="shortlisted", decided_by="a@b.c")
    add_decision(station_id, key, state="rejected", reason="off-target", decided_by="a@b.c")
    detail = compound_detail(station_id, key)
    assert detail["current_decision"]["state"] == "rejected"
    assert len(detail["decision_history"]) == 2


def test_a_compound_with_no_decision_reads_as_untriaged(station):
    station_id, _ = station
    from docking_pro.registry.store import compound_detail, register_compound

    key = register_compound(station_id, CAFFEINE).inchikey
    assert compound_detail(station_id, key)["current_decision"]["state"] == "untriaged"


def test_bulk_decision_applies_to_a_whole_selection(station):
    station_id, _ = station
    from docking_pro.registry.store import add_decisions, register_compound, search_compounds

    keys = [register_compound(station_id, smiles).inchikey for smiles in (ASPIRIN, CAFFEINE)]
    written = add_decisions(
        station_id, keys, state="shortlisted", reason="assay batch 3", decided_by="a@b.c"
    )
    assert len(written) == 2
    states = {
        row["inchikey"]: row["current_decision"]["state"]
        for row in search_compounds(station_id)["compounds"]
    }
    assert set(states.values()) == {"shortlisted"}


def test_bulk_decision_is_all_or_nothing(station):
    station_id, _ = station
    from docking_pro.registry.store import (
        RegistryError,
        add_decisions,
        decision_history,
        register_compound,
    )

    known = register_compound(station_id, ASPIRIN).inchikey
    with pytest.raises(RegistryError):
        add_decisions(
            station_id,
            [known, "ZZZZZZZZZZZZZZ-ZZZZZZZZZZ-Z"],
            state="shortlisted",
            decided_by="a@b.c",
        )
    assert decision_history(station_id, known) == []


def test_decision_needs_a_known_state_and_an_author(station):
    station_id, _ = station
    from docking_pro.registry.store import RegistryError, add_decision, register_compound

    key = register_compound(station_id, ASPIRIN).inchikey
    with pytest.raises(RegistryError):
        add_decision(station_id, key, state="maybe", decided_by="a@b.c")
    with pytest.raises(RegistryError):
        add_decision(station_id, key, state="shortlisted", decided_by="  ")


# --------------------------------------------------------------------------
# Cross-run aggregation
# --------------------------------------------------------------------------


def test_best_per_target_across_three_runs_and_two_targets(station):
    station_id, _ = station
    from docking_pro.registry.store import compound_detail, record_observation
    from docking_pro.registry.identity import compound_identity

    key = compound_identity(ASPIRIN).inchikey
    observations = [
        ("run-1", "COX1", -7.1),
        ("run-2", "COX1", -8.4),  # best for COX1
        ("run-2", "COX2", -6.0),
        ("run-3", "COX1", -7.9),
        ("run-3", "COX2", -6.8),  # best for COX2
    ]
    for run_id, target, score in observations:
        record_observation(
            station_id,
            smiles=ASPIRIN,
            run_id=run_id,
            target=target,
            ligand_name="asp",
            score=score,
        )

    detail = compound_detail(station_id, key)
    assert detail["run_count"] == 3
    best = {row["target"]: row for row in detail["best_per_target"]}
    assert best["COX1"]["best_score"] == pytest.approx(-8.4)
    assert best["COX1"]["run_id"] == "run-2"
    assert best["COX2"]["best_score"] == pytest.approx(-6.8)
    assert best["COX2"]["run_id"] == "run-3"


def test_search_finds_a_compound_by_smiles_inchikey_skeleton_and_ligand_id(station):
    station_id, _ = station
    from docking_pro.registry.identity import compound_identity
    from docking_pro.registry.store import record_observation, search_compounds

    identity = compound_identity(ASPIRIN)
    record_observation(
        station_id, smiles=ASPIRIN, run_id="run-1", target="COX1", ligand_name="ASP-001", score=-7.0
    )
    record_observation(
        station_id, smiles=CAFFEINE, run_id="run-1", target="COX1", ligand_name="CAF-001", score=-5.0
    )

    # a differently written SMILES still finds it: search normalises first
    by_smiles = search_compounds(station_id, ASPIRIN_SODIUM_SALT)
    assert by_smiles["matched_as"] == "smiles"
    assert [row["inchikey"] for row in by_smiles["compounds"]] == [identity.inchikey]

    assert search_compounds(station_id, identity.inchikey)["total"] == 1
    by_skeleton = search_compounds(station_id, identity.skeleton)
    assert by_skeleton["matched_as"] == "skeleton"
    assert by_skeleton["total"] == 1
    by_id = search_compounds(station_id, "ASP-001")
    assert by_id["matched_as"] == "text"
    assert [row["inchikey"] for row in by_id["compounds"]] == [identity.inchikey]


def test_a_ligand_id_rdkit_reads_as_a_molecule_still_finds_its_compound(station):
    """``C1`` is a valid-looking SMILES fragment and a plausible ligand id.

    Keying it and finding nothing used to mean "no such compound"; now the
    search falls back to matching it as text, so the chemist's own id works.
    """
    station_id, _ = station
    from docking_pro.registry.identity import compound_identity
    from docking_pro.registry.store import record_observation, search_compounds

    record_observation(
        station_id, smiles=ASPIRIN, run_id="run-1", target="COX1", ligand_name="N1", score=-7.0
    )
    found = search_compounds(station_id, "N1")
    assert found["matched_as"] == "text"
    assert [row["inchikey"] for row in found["compounds"]] == [
        compound_identity(ASPIRIN).inchikey
    ]


def test_first_seen_is_never_rewritten_by_a_later_sighting(station):
    station_id, _ = station
    from docking_pro.db.workspace_db import station_registry_connection
    from docking_pro.registry.store import record_observation

    record_observation(station_id, smiles=ASPIRIN, run_id="run-1", target="T", score=-7.0)
    with station_registry_connection(station_id) as conn:
        first = conn.execute("SELECT first_seen_at FROM compounds").fetchone()["first_seen_at"]
    record_observation(station_id, smiles=ASPIRIN, run_id="run-2", target="T", score=-8.0)
    with station_registry_connection(station_id) as conn:
        again = conn.execute("SELECT first_seen_at FROM compounds").fetchone()["first_seen_at"]
    assert again == first


# --------------------------------------------------------------------------
# "Seen before" at upload time
# --------------------------------------------------------------------------


def test_seen_before_fires_on_a_repeat_and_stays_silent_on_a_novel_ligand(station):
    station_id, _ = station
    from docking_pro.registry.identity import compound_identity
    from docking_pro.registry.store import add_decision, record_observation, seen_before

    record_observation(
        station_id, smiles=ASPIRIN, run_id="run-1", target="COX1", ligand_name="asp", score=-8.4
    )
    add_decision(
        station_id,
        compound_identity(ASPIRIN).inchikey,
        state="rejected",
        reason="hydrolyses in buffer",
        decided_by="march@lab.test",
    )

    # the same compound, pasted as its salt and kekulised — still recognised
    repeat = seen_before(station_id, ASPIRIN_SODIUM_SALT)
    assert repeat["known"] is True
    assert repeat["previous_best_score"] == pytest.approx(-8.4)
    assert repeat["previous_decision"]["state"] == "rejected"
    assert repeat["previous_decision"]["reason"] == "hydrolyses in buffer"
    assert repeat["run_count"] == 1

    novel = seen_before(station_id, CAFFEINE)
    assert novel["known"] is False
    assert not novel.get("related_by_skeleton")


def test_seen_before_flags_a_stereoisomer_as_related_not_identical(station):
    station_id, _ = station
    from docking_pro.registry.store import record_observation, seen_before

    record_observation(
        station_id, smiles=L_ALANINE, run_id="run-1", target="T", ligand_name="L", score=-4.0
    )
    answer = seen_before(station_id, D_ALANINE)
    assert answer["known"] is False
    assert [row["inchikey"] for row in answer["related_by_skeleton"]]


def test_seen_before_never_raises_on_junk_or_an_empty_registry(station):
    station_id, _ = station
    from docking_pro.registry.store import seen_before

    # No registry file at all yet.
    assert seen_before(station_id, ASPIRIN)["known"] is False
    junk = seen_before(station_id, "not a molecule (((")
    assert junk["known"] is False
    assert junk["reason"]


def test_seen_before_batch_keeps_the_paste_order_and_counts_hits(station):
    station_id, _ = station
    from docking_pro.registry.store import record_observation, seen_before_batch

    record_observation(station_id, smiles=ASPIRIN, run_id="run-1", target="T", score=-8.0)
    result = seen_before_batch(
        station_id, {"LIG1": CAFFEINE, "LIG2": ASPIRIN_KEKULE, "LIG3": "junk((("}
    )
    assert [entry["ligand_name"] for entry in result["checked"]] == ["LIG1", "LIG2", "LIG3"]
    assert result["known_count"] == 1


# --------------------------------------------------------------------------
# Export
# --------------------------------------------------------------------------


def test_registry_csv_carries_the_identity_caveat_and_the_rows(station):
    station_id, _ = station
    from docking_pro.registry.export import registry_csv_bytes
    from docking_pro.registry.store import add_decision, record_observation
    from docking_pro.registry.identity import compound_identity

    record_observation(
        station_id, smiles=ASPIRIN, run_id="run-1", target="COX1", ligand_name="ASP-001", score=-8.4
    )
    add_decision(
        station_id,
        compound_identity(ASPIRIN).inchikey,
        state="shortlisted",
        reason="order it",
        decided_by="a@b.c",
    )
    text = registry_csv_bytes(station_id).decode("utf-8")
    assert "not the same assay-relevant species" in text
    assert compound_identity(ASPIRIN).inchikey in text
    assert "ASP-001" in text
    assert "shortlisted" in text


def test_shortlist_reuses_the_eln_hit_payload(station):
    station_id, _ = station
    from docking_pro.integrations.eln.payload import HitExportPayload
    from docking_pro.registry.eln_shortlist import SHORTLIST_RUN_ID, build_shortlist_payload
    from docking_pro.registry.identity import compound_identity
    from docking_pro.registry.store import add_decision, record_observation

    for smiles, name, score in ((ASPIRIN, "ASP-001", -8.4), (CAFFEINE, "CAF-001", -5.1)):
        record_observation(
            station_id, smiles=smiles, run_id="run-1", target="COX1", ligand_name=name, score=score
        )
    add_decision(
        station_id,
        compound_identity(ASPIRIN).inchikey,
        state="shortlisted",
        decided_by="a@b.c",
    )

    payload = build_shortlist_payload(station_id)
    assert isinstance(payload, HitExportPayload)
    assert payload.run_id == SHORTLIST_RUN_ID
    assert [ligand.ligand_name for ligand in payload.ligands] == ["ASP-001"]
    assert payload.ligands[0].best_affinity == pytest.approx(-8.4)
    assert "not the same assay-relevant species" in (
        payload.ligands[0].interactions_summary or ""
    )


# --------------------------------------------------------------------------
# Tier split
# --------------------------------------------------------------------------


def test_cross_run_view_is_pro_but_the_feature_member_exists_everywhere():
    from docking_pro.licensing.tier_manager import Feature, ProductTier, TierManager

    assert Feature.COMPOUND_REGISTRY.value == "compound_registry"
    assert not TierManager(ProductTier.ACADEMIC).is_feature_enabled(Feature.COMPOUND_REGISTRY)
    assert TierManager(ProductTier.PRO).is_feature_enabled(Feature.COMPOUND_REGISTRY)
    assert TierManager(ProductTier.ENTERPRISE).is_feature_enabled(Feature.COMPOUND_REGISTRY)
