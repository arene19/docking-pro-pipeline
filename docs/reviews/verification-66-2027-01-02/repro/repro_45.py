import sys, threading, tempfile
from pathlib import Path
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.figure import Figure
TREE = Path(sys.argv[1]); sys.path.insert(0, str(TREE / "src"))
import pandas as pd
from docking_pro.pipeline import analysis
from PIL import Image

_orig = Figure.__init__
barrier = None
def patched(self, *a, **k):
    _orig(self, *a, **k)
    if barrier is not None:
        try: barrier.wait(timeout=10)
        except Exception: pass

def df_of(n):
    return pd.DataFrame({"ligand_name": [f"L{i}" for i in range(n)],
                         "best_affinity": [-9.0 - 0.1*i for i in range(n)],
                         "success": [True]*n})

def size(p):
    try:
        with Image.open(p) as im: return im.size
    except Exception as e: return f"<{type(e).__name__}>"

def run(mode):
    global barrier
    with tempfile.TemporaryDirectory() as td:
        td = Path(td); a = td/"big.png"; b = td/"small.png"
        errs=[]
        def one(n, out):
            try: analysis.plot_binding_affinities(df_of(n), output_path=str(out))
            except Exception as e: errs.append(f"{out.name}: {type(e).__name__}: {e}")
        if mode=="concurrent":
            barrier = threading.Barrier(2, timeout=10); Figure.__init__ = patched
            ts=[threading.Thread(target=one,args=(10,a)), threading.Thread(target=one,args=(2,b))]
            for t in ts: t.start()
            for t in ts: t.join(30)
            Figure.__init__ = _orig; barrier=None
        else:
            one(10,a); one(2,b)
        print(f"  {mode:11s} big.png={size(a)}  small.png={size(b)}  errors={errs}")

print("=== ROW #45: two plot_binding_affinities calls, 10 rows and 2 rows ===")
print("  (10 and 2 rows give different figure widths, so a swap or a blank is visible)")
run("serial")
run("concurrent")
print("  pyplot figures still open at the end:", len(plt.get_fignums()))
