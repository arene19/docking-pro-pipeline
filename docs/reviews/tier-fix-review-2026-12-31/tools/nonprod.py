"""nonprod.py <src> : TIER env only, no key, on a non-production (dev) start: does the hint grant anything?"""
import os, subprocess, sys
CHILD = "import sys,json;sys.path.insert(0,sys.argv[1]);from docking_pro.licensing.tier_manager import TierManager;from docking_pro.licensing import license_manager as lm;s=lm.license_status();print(TierManager.resolve_tier().value, s.get('state'), s.get('severity'))"
for label, extra in (("dev start, TIER=enterprise, no key", {"DOCKING_PRO_TIER": "enterprise"}), ("dev start, TIER=pro, no key", {"DOCKING_PRO_TIER": "pro"}),
                     ("customer start, TIER=enterprise, no key", {"DOCKING_PRO_TIER": "enterprise", "DOCKING_PRO_DEPLOY": "customer"}),
                     ("dev start, TIER=enterprise, key=garbage", {"DOCKING_PRO_TIER": "enterprise", "DOCKING_PRO_LICENSE_KEY": "garbage"})):
    env = {k: v for k, v in os.environ.items() if not k.startswith("DOCKING_PRO_")}; env.update(extra); env["PYTHONUTF8"] = "1"
    r = subprocess.run([sys.executable, "-c", CHILD, sys.argv[1]], env=env, capture_output=True, text=True, timeout=120)
    print(f"{label:42s} -> {(r.stdout.strip() or r.stderr.strip()[-100:])}")
