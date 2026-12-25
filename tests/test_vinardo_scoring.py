"""Vinardo as a second scoring function.

The point of these tests is the ``Vina(sf_name=...)`` boundary. Every call site
in :mod:`docking_pro.pipeline.docking_engine` used to hardcode ``"vina"``; a
future refactor that quietly reintroduces that must fail here rather than ship
a run scored by a function the user did not ask for.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pandas as pd
import pytest

from docking_pro.pipeline import docking_engine
from docking_pro.pipeline.docking_engine import (
    VINA_SCORING_FUNCTIONS,
    resolve_sf_name,
)


class _RecordingVina:
    """Stand-in for ``vina.Vina`` that records the ``sf_name`` it was built with."""

    instances: list["_RecordingVina"] = []
    #: Per-sf_name affinities, so a test can show the two functions disagree.
    scores: dict[str, list[float]] = {"vina": [-8.5], "vinardo": [-6.25]}

    def __init__(self, sf_name="vina", cpu=1, seed=42, verbosity=0):
        self.sf_name = sf_name
        type(self).instances.append(self)

    def set_receptor(self, **kwargs):
        self.receptor = kwargs

    def set_ligand_from_file(self, path):
        self.ligand = path

    def compute_vina_maps(self, **kwargs):
        self.maps = kwargs

    def load_maps(self, prefix):
        self.maps_prefix = prefix

    def write_maps(self, prefix):
        self.written_maps = prefix

    def dock(self, **kwargs):
        self.docked = kwargs

    def energies(self, n_poses=9):
        return [[score] for score in type(self).scores[self.sf_name]]

    def write_poses(self, path, n_poses=1, overwrite=True):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        lines = []
        for index, score in enumerate(type(self).scores[self.sf_name], start=1):
            lines.append(f"MODEL     {index:4d}")
            lines.append(f"REMARK VINA RESULT:    {score:.3f}      0.000      0.000")
            lines.append(
                "ATOM      1  C   UNL     1       0.000   0.000   0.000  1.00  0.00     0.000 C"
            )
            lines.append("ENDMDL")
        Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def recording_vina(monkeypatch):
    """Install ``_RecordingVina`` as the ``vina`` module's ``Vina``."""
    _RecordingVina.instances = []
    module = types.ModuleType("vina")
    module.Vina = _RecordingVina  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "vina", module)
    return _RecordingVina


@pytest.fixture
def ligand_and_receptor(tmp_path: Path) -> tuple[Path, Path]:
    receptor = tmp_path / "receptor.pdbqt"
    receptor.write_text("ATOM      1  N   ALA A   1       0.000   0.000   0.000\n", encoding="utf-8")
    ligand = tmp_path / "lig1.pdbqt"
    ligand.write_text("ATOM      1  C   UNL     1       0.000   0.000   0.000\n", encoding="utf-8")
    return receptor, ligand


BOX = {"center": [0.0, 0.0, 0.0], "size": [20.0, 20.0, 20.0]}


# --------------------------------------------------------------------------
# resolve_sf_name
# --------------------------------------------------------------------------


def test_supported_scoring_functions() -> None:
    assert VINA_SCORING_FUNCTIONS == ("vina", "vinardo")
    assert resolve_sf_name("vina") == "vina"
    assert resolve_sf_name("Vinardo") == "vinardo"
    assert resolve_sf_name(None) == "vina"
    assert resolve_sf_name("") == "vina"


@pytest.mark.parametrize("engine", ["ad4", "gnina", "smina", "vinardoo"])
def test_unknown_scoring_function_is_refused_not_silently_vina(engine: str) -> None:
    """An unrecognised engine must raise, never fall back to Vina.

    Falling back is how a run gets scored by a function the user did not pick —
    the exact failure this plumbing replaced.
    """
    with pytest.raises(ValueError, match="Unsupported scoring function"):
        resolve_sf_name(engine)


# --------------------------------------------------------------------------
# the Vina(sf_name=...) boundary
# --------------------------------------------------------------------------


def test_single_dock_passes_the_requested_function_to_vina(
    recording_vina, ligand_and_receptor, tmp_path, monkeypatch
) -> None:
    receptor, ligand = ligand_and_receptor
    monkeypatch.setattr(
        docking_engine, "prepare_flexible_receptor", lambda *a, **k: (str(receptor), "")
    )
    result = docking_engine._run_vina_docking_impl(
        str(receptor),
        str(ligand),
        str(tmp_path / "out.pdbqt"),
        BOX,
        scoring_engine="vinardo",
    )
    assert [instance.sf_name for instance in recording_vina.instances] == ["vinardo"]
    assert result.scoring_engine == "vinardo"
    assert result.success


def test_single_dock_defaults_to_vina(
    recording_vina, ligand_and_receptor, tmp_path, monkeypatch
) -> None:
    receptor, ligand = ligand_and_receptor
    monkeypatch.setattr(
        docking_engine, "prepare_flexible_receptor", lambda *a, **k: (str(receptor), "")
    )
    docking_engine._run_vina_docking_impl(
        str(receptor), str(ligand), str(tmp_path / "out.pdbqt"), BOX
    )
    assert [instance.sf_name for instance in recording_vina.instances] == ["vina"]


def test_map_reuse_dock_passes_the_requested_function(
    recording_vina, ligand_and_receptor, tmp_path
) -> None:
    """Maps are scoring-function specific — the map-reuse path must not drop the name."""
    _, ligand = ligand_and_receptor
    result = docking_engine._dock_with_precomputed_maps(
        str(tmp_path / "maps"),
        str(ligand),
        str(tmp_path / "out.pdbqt"),
        "T1",
        8,
        9,
        1.0,
        3.0,
        42,
        1,
        scoring_engine="vinardo",
    )
    assert [instance.sf_name for instance in recording_vina.instances] == ["vinardo"]
    assert result.scoring_engine == "vinardo"


def test_batch_passes_the_requested_function_to_every_vina(
    recording_vina, ligand_and_receptor, tmp_path, monkeypatch
) -> None:
    """Both the map-setup Vina and every per-ligand Vina get the run's function."""
    receptor, ligand = ligand_and_receptor
    second = tmp_path / "lig2.pdbqt"
    second.write_text(ligand.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(
        docking_engine, "prepare_flexible_receptor", lambda *a, **k: (str(receptor), "")
    )
    monkeypatch.setenv("_DOCKING_PRO_VINA_WORKER", "1")
    monkeypatch.setattr(docking_engine, "rel", lambda *parts: tmp_path.joinpath(*parts))

    payload = {
        "ligand_jobs": [
            {
                "ligand_name": path.stem,
                "ligand_pdbqt": str(path),
                "output_pdbqt": str(tmp_path / f"{path.stem}_out.pdbqt"),
            }
            for path in (ligand, second)
        ],
        "receptor_pdbqt": str(receptor),
        "target_name": "T1",
        "box_params": BOX,
        "scoring_engine": "vinardo",
    }
    rows = docking_engine._run_vina_screening_batch_impl(payload)
    assert rows
    assert {instance.sf_name for instance in recording_vina.instances} == {"vinardo"}
    assert {row["scoring_engine"] for row in rows} == {"vinardo"}


def test_virtual_screening_refuses_an_unsupported_engine(tmp_path) -> None:
    with pytest.raises(ValueError, match="Unsupported scoring function"):
        docking_engine.virtual_screening(
            ligand_pdbqt_dir=tmp_path,
            receptor_pdbqt=str(tmp_path / "r.pdbqt"),
            target_name="T1",
            box_params=BOX,
            output_dir=tmp_path / "out",
            scoring_engine="ad4",
        )


def test_map_cache_prefix_separates_the_two_functions(
    recording_vina, ligand_and_receptor, tmp_path, monkeypatch
) -> None:
    """A Vinardo batch must never load Vina maps left at the same prefix."""
    receptor, ligand = ligand_and_receptor
    second = tmp_path / "lig2.pdbqt"
    second.write_text(ligand.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(
        docking_engine, "prepare_flexible_receptor", lambda *a, **k: (str(receptor), "")
    )
    monkeypatch.setenv("_DOCKING_PRO_VINA_WORKER", "1")
    monkeypatch.setattr(docking_engine, "rel", lambda *parts: tmp_path.joinpath(*parts))

    def run(engine: str) -> str:
        recording_vina.instances = []
        payload = {
            "ligand_jobs": [
                {
                    "ligand_name": path.stem,
                    "ligand_pdbqt": str(path),
                    "output_pdbqt": str(tmp_path / f"{path.stem}_{engine}.pdbqt"),
                }
                for path in (ligand, second)
            ],
            "receptor_pdbqt": str(receptor),
            "target_name": "T1",
            "box_params": BOX,
            "scoring_engine": engine,
        }
        docking_engine._run_vina_screening_batch_impl(payload)
        written = [
            getattr(instance, "written_maps", None) for instance in recording_vina.instances
        ]
        return next(prefix for prefix in written if prefix)

    vina_prefix = run("vina")
    vinardo_prefix = run("vinardo")
    assert vina_prefix != vinardo_prefix
    assert vina_prefix.endswith("_vina")
    assert vinardo_prefix.endswith("_vinardo")


def test_the_two_functions_report_different_scores(
    recording_vina, ligand_and_receptor, tmp_path, monkeypatch
) -> None:
    """Same receptor, same ligand, two functions, two different numbers.

    The fixture's scores stand in for the real measurement recorded in
    docs/VALIDATION.md (Vinardo runs ~1.5-3 kcal/mol less negative than Vina on
    1HSG). What this asserts is that the two numbers reach the result rows
    separately and are labelled with the function that produced them — a test
    asserting only "returns a float" would pass with sf_name hardcoded.
    """
    receptor, ligand = ligand_and_receptor
    monkeypatch.setattr(
        docking_engine, "prepare_flexible_receptor", lambda *a, **k: (str(receptor), "")
    )
    results = {}
    for engine in ("vina", "vinardo"):
        results[engine] = docking_engine._run_vina_docking_impl(
            str(receptor),
            str(ligand),
            str(tmp_path / f"out_{engine}.pdbqt"),
            BOX,
            scoring_engine=engine,
        )
    assert results["vina"].best_affinity != results["vinardo"].best_affinity
    assert results["vina"].best_affinity == pytest.approx(-8.5)
    assert results["vinardo"].best_affinity == pytest.approx(-6.25)
    assert results["vina"].scoring_engine == "vina"
    assert results["vinardo"].scoring_engine == "vinardo"


# --------------------------------------------------------------------------
# the Vina-derived binder band must not be reused for Vinardo
# --------------------------------------------------------------------------


def test_vina_binder_band_thresholds_are_not_applied_to_vinardo() -> None:
    """-8.5 is "Strong" on the Vina scale; on the Vinardo scale it means nothing.

    The band's -8.0 / -6.0 cut points were derived for Vina. Vinardo re-weights
    the terms, so the same number is a different quantity and the band is
    suppressed rather than re-used.
    """
    from docking_pro.export.report_export import _binder_band

    assert _binder_band(-8.5, "vina") == "Strong"
    assert _binder_band(-6.5, "vina") == "Medium"
    assert _binder_band(-3.0, "vina") == "Weak"

    for score in (-8.5, -6.5, -3.0):
        band = _binder_band(score, "vinardo")
        assert band not in {"Strong", "Medium", "Weak"}
        assert "Vina band only" in band


def test_vinardo_rows_carry_their_engine_into_the_export_band() -> None:
    """A mixed frame bands each row by its own engine, never by the run's default."""
    from docking_pro.export.report_export import _binder_band

    frame = pd.DataFrame(
        [
            {"ligand_name": "A", "best_affinity": -8.5, "scoring_engine": "vina"},
            {"ligand_name": "B", "best_affinity": -8.5, "scoring_engine": "vinardo"},
        ]
    )
    bands = [
        _binder_band(row["best_affinity"], row["scoring_engine"]) for _, row in frame.iterrows()
    ]
    assert bands[0] == "Strong"
    assert bands[1] != "Strong"


# --------------------------------------------------------------------------
# the real library, not a stand-in
# --------------------------------------------------------------------------

#: Module-level skip would also skip the stand-in tests above, which must run
#: wherever the suite runs; only the two tests below need the real wheel.
requires_vina = pytest.mark.skipif(
    importlib.util.find_spec("vina") is None,
    reason="the vina wheel is only installed in the container",
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
TINY_RECEPTOR = FIXTURES / "tiny_pocket_receptor.pdbqt"
TINY_LIGAND = FIXTURES / "tiny_ligand.pdbqt"
TINY_BOX = {"center": [0.0, 0.0, 0.0], "size": [16.0, 16.0, 16.0]}


@requires_vina
def test_real_vinardo_scores_the_same_complex_differently_from_vina(
    tmp_path, monkeypatch
) -> None:
    """Same receptor, same ligand, same seed, real ``vina==1.2.7`` — different numbers.

    Run through the app's own ``_run_vina_docking_impl`` rather than raw
    ``vina.Vina``, so this covers the plumbing as well as the library: if a
    refactor re-hardcodes ``sf_name="vina"``, the two runs collapse to one
    number and this fails.

    The fixture is a 60-atom hydrophobic cage with two polar atoms and an
    ethanol ligand, so both functions' re-weighted steric and H-bond terms have
    something to say. Measured in docking-pro:1.0.4 the two differ by more than
    0.5 kcal/mol; the assertion is deliberately loose, because the point is that
    they are not the same function, not that they hit a recorded value.
    """
    monkeypatch.setattr(
        docking_engine,
        "prepare_flexible_receptor",
        lambda *a, **k: (str(TINY_RECEPTOR), ""),
    )
    results = {}
    for engine in ("vina", "vinardo"):
        results[engine] = docking_engine._run_vina_docking_impl(
            str(TINY_RECEPTOR),
            str(TINY_LIGAND),
            str(tmp_path / f"{engine}.pdbqt"),
            TINY_BOX,
            exhaustiveness=1,
            seed=42,
            num_modes=3,
            n_cpu=1,
            scoring_engine=engine,
        )

    for engine, result in results.items():
        assert result.success, f"{engine} failed: {result.error}"
        assert result.scoring_engine == engine
        assert result.best_affinity < 0

    delta = abs(results["vina"].best_affinity - results["vinardo"].best_affinity)
    assert delta > 0.5, (
        f"vina={results['vina'].best_affinity} vinardo={results['vinardo'].best_affinity}: "
        "the two scoring functions returned near-identical numbers, which means the "
        "requested sf_name is probably not reaching vina.Vina"
    )


@requires_vina
def test_real_vina_rejects_an_unsupported_sf_name_before_touching_the_library() -> None:
    """The guard fires in our code, so the error names the app's supported set."""
    with pytest.raises(ValueError, match="expected one of vina, vinardo"):
        resolve_sf_name("ad4")
