"""09#2 / audit #45: analysis.py figures must not ride pyplot's current figure.

``viz/publication_plots.py`` was moved onto ``matplotlib.figure.Figure`` so that
no two callers can share a "current figure", but the plotting helpers in
``pipeline/analysis.py`` still built theirs with ``plt.subplots()`` and then
saved and closed *pyplot's* current figure. The API worker thread
(``server.py`` runs the pipeline on a ``threading.Thread`` in the same process)
and the FastAPI threadpool therefore shared one global, and a publication-figures
request overlapping a finishing job could write one run's plot into the other
run's file -- or a blank default figure, once the other thread's ``plt.close()``
had closed the figure out from under it.

Reproduced on 2027-01-01: on the unfixed tree the bar-chart file came out with
the heatmap's dimensions and the heatmap file came out as an empty 800x500
default figure.
"""

from __future__ import annotations

import struct
import threading
from pathlib import Path

import matplotlib
import pandas as pd
import pytest

matplotlib.use("Agg")
from matplotlib.figure import Figure  # noqa: E402

from docking_pro.pipeline.analysis import (  # noqa: E402
    generate_interaction_heatmap,
    plot_binding_affinities,
)

HEATMAP_NAME = "RCP_interaction_heatmap.png"
BARCHART_NAME = "affinities.png"


def _png_size(path: Path) -> tuple[int, int] | None:
    """Pixel dimensions from the PNG header, or None if it is not a PNG."""
    if not path.is_file():
        return None
    blob = path.read_bytes()
    if len(blob) < 24 or blob[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    width, height = struct.unpack(">II", blob[16:24])
    return int(width), int(height)


@pytest.fixture
def plots(tmp_path):
    """The two frames, and a writer for each plot, with distinguishable sizes."""
    affinities = pd.DataFrame(
        {
            "ligand_name": [f"L{i}" for i in range(8)],
            "best_affinity": [-9.1, -8.7, -8.3, -7.9, -7.4, -7.0, -6.6, -6.1],
            "success": [True] * 8,
        }
    )
    plip_csv = tmp_path / "interaction_profile.csv"
    pd.DataFrame(
        {
            "Ligand": ["L0", "L1"],
            "Receptor": ["RCP", "RCP"],
            "Hydrophobic_Residues": ["ALA10, LEU22, VAL31", "ALA10, TYR99"],
            "HBond_Residues": ["SER55", "SER55, THR77"],
            "PLIP_Status": ["ok", "ok"],
        }
    ).to_csv(plip_csv, index=False)

    def write_barchart(out_dir: Path) -> None:
        plot_binding_affinities(
            affinities, target_name="TGT", output_path=out_dir / BARCHART_NAME
        )

    def write_heatmap(out_dir: Path) -> None:
        generate_interaction_heatmap(plip_csv, output_dir=out_dir, include_ligands=None)

    return write_barchart, write_heatmap


def test_concurrent_analysis_plots_keep_their_own_figures(plots, tmp_path) -> None:
    """Two plots drawn at once must each save the figure they built.

    The barrier sits on ``Figure.__init__``, which both the old
    ``plt.subplots()`` path and the fixed ``Figure(...)`` path reach, so this
    test can go red on the defect and green on the fix. It forces one ordering
    that the threads can genuinely take: both figures built, neither saved yet.
    """
    write_barchart, write_heatmap = plots

    # What each figure looks like when nothing else is touching matplotlib.
    serial = tmp_path / "serial"
    serial.mkdir()
    write_barchart(serial)
    write_heatmap(serial)
    own_barchart = _png_size(serial / BARCHART_NAME)
    own_heatmap = _png_size(serial / HEATMAP_NAME)
    assert own_barchart is not None, "the bar chart did not render at all"
    assert own_heatmap is not None, "the heatmap did not render at all"
    # Without this the test could not tell one figure from the other.
    assert own_barchart != own_heatmap, (
        f"fixture is not discriminating: both figures are {own_barchart}"
    )

    concurrent = tmp_path / "concurrent"
    concurrent.mkdir()
    barrier = threading.Barrier(2, timeout=60)
    state = threading.local()
    real_init = Figure.__init__

    def barrier_init(self, *args, **kwargs):
        real_init(self, *args, **kwargs)
        if getattr(state, "waited", False):
            return  # only the first figure on each thread
        state.waited = True
        try:
            barrier.wait()
        except threading.BrokenBarrierError:
            pass

    errors: list[str] = []

    def guard(write):
        try:
            write(concurrent)
        except Exception as exc:  # surfaced below, never swallowed
            errors.append(f"{write.__name__}: {type(exc).__name__}: {exc}")
        finally:
            if not getattr(state, "waited", False):
                barrier.abort()  # never strand the other thread

    Figure.__init__ = barrier_init
    try:
        threads = [
            threading.Thread(target=guard, args=(write_barchart,), name="figures-request"),
            threading.Thread(target=guard, args=(write_heatmap,), name="finishing-job"),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(90)
            assert not thread.is_alive(), f"{thread.name} did not finish"
    finally:
        Figure.__init__ = real_init

    assert not errors, f"a plotting thread raised: {errors}"

    got_barchart = _png_size(concurrent / BARCHART_NAME)
    got_heatmap = _png_size(concurrent / HEATMAP_NAME)
    assert got_barchart == own_barchart, (
        f"{BARCHART_NAME} is {got_barchart}, not its own {own_barchart}"
        + (" -- it holds the heatmap's figure" if got_barchart == own_heatmap else "")
    )
    assert got_heatmap == own_heatmap, (
        f"{HEATMAP_NAME} is {got_heatmap}, not its own {own_heatmap}"
        + (" -- it holds the bar chart's figure" if got_heatmap == own_barchart else "")
    )


def test_adjust_text_is_always_given_the_axes() -> None:
    """adjustText defaults ``ax`` to ``plt.gca()``, which is no longer our axes.

    Once the figure stopped being registered with pyplot, an ``adjust_text`` call
    with no ``ax`` laid the ligand labels out against a brand-new empty pyplot
    axes -- wrong label positions on a published figure, plus a stray pyplot
    figure left open. Parsed rather than grepped so reformatting cannot hide a
    call, and the count is asserted so "no calls found" cannot pass as "all
    calls are fine".
    """
    import ast

    from docking_pro.pipeline import analysis

    tree = ast.parse(Path(analysis.__file__).read_text(encoding="utf-8"))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "adjust_text"
    ]
    assert len(calls) == 2, f"expected 2 adjust_text calls, found {len(calls)}"
    missing = [c.lineno for c in calls if not any(k.arg == "ax" for k in c.keywords)]
    assert not missing, (
        f"adjust_text called without ax= (at lines {missing}); it would fall back to "
        "plt.gca(), which is not the Figure these helpers build."
    )


def test_analysis_module_does_not_save_or_close_the_current_figure() -> None:
    """Guard the fix: no pyplot global-figure call may come back into analysis.py.

    ``plt.rcParams`` stays -- the style is process-global by design and
    ``publication_plots`` serializes it on its own lock -- and this test asserts
    the probe can still see it, so an empty result means "none left", not
    "looked in the wrong place".
    """
    from docking_pro.pipeline import analysis

    source = Path(analysis.__file__).read_text(encoding="utf-8")

    # Control: the probe reads the file it thinks it reads.
    assert "plt.rcParams" in source, "probe is not reading analysis.py"

    forbidden = ["plt.subplots(", "plt.savefig(", "plt.close(", "plt.tight_layout(", "plt.figure("]
    found = sorted(call for call in forbidden if call in source)
    assert not found, (
        f"analysis.py is back on pyplot's current figure: {found}. "
        "Build an unregistered matplotlib.figure.Figure and call fig.savefig instead."
    )
