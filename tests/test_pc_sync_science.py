from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from docking_pro.pipeline import docking_engine
from docking_pro.validation import receptor_validation
from docking_pro.workflow import results_view


CORRECT_ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
MISLABELED_ASPIRIN = "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O"


def _minimal_pdb() -> str:
    return (
        "ATOM      1  N   ASN A  10      11.104  13.207   8.000  1.00 20.00           N  \n"
        "ATOM      2  CA  ASN A  10      12.000  12.100   8.000  1.00 20.00           C  \n"
        "ATOM      3  CB  ASN A  10      13.300  12.700   8.000  1.00 20.00           C  \n"
        "ATOM      4  CG  ASN A  10      14.300  11.700   8.000  1.00 20.00           C  \n"
        "HETATM    5  C1  LIG A 501      15.000  10.000   8.000  1.00 20.00           C  \n"
        "HETATM    6  C2  LIG A 501      16.000  10.000   8.000  1.00 20.00           C  \n"
        "HETATM    7  C3  LIG A 501      17.000  10.000   8.000  1.00 20.00           C  \n"
        "HETATM    8  C4  LIG A 501      18.000  10.000   8.000  1.00 20.00           C  \n"
        "HETATM    9  C5  LIG A 501      19.000  10.000   8.000  1.00 20.00           C  \n"
        "HETATM   10 ZN    ZN A 600      20.000  10.000   8.000  1.00 20.00          ZN  \n"
        "HETATM   11  O   HOH A 700      21.000  10.000   8.000  1.00 20.00           O  \n"
        "END\n"
    )


def test_aspirin_default_is_correct() -> None:
    sources = [
        Path("config/default.yaml"),
        Path("data/examples/demo_ligands.csv"),
        Path("data/examples/sample_report_pack/admet_profile.csv"),
    ]
    for path in sources:
        text = path.read_text(encoding="utf-8")
        assert CORRECT_ASPIRIN in text
        assert MISLABELED_ASPIRIN not in text


def test_fingerprint_changes_for_scientific_inputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdb = tmp_path / "receptor.pdb"
    pdb.write_text(_minimal_pdb(), encoding="utf-8")
    monkeypatch.setattr(
        receptor_validation,
        "load_config",
        lambda *_args, **_kwargs: {
            "docking_params": {"random_seed": 42, "scoring_engine": "vina"},
            "workflow": {"allow_flexible_rigid_fallback": False},
        },
    )
    receptor = {
        "chain": "A",
        "native_ligand_resname": "LIG",
        "native_ligand_chain": "A",
        "flexible_residues": ["A:10"],
        "retain_heterogens": True,
    }
    native = {"resname": "LIG", "chain": "A", "resnum": 501}
    box = {"center": [1.0, 2.0, 3.0], "size": [20.0, 20.0, 20.0]}
    first, inputs = receptor_validation.build_redocking_setup_fingerprint(
        "target", receptor, raw_pdb=pdb, native=native, box_params=box
    )
    assert first
    assert inputs["heterogens"]["inventory"]["competing_ligand"] == ["LIG:A:501"]
    assert inputs["heterogens"]["inventory"]["metals"] == ["ZN:A:600"]

    changed_grid, _ = receptor_validation.build_redocking_setup_fingerprint(
        "target",
        receptor,
        raw_pdb=pdb,
        native=native,
        box_params={**box, "size": [22.0, 20.0, 20.0]},
    )
    assert changed_grid != first


def test_old_or_changed_redocking_result_is_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sidecar = tmp_path / "redocking_validation.json"
    monkeypatch.setattr(receptor_validation, "_redocking_sidecar_path", lambda: sidecar)
    monkeypatch.setattr(
        receptor_validation,
        "build_redocking_setup_fingerprint",
        lambda *_args, **_kwargs: ("current", {"schema": 1}),
    )
    receptor_validation.save_redocking_result(
        receptor_validation.RedockingResult(
            target_name="target", status="pass", setup_fingerprint="old"
        )
    )
    result = receptor_validation.redocking_result_with_freshness("target", {})
    assert result is not None
    assert result.stale is True
    assert result.passed is False
    assert "changed" in result.stale_reason


def test_redocking_check_semantics_never_pass_stale_or_failure() -> None:
    for status, expected in [
        ("pass", "pass"),
        ("marginal", "warning"),
        ("fail", "failure"),
        ("error", "failure"),
        ("no_native_ligand", "unavailable"),
    ]:
        result = receptor_validation.RedockingResult(target_name="target", status=status)
        assert result.passed is (status == "pass")
        assert receptor_validation.redocking_semantic_status(result) == expected
    stale = receptor_validation.RedockingResult(
        target_name="target", status="pass", stale=True, stale_reason="changed"
    )
    assert stale.passed is False
    assert receptor_validation.redocking_semantic_status(stale) == "warning"


def test_flex_omission_fails_closed_without_authorization(tmp_path: Path) -> None:
    rigid = tmp_path / "rigid.pdbqt"
    flex = tmp_path / "flex.pdbqt"
    rigid.write_text("ATOM\n", encoding="utf-8")
    flex.write_text("BEGIN_RES ASN A 10\nEND_RES ASN A 10\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"A:11"):
        docking_engine._validated_flex_outputs(
            receptor_pdbqt="original.pdbqt",
            rigid_output=rigid,
            flex_output=flex,
            requested=["A:10", "A:11"],
            target_name="target",
            allow_flexible_rigid_fallback=False,
        )


def test_complete_flex_prep_records_flex(tmp_path: Path) -> None:
    rigid = tmp_path / "rigid.pdbqt"
    flex = tmp_path / "flex.pdbqt"
    rigid.write_text("ATOM\n", encoding="utf-8")
    flex.write_text(
        "BEGIN_RES ASN A 10\nEND_RES ASN A 10\nBEGIN_RES TYR A 11\nEND_RES TYR A 11\n",
        encoding="utf-8",
    )
    receptor, flex_path, mode = docking_engine._validated_flex_outputs(
        receptor_pdbqt="original.pdbqt",
        rigid_output=rigid,
        flex_output=flex,
        requested=["A:10", "A:11"],
        target_name="target",
        allow_flexible_rigid_fallback=False,
    )
    assert mode == "FLEX"
    assert flex_path == str(flex)
    assert receptor == str(rigid)


def test_flex_file_without_begin_res_is_not_flex(tmp_path: Path) -> None:
    rigid = tmp_path / "rigid.pdbqt"
    flex = tmp_path / "flex.pdbqt"
    rigid.write_text("ATOM\n", encoding="utf-8")
    flex.write_text("FLEX\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"A:10"):
        docking_engine._validated_flex_outputs(
            receptor_pdbqt="original.pdbqt",
            rigid_output=rigid,
            flex_output=flex,
            requested=["A:10"],
            target_name="target",
            allow_flexible_rigid_fallback=False,
        )


def test_used_features_payload_reports_engine_and_fallback() -> None:
    df = pd.DataFrame(
        [
            {
                "run_id": "run_1",
                "scoring_engine": "gnina",
                "docking_mode_used": "RIGID FALLBACK",
                "param_fingerprint": "abc",
            }
        ]
    )
    payload = results_view.used_features_payload(df, scope="comparable", selected_run_id="run_1")
    assert payload["scoring_engine"] == "gnina"
    assert payload["fallback_used"] is True
    assert payload["comparable_identity"]["param_fingerprint"] == "abc"


def test_setup_page_does_not_paint_stale_redock_green() -> None:
    page = Path("web/src/pages/SetupPage.tsx").read_text(encoding="utf-8")
    assert "redockIsFreshPass" in page
    assert 'redock.status === "pass" ? "success"' not in page
    assert "Stale —" in page
