import json, sys
d = json.load(sys.stdin)
print("name:", d.get("name"))
s = d["services"]["docking-pro-api"]
print("container_name:", s.get("container_name"), "| image:", s.get("image"))
print("ports:", [(p.get("host_ip"), p.get("published"), p.get("target")) for p in s.get("ports", [])])
print("volumes:", [v["source"].replace("\\","/")[-40:] + "->" + v["target"] for v in s.get("volumes", [])])
show = {"DOCKING_PRO_TIER","DOCKING_PRO_AUDIT_STRICT","DOCKING_PRO_API_REDACT_JOBS","DOCKING_PRO_SSO_ENABLED","DOCKING_PRO_UI","DOCKING_PRO_DEPLOY","DOCKING_PRO_API_REQUIRE_KEY"}
for k, v in sorted(s["environment"].items()):
    if k in show: print(f"  {k}={v!r}")
    elif k in ("DOCKING_PRO_LICENSE_KEY","DOCKING_PRO_API_KEY","DOCKING_PRO_AUDIT_HMAC_KEY","DOCKING_PRO_SSO_COOKIE_SECRET"): print(f"  {k} len={len(v or '')}")
