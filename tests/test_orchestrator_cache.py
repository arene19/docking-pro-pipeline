"""Tests for orchestrator ligand cache invalidation."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd
from rdkit import Chem

from docking_pro.workflow.cache_fingerprint import docking_param_fingerprint, file_content_fingerprint


def test_prepare_receptor_conformer_invalidates_on_content_change_same_mtime(
    monkeypatch, tmp_path
) -> None:
    """P3-010: receptor prep cache must not rely on second-resolution mtime alone."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, rel
    from docking_pro.pipeline.orchestrator import _prepare_receptor_conformer

    get_project_root.cache_clear()
    clear_paths_cache()

    source = rel("proteins", "raw", "6WV3.pdb")
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("ATOM      1  CA  ALA A   1\n", encoding="utf-8")
    stat = source.stat()

    receptor_base = "VKORC1_Human_allchains_protonated"
    expected_pdbqt = rel("pdbqt_receptors", f"{receptor_base}.pdbqt")
    expected_pdbqt.parent.mkdir(parents=True, exist_ok=True)
    expected_pdbqt.write_text("CACHED_PDBQT", encoding="utf-8")
    meta_path = expected_pdbqt.with_suffix(".prep.meta")
    meta_path.write_text(
        f"sd=False|rs=False|rh=False|policy=legacy|src={file_content_fingerprint(source)}|cache=test|tool=meeko",
        encoding="utf-8",
    )

    prep_calls: list[str] = []

    def _track_clean(*_a, **_k):
        prep_calls.append("clean")
        return source

    monkeypatch.setattr("docking_pro.pipeline.orchestrator.clean_protein", _track_clean)

    pdbqt, _, _, _prep_result = _prepare_receptor_conformer(
        source, "VKORC1_Human", "all", [], cache_identity="test"
    )
    assert prep_calls == []
    assert pdbqt == str(expected_pdbqt)

    source.write_text("ATOM      1  CA  GLY A   1\n", encoding="utf-8")
    os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert source.stat().st_mtime_ns == stat.st_mtime_ns

    from docking_pro.pipeline.protein_prep import ReceptorPrepResult

    monkeypatch.setattr(
        "docking_pro.pipeline.orchestrator.add_hydrogens_pdbfixer", lambda *_a, **_k: (str(expected_pdbqt), [])
    )
    monkeypatch.setattr(
        "docking_pro.pipeline.orchestrator.protein_to_pdbqt",
        lambda *_a, **_k: ReceptorPrepResult(str(expected_pdbqt), "meeko"),
    )

    _prepare_receptor_conformer(source, "VKORC1_Human", "all", [], cache_identity="test")
    assert prep_calls == ["clean"]


def test_prepare_receptor_conformer_cache_hit_reads_prep_tool_sidecar(monkeypatch, tmp_path) -> None:
    """A cache hit must reconstruct the prep-tool badge from the .prep_tool.json sidecar."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, rel
    from docking_pro.pipeline.orchestrator import _prepare_receptor_conformer

    get_project_root.cache_clear()
    clear_paths_cache()

    source = rel("proteins", "raw", "6WV3.pdb")
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("ATOM      1  CA  ALA A   1\n", encoding="utf-8")

    receptor_base = "VKORC1_Human_allchains_protonated"
    expected_pdbqt = rel("pdbqt_receptors", f"{receptor_base}.pdbqt")
    expected_pdbqt.parent.mkdir(parents=True, exist_ok=True)
    expected_pdbqt.write_text("CACHED_PDBQT", encoding="utf-8")
    meta_path = expected_pdbqt.with_suffix(".prep.meta")
    meta_path.write_text(
        f"sd=False|rs=False|rh=False|policy=legacy|src={file_content_fingerprint(source)}|cache=test|tool=meeko",
        encoding="utf-8",
    )
    prep_info_path = expected_pdbqt.with_suffix(".prep_tool.json")
    prep_info_path.write_text(
        json.dumps({"tool": "adfr", "heterogens_stripped": ["CRO"]}), encoding="utf-8"
    )

    _pdbqt, _protonated, _raw, prep_result = _prepare_receptor_conformer(
        source, "VKORC1_Human", "all", [], cache_identity="test"
    )
    assert prep_result.tool == "adfr"
    assert prep_result.heterogens_stripped == ["CRO"]
    assert prep_result.pdbqt_path == str(expected_pdbqt)


def test_prepare_receptor_conformer_cache_hit_without_sidecar_defaults_to_unknown(
    monkeypatch, tmp_path
) -> None:
    """Old caches from before this feature shipped must not crash — tool reads as 'unknown'."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, rel
    from docking_pro.pipeline.orchestrator import _prepare_receptor_conformer

    get_project_root.cache_clear()
    clear_paths_cache()

    source = rel("proteins", "raw", "6WV3.pdb")
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("ATOM      1  CA  ALA A   1\n", encoding="utf-8")

    receptor_base = "VKORC1_Human_allchains_protonated"
    expected_pdbqt = rel("pdbqt_receptors", f"{receptor_base}.pdbqt")
    expected_pdbqt.parent.mkdir(parents=True, exist_ok=True)
    expected_pdbqt.write_text("CACHED_PDBQT", encoding="utf-8")
    meta_path = expected_pdbqt.with_suffix(".prep.meta")
    meta_path.write_text(
        f"sd=False|rs=False|rh=False|policy=legacy|src={file_content_fingerprint(source)}|cache=test|tool=meeko",
        encoding="utf-8",
    )
    # No .prep_tool.json sidecar written — simulates a pre-existing cache.

    _pdbqt, _protonated, _raw, prep_result = _prepare_receptor_conformer(
        source, "VKORC1_Human", "all", [], cache_identity="test"
    )
    assert prep_result.tool == "unknown"
    assert prep_result.heterogens_stripped == []


def test_prepare_receptor_conformer_invalidates_when_preferred_tool_improves(
    monkeypatch, tmp_path
) -> None:
    """BETA-SCI-008: OpenBabel-cached PDBQT must not stick once Meeko is preferred."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, rel
    from docking_pro.pipeline.orchestrator import _prepare_receptor_conformer
    from docking_pro.pipeline.protein_prep import ReceptorPrepResult

    get_project_root.cache_clear()
    clear_paths_cache()

    source = rel("proteins", "raw", "6WV3.pdb")
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("ATOM      1  CA  ALA A   1\n", encoding="utf-8")

    receptor_base = "VKORC1_Human_allchains_protonated"
    expected_pdbqt = rel("pdbqt_receptors", f"{receptor_base}.pdbqt")
    expected_pdbqt.parent.mkdir(parents=True, exist_ok=True)
    expected_pdbqt.write_text("CACHED_PDBQT", encoding="utf-8")
    meta_path = expected_pdbqt.with_suffix(".prep.meta")
    meta_path.write_text(
        f"sd=False|rs=False|rh=False|policy=legacy|src={file_content_fingerprint(source)}|cache=test|tool=openbabel",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "docking_pro.pipeline.orchestrator.preferred_receptor_prep_tool",
        lambda: "meeko",
    )
    prep_calls: list[str] = []

    def _track_clean(*_a, **_k):
        prep_calls.append("clean")
        return source

    monkeypatch.setattr("docking_pro.pipeline.orchestrator.clean_protein", _track_clean)
    monkeypatch.setattr(
        "docking_pro.pipeline.orchestrator.add_hydrogens_pdbfixer",
        lambda *_a, **_k: (str(expected_pdbqt), []),
    )
    monkeypatch.setattr(
        "docking_pro.pipeline.orchestrator.protein_to_pdbqt",
        lambda *_a, **_k: ReceptorPrepResult(str(expected_pdbqt), "meeko"),
    )

    _prepare_receptor_conformer(source, "VKORC1_Human", "all", [], cache_identity="test")
    assert prep_calls == ["clean"]
    assert "tool=meeko" in meta_path.read_text(encoding="utf-8")


def test_summarize_receptor_prep_picks_worst_tool_and_unions_heterogens() -> None:
    from docking_pro.pipeline.orchestrator import _summarize_receptor_prep
    from docking_pro.pipeline.protein_prep import ReceptorPrepResult

    summary = _summarize_receptor_prep(
        [
            ReceptorPrepResult("frame_0.pdbqt", "meeko", ["CRO"]),
            ReceptorPrepResult("frame_1.pdbqt", "openbabel", ["OLC"]),
        ]
    )
    assert summary["tool"] == "openbabel"
    assert summary["heterogens_stripped"] == ["CRO", "OLC"]


def test_summarize_receptor_prep_single_result() -> None:
    from docking_pro.pipeline.orchestrator import _summarize_receptor_prep
    from docking_pro.pipeline.protein_prep import ReceptorPrepResult

    summary = _summarize_receptor_prep([ReceptorPrepResult("out.pdbqt", "meeko", [])])
    assert summary == {"tool": "meeko", "heterogens_stripped": []}


def test_orchestrator_invalidates_ligand_cache_on_smiles_change(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "CacheTest")
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()

    sdf = rel("results", "ligands", "warfarin_S.sdf")
    pdbqt = rel("pdbqt_ligands", "warfarin_S.pdbqt")
    admet = rel("results", "admet_profile.csv")
    runs = rel("runs", "run_test")
    sdf.parent.mkdir(parents=True, exist_ok=True)
    pdbqt.parent.mkdir(parents=True, exist_ok=True)
    runs.mkdir(parents=True, exist_ok=True)
    sdf.write_text("stub", encoding="utf-8")
    pdbqt.write_text("stub", encoding="utf-8")
    pd.DataFrame(
        [{"Name": "warfarin_S", "SMILES": "OLD_SMILES", "MW": 1, "LogP": 1, "QED": 1, "Lipinski_Pass": True}]
    ).to_csv(admet, index=False)

    config_path = rel("config.yaml")
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        "project_name: CacheTest\n"
        "workflow:\n  physiological_protonation: false\n  pre_dock_filter_pains: false\n"
        "docking_params:\n  exhaustiveness: 8\n  num_modes: 9\n  num_conformers: 5\n"
        "receptors:\n  VKORC1_Human:\n    active: true\n    pdb_id: '6WV3'\n    chain: A\n"
        "ligands:\n  warfarin_S:\n    active: true\n"
        "    smiles: CC(=O)C[C@@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O\n",
        encoding="utf-8",
    )

    from docking_pro.pipeline import orchestrator as orch

    mol = Chem.MolFromSmiles("CC(=O)C[C@@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O")

    monkeypatch.setattr(
        orch,
        "prepare_ligand_library",
        lambda smiles_dict: pd.DataFrame({"Name": ["warfarin_S"], "Mol": [mol]}),
    )
    monkeypatch.setattr(orch, "generate_3d_conformers", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("stop")))
    monkeypatch.setattr(orch, "apply_results_policy_before_run", lambda *a, **k: None)
    monkeypatch.setattr(orch, "create_run_folder", lambda *a, **k: runs)

    try:
        orch.run_pipeline(config_path=config_path, enable_flexible=False)
    except RuntimeError as exc:
        assert str(exc) == "stop"

    assert not sdf.exists()
    assert not pdbqt.exists()


def test_orchestrator_keeps_ligand_cache_without_admet_csv(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "CacheTest")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()

    sdf = rel("results", "ligands", "warfarin_S.sdf")
    pdbqt = rel("pdbqt_ligands", "warfarin_S.pdbqt")
    cache_meta = rel("results", "ligands", ".cache", "warfarin_S.meta")
    runs = rel("runs", "run_test")
    sdf.parent.mkdir(parents=True, exist_ok=True)
    pdbqt.parent.mkdir(parents=True, exist_ok=True)
    cache_meta.parent.mkdir(parents=True, exist_ok=True)
    runs.mkdir(parents=True, exist_ok=True)
    sdf.write_text("stub", encoding="utf-8")
    pdbqt.write_text("stub", encoding="utf-8")
    cache_meta.write_text(
        docking_param_fingerprint(
            num_conformers=5,
            seed=42,
            box_params=None,
            exhaustiveness=8,
            engine="vina",
            tier="academic",
            extra={
                "ligand_name": "warfarin_S",
                "smiles": "CC(=O)C[C@@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O",
                "target_scope": "global",
                "prep_tool": "meeko",
            },
        ),
        encoding="utf-8",
    )

    config_path = rel("config.yaml")
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        "project_name: CacheTest\n"
        "workflow:\n  physiological_protonation: false\n  pre_dock_filter_pains: false\n"
        "docking_params:\n  exhaustiveness: 8\n  num_modes: 9\n  num_conformers: 5\n  random_seed: 42\n"
        "receptors:\n  VKORC1_Human:\n    active: true\n    pdb_id: '6WV3'\n    chain: A\n"
        "ligands:\n  warfarin_S:\n    active: true\n"
        "    smiles: CC(=O)C[C@@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O\n",
        encoding="utf-8",
    )

    from docking_pro.pipeline import orchestrator as orch

    mol = Chem.MolFromSmiles("CC(=O)C[C@@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O")
    monkeypatch.setattr(
        orch,
        "prepare_ligand_library",
        lambda smiles_dict: pd.DataFrame({"Name": ["warfarin_S"], "Mol": [mol]}),
    )
    monkeypatch.setattr(orch, "generate_3d_conformers", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("regen")))
    monkeypatch.setattr(orch, "apply_results_policy_before_run", lambda *a, **k: None)
    monkeypatch.setattr(orch, "create_run_folder", lambda *a, **k: runs)

    def _stop(*_a, **_k):
        raise RuntimeError("stop")

    monkeypatch.setattr(orch, "batch_convert_ligands", _stop)

    try:
        orch.run_pipeline(config_path=config_path, enable_flexible=False)
    except RuntimeError as exc:
        assert str(exc) == "stop"

    assert sdf.exists()
    assert pdbqt.exists()


def test_academic_ligand_cache_invalidates_on_random_seed_change(monkeypatch, tmp_path) -> None:
    """P3-006: Academic tier must invalidate ligand cache when docking params change."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "CacheTest")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()

    sdf = rel("results", "ligands", "warfarin_S.sdf")
    pdbqt = rel("pdbqt_ligands", "warfarin_S.pdbqt")
    cache_meta = rel("results", "ligands", ".cache", "warfarin_S.meta")
    runs = rel("runs", "run_test")
    sdf.parent.mkdir(parents=True, exist_ok=True)
    pdbqt.parent.mkdir(parents=True, exist_ok=True)
    cache_meta.parent.mkdir(parents=True, exist_ok=True)
    runs.mkdir(parents=True, exist_ok=True)
    sdf.write_text("stub", encoding="utf-8")
    pdbqt.write_text("stub", encoding="utf-8")
    smiles = "CC(=O)C[C@@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O"
    cache_meta.write_text(
        docking_param_fingerprint(
            num_conformers=5,
            seed=42,
            box_params=None,
            exhaustiveness=8,
            engine="vina",
            tier="academic",
            extra={
                "ligand_name": "warfarin_S",
                "smiles": smiles,
                "target_scope": "global",
                "prep_tool": "meeko",
            },
        ),
        encoding="utf-8",
    )

    config_path = rel("config.yaml")
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        "project_name: CacheTest\n"
        "workflow:\n  physiological_protonation: false\n  pre_dock_filter_pains: false\n"
        "docking_params:\n  exhaustiveness: 8\n  num_modes: 9\n  num_conformers: 5\n  random_seed: 99\n"
        "receptors:\n  VKORC1_Human:\n    active: true\n    pdb_id: '6WV3'\n    chain: A\n"
        "ligands:\n  warfarin_S:\n    active: true\n"
        f"    smiles: {smiles}\n",
        encoding="utf-8",
    )

    from docking_pro.pipeline import orchestrator as orch

    mol = Chem.MolFromSmiles(smiles)
    monkeypatch.setattr(
        orch,
        "prepare_ligand_library",
        lambda smiles_dict: pd.DataFrame({"Name": ["warfarin_S"], "Mol": [mol]}),
    )
    monkeypatch.setattr(orch, "generate_3d_conformers", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("stop")))
    monkeypatch.setattr(orch, "apply_results_policy_before_run", lambda *a, **k: None)
    monkeypatch.setattr(orch, "create_run_folder", lambda *a, **k: runs)

    try:
        orch.run_pipeline(config_path=config_path, enable_flexible=False)
    except RuntimeError as exc:
        assert str(exc) == "stop"

    assert not sdf.exists()
    assert not pdbqt.exists()
