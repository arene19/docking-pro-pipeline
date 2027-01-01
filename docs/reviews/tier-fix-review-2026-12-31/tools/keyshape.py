"""keyshape.py <src> : valid Pro key mangled the ways a lab mangles one in .env; never prints the key."""
import os, subprocess, sys, pathlib, json
src = sys.argv[1]; S = pathlib.Path(__file__).parent / "secrets"
key = [l.split("=", 1)[1] for l in (S / "pro.env").read_text().splitlines() if l.startswith("DOCKING_PRO_LICENSE_KEY=")][0].strip()
CHILD = r'''
import sys, json
sys.path.insert(0, sys.argv[1])
from docking_pro.licensing import license_manager as lm
from docking_pro.licensing.tier_manager import TierManager
o = {}
try: lm.enforce_production_deploy(); o["enforce"] = "starts"
except Exception as e: o["enforce"] = "RAISES " + type(e).__name__
o["tier"] = TierManager.resolve_tier().value
s = lm.license_status(); o["state"] = f'{s.get("state")}/{s.get("severity")}'
print(json.dumps(o))
'''
shapes = {
 "exact": key, "trailing space": key + " ", "leading space": " " + key, "trailing newline": key + "\n", "trailing CRLF": key + "\r\n",
 "double-quoted": '"' + key + '"', "single-quoted": "'" + key + "'", "key with a space inside": key[:40] + " " + key[40:],
 "last char dropped": key[:-1], "last char changed": key[:-1] + ("A" if key[-1] != "A" else "B"), "first char changed": ("A" if key[0] != "A" else "B") + key[1:],
 "upper-cased": key.upper(), "doubled": key + key, "empty string": "", "only spaces": "   ",
}
for name, val in shapes.items():
    env = {k: v for k, v in os.environ.items() if not k.startswith("DOCKING_PRO_")}
    env.update({"DOCKING_PRO_DEPLOY": "customer", "DOCKING_PRO_TIER": "pro", "DOCKING_PRO_LICENSE_KEY": val, "DOCKING_PRO_API_KEY": "x" * 24, "PYTHONUTF8": "1"})
    r = subprocess.run([sys.executable, "-c", CHILD, src], env=env, capture_output=True, text=True, timeout=120)
    line = (r.stdout.strip().splitlines() or ["NO OUTPUT: " + r.stderr.strip()[-120:]])[-1]
    print(f"{name:26s} {line}")
