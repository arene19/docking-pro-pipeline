"""wh357_station.py <src> : webhook URL set on the RUN SCREEN (per-station), not in .env, no secret: is there a notice, is anything sent?"""
import os, sys, json
sys.path.insert(0, sys.argv[1])
ed = os.path.join(os.path.dirname(__file__), "secrets", "ent-settings.env")
for l in open(ed).read().splitlines():
    if "=" in l:
        k, v = l.split("=", 1)
        if k not in ("DOCKING_PRO_WEBHOOK_URL", "DOCKING_PRO_WEBHOOK_SECRET"): os.environ[k] = v.strip().strip('"').strip("'")
os.environ["DOCKING_PRO_DEPLOY"] = "customer"
import logging; logging.basicConfig(level=logging.WARNING, format="LOG %(name)s: %(message)s")
from docking_pro.integrations import webhooks as wh
from docking_pro.shared.deploy_notices import deploy_notices
wh.load_master_config = lambda sid: {"workflow": {"webhook_url": "https://hooks.tiertest.invalid/x"}}
wh.validate_webhook_url = lambda u: u
calls = []; wh.notify_run_webhook_async = lambda p, u: calls.append(u)
wh.maybe_notify_run_webhook(run_id="r1", station_id="s1", project_name="p", status="completed", manifest={})
print("env URL set:", bool(os.environ.get("DOCKING_PRO_WEBHOOK_URL")), "| station URL set: True | secret set:", bool(os.environ.get("DOCKING_PRO_WEBHOOK_SECRET")))
print("delivery:", "handed to sender" if calls else "SKIPPED (nothing leaves)")
print("deploy_notices():", [n["code"] for n in deploy_notices()] or "NONE (no screen notice)")
