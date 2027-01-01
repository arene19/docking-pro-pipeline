"""unit_keys.py <src-dir> : in-process view of the key-refusal behaviour, one clean subprocess per scenario (no containers)."""
import json, os, subprocess, sys, pathlib
src = sys.argv[1]; S = pathlib.Path(__file__).parent / "secrets"
CHILD = r'''
import os, sys, json
sys.path.insert(0, sys.argv[1])
from docking_pro.licensing import license_manager as lm
from docking_pro.licensing.tier_manager import Feature, ProductTier, TierManager
out = {}
try:
    lm.enforce_production_deploy(); out["enforce"] = "starts"
except Exception as e:
    out["enforce"] = f"RAISES {type(e).__name__}: {str(e)[:90]}"
out["tier"] = TierManager.resolve_tier().value
live, acad = TierManager.from_env(), TierManager(ProductTier.ACADEMIC)
out["paid_features"] = [f.value for f in Feature if live.is_feature_enabled(f) != acad.is_feature_enabled(f)][:3]
st = lm.license_status()
out["state"], out["severity"] = st.get("state"), st.get("severity")
out["msg"] = str(st.get("message"))[:130]
print(json.dumps(out))
'''
names = sys.argv[2:] or sorted(p.stem for p in S.glob("*.env") if p.stem not in ("common", "ent-override"))
for n in names:
    env = {k: v for k, v in os.environ.items() if not k.startswith("DOCKING_PRO_")}
    for l in (S / f"{n}.env").read_text().splitlines():
        if "=" in l: k, v = l.split("=", 1); env[k] = v
    env["DOCKING_PRO_DEPLOY"] = "customer"; env["DOCKING_PRO_ROOT"] = str(pathlib.Path(src).parent)
    r = subprocess.run([sys.executable, "-I", "-c", CHILD, src], capture_output=True, text=True, env=env, timeout=120)
    line = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "NO OUTPUT: " + r.stderr.strip().splitlines()[-1][:160]
    try:
        d = json.loads(line); print(f"{n:30s} enforce={d['enforce'][:70]:70s} tier={d['tier']:10s} paid_vs_academic={d['paid_features'] or '-'} state={d['state']}/{d['severity']}")
    except Exception: print(f"{n:30s} {line}")
