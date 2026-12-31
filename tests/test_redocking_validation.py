"""Tests for Task 2 — redocking validation ("Validate this target" button).

Reuses ``test_data/smoke_test/1HSG.pdb`` (HIV protease + the co-crystallized
MK1 inhibitor) as the real-structure fixture, per repo convention of not
downloading new structures in tests when an existing fixture will do.

The end-to-end tests patch the ``vina`` Python bindings the same way
``tests/test_docking_engine.py`` does (the real ``vina`` package is a stub in
this environment — see ``.venv/**/site-packages/vina.py`` — that intentionally
raises unless a test patches it), and force in-process execution via the
``_DOCKING_PRO_VINA_WORKER`` env var so no subprocess/real Vina binary is
needed. This keeps the tests fast (a few seconds) and deterministic while
still exercising the real native-ligand-extraction, ligand-prep, receptor-prep
(Meeko/ADFR/OpenBabel fallback chain), grid-box, and RMSD plumbing.
"""

from __future__ import annotations

import shutil
import sys
import types
from importlib.util import find_spec
from pathlib import Path

import pytest

from docking_pro.validation.receptor_validation import (
    REDOCKING_RMSD_MARGINAL_ANGSTROM,
    REDOCKING_RMSD_PASS_ANGSTROM,
    RedockingResult,
    classify_redocking_rmsd,
    extract_native_ligand_smiles,
    find_native_ligand_for_redocking,
    load_redocking_result,
    load_redocking_validation_sidecar,
    save_redocking_result,
    validate_target_redocking,
)

HSG_PDB = Path(__file__).resolve().parents[1] / "test_data" / "smoke_test" / "1HSG.pdb"

# The gate and the message it prints are derived from ONE dict, so a skip line can
# never again name a tool that is in fact installed. It used to: the reason on
# `test_extract_native_ligand_smiles_produces_valid_drug_like_molecule` read
# "rdkit not available" while this gate needs obabel AND meeko AND rdkit, so on a
# host with rdkit present and obabel absent the suite told whoever was triaging
# the skip list to go and install the one dependency that was already there.
_REQUIRED_TOOLS = {
    "obabel": bool(shutil.which("obabel")),
    "meeko": find_spec("meeko") is not None,
    "rdkit": find_spec("rdkit") is not None,
}
_TOOLS_AVAILABLE = all(_REQUIRED_TOOLS.values())
_MISSING_TOOLS = sorted(name for name, present in _REQUIRED_TOOLS.items() if not present)
_TOOLS_REASON = "needs " + ", ".join(_MISSING_TOOLS) if _MISSING_TOOLS else "all tools present"


# ---------------------------------------------------------------------------
# Threshold classification
# ---------------------------------------------------------------------------


def test_classify_redocking_rmsd_pass_below_threshold():
    assert classify_redocking_rmsd(0.0) == "pass"
    assert classify_redocking_rmsd(1.99) == "pass"


def test_classify_redocking_rmsd_boundary_at_pass_threshold_is_marginal():
    assert classify_redocking_rmsd(REDOCKING_RMSD_PASS_ANGSTROM) == "marginal"


def test_classify_redocking_rmsd_marginal_range():
    assert classify_redocking_rmsd(2.5) == "marginal"
    assert classify_redocking_rmsd(REDOCKING_RMSD_MARGINAL_ANGSTROM) == "marginal"


def test_classify_redocking_rmsd_fail_above_marginal_threshold():
    assert classify_redocking_rmsd(REDOCKING_RMSD_MARGINAL_ANGSTROM + 0.01) == "fail"
    assert classify_redocking_rmsd(10.0) == "fail"


# ---------------------------------------------------------------------------
# RedockingResult dataclass
# ---------------------------------------------------------------------------


def test_redocking_result_passed_property():
    assert RedockingResult(target_name="T", status="pass").passed is True
    assert RedockingResult(target_name="T", status="marginal").passed is False
    assert RedockingResult(target_name="T", status="fail").passed is False
    assert RedockingResult(target_name="T", status="no_native_ligand").passed is False
    assert RedockingResult(target_name="T", status="error").passed is False


def test_redocking_result_to_dict_and_from_dict_round_trip():
    result = RedockingResult(
        target_name="HIV_Protease",
        status="pass",
        rmsd_angstrom=0.85,
        native_ligand_resname="MK1",
        native_ligand_chain="B",
        engine="vina",
        detail="0.85 Å vs. crystal MK1",
        checked_at="2026-01-01T00:00:00+00:00",
    )
    restored = RedockingResult.from_dict(result.to_dict())
    assert restored == result


def test_redocking_result_from_dict_ignores_unknown_keys():
    restored = RedockingResult.from_dict({"target_name": "T", "status": "pass", "unexpected_future_field": 1})
    assert restored.target_name == "T"
    assert restored.status == "pass"


# ---------------------------------------------------------------------------
# Native ligand detection (real HETATM ligand vs. water/buffer-only)
# ---------------------------------------------------------------------------


def test_find_native_ligand_detects_real_co_crystal_ligand():
    native = find_native_ligand_for_redocking(HSG_PDB, {"native_ligand_resname": "MK1"})
    assert native == {"resname": "MK1", "chain": "B", "resnum": 902}


def test_validate_receptor_finds_ligand_on_other_chain(tmp_path, monkeypatch):
    """Checklist must match redock: MK1 on chain B when protein chain is A (1HSG)."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.validation.receptor_validation import validate_receptor

    get_project_root.cache_clear()
    clear_paths_cache()

    custom = tmp_path / "1HSG.pdb"
    custom.write_text(HSG_PDB.read_text(encoding="utf-8"), encoding="utf-8")

    report = validate_receptor(
        "HIV_Protease",
        {
            "pdb_id": "1HSG",
            "chain": "A",
            "native_ligand_resname": "MK1",
            "custom_pdb_path": str(custom),
        },
        download_if_missing=False,
    )
    by_id = {c.check_id: c for c in report.checks}
    assert by_id["native_ligand"].passed
    assert "chain B" in by_id["native_ligand"].detail
    assert by_id["grid_box"].passed


def test_find_native_ligand_rejects_water_only_resname():
    """HOH is the only other HETATM in 1HSG — must not be treated as a native ligand."""
    assert find_native_ligand_for_redocking(HSG_PDB, {"native_ligand_resname": "HOH"}) is None


def test_find_native_ligand_missing_resname_in_structure_returns_none():
    assert find_native_ligand_for_redocking(HSG_PDB, {"native_ligand_resname": "ZZZ"}) is None


def test_find_native_ligand_no_resname_configured_returns_none():
    assert find_native_ligand_for_redocking(HSG_PDB, {}) is None
    assert find_native_ligand_for_redocking(HSG_PDB, {"native_ligand_resname": ""}) is None


def test_find_native_ligand_rejects_solvent_resnames_directly():
    for resname in ("HOH", "WAT", "SO4", "GOL", "PEG", "EDO", "PO4"):
        assert find_native_ligand_for_redocking(HSG_PDB, {"native_ligand_resname": resname}) is None


@pytest.mark.skipif(not _TOOLS_AVAILABLE, reason=_TOOLS_REASON)
def test_extract_native_ligand_smiles_produces_valid_drug_like_molecule():
    from rdkit import Chem

    smiles = extract_native_ligand_smiles(HSG_PDB, "MK1", "B", 902, allow_network=False)
    assert smiles
    mol = Chem.MolFromSmiles(smiles)
    assert mol is not None
    # MK1 (an indinavir-like peptidomimetic inhibitor) has ~40+ heavy atoms.
    assert mol.GetNumHeavyAtoms() >= 30


def test_extract_native_ligand_smiles_returns_none_for_missing_residue():
    assert extract_native_ligand_smiles(HSG_PDB, "MK1", "Z", 9999) is None


# ---------------------------------------------------------------------------
# Sidecar persistence
# ---------------------------------------------------------------------------


def _reset_paths(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()


def test_load_redocking_validation_sidecar_missing_file_returns_empty_dict(monkeypatch, tmp_path):
    _reset_paths(monkeypatch, tmp_path)
    assert load_redocking_validation_sidecar() == {}


def test_save_and_load_redocking_result_round_trips(monkeypatch, tmp_path):
    _reset_paths(monkeypatch, tmp_path)
    result = RedockingResult(
        target_name="VKORC1_Human",
        status="marginal",
        rmsd_angstrom=2.4,
        native_ligand_resname="SWF",
        native_ligand_chain="A",
        detail="2.40 Å vs. crystal SWF",
        checked_at="2026-01-01T00:00:00+00:00",
    )
    save_redocking_result(result)

    loaded = load_redocking_result("VKORC1_Human")
    assert loaded == result


def test_load_redocking_result_missing_target_returns_none(monkeypatch, tmp_path):
    _reset_paths(monkeypatch, tmp_path)
    assert load_redocking_result("NoSuchTarget") is None


def test_save_redocking_result_preserves_other_targets(monkeypatch, tmp_path):
    _reset_paths(monkeypatch, tmp_path)
    save_redocking_result(RedockingResult(target_name="Target_A", status="pass", rmsd_angstrom=0.5))
    save_redocking_result(RedockingResult(target_name="Target_B", status="fail", rmsd_angstrom=5.0))

    sidecar = load_redocking_validation_sidecar()
    assert set(sidecar) == {"Target_A", "Target_B"}
    assert load_redocking_result("Target_A").status == "pass"
    assert load_redocking_result("Target_B").status == "fail"


# ---------------------------------------------------------------------------
# validate_target_redocking — fast failure paths (no docking required)
# ---------------------------------------------------------------------------


def test_validate_target_redocking_neither_aborts_on_nor_clears_caller_cancel(monkeypatch, tmp_path):
    """A prior Cancel left the process cancel event set — redock must reset it."""
    from docking_pro.pipeline.cancel import clear_cancel, is_cancelled, request_cancel

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    request_cancel()
    assert is_cancelled()

    # Fail early (no structure). Redocking runs in its own cancel scope, so a
    # leftover cancel does not abort it, and it does not clear the caller's
    # cancel either — that flag may belong to a running docking job (04#8, 06#11).
    result = validate_target_redocking(
        "Missing_Target",
        {"pdb_id": "ZZZZ", "chain": "A", "native_ligand_resname": "LIG"},
        download_if_missing=False,
    )
    assert is_cancelled()
    assert "cancelled by user" not in (result.detail or "").lower()
    assert result.status == "error"
    clear_cancel()


def test_validate_target_redocking_rejects_covalent_docking_mode(monkeypatch, tmp_path):
    _reset_paths(monkeypatch, tmp_path)
    receptor_info = {"pdb_id": "1HSG", "native_ligand_resname": "MK1", "docking_mode": "covalent"}
    result = validate_target_redocking("Covalent_Target", receptor_info)
    assert result.status == "error"
    assert "covalent" in result.detail.lower()


def test_a_failure_before_prep_records_no_prep_tool(monkeypatch, tmp_path):
    """``receptor_prep_tool`` must stay empty when preparation never ran.

    The field is filled from a holder that ``_error`` reads, so the failure to
    guard against is it defaulting to a tool name — or to ``"unknown"``, which
    means something different: a receptor cached before the prep sidecar
    existed. A refusal this early has not touched a receptor at all, and the
    record should say so rather than guess.
    """
    _reset_paths(monkeypatch, tmp_path)
    receptor_info = {"pdb_id": "1HSG", "native_ligand_resname": "MK1", "docking_mode": "covalent"}
    result = validate_target_redocking("Covalent_Target", receptor_info)
    assert result.status == "error"
    assert result.receptor_prep_tool == ""


def test_validate_target_redocking_no_native_ligand_reports_clearly(monkeypatch, tmp_path):
    _reset_paths(monkeypatch, tmp_path)
    receptor_info = {
        "pdb_id": "1HSG",
        "native_ligand_resname": "HOH",
        "custom_pdb_path": str(HSG_PDB),
    }
    result = validate_target_redocking("Apo_Like_Target", receptor_info)
    assert result.status == "no_native_ligand"
    assert "no co-crystal ligand" in result.detail.lower()


def test_validate_target_redocking_missing_structure_and_no_download_is_error(monkeypatch, tmp_path):
    _reset_paths(monkeypatch, tmp_path)
    receptor_info = {"pdb_id": "9ZZZ", "native_ligand_resname": "MK1"}
    result = validate_target_redocking("Missing_Target", receptor_info, download_if_missing=False)
    assert result.status == "error"


# ---------------------------------------------------------------------------
# Full pipeline integration (fast — patches the Vina python bindings so no
# subprocess/real Vina binary or GPU is required; everything else — native
# ligand extraction, RDKit/Meeko ligand prep, PDBFixer/OpenBabel receptor
# prep, grid-box derivation, and RMSD scoring — runs for real).
# ---------------------------------------------------------------------------


class _FakeVina:
    """Minimal stand-in for the ``vina.Vina`` python bindings.

    ``pose_text_fn`` is called with the ligand PDBQT path that was set via
    ``set_ligand_from_file`` and must return the PDBQT text to write as the
    "docked" pose — lets each test control exactly what pose comes back
    without touching a real Vina engine.
    """

    def __init__(self, pose_text_fn):
        self._pose_text_fn = pose_text_fn
        self._ligand_path: str | None = None

    def __call__(self, *args, **kwargs):
        return self

    def set_receptor(self, **kwargs):
        return None

    def set_ligand_from_file(self, ligand_path):
        self._ligand_path = ligand_path

    def compute_vina_maps(self, **kwargs):
        return None

    def dock(self, **kwargs):
        return None

    def energies(self, **kwargs):
        return [[-8.0, 0.0, 0.0, 0.0, 0.0, 0.0]]

    def write_poses(self, output_path, **kwargs):
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        Path(output_path).write_text(self._pose_text_fn(self._ligand_path), encoding="utf-8")


def _patch_fake_vina(monkeypatch, pose_text_fn) -> None:
    monkeypatch.setenv("_DOCKING_PRO_VINA_WORKER", "1")
    fake_vina_instance = _FakeVina(pose_text_fn)
    monkeypatch.setitem(sys.modules, "vina", types.SimpleNamespace(Vina=fake_vina_instance))


def _mk1_crystal_pose_text() -> str:
    """The exact native-ligand HETATM lines from 1HSG — a "perfect redock"."""
    lines = [
        line
        for line in HSG_PDB.read_text(encoding="utf-8").splitlines()
        if line.startswith("HETATM") and line[17:20].strip() == "MK1"
    ]
    return "MODEL        1\n" + "\n".join(lines) + "\nENDMDL\n"


_FAST_DOCK_CFG = {"exhaustiveness": 4, "num_modes": 2, "num_conformers": 5, "random_seed": 7}


def _redock_receptor_info(**overrides) -> dict:
    info = {
        "pdb_id": "1HSG",
        "chain_mode": "all",
        "chains": [],
        "native_ligand_resname": "MK1",
        "padding": 4.0,
        "custom_pdb_path": str(HSG_PDB),
    }
    info.update(overrides)
    return info


@pytest.mark.skipif(not _TOOLS_AVAILABLE, reason=_TOOLS_REASON)
def test_validate_target_redocking_perfect_pose_passes(monkeypatch, tmp_path):
    """Feeding back the exact crystal coordinates as the 'docked' pose must
    classify as a pass with ~0 Å RMSD — validates the full plumbing end to end
    (native ligand extraction -> ligand prep -> receptor prep -> grid box ->
    docking -> RMSD -> classification)."""
    _reset_paths(monkeypatch, tmp_path)
    _patch_fake_vina(monkeypatch, lambda _ligand_path: _mk1_crystal_pose_text())

    result = validate_target_redocking("HIV_Protease_Redock", _redock_receptor_info(), dock_cfg=_FAST_DOCK_CFG)

    assert result.status == "pass"
    assert result.native_ligand_resname == "MK1"
    assert result.native_ligand_chain == "B"
    assert result.rmsd_angstrom is not None
    assert result.rmsd_angstrom < REDOCKING_RMSD_PASS_ANGSTROM

    save_redocking_result(result)
    assert load_redocking_result("HIV_Protease_Redock") == result


@pytest.mark.skipif(not _TOOLS_AVAILABLE, reason=_TOOLS_REASON)
def test_a_real_redock_records_the_receptor_prep_tool_that_ran(monkeypatch, tmp_path):
    """The prep toolchain reaches the result through the real prep path.

    Not asserted as a fixed string: which tier runs depends on what is on PATH,
    which is the whole point of recording it. What must hold is that a run which
    really prepared a receptor names one of the three tiers — never ``""``
    (prep did not run) and never ``"unknown"`` (a cache hit from a pipeline
    older than the sidecar), neither of which is true here, because the
    workspace is a fresh tmp_path and prep ran for real.

    This is the link no unit test covers: everything between
    ``_prepare_receptor_conformer`` returning a ``ReceptorPrepResult`` and the
    field arriving on ``RedockingResult``.
    """
    _reset_paths(monkeypatch, tmp_path)
    _patch_fake_vina(monkeypatch, lambda _ligand_path: _mk1_crystal_pose_text())

    result = validate_target_redocking(
        "HIV_Protease_PrepTool", _redock_receptor_info(), dock_cfg=_FAST_DOCK_CFG
    )

    assert result.status == "pass"
    assert result.receptor_prep_tool in {"meeko", "adfr", "openbabel"}, (
        f"a real receptor prep reported {result.receptor_prep_tool!r}"
    )

    # The protonation engine is the other half, and it must AGREE with what the
    # environment snapshot says is installed. This is the cross-check between the
    # two records: if PDBFixer cannot be imported the run must say "openbabel",
    # and if it can the run must not claim the fallback. Asserting a literal here
    # would pin whichever machine happened to run it -- this host has no PDBFixer
    # and the image does, so the pair is the invariant and the value is not.
    from docking_pro.workflow.run_manager import (
        PROTONATION_LIBRARY_MISSING,
        snapshot_environment_versions,
    )

    env = snapshot_environment_versions()
    pdbfixer_usable = env.get("pdbfixer") != PROTONATION_LIBRARY_MISSING
    assert result.protonation_engine in {"pdbfixer", "openbabel"}, (
        f"a real receptor prep reported {result.protonation_engine!r}"
    )
    if pdbfixer_usable:
        assert result.protonation_engine == "pdbfixer", (
            "PDBFixer is importable but the run reported the OpenBabel fallback"
        )
    else:
        assert result.protonation_engine == "openbabel", (
            "PDBFixer is not importable, so the run cannot have protonated with it"
        )

    # And it survives the round-trip the station persists results through, so a
    # saved figure keeps the discrimination it was measured with.
    save_redocking_result(result)
    assert load_redocking_result("HIV_Protease_PrepTool").protonation_engine == (
        result.protonation_engine
    )
    assert load_redocking_result("HIV_Protease_PrepTool").receptor_prep_tool == (
        result.receptor_prep_tool
    )


@pytest.mark.skipif(not _TOOLS_AVAILABLE, reason=_TOOLS_REASON)
def test_validate_target_redocking_unposed_conformer_is_not_a_pass(monkeypatch, tmp_path):
    """Returning the freshly-embedded (unposed) ligand conformer as the
    'docked' pose is a stand-in for a badly-docked/undersampled result — it
    must not be classified as a pass."""
    _reset_paths(monkeypatch, tmp_path)

    def _unposed_conformer_pose(ligand_pdbqt_path: str) -> str:
        return Path(ligand_pdbqt_path).read_text(encoding="utf-8")

    _patch_fake_vina(monkeypatch, _unposed_conformer_pose)

    result = validate_target_redocking("HIV_Protease_Redock_Bad", _redock_receptor_info(), dock_cfg=_FAST_DOCK_CFG)

    assert result.status in {"marginal", "fail"}
    assert result.rmsd_angstrom is not None
    assert result.rmsd_angstrom > REDOCKING_RMSD_PASS_ANGSTROM


@pytest.mark.skipif(not _TOOLS_AVAILABLE, reason=_TOOLS_REASON)
def test_validate_target_redocking_no_docked_pose_produced_is_error(monkeypatch, tmp_path):
    _reset_paths(monkeypatch, tmp_path)

    def _write_nothing(_ligand_path: str) -> str:
        return ""

    monkeypatch.setenv("_DOCKING_PRO_VINA_WORKER", "1")

    class _EmptyVina(_FakeVina):
        def write_poses(self, output_path, **kwargs):
            return None  # simulate Vina silently producing no output file

    monkeypatch.setitem(sys.modules, "vina", types.SimpleNamespace(Vina=_EmptyVina(_write_nothing)))

    result = validate_target_redocking("HIV_Protease_NoPose", _redock_receptor_info(), dock_cfg=_FAST_DOCK_CFG)
    assert result.status == "error"


def test_redock_flex_fallback_defaults_true_without_workflow():
    from docking_pro.validation.receptor_validation import _allow_flex_fallback_for_redock

    assert _allow_flex_fallback_for_redock({}) is True
    assert _allow_flex_fallback_for_redock({"allow_flexible_rigid_fallback": False}) is False
    assert _allow_flex_fallback_for_redock(
        {}, workflow={"allow_flexible_rigid_fallback": True}
    ) is True
    assert _allow_flex_fallback_for_redock(
        {"workflow": {"allow_flexible_rigid_fallback": False}}
    ) is False


def test_ccd_swf_seed_is_aromatic_not_saturated():
    from rdkit import Chem

    from docking_pro.chemistry.ccd_cache import ccd_smiles_for_resname

    smiles = ccd_smiles_for_resname("SWF", allow_network=False)
    assert smiles
    mol = Chem.MolFromSmiles(smiles)
    assert mol is not None
    aromatic = sum(1 for atom in mol.GetAtoms() if atom.GetIsAromatic())
    assert aromatic >= 6
    assert "C1CCCCC1" not in smiles.replace(" ", "")


def test_swf_fixture_refuses_pdb_guess_when_ccd_exists(tmp_path, monkeypatch):
    from docking_pro.validation.receptor_validation import resolve_native_ligand_chemistry

    fixture = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    _reset_paths(monkeypatch, tmp_path)
    smiles, source = resolve_native_ligand_chemistry(
        fixture, "SWF", "A", 100, allow_network=False
    )
    assert source == "ccd_mismatch"
    assert smiles is None


def test_library_smiles_used_when_ccd_missing(tmp_path, monkeypatch):
    from rdkit import Chem

    from docking_pro.validation.receptor_validation import resolve_native_ligand_chemistry

    fixture = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    _reset_paths(monkeypatch, tmp_path)
    monkeypatch.setattr(
        "docking_pro.chemistry.ccd_cache.ccd_smiles_for_resname",
        lambda *_a, **_k: None,
    )
    monkeypatch.setattr(
        "docking_pro.validation.receptor_validation._assign_smiles_onto_coords",
        lambda smi, _mol: smi if "c1ccccc1" in smi else None,
    )
    monkeypatch.setattr(
        "docking_pro.validation.receptor_validation._pdb_residue_mol",
        lambda *_a, **_k: Chem.MolFromSmiles("c1ccccc1"),
    )
    smiles, source = resolve_native_ligand_chemistry(
        fixture,
        "LIG",
        "A",
        100,
        library_ligands={"benzene": {"smiles": "c1ccccc1", "active": True}},
        allow_network=False,
    )
    assert source == "library"
    assert smiles == "c1ccccc1"


# ---------------------------------------------------------------------------
# Concurrency: shared temp names and the unlocked sidecar (review 09#5)
#
# Two validation requests can overlap inside one station — two users, or one
# user and a retry, calling ``POST .../validate/redocking`` — and neither the
# native-ligand extraction nor the sidecar write used to be safe against it.
# ---------------------------------------------------------------------------


def test_save_redocking_result_leaves_no_temp_file_behind(monkeypatch, tmp_path):
    _reset_paths(monkeypatch, tmp_path)
    save_redocking_result(RedockingResult(target_name="Target_A", status="pass", rmsd_angstrom=0.5))

    results_dir = tmp_path / "results"
    leftovers = sorted(p.name for p in results_dir.glob("redocking_validation.json.tmp*"))
    assert leftovers == []


def test_save_redocking_result_serialises_concurrent_writers(monkeypatch, tmp_path):
    """Every concurrent save survives: no writer overwrites another's result.

    Before 09#5 each caller read the whole sidecar, added its own target and
    wrote the lot back, so two overlapping saves each published a copy of what
    they read and the later write silently dropped the earlier target.
    """
    import threading as _threading

    _reset_paths(monkeypatch, tmp_path)

    targets = [f"Target_{i:02d}" for i in range(12)]
    start = _threading.Barrier(len(targets))
    errors: list[BaseException] = []

    def _save(name: str) -> None:
        try:
            start.wait(timeout=30)
            save_redocking_result(RedockingResult(target_name=name, status="pass", rmsd_angstrom=1.0))
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion below
            errors.append(exc)

    threads = [_threading.Thread(target=_save, args=(name,)) for name in targets]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
        assert not thread.is_alive()

    assert errors == []
    assert set(load_redocking_validation_sidecar()) == set(targets)


def test_save_redocking_result_waits_for_the_station_guard(monkeypatch, tmp_path):
    """The read-modify-write is actually serialised, not merely usually lucky."""
    import threading as _threading

    from docking_pro.validation import receptor_validation as rv

    _reset_paths(monkeypatch, tmp_path)
    save_redocking_result(RedockingResult(target_name="Target_A", status="pass", rmsd_angstrom=0.5))

    done = _threading.Event()

    def _save() -> None:
        save_redocking_result(RedockingResult(target_name="Target_B", status="fail", rmsd_angstrom=5.0))
        done.set()

    with rv._redocking_sidecar_guard():
        thread = _threading.Thread(target=_save)
        thread.start()
        # While the guard is held nothing else may publish the sidecar.
        assert not done.wait(timeout=1.0)
        assert set(load_redocking_validation_sidecar()) == {"Target_A"}

    assert done.wait(timeout=30)
    thread.join(timeout=30)
    assert set(load_redocking_validation_sidecar()) == {"Target_A", "Target_B"}


def test_unreadable_sidecar_is_reported_not_swallowed_silently(monkeypatch, tmp_path, caplog):
    """A corrupt sidecar still reads as empty, but no longer without a trace."""
    import logging

    _reset_paths(monkeypatch, tmp_path)
    path = tmp_path / "results" / "redocking_validation.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        assert load_redocking_validation_sidecar() == {}
    assert any("redocking_validation.json" in record.getMessage() for record in caplog.records)


def test_native_ligand_extraction_writes_nothing_into_the_station_directory(monkeypatch, tmp_path):
    """The extraction temp PDB is private, so two requests cannot share it.

    Checked while the file still exists — the old code deleted it in a
    ``finally``, so looking only after the call would not see it.
    """
    from rdkit import Chem

    from docking_pro.validation import receptor_validation as rv

    _reset_paths(monkeypatch, tmp_path)

    seen: list[Path] = []
    real_from_pdb_file = Chem.MolFromPDBFile

    def _spy(path, *args, **kwargs):
        seen.append(Path(path))
        return real_from_pdb_file(path, *args, **kwargs)

    monkeypatch.setattr(rv.Chem, "MolFromPDBFile", _spy)
    rv._pdb_residue_mol(HSG_PDB, "MK1", "B", 902)

    assert seen, "the extraction never wrote a temp PDB"
    station = tmp_path.resolve()
    for path in seen:
        assert station not in path.resolve().parents, f"{path} is inside the station directory"
    assert sorted(tmp_path.rglob("_tmp_native_extract_*")) == []


@pytest.mark.skipif(find_spec("rdkit") is None, reason="rdkit not available")
def test_two_concurrent_requests_both_extract_the_native_ligand(monkeypatch, tmp_path):
    """Two overlapping validate/redocking requests in one station.

    Both used to resolve the same ``_tmp_native_extract_MK1_B_902.pdb`` under
    the station's ``validation`` directory: one request's write truncated the
    file the other was parsing, and its ``finally`` deleted the file underneath,
    so a valid co-crystal ligand came back as "Could not perceive a valid
    molecule from native ligand".
    """
    import threading as _threading

    _reset_paths(monkeypatch, tmp_path)

    start = _threading.Barrier(2)
    results: list[str | None] = []
    lock = _threading.Lock()

    def _extract() -> None:
        start.wait(timeout=30)
        for _ in range(5):
            smiles = extract_native_ligand_smiles(HSG_PDB, "MK1", "B", 902, allow_network=False)
            with lock:
                results.append(smiles)

    threads = [_threading.Thread(target=_extract) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
        assert not thread.is_alive()

    assert len(results) == 10
    assert all(smiles for smiles in results), results
    assert len(set(results)) == 1, results


# ── the tool gate must not misreport which tool is missing ───────────────────


def test_the_tool_gate_names_exactly_the_tools_that_are_absent() -> None:
    """The skip reason is read by whoever triages the skip list, and it used to
    say "rdkit not available" for a gate that needs obabel and meeko too. On this
    host rdkit is installed, so that line sent the reader after a dependency that
    was already present. Assert the message against the live probes rather than
    against a hard-coded list, so it cannot drift from the gate again.
    """
    for name, present in _REQUIRED_TOOLS.items():
        if present:
            assert name not in _TOOLS_REASON, (
                f"{name} is installed but the skip reason still names it: {_TOOLS_REASON!r}"
            )
        else:
            assert name in _TOOLS_REASON, (
                f"{name} is missing but the skip reason does not name it: {_TOOLS_REASON!r}"
            )
    assert _TOOLS_AVAILABLE == (not _MISSING_TOOLS)


@pytest.mark.skipif(not _TOOLS_AVAILABLE, reason=_TOOLS_REASON)
def test_a_redock_with_no_rmsd_states_why_on_the_setup_screen(monkeypatch, tmp_path):
    """The redock detail string is what the Setup screen shows, and what the
    held-out harness records as ``detail`` — four of the five complexes with no
    RMSD on the 2026-12-30 set recorded the old bare sentence, which said
    nothing about which situation it was.

    Nothing executed this path. Replacing the whole detail with ``"MUTATED: "``
    left 72 tests green across the redocking, checklist and wording files,
    because the three checklist tests cover ``validate_receptor``'s line and
    this is a different one. Here the "docked" pose is the real crystal ligand
    plus one Meeko ring-closure atom, which is what the held-out macrocycles
    carry: RDKit then refuses the file and the RMSD is ``None`` for the reason
    the sentence has to name.
    """
    from docking_pro.pipeline.rmsd_verdict import RMSD_NOT_COMPUTED_PREFIX

    glued = _mk1_crystal_pose_text().replace(
        "ENDMDL",
        "HETATM 9999  G1  MK1 B 999      14.000  22.000   5.000  1.00  0.00     0.000 CG0\nENDMDL",
    )
    _reset_paths(monkeypatch, tmp_path)
    _patch_fake_vina(monkeypatch, lambda _ligand_path: glued)

    result = validate_target_redocking(
        "HIV_Protease_Redock", _redock_receptor_info(), dock_cfg=_FAST_DOCK_CFG
    )

    assert result.rmsd_angstrom is None, (
        "precondition: the glue atom must stop the comparison, or this test is "
        f"asserting the wrong branch (rmsd={result.rmsd_angstrom})"
    )
    assert result.detail, "the redock recorded no detail at all"
    assert result.detail.startswith(RMSD_NOT_COMPUTED_PREFIX), result.detail
    assert "ring-closure pseudo-atoms (CG0)" in result.detail, (
        "the one nameable cause is not in the sentence the Setup screen shows: "
        + result.detail
    )

    # Control: the same plumbing with a clean pose measures an RMSD, so the
    # assertions above are about the glue atom and not about a redock that
    # cannot run at all here.
    _patch_fake_vina(monkeypatch, lambda _ligand_path: _mk1_crystal_pose_text())
    clean = validate_target_redocking(
        "HIV_Protease_Redock", _redock_receptor_info(), dock_cfg=_FAST_DOCK_CFG
    )
    assert clean.rmsd_angstrom is not None, clean.detail
    assert RMSD_NOT_COMPUTED_PREFIX not in (clean.detail or ""), clean.detail
