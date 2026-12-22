"""09#2: publication figures must not go through pyplot's global current figure.

The route behind these generators is a sync `def`, so FastAPI runs it in its
threadpool and nothing serializes it. Every generator used to call
`plt.subplots(...)`, draw, then `plt.savefig(out_path)` and `plt.close()` - both
of which act on whatever figure pyplot currently considers current, which is
process-global. If a second request called `plt.subplots` in between, the first
request's `savefig` wrote the second request's figure, carrying the other
station's compound names and scores, into the first request's output folder.

This is a correctness bug, not only a crash: the file that lands is a plausible
figure of the wrong data.
"""

from __future__ import annotations

import threading
from pathlib import Path

import matplotlib
import pandas as pd
import pytest
from matplotlib.figure import Figure

matplotlib.use("Agg")  # the decoys below must not try to open a window

import matplotlib.pyplot as plt  # noqa: E402  (after the backend is fixed)

from docking_pro.viz import publication_plots as pp


@pytest.fixture(autouse=True)
def _no_stray_figures():
    """Every test here starts and ends with pyplot holding nothing."""
    for num in plt.get_fignums():
        plt.close(num)
    yield
    for num in plt.get_fignums():
        plt.close(num)


def _docking_df() -> pd.DataFrame:
    """Named `_S`/`_R` so the stereoselectivity figure finds a pair to draw."""
    return pd.DataFrame(
        {
            "Ligand": ["warfarin_S", "warfarin_R", "lig_b"],
            "VKORC1": [-8.1, -7.6, -7.2],
        }
    )


def _admet_df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Name": ["lig_a"],
            "MW": [308.0],
            "LogP": [2.7],
            "QED": [0.5],
            "Lipinski": [True],
            "SA_Pass": [True],
        }
    )


def _interaction_df() -> pd.DataFrame:
    """Residue strings in the shape `parse_residues` expects (`ABC123`)."""
    return pd.DataFrame(
        {
            "Ligand": ["lig_a", "lig_b"],
            "Receptor": ["VKORC1", "VKORC1"],
            "H_Bond_Residues": ["ASP123, SER77", "ASP123"],
            "Hydrophobic_Residues": ["PHE55, LEU90", "PHE55"],
        }
    )


GENERATORS = [
    ("heatmap", lambda d: pp.generate_heatmap_figure(_docking_df(), d, "u", primary_target="VKORC1")),
    ("stereo", lambda d: pp.generate_stereoselectivity_figure(_docking_df(), d, "u", "VKORC1")),
    ("admet", lambda d: pp.generate_admet_table_figure(_admet_df(), d, "u")),
    (
        "fingerprint",
        lambda d: pp.generate_fingerprint_figure(
            _interaction_df(), d, "u", target_receptor="VKORC1"
        ),
    ),
]


@pytest.mark.parametrize("name,call", GENERATORS, ids=[n for n, _ in GENERATORS])
def test_generator_registers_no_figure_with_pyplot(name: str, call, tmp_path: Path) -> None:
    """An unregistered figure cannot be another thread's "current" one."""
    assert plt.get_fignums() == []
    call(tmp_path)
    assert plt.get_fignums() == [], (
        f"{name} left a figure in pyplot's registry; it can be picked up as the "
        "current figure by another request, and it is never freed"
    )


def test_an_interleaved_second_figure_does_not_become_the_output(
    tmp_path: Path, monkeypatch
) -> None:
    """The reported interleaving, reproduced in one process.

    Request A builds its figure; request B creates one after A's `subplots` and
    before A's `savefig`. `sns.heatmap` is the seam because it runs between the
    two in every version of this code. Under the old code B's figure became
    pyplot's current figure, so A's `plt.savefig` wrote B's figure into A's
    folder and A's `plt.close()` closed B's.
    """
    real_heatmap = pp.sns.heatmap
    decoys: list = []

    def heatmap_then_interleave(*args, **kwargs):
        out = real_heatmap(*args, **kwargs)
        other = plt.figure()  # request B, now pyplot's "current figure"
        other.text(0.5, 0.5, "station B's figure")
        decoys.append(other)
        return out

    monkeypatch.setattr(pp.sns, "heatmap", heatmap_then_interleave)

    saved: list = []
    real_savefig = Figure.savefig

    def spy(self, *args, **kwargs):
        saved.append(self)
        return real_savefig(self, *args, **kwargs)

    monkeypatch.setattr(Figure, "savefig", spy)

    pp.generate_heatmap_figure(_docking_df(), tmp_path, "u", primary_target="VKORC1")

    assert decoys, "the interleaving never happened; the seam moved"
    assert saved, "nothing was saved"
    written = saved[0]
    assert written is not decoys[0], "request B's figure was written into A's folder"
    texts = " ".join(t.get_text() for t in written.texts)
    assert "station B" not in texts
    assert written.axes, "an empty figure was written out"


def test_a_failure_mid_draw_leaves_no_figure_behind(tmp_path: Path, monkeypatch) -> None:
    """A figure registered with pyplot and never closed is leaked for the process life.

    The generators had no try/finally, so anything raising between `subplots`
    and `close` left the figure in pyplot's manager at 300 dpi.
    """
    def boom(*args, **kwargs):
        raise RuntimeError("drawing failed")

    monkeypatch.setattr(pp.sns, "heatmap", boom)

    assert plt.get_fignums() == []
    with pytest.raises(RuntimeError):
        pp.generate_heatmap_figure(_docking_df(), tmp_path, "u", primary_target="VKORC1")

    assert plt.get_fignums() == [], "the figure was leaked when drawing raised"


def test_generation_is_serialized() -> None:
    """`set_academic_style` mutates global rcParams, so it needs the lock."""
    assert isinstance(pp._STYLE_LOCK, type(threading.Lock()))

    order: list[str] = []
    inner_ran = threading.Event()

    def other() -> None:
        order.append("waited")
        inner_ran.set()

    with pp._STYLE_LOCK:
        worker = threading.Thread(
            target=lambda: (pp._STYLE_LOCK.acquire(), other(), pp._STYLE_LOCK.release())
        )
        worker.start()
        worker.join(timeout=0.3)
        assert not inner_ran.is_set(), "the lock did not hold the second caller off"
        order.append("held")

    worker.join(timeout=2)
    assert order == ["held", "waited"]
