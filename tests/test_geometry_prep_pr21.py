"""Regression tests for summary PR 21 — geometry and prep.

Covers 07#2, 07#5, 07#9, 07#10, 07#13, 07#14, 07#15 and 08#10.

Every test here fails on 9e884a7 except the two marked as controls, which pin
behaviour that must *not* change.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest
from Bio.PDB import PDBIO, PDBParser

from docking_pro.chemistry import ccd_cache
from docking_pro.pipeline.covalent_prep import (
    detect_residue_type,
    meeko_rec_residue,
    parse_covalent_residue_token,
)
from docking_pro.pipeline.docking_engine import clear_run_warnings, consume_run_warnings
from docking_pro.pipeline.grid_box import auto_box_from_native_ligand
from docking_pro.pipeline.pocket_detection import (
    _box_from_coords,
    parse_fpocket_output,
    parse_p2rank_output,
)
from docking_pro.pipeline.prep_policy import (
    ReceptorPrepPolicy,
    ReceptorPrepRecord,
    classify_heteroresidue,
)
from docking_pro.pipeline.protein_prep import ChainSelect


# --------------------------------------------------------------------------
# PDB writing helper
#
# The altLoc column (17) must be present and blank. Omitting it shifts
# resName, chainID and resSeq one column left, and both Biopython and the
# pipeline's own fixed-column parser then read the wrong fields.
# --------------------------------------------------------------------------
class _PdbBuilder:
    def __init__(self) -> None:
        self._lines: list[str] = []
        self._serial = 1

    def atom(
        self,
        *,
        record: str = "ATOM  ",
        name: str = " CA ",
        resname: str = "ALA",
        chain: str = "A",
        resnum: int = 1,
        icode: str = " ",
        x: float = 0.0,
        y: float = 0.0,
        z: float = 0.0,
        element: str = "C",
    ) -> "_PdbBuilder":
        self._lines.append(
            f"{record}{self._serial:>5} {name:<4}{' '}{resname:>3} {chain}{resnum:>4}{icode}   "
            f"{x:8.3f}{y:8.3f}{z:8.3f}{1.00:6.2f}{20.00:6.2f}          {element:>2}"
        )
        self._serial += 1
        return self

    def write(self, path: Path) -> Path:
        path.write_text("\n".join(self._lines) + "\nEND\n", encoding="utf-8")
        return path


def _residues_in(pdb_path: Path) -> set[str]:
    structure = PDBParser(QUIET=True).get_structure("s", str(pdb_path))
    return {
        residue.get_resname().strip().upper()
        for model in structure
        for chain in model
        for residue in chain
    }


# ==========================================================================
# 07#2 — modified polymer residues must stay in the chain
# ==========================================================================
def test_selenomethionine_is_not_classified_as_a_cofactor() -> None:
    """MSE is part of the protein, not a cofactor to be stripped."""
    from docking_pro.pipeline.prep_policy import is_modified_polymer_residue

    assert is_modified_polymer_residue("MSE") is True
    # The catch-all still calls it a cofactor; the point is that the allowlist
    # is consulted first.
    assert classify_heteroresidue("MSE") == "cofactor"


@pytest.mark.parametrize("resname", ["MSE", "SEP", "TPO", "PTR", "HYP", "MLY", "CSO"])
def test_common_modified_residues_are_recognised(resname: str) -> None:
    from docking_pro.pipeline.prep_policy import is_modified_polymer_residue

    assert is_modified_polymer_residue(resname) is True


@pytest.mark.parametrize("resname", ["HOH", "ZN", "GOL", "ATP", "HEM"])
def test_waters_ions_buffers_and_real_cofactors_are_not_modified_residues(resname: str) -> None:
    """Control: the allowlist must not swallow genuine heterogens."""
    from docking_pro.pipeline.prep_policy import is_modified_polymer_residue

    assert is_modified_polymer_residue(resname) is False


def test_mse_survives_chain_extraction_under_the_default_remove_policy(tmp_path: Path) -> None:
    """The bug: MSE was deleted before PDBFixer could convert it to MET.

    On 9e884a7 the written structure has no MSE — the selenomethionine is gone
    and the backbone has a gap where it was.
    """
    source = (
        _PdbBuilder()
        .atom(name=" N  ", resname="ALA", resnum=1, x=0.0, y=0.0, z=0.0, element="N")
        .atom(name=" CA ", resname="ALA", resnum=1, x=1.5, y=0.0, z=0.0)
        .atom(record="HETATM", name=" CA ", resname="MSE", resnum=2, x=3.0, y=0.0, z=0.0)
        .atom(record="HETATM", name="SE  ", resname="MSE", resnum=2, x=4.0, y=1.0, z=0.0, element="SE")
        .atom(name=" CA ", resname="GLY", resnum=3, x=6.0, y=0.0, z=0.0)
        .atom(record="HETATM", name="ZN  ", resname=" ZN", resnum=401, x=20.0, y=0.0, z=0.0, element="ZN")
        .atom(record="HETATM", name=" O  ", resname="HOH", resnum=501, x=30.0, y=0.0, z=0.0, element="O")
        .write(tmp_path / "in.pdb")
    )

    structure = PDBParser(QUIET=True).get_structure("s", str(source))
    record = ReceptorPrepRecord(policy=ReceptorPrepPolicy())
    io = PDBIO()
    io.set_structure(structure)
    out = tmp_path / "out.pdb"
    io.save(str(out), ChainSelect(policy=ReceptorPrepPolicy(), record=record))

    kept = _residues_in(out)
    assert "MSE" in kept, "selenomethionine was deleted from the chain"
    assert "ALA" in kept and "GLY" in kept
    # The genuine heterogens are still removed by the default policy.
    assert "ZN" not in kept
    assert "HOH" not in kept
    # And the retention is recorded for the manifest.
    assert "MSE" in record.modified_residues_retained
    assert "MSE" not in record.cofactors_removed


# ==========================================================================
# 07#5 — fpocket scores
# ==========================================================================
def _fpocket_tree(tmp_path: Path, info_body: str, *, atoms: int = 7) -> tuple[Path, str]:
    stem = "rec"
    out_dir = tmp_path / "fp"
    nested = out_dir / f"{stem}_out"
    (nested / "pockets").mkdir(parents=True)
    (nested / f"{stem}_info.txt").write_text(info_body, encoding="utf-8")

    builder = _PdbBuilder()
    for i in range(atoms):
        builder.atom(name=" C  ", resname="ALA", resnum=i + 1, x=float(i), y=0.0, z=0.0)
    builder.write(nested / "pockets" / "pocket1_atm.pdb")
    return out_dir, stem


def test_fpocket_score_is_read_from_the_nested_report(tmp_path: Path) -> None:
    """The bug: the report was looked for one directory too high.

    On 9e884a7 `scores` stays empty and the score falls back to the atom count
    (7.0), which is then reported to the user as an fpocket score.
    """
    out_dir, stem = _fpocket_tree(
        tmp_path,
        "Pocket 1 :\n\tScore : \t0.342\n\tDruggability Score : \t0.981\n",
        atoms=7,
    )
    pockets = parse_fpocket_output(out_dir, stem)
    assert len(pockets) == 1
    assert pockets[0].score == pytest.approx(0.342)
    assert pockets[0].score != pytest.approx(7.0)


def test_druggability_score_does_not_overwrite_the_pocket_score(tmp_path: Path) -> None:
    """The bug: the unanchored regex also matched "Druggability Score :".

    It appears after "Score :", so on 9e884a7 the stored value is 0.981.
    """
    out_dir, stem = _fpocket_tree(
        tmp_path,
        "Pocket 1 :\n\tScore : \t0.342\n\tDruggability Score : \t0.981\n",
    )
    pockets = parse_fpocket_output(out_dir, stem)
    assert pockets[0].score == pytest.approx(0.342)


def test_score_regex_does_not_match_the_druggability_line() -> None:
    """Isolates the second half of 07#5.

    In the end-to-end test above the wrong report path masks this: the file is
    never read at all. Here the regex is checked directly. Unanchored, it
    matched "Druggability Score :" too, and since that line follows "Score :"
    it overwrote the real score.
    """
    from docking_pro.pipeline.pocket_detection import POCKET_SCORE_RE

    assert POCKET_SCORE_RE.search("\tScore : \t0.342") is not None
    assert POCKET_SCORE_RE.search("\tDruggability Score : \t0.981") is None


def test_unscored_pockets_raise_a_run_warning(tmp_path: Path) -> None:
    """An atom count must not be passed off silently as an fpocket score."""
    out_dir, stem = _fpocket_tree(tmp_path, "nothing parseable here\n")
    clear_run_warnings()
    try:
        pockets = parse_fpocket_output(out_dir, stem)
        warnings = consume_run_warnings()
    finally:
        clear_run_warnings()
    assert pockets, "the pocket should still be returned"
    assert any("not an fpocket score" in w for w in warnings), warnings


# ==========================================================================
# 07#9 — box centre must be the bounding-box midpoint
# ==========================================================================
def test_pocket_box_centre_is_the_bounding_box_midpoint() -> None:
    """The bug: centre was the centroid while size was the bbox extent.

    Nine atoms clustered at one end and one atom far away: the centroid sits
    near the cluster, several Angstrom from the midpoint the size was computed
    for, so the padding is asymmetric.
    """
    coords = np.array([[0.0, 0.0, 0.0]] * 9 + [[10.0, 0.0, 0.0]])
    center, size = _box_from_coords(coords, padding=1.0)
    assert center[0] == pytest.approx(5.0), "centre is not the bounding-box midpoint"
    assert size[0] == pytest.approx(12.0)
    # The box must actually contain every atom it was sized for.
    assert center[0] - size[0] / 2 <= 0.0
    assert center[0] + size[0] / 2 >= 10.0


def test_native_ligand_box_centre_is_the_bounding_box_midpoint(tmp_path: Path) -> None:
    """Same arithmetic in grid_box.auto_box_from_native_ligand."""
    builder = _PdbBuilder()
    for i in range(9):
        builder.atom(
            record="HETATM", name=f"C{i + 1:<3}", resname="LIG", resnum=1,
            x=0.0, y=0.0, z=0.0,
        )
    builder.atom(record="HETATM", name="C10 ", resname="LIG", resnum=1, x=10.0, y=0.0, z=0.0)
    pdb = builder.write(tmp_path / "lig.pdb")

    box = auto_box_from_native_ligand(str(pdb), "LIG", padding=1.0, log_result=False)
    cx, _, _ = box["center"]
    sx, _, _ = box["size"]
    assert cx == pytest.approx(5.0), "centre is the centroid, not the midpoint"
    assert cx - sx / 2 <= 0.0
    assert cx + sx / 2 >= 10.0


# ==========================================================================
# 07#10 — P2Rank box
# ==========================================================================
def _p2rank_csv(path: Path, *, center: tuple[float, float, float], residue_ids: str) -> Path:
    path.write_text(
        "rank,score,center_x,center_y,center_z,residue_ids\n"
        f"1,0.9,{center[0]},{center[1]},{center[2]},{residue_ids}\n",
        encoding="utf-8",
    )
    return path


def test_p2rank_fallback_size_does_not_double_count_padding(tmp_path: Path) -> None:
    """The bug: default_size is already an edge length.

    On 9e884a7, 20 A with the REST route's padding of 6.0 gives a 32 A cube.
    """
    csv_path = _p2rank_csv(tmp_path / "p.csv", center=(1.0, 2.0, 3.0), residue_ids="")
    pockets = parse_p2rank_output(csv_path, padding=6.0, top_n=3, receptor_pdb=None)
    assert len(pockets) == 1
    assert pockets[0].size == pytest.approx((20.0, 20.0, 20.0))


def test_p2rank_box_centre_comes_from_the_lining_residues(tmp_path: Path) -> None:
    """The bug: size from the lining residues, centre from P2Rank's CSV.

    The two reference frames disagree, so on 9e884a7 the box is centred at the
    CSV's (50, 50, 50) while sized for residues spanning x=0..10.
    """
    builder = _PdbBuilder()
    for resnum, x in ((10, 0.0), (11, 10.0)):
        builder.atom(name=" CA ", resname="ALA", chain="A", resnum=resnum, x=x, y=0.0, z=0.0)
    receptor = builder.write(tmp_path / "rec.pdb")

    csv_path = _p2rank_csv(
        tmp_path / "p.csv", center=(50.0, 50.0, 50.0), residue_ids="A_10 A_11"
    )
    pockets = parse_p2rank_output(csv_path, padding=1.0, top_n=3, receptor_pdb=receptor)
    assert len(pockets) == 1
    cx, cy, cz = pockets[0].center
    sx, _, _ = pockets[0].size
    assert (cx, cy, cz) != pytest.approx((50.0, 50.0, 50.0)), "centre still from the CSV"
    assert cx == pytest.approx(5.0)
    # Sized and centred on the same atoms, the box contains them.
    assert cx - sx / 2 <= 0.0
    assert cx + sx / 2 >= 10.0


# ==========================================================================
# 07#13 — chain handling
# ==========================================================================
def test_lower_case_chain_is_not_upper_cased_for_meeko() -> None:
    """The bug: validation found chain 'a', Meeko was told 'A'."""
    assert meeko_rec_residue("a", 797, "cys") == "a:CYS:797"


def test_meeko_rec_residue_still_upper_cases_the_residue_name() -> None:
    """Control: only the chain changed."""
    assert meeko_rec_residue("B", 797, "cys") == "B:CYS:797"


def test_blank_chain_token_is_accepted() -> None:
    """Meeko writes a blank chain as ':CYS:797'; the token could not express it."""
    from docking_pro.pipeline.covalent_prep import parse_covalent_residue_token_full

    chain, resnum, icode = parse_covalent_residue_token_full(":797")
    assert chain == ""
    assert resnum == 797
    assert icode == ""
    assert meeko_rec_residue(chain, resnum, "CYS") == ":CYS:797"


def test_multi_character_chain_token_is_accepted() -> None:
    """mmCIF entries past 62 chains produce multi-character chain IDs."""
    chain, resnum = parse_covalent_residue_token("AB:797")
    assert (chain, resnum) == ("AB", 797)


def test_parse_covalent_residue_token_still_rejects_nonsense() -> None:
    """Control: widening the token must not make it accept anything."""
    for bad in ("ASP797", "A:", ":", "A:12:3", "A-797"):
        with pytest.raises(ValueError):
            parse_covalent_residue_token(bad)


# ==========================================================================
# 07#14 — residue matching
# ==========================================================================
def test_hetatm_sharing_a_residue_number_is_not_reported_as_the_residue_type(
    tmp_path: Path,
) -> None:
    """The bug: the first residue with that number won, hetero flag ignored.

    The HETATM is written first here, which is what it takes to reach the bug;
    on 9e884a7 this returns "ZN" instead of "CYS".
    """
    pdb = (
        _PdbBuilder()
        .atom(record="HETATM", name="ZN  ", resname=" ZN", chain="A", resnum=797,
              x=0.0, y=0.0, z=0.0, element="ZN")
        .atom(name=" N  ", resname="CYS", chain="A", resnum=797, x=5.0, y=0.0, z=0.0, element="N")
        .atom(name=" CA ", resname="CYS", chain="A", resnum=797, x=6.0, y=0.0, z=0.0)
        .write(tmp_path / "rec.pdb")
    )
    assert detect_residue_type(pdb, "A", 797) == "CYS"


def test_insertion_code_variants_are_rejected_rather_than_guessed(tmp_path: Path) -> None:
    """The bug: 797 and 797A were indistinguishable.

    Meeko targets a residue by number alone, so when both exist the tether can
    land on either. On 9e884a7 this silently returns the first one.
    """
    pdb = (
        _PdbBuilder()
        .atom(name=" CA ", resname="SER", chain="A", resnum=797, icode=" ", x=0.0, y=0.0, z=0.0)
        .atom(name=" CA ", resname="CYS", chain="A", resnum=797, icode="A", x=5.0, y=0.0, z=0.0)
        .write(tmp_path / "rec.pdb")
    )
    with pytest.raises(ValueError, match="ambiguous"):
        detect_residue_type(pdb, "A", 797, icode="A")


def test_unambiguous_insertion_code_resolves(tmp_path: Path) -> None:
    """Only 797A exists, so Meeko's number match is safe."""
    pdb = (
        _PdbBuilder()
        .atom(name=" CA ", resname="CYS", chain="A", resnum=797, icode="A", x=5.0, y=0.0, z=0.0)
        .write(tmp_path / "rec.pdb")
    )
    assert detect_residue_type(pdb, "A", 797, icode="A") == "CYS"


# ==========================================================================
# 07#15 — MMFF return code
# ==========================================================================
#: build_conjugate_sdf refuses a ligand that does not carry the warhead
#: substructure, so the MMFF tests need a real acrylamide.
_ACRYLAMIDE_LIGAND = "C=CC(=O)NCc1ccccc1"
@pytest.mark.parametrize(
    ("status", "fragment"),
    [(-1, "no parameters"), (1, "did not converge")],
)
def test_mmff_failure_return_code_raises_a_run_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int, fragment: str
) -> None:
    """The bug: only a raised exception produced the warning.

    RDKit signals failure by returning -1 or 1, so on 9e884a7 both cases write
    un-optimized geometry and say nothing.
    """
    pytest.importorskip("rdkit")
    from docking_pro.pipeline import covalent_prep

    monkeypatch.setattr(
        covalent_prep.AllChem, "MMFFOptimizeMolecule", lambda *a, **k: status
    )
    clear_run_warnings()
    try:
        covalent_prep.build_conjugate_sdf(
            _ACRYLAMIDE_LIGAND,
            "acrylamide",
            tmp_path / "conj.sdf",
            residue_type="CYS",
            ligand_name="lig1",
        )
        warnings = consume_run_warnings()
    finally:
        clear_run_warnings()

    assert any("MMFF optimization failed" in w for w in warnings), warnings
    assert any(fragment in w for w in warnings), warnings


def test_mmff_success_raises_no_warning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Control: a converged optimisation stays silent."""
    pytest.importorskip("rdkit")
    from docking_pro.pipeline import covalent_prep

    monkeypatch.setattr(covalent_prep.AllChem, "MMFFOptimizeMolecule", lambda *a, **k: 0)
    clear_run_warnings()
    try:
        covalent_prep.build_conjugate_sdf(
            _ACRYLAMIDE_LIGAND, "acrylamide", tmp_path / "conj.sdf",
            residue_type="CYS", ligand_name="lig1",
        )
        warnings = consume_run_warnings()
    finally:
        clear_run_warnings()
    assert not [w for w in warnings if "MMFF" in w], warnings


# ==========================================================================
# 08#10 — a cached fetch failure must be honoured
# ==========================================================================
def test_fetch_failed_status_is_honoured_within_its_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    """The bug: only "missing" short-circuited, so every lookup re-fetched.

    On 9e884a7 `fetch_ccd_smiles` is called despite a fresh fetch_failed
    record — up to an 8 s network timeout per residue, every pose, every pass.
    """
    fresh = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(ccd_cache, "read_cached_ccd_smiles", lambda *a, **k: None)
    monkeypatch.setattr(
        ccd_cache,
        "read_cached_ccd_status",
        lambda *a, **k: {"status": "fetch_failed", "checked_at": fresh},
    )
    calls: list[str] = []

    def _no_network(resname: str, **kwargs: object) -> None:
        calls.append(resname)
        return None

    monkeypatch.setattr(ccd_cache, "fetch_ccd_smiles", _no_network)
    assert ccd_cache.ccd_smiles_for_resname("XYZ") is None
    assert calls == [], "a cached fetch failure was ignored and the network was hit again"


def test_stale_fetch_failed_status_allows_a_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    """The back-off is short: a transient failure must be retried later."""
    stale = (
        datetime.now(timezone.utc)
        - timedelta(seconds=ccd_cache._CCD_FETCH_FAILED_TTL_S + 60)
    ).isoformat()
    monkeypatch.setattr(ccd_cache, "read_cached_ccd_smiles", lambda *a, **k: None)
    monkeypatch.setattr(
        ccd_cache,
        "read_cached_ccd_status",
        lambda *a, **k: {"status": "fetch_failed", "checked_at": stale},
    )
    calls: list[str] = []
    monkeypatch.setattr(
        ccd_cache, "fetch_ccd_smiles", lambda resname, **k: calls.append(resname)
    )
    ccd_cache.ccd_smiles_for_resname("XYZ")
    assert calls == ["XYZ"], "a stale failure should be retried"


def test_missing_status_still_has_the_long_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    """Control: a confirmed 404 keeps its 24 h back-off."""
    recent = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    monkeypatch.setattr(ccd_cache, "read_cached_ccd_smiles", lambda *a, **k: None)
    monkeypatch.setattr(
        ccd_cache,
        "read_cached_ccd_status",
        lambda *a, **k: {"status": "missing", "checked_at": recent},
    )
    calls: list[str] = []
    monkeypatch.setattr(
        ccd_cache, "fetch_ccd_smiles", lambda resname, **k: calls.append(resname)
    )
    assert ccd_cache.ccd_smiles_for_resname("XYZ") is None
    assert calls == []
