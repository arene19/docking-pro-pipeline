"""A3 probe 2: is the engine sentence a function of the licence at EXPORT time?

The only input _resolve_scoring_engine reads for the gate is
methods_export.get_tier_manager -- substituting it is substituting the seam,
not mocking the assertion. Controls: the same manifest is rendered twice and
nothing but the tier answer changes.
"""
import json, os, sys, pathlib, yaml

ROOT = pathlib.Path(sys.argv[1]).resolve()
SRC = pathlib.Path(sys.argv[2]).resolve()
os.environ["DOCKING_PRO_ROOT"] = str(ROOT)
sys.path.insert(0, str(SRC))

rid = "gnina_run"
d = ROOT / "runs" / rid
d.mkdir(parents=True, exist_ok=True)
(d / "manifest.json").write_text(json.dumps({
    "run_id": rid, "status": "completed",
    "inputs": {"docking_params": {"scoring_engine": "gnina", "cnn_scoring": "rescore"},
               "active_receptors": ["T"], "active_ligands": ["l1"]},
    "environment": {}, "warnings": [],
}), encoding="utf-8")
(d / "config_snapshot.yaml").write_text(yaml.safe_dump(
    {"workflow": {}, "receptors": {"T": {"active": True}}, "ligands": {"l1": {}}}), encoding="utf-8")

import docking_pro.export.methods_export as me
from docking_pro.licensing.tier_manager import Feature

class Tier:
    def __init__(self, gnina): self.gnina = gnina
    def is_feature_enabled(self, f): return self.gnina if f is Feature.GNINA else True

def render(gnina_licensed):
    me.get_tier_manager = lambda: Tier(gnina_licensed)
    return me.build_methods_paragraph(run_id=rid).split("\n\n")[0]

pro = render(True)
academic = render(False)
print("--- GNINA licensed at export time ---"); print(pro); print()
print("--- GNINA NOT licensed at export time ---"); print(academic); print()
print("same manifest, same run, texts differ:", pro != academic)
print("'GNINA' claimed when licensed      :", "GNINA" in pro)
print("'GNINA' claimed when not licensed  :", "GNINA" in academic)
print("manifest records no engine outcome :",
      "scoring_engine" not in json.loads((d / "manifest.json").read_text())
      .get("workflow", {}))
