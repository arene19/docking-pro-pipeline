"""Tests for pipeline dry-run validation."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from docking_pro.paths import set_active_station
from docking_pro.pipeline.dry_run import validate_pipeline_config
from docking_pro.workspace.manager import create_station, delete_station


@pytest.fixture
def demo_station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"))
    station_id = create_station("DryRunTest")
    set_active_station(station_id)
    yield station_id, tmp_path
    set_active_station(None)
    delete_station(station_id)


def test_dry_run_valid_demo_config(demo_station, monkeypatch):
    station_id, tmp_path = demo_station
    from docking_pro.workspace.manager import load_station_config

    config = load_station_config(station_id)
    assert config
    for receptor in (config.get("receptors") or {}).values():
        receptor["flexible_residues"] = []

    raw_dir = tmp_path / "workspaces" / station_id / "proteins" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    fixture_pdb = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    (raw_dir / "6WV3.pdb").write_text(fixture_pdb.read_text(encoding="utf-8"))

    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert result.ok, result.errors
    assert len(result.messages) >= 1


def test_dry_run_warns_when_pdb_missing_offline(demo_station) -> None:
    station_id, _tmp_path = demo_station
    from docking_pro.workspace.manager import load_station_config

    config = load_station_config(station_id)
    for receptor in (config.get("receptors") or {}).values():
        receptor["flexible_residues"] = []

    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert not result.ok
    assert any("air-gapped" in message.lower() for message in result.messages)


def test_dry_run_fails_without_ligands():
    config = {"project_name": "Empty", "receptors": {}, "ligands": {}}
    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert not result.ok
    assert any("ligand" in e.lower() for e in result.errors)


# ---------------------------------------------------------------------------
# The preview is a prediction about the run, so it must apply the run's rules
# ---------------------------------------------------------------------------

# Tetrodotoxin, SA 7.14 against the 6.0 default. Measured; the control below
# asserts the gate really rejects it, so a scorer change cannot leave this
# testing nothing.
_SA_OVER_THRESHOLD = (
    "OC[C@]12[C@@H](O)[C@H](O)[C@@]3(O)[C@@H](O)[C@H]4O[C@](O)(N=C(N)N4)"
    "[C@@H]1[C@@H]3O2"
)


def _preview_messages(ligand_name: str) -> list[str]:
    config = {
        "ligands": {
            "lig_one": {"smiles": "CCO", "active": True},
            ligand_name: {"smiles": _SA_OVER_THRESHOLD, "active": True},
        },
        "receptors": {
            "T1": {
                "pdb_id": "6WV3",
                "chain": "A",
                "active": True,
                "native_ligand_resname": "SWF",
            }
        },
        "workflow": {},
    }
    return list(validate_pipeline_config(config, download_missing_pdb=False).messages)


def test_the_preview_does_not_promise_to_skip_a_reference_ligand() -> None:
    """"Pre-dock filter would skip N" is a promise about the run that follows.

    Since the owner's decision of 2026-12-31 the run exempts reference ligands
    from the PAINS and SA gates, so a preview that still counted them would
    tell a professor their sanity check is about to be dropped and then dock it
    anyway. A surface stating something untrue is the defect #336, #337 and
    #341 each closed one route to; this is the same thing one layer up.
    """
    assert not [m for m in _preview_messages("probe_ref") if "would skip" in m], (
        "the preview still counts an exempt reference ligand: "
        + str(_preview_messages("probe_ref"))
    )

    # Control, same molecule: under a non-reference name the preview says it,
    # so the assertion above is about the exemption and not about a preview
    # that never mentions skipping at all.
    plain = [m for m in _preview_messages("probe_hard") if "would skip" in m]
    assert plain, f"precondition: the preview must count an ordinary skip: {plain}"
    assert "1 parent ligand(s)" in plain[0], plain
