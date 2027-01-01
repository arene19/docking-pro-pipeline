"""wh357.py <src> : PR 357 review. Per scenario (one clean subprocess each): does the boot check pass, what notices
are served, do they contain any secret/URL value, and can an unsigned webhook leave (safe_post patched, nothing is sent)."""
import json, os, pathlib, subprocess, sys
src = sys.argv[1]; S = pathlib.Path(__file__).parent / "secrets"
CHILD = r'''
import sys, json, os
sys.path.insert(0, sys.argv[1])
from docking_pro.licensing import license_manager as lm
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
out = {}
try: lm.enforce_production_deploy(); out["boot"] = "starts"
except Exception as e: out["boot"] = "RAISES " + str(e)[:70]
out["tier"] = get_tier_manager().tier.value if hasattr(get_tier_manager(), "tier") else "?"
try:
    from docking_pro.shared.deploy_notices import deploy_notices
    n = deploy_notices(); out["notices"] = [x["code"] + "/" + x["severity"] for x in n]
    blob = json.dumps(n)
    vals = [v for k, v in os.environ.items() if k.startswith("DOCKING_PRO_") and len(v.strip()) >= 8 and v.strip() not in ("customer", "enterprise", "academic", "benchling")]
    out["notice_contains_an_env_value"] = [k for k, v in os.environ.items() if k.startswith("DOCKING_PRO_") and len(v.strip()) >= 8 and v.strip() in blob]
except ImportError:
    out["notices"] = "NO deploy_notices MODULE"
from docking_pro.integrations import webhooks as wh
sent = []
class R:
    status_code = 200
    def raise_for_status(self): pass
wh.validate_webhook_url = lambda u: u
wh.safe_http.safe_post = lambda url, **kw: (sent.append({"signed": "X-Arene-Signature" in kw.get("headers", {}) or any("ignature" in h for h in kw.get("headers", {}))}), R())[1]
try:
    wh._post_webhook("https://hooks.example.com/x", {"run_id": "r"}); out["_post_webhook"] = "SENT" + (" signed" if sent and sent[-1]["signed"] else " UNSIGNED")
except Exception as e:
    out["_post_webhook"] = "refused (" + type(e).__name__ + ")" if not sent else "SENT?"
calls = []
wh.notify_run_webhook_async = lambda payload, url: calls.append(url)
wh.maybe_notify_run_webhook(run_id="r", station_id=None, project_name="p", status="completed", manifest={})
out["maybe_notify"] = "handed to sender" if calls else "skipped"
print(json.dumps(out))
'''
def envfile(n):
    d = {}
    for l in (S / f"{n}.env").read_text().splitlines():
        if "=" in l: k, v = l.split("=", 1); d[k] = v.strip().strip('"').strip("'")
    return d
URL = "https://hooks.tiertest.invalid/x"; SEC = "DOCKING_PRO_WEBHOOK_SECRET"; UR = "DOCKING_PRO_WEBHOOK_URL"
def strip(d): return {k: v for k, v in d.items() if k not in (SEC, UR)}
cases = [
 ("ent key + URL, NO secret (the case)", {**strip(envfile("ent-settings")), UR: URL}),
 ("ent key + URL, secret = 3 spaces", {**strip(envfile("ent-settings")), UR: URL, SEC: "   "}),
 ("ent key + URL + secret (control: signs)", {**strip(envfile("ent-settings")), UR: URL, SEC: "PLANTED-webhook-secret-0123456789"}),
 ("ent key, no URL, no secret", strip(envfile("ent-settings"))),
 ("ent key + URL of 3 spaces, no secret", {**strip(envfile("ent-settings")), UR: "   "}),
 ("Pro key + URL, no secret", {**strip(envfile("pro")), UR: URL}),
 ("Academic (no key) + URL, no secret", {**strip(envfile("academic")), UR: URL}),
 ("Ent key, no key present + URL (refused key)", {**strip(envfile("ent-nokey")), UR: URL}),
 ("Ent key, wrong signature + URL", {**strip(envfile("ent-badsig")), UR: URL}),
 ("Ent key + FORCE_DOWNGRADE + URL", {**strip(envfile("ent-force-downgrade")), UR: URL}),
 ("Pro key with TIER=enterprise + URL", {**strip(envfile("ent-tier-with-pro-key")), UR: URL}),
 ("ent key, no AUDIT_HMAC_KEY, URL+no secret", {**strip(envfile("ent-nohmac")), UR: URL}),
]
for name, extra in cases:
    env = {k: v for k, v in os.environ.items() if not k.startswith("DOCKING_PRO_")}
    env.update(extra); env["PYTHONUTF8"] = "1"
    if os.environ.get("WH_DEPLOY", "customer") != "none": env["DOCKING_PRO_DEPLOY"] = os.environ.get("WH_DEPLOY", "customer")
    r = subprocess.run([sys.executable, "-c", CHILD, src], env=env, capture_output=True, text=True, timeout=180)
    line = (r.stdout.strip().splitlines() or ["NO OUTPUT: " + r.stderr.strip()[-200:]])[-1]
    try: o = json.loads(line); line = f'boot={o["boot"]:9s} notices={o["notices"]} leak={o.get("notice_contains_an_env_value")} _post_webhook={o["_post_webhook"]} run_end={o["maybe_notify"]}'
    except Exception: pass
    print(f"{name:46s} {line}")
