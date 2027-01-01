"""Build the scenario env files (secrets/*.env) from key files. Prints names and lengths only, never a value."""
import base64, pathlib, secrets, sys
sp = pathlib.Path(__file__).parent
S = sp / "secrets"; S.mkdir(exist_ok=True)
keys = pathlib.Path(sys.argv[1])
pro = (keys / "pro.key").read_text().strip()
lapsed = (keys / "pro-lapsed.key").read_text().strip()
main_env = pathlib.Path(r"C:/Users/Admin/AppData/Local/DockingProBuild/repo/.env").read_text().splitlines()
ent = next(l.split("=", 1)[1].strip().strip('"').strip("'") for l in main_env if l.startswith("DOCKING_PRO_LICENSE_KEY="))
api = (S / "api.key").read_text().strip() if (S / "api.key").exists() else secrets.token_hex(24)
(S / "api.key").write_text(api)
hmac = (S / "hmac.key").read_text().strip() if (S / "hmac.key").exists() else secrets.token_hex(32)
(S / "hmac.key").write_text(hmac)

def flip(k):  # one character changed, mid-string (letter -> a different letter)
    i = len(k) // 2
    return k[:i] + ("A" if k[i] != "A" else "B") + k[i + 1:]

def b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)).decode()
def b64e(s):
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")

# forged keys
sys.path.insert(0, r"C:/Users/Admin/AppData/Local/DockingProBuild/repo/.claude/worktrees/optimistic-edison-82f395/src")
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
foreign = Ed25519PrivateKey.generate()
def sign(payload):
    sig = foreign.sign(payload.encode())
    return b64e(f"v2:{payload}:{base64.urlsafe_b64encode(sig).decode().rstrip('=')}")
decoded_pro = b64d(pro)          # v2:pro:2027-12-31:<sig>
_, _t, _e, _s = decoded_pro.split(":")
forged = {
    "foreign-ent": sign("enterprise:2099-12-31"),                 # right format, signed by a key that is not the vendor's
    "edited-tier": b64e(f"v2:enterprise:{_e}:{_s}"),               # a valid Pro key edited to say enterprise
    "edited-expiry": b64e(f"v2:pro:2099-12-31:{_s}"),              # expiry edited (tier unchanged, signature no longer matches)
    "legacy-hmac": b64e("pro:2099-12-31:deadbeefdeadbeef"),        # an old-format key
    "garbage": "not-a-valid-key",
}
common = {"DOCKING_PRO_UI": "react", "DOCKING_PRO_API_KEY": api, "DOCKING_PRO_API_REQUIRE_KEY": "1", "DOCKING_PRO_API_REDACT_JOBS": "1"}
def write(name, d):
    (S / f"{name}.env").write_text("".join(f"{k}={v}\n" for k, v in {**common, **d}.items()))
    print(f"{name}.env: " + " ".join(f"{k}(len={len(v)})" for k, v in d.items()))
write("common", {})
write("academic", {"DOCKING_PRO_TIER": "academic"})
write("pro", {"DOCKING_PRO_TIER": "pro", "DOCKING_PRO_LICENSE_KEY": pro})
write("pro-lapsed", {"DOCKING_PRO_TIER": "pro", "DOCKING_PRO_LICENSE_KEY": lapsed})
ent_base = {"DOCKING_PRO_AUDIT_STRICT": "1", "DOCKING_PRO_AUDIT_HMAC_KEY": hmac, "DOCKING_PRO_SSO_ENABLED": "0"}
write("ent", {"DOCKING_PRO_TIER": "enterprise", "DOCKING_PRO_LICENSE_KEY": ent, **ent_base})
# key-refusal scenarios (pro requested with a refused key, enterprise requested with a refused key)
for req, good, extra in (("pro", pro, {}), ("enterprise", ent, ent_base)):
    p = "pro" if req == "pro" else "ent"
    write(f"{p}-nokey", {"DOCKING_PRO_TIER": req, **extra})
    write(f"{p}-badsig", {"DOCKING_PRO_TIER": req, "DOCKING_PRO_LICENSE_KEY": flip(good), **extra})
    write(f"{p}-trunc", {"DOCKING_PRO_TIER": req, "DOCKING_PRO_LICENSE_KEY": good[: len(good) // 2], **extra})
for name, k in forged.items():
    write(f"ent-forged-{name}", {"DOCKING_PRO_TIER": "enterprise", "DOCKING_PRO_LICENSE_KEY": k, **ent_base})
# the seven Enterprise settings a pack .env can carry (7.01-7.06); SSO off
settings = {
    "DOCKING_PRO_ESIGN_REAUTH_SECRET": secrets.token_hex(16),
    "DOCKING_PRO_WEBHOOK_SECRET": secrets.token_hex(16),
    "DOCKING_PRO_WEBHOOK_URL": "https://hooks.tiertest.invalid/x",
    "DOCKING_PRO_SCIM_TOKEN": secrets.token_hex(16),
    "DOCKING_PRO_RETENTION_DAYS": "45",
    "DOCKING_PRO_ELN_ENABLED": "benchling",
}
write("ent-settings", {"DOCKING_PRO_TIER": "enterprise", "DOCKING_PRO_LICENSE_KEY": ent, **ent_base, **settings})
write("ent-badsig-settings", {"DOCKING_PRO_TIER": "enterprise", "DOCKING_PRO_LICENSE_KEY": flip(ent), **ent_base, **settings})
write("ent-nokey-settings", {"DOCKING_PRO_TIER": "enterprise", **ent_base, **settings})
write("academic-settings", {"DOCKING_PRO_TIER": "academic", **settings})
write("ent-as-pro", {"DOCKING_PRO_TIER": "pro", "DOCKING_PRO_LICENSE_KEY": pro, **ent_base})
write("academic-with-pro-key", {"DOCKING_PRO_TIER": "academic", "DOCKING_PRO_LICENSE_KEY": pro})
write("ent-tier-with-pro-key", {"DOCKING_PRO_TIER": "enterprise", "DOCKING_PRO_LICENSE_KEY": pro, **ent_base})
write("ent-force-downgrade", {"DOCKING_PRO_TIER": "enterprise", "DOCKING_PRO_LICENSE_KEY": ent, **ent_base, "DOCKING_PRO_FORCE_DOWNGRADE": "1"})
write("ent-empty-settings", {"DOCKING_PRO_TIER": "enterprise", "DOCKING_PRO_LICENSE_KEY": ent, **ent_base, "DOCKING_PRO_ESIGN_REAUTH_SECRET": "", "DOCKING_PRO_SCIM_TOKEN": "", "DOCKING_PRO_RETENTION_DAYS": "", "DOCKING_PRO_ELN_ENABLED": "", "DOCKING_PRO_WEBHOOK_URL": "", "DOCKING_PRO_WEBHOOK_SECRET": "", "DOCKING_PRO_LICENSE_SEATS": "", "DOCKING_PRO_FORCE_DOWNGRADE": ""})
write("ent-odd-values", {"DOCKING_PRO_TIER": "enterprise", "DOCKING_PRO_LICENSE_KEY": ent, **ent_base, "DOCKING_PRO_RETENTION_DAYS": "abc", "DOCKING_PRO_ELN_ENABLED": "benchling,notaconnector"})
nohmac = {k: v for k, v in ent_base.items() if k != "DOCKING_PRO_AUDIT_HMAC_KEY"}
write("ent-nohmac", {"DOCKING_PRO_TIER": "enterprise", "DOCKING_PRO_LICENSE_KEY": ent, **nohmac})
write("ent-url-nosecret", {"DOCKING_PRO_TIER": "enterprise", "DOCKING_PRO_LICENSE_KEY": ent, **ent_base, "DOCKING_PRO_WEBHOOK_URL": "https://hooks.tiertest.invalid/x"})
