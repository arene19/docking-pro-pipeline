# usage: python3 mint.py <pro|enterprise> <YYYY-MM-DD> <outfile>   (run with PYTHONPATH=src and vendor.env sourced)
import sys
from docking_pro.licensing.license_manager import generate_license_key
from docking_pro.licensing.tier_manager import ProductTier
tier, expiry, out = sys.argv[1], sys.argv[2], sys.argv[3]
key = generate_license_key(ProductTier(tier), expiry=expiry)
open(out, "w", encoding="utf-8").write(key)
print(f"minted tier={tier} expiry={expiry} len={len(key)} -> {out}")
