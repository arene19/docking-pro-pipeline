"""Tests for PDB structural quality metadata parsing (resolution / R-free /
experimental method) — Task 1, PDB structural quality gate.

Fixtures are small hand-built legacy-PDB header snippets modeled on real RCSB
header text (verified against live downloads of 1HSG, 6WV3, 1BNA, 6VXX, and
1D3Z during development), not full downloaded files.
"""

from __future__ import annotations

from docking_pro.pipeline.pdb_quality import (
    RESOLUTION_WARNING_THRESHOLD_ANGSTROM,
    PdbQualityMetadata,
    parse_pdb_quality_metadata,
)
from docking_pro.pipeline import pdb_quality as pdb_quality_module

# High-resolution X-ray structure with a populated R-free value (modeled on 6WV3).
_XRAY_HIGH_RES = """\
HEADER    OXIDOREDUCTASE                          01-JAN-20   XXXX              
EXPDTA    X-RAY DIFFRACTION                                                     
REMARK   2                                                                      
REMARK   2 RESOLUTION.    2.20 ANGSTROMS.                                       
REMARK   3                                                                      
REMARK   3 REFINEMENT.                                                          
REMARK   3   PROGRAM     : PHENIX                                               
REMARK   3  FIT TO DATA USED IN REFINEMENT.                                     
REMARK   3   CROSS-VALIDATION METHOD          : THROUGHOUT                      
REMARK   3   FREE R VALUE TEST SET SELECTION  : RANDOM                          
REMARK   3   R VALUE            (WORKING SET) : 0.183                           
REMARK   3   FREE R VALUE                     : 0.223                           
REMARK   3   FREE R VALUE TEST SET SIZE   (%) : 4.840                           
REMARK   3   FREE R VALUE TEST SET COUNT      : 1205                            
ATOM      1  N   ALA A   1      10.000  10.000  10.000  1.00 20.00           N  
"""

# Coarse-resolution X-ray structure with no R-free reported (modeled on 1BNA,
# an older legacy deposit that never refined a free-R set).
_XRAY_COARSE_RES = """\
HEADER    DNA                                     01-JAN-20   YYYY              
EXPDTA    X-RAY DIFFRACTION                                                     
REMARK   2                                                                      
REMARK   2 RESOLUTION.    3.20 ANGSTROMS.                                       
REMARK   3                                                                      
REMARK   3  FIT TO DATA USED IN REFINEMENT.                                     
REMARK   3   FREE R VALUE TEST SET SELECTION  : NULL                            
REMARK   3   FREE R VALUE                     : NULL                            
REMARK   3   FREE R VALUE TEST SET SIZE   (%) : NULL                            
ATOM      1  P   DA  A   1      10.000  10.000  10.000  1.00 20.00           P  
"""

# Solution NMR ensemble — no resolution line at all (modeled on 1D3Z).
_NMR_ENSEMBLE = """\
HEADER    PROTEIN BINDING                         01-JAN-20   ZZZZ              
EXPDTA    SOLUTION NMR                                                          
REMARK   2                                                                      
REMARK   2 RESOLUTION. NOT APPLICABLE.                                         
MODEL        1                                                                  
ATOM      1  N   MET A   1      10.000  10.000  10.000  1.00  0.00           N  
ENDMDL                                                                          
"""

# Cryo-EM structure — uses the same REMARK 2 RESOLUTION line as X-ray, but
# REMARK 3 is EM-specific and carries no FREE R VALUE line (modeled on 6VXX).
_CRYO_EM = """\
HEADER    VIRAL PROTEIN                           01-JAN-20   WWWW              
EXPDTA    ELECTRON MICROSCOPY                                                   
REMARK   2                                                                      
REMARK   2 RESOLUTION.    2.80 ANGSTROMS.                                       
REMARK   3                                                                      
REMARK   3 REFINEMENT.                                                          
REMARK   3   SOFTWARE PACKAGES      : RELION, CRYOSPARC                        
REMARK   3 EM IMAGE RECONSTRUCTION STATISTICS                                   
REMARK   3   EFFECTIVE RESOLUTION (ANGSTROMS)  : 2.800                          
ATOM      1  N   ALA A   1      10.000  10.000  10.000  1.00 20.00           N  
"""

# Legacy/obsolete-style entry with no REMARK 2/3 metadata at all.
_NO_HEADER_METADATA = """\
HEADER    UNKNOWN                                 01-JAN-70   0000              
ATOM      1  N   ALA A   1      10.000  10.000  10.000  1.00 20.00           N  
"""


def test_parses_high_resolution_xray_with_r_free():
    result = parse_pdb_quality_metadata(_XRAY_HIGH_RES)
    assert result["resolution_angstrom"] == 2.20
    assert result["r_free"] == 0.223
    assert result["experimental_method"] == "X-RAY DIFFRACTION"


def test_r_free_parser_does_not_match_sibling_test_set_lines():
    """FREE R VALUE TEST SET SIZE/COUNT lines share a prefix but must not be
    mistaken for the FREE R VALUE line itself."""
    result = parse_pdb_quality_metadata(_XRAY_HIGH_RES)
    assert result["r_free"] == 0.223
    assert result["r_free"] != 4.840
    assert result["r_free"] != 1205


def test_parses_coarse_resolution_xray_without_r_free():
    result = parse_pdb_quality_metadata(_XRAY_COARSE_RES)
    assert result["resolution_angstrom"] == 3.20
    assert result["r_free"] is None
    assert result["experimental_method"] == "X-RAY DIFFRACTION"


def test_parses_nmr_structure_with_no_resolution():
    result = parse_pdb_quality_metadata(_NMR_ENSEMBLE)
    assert result["resolution_angstrom"] is None
    assert result["r_free"] is None
    assert result["experimental_method"] == "SOLUTION NMR"


def test_parses_cryo_em_resolution_and_method():
    """Cryo-EM entries use the same REMARK 2 RESOLUTION line as X-ray, but
    have no FREE R VALUE line in their EM-specific REMARK 3 block."""
    result = parse_pdb_quality_metadata(_CRYO_EM)
    assert result["resolution_angstrom"] == 2.80
    assert result["r_free"] is None
    assert result["experimental_method"] == "ELECTRON MICROSCOPY"


def test_missing_header_metadata_does_not_crash():
    result = parse_pdb_quality_metadata(_NO_HEADER_METADATA)
    assert result == {
        "resolution_angstrom": None,
        "r_free": None,
        "experimental_method": None,
    }


def test_parse_empty_text_does_not_crash():
    result = parse_pdb_quality_metadata("")
    assert result["resolution_angstrom"] is None
    assert result["r_free"] is None
    assert result["experimental_method"] is None


def test_metadata_resolution_is_coarse_threshold_boundary():
    at_threshold = PdbQualityMetadata(resolution_angstrom=RESOLUTION_WARNING_THRESHOLD_ANGSTROM)
    just_over = PdbQualityMetadata(resolution_angstrom=RESOLUTION_WARNING_THRESHOLD_ANGSTROM + 0.01)
    just_under = PdbQualityMetadata(resolution_angstrom=RESOLUTION_WARNING_THRESHOLD_ANGSTROM - 0.01)

    assert at_threshold.resolution_is_coarse is False
    assert just_over.resolution_is_coarse is True
    assert just_under.resolution_is_coarse is False


def test_metadata_resolution_is_coarse_none_is_false():
    assert PdbQualityMetadata(resolution_angstrom=None).resolution_is_coarse is False


def test_metadata_is_ensemble_method():
    assert PdbQualityMetadata(experimental_method="SOLUTION NMR").is_ensemble_method is True
    assert PdbQualityMetadata(experimental_method="X-RAY DIFFRACTION").is_ensemble_method is False
    assert PdbQualityMetadata(experimental_method=None).is_ensemble_method is False


def test_metadata_to_dict_round_trips():
    meta = PdbQualityMetadata(resolution_angstrom=1.8, r_free=0.21, experimental_method="X-RAY DIFFRACTION")
    as_dict = meta.to_dict()
    assert as_dict == {
        "resolution_angstrom": 1.8,
        "r_free": 0.21,
        "experimental_method": "X-RAY DIFFRACTION",
    }


def _reset_paths(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()


def test_ensure_pdb_quality_cached_parses_and_persists_sidecar(monkeypatch, tmp_path):
    _reset_paths(monkeypatch, tmp_path)
    from docking_pro.paths import rel

    pdb_path = tmp_path / "6WV3.pdb"
    pdb_path.write_text(_XRAY_HIGH_RES, encoding="utf-8")

    metadata = pdb_quality_module.ensure_pdb_quality_cached("6WV3", pdb_path)
    assert metadata.resolution_angstrom == 2.20
    assert metadata.r_free == 0.223

    sidecar_path = rel("results", "pdb_quality.json")
    assert sidecar_path.is_file()

    cached = pdb_quality_module.get_cached_pdb_quality("6wv3")
    assert cached is not None
    assert cached.resolution_angstrom == 2.20


def test_ensure_pdb_quality_cached_skips_reparse_when_already_cached(monkeypatch, tmp_path):
    _reset_paths(monkeypatch, tmp_path)

    pdb_path = tmp_path / "1ABC.pdb"
    pdb_path.write_text(_XRAY_HIGH_RES, encoding="utf-8")
    pdb_quality_module.ensure_pdb_quality_cached("1ABC", pdb_path)

    calls: list[str] = []
    original = pdb_quality_module.parse_pdb_quality_metadata

    def _tracking_parse(text: str) -> dict:
        calls.append(text)
        return original(text)

    monkeypatch.setattr(pdb_quality_module, "parse_pdb_quality_metadata", _tracking_parse)
    pdb_quality_module.ensure_pdb_quality_cached("1ABC", pdb_path)
    assert calls == []


def test_ensure_pdb_quality_cached_missing_file_returns_empty_metadata(monkeypatch, tmp_path):
    _reset_paths(monkeypatch, tmp_path)
    metadata = pdb_quality_module.ensure_pdb_quality_cached("NOPE", tmp_path / "does_not_exist.pdb")
    assert metadata.resolution_angstrom is None
    assert metadata.r_free is None
    assert metadata.experimental_method is None


def test_get_cached_pdb_quality_missing_entry_returns_none(monkeypatch, tmp_path):
    _reset_paths(monkeypatch, tmp_path)
    assert pdb_quality_module.get_cached_pdb_quality("MISSING") is None


def test_ensure_pdb_quality_cached_reparses_when_source_file_replaced(monkeypatch, tmp_path):
    """A newer mtime on the source PDB (e.g. a custom re-upload reusing the same
    id) must invalidate the cached quality metadata rather than serving stale
    data forever."""
    _reset_paths(monkeypatch, tmp_path)
    import os
    import time

    pdb_path = tmp_path / "1ABC.pdb"
    pdb_path.write_text(_XRAY_HIGH_RES, encoding="utf-8")
    first = pdb_quality_module.ensure_pdb_quality_cached("1ABC", pdb_path)
    assert first.resolution_angstrom == 2.20

    # Simulate the file being replaced with a different structure later.
    time.sleep(0.01)
    pdb_path.write_text(_XRAY_COARSE_RES, encoding="utf-8")
    newer = time.time() + 5
    os.utime(pdb_path, (newer, newer))

    second = pdb_quality_module.ensure_pdb_quality_cached("1ABC", pdb_path)
    assert second.resolution_angstrom != first.resolution_angstrom

    cached = pdb_quality_module.get_cached_pdb_quality("1ABC")
    assert cached is not None
    assert cached.resolution_angstrom == second.resolution_angstrom


def test_ensure_pdb_quality_cached_no_source_mtime_still_serves_cache(monkeypatch, tmp_path):
    """If mtime bookkeeping is unavailable (e.g. legacy sidecar entries written
    before this fix), the cache is still served rather than reparsing forever."""
    _reset_paths(monkeypatch, tmp_path)
    from docking_pro.paths import rel

    pdb_path = tmp_path / "1ABC.pdb"
    pdb_path.write_text(_XRAY_HIGH_RES, encoding="utf-8")
    pdb_quality_module.ensure_pdb_quality_cached("1ABC", pdb_path)

    # Simulate a legacy sidecar entry with no "_source_mtime" key.
    sidecar_path = rel("results", "pdb_quality.json")
    import json

    data = json.loads(sidecar_path.read_text(encoding="utf-8"))
    del data["1ABC"]["_source_mtime"]
    sidecar_path.write_text(json.dumps(data), encoding="utf-8")

    calls: list[str] = []
    original = pdb_quality_module.parse_pdb_quality_metadata

    def _tracking_parse(text: str) -> dict:
        calls.append(text)
        return original(text)

    monkeypatch.setattr(pdb_quality_module, "parse_pdb_quality_metadata", _tracking_parse)
    pdb_quality_module.ensure_pdb_quality_cached("1ABC", pdb_path)
    assert calls == []
