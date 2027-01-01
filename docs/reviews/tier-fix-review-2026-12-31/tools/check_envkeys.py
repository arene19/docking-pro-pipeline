import sys, pathlib
sys.path.insert(0, r"C:/Users/Admin/AppData/Local/DockingProBuild/repo/.claude/worktrees/optimistic-edison-82f395/src")
from docking_pro.licensing.license_manager import verify_license
S = pathlib.Path(__file__).parent / "secrets"
for f in sorted(S.glob("*.env")):
    d = dict(l.split("=", 1) for l in f.read_text().splitlines() if "=" in l)
    k = d.get("DOCKING_PRO_LICENSE_KEY", "")
    print(f"{f.name:34s} TIER={d.get('DOCKING_PRO_TIER','-'):10s} key_len={len(k):3d} verify_license -> {verify_license(k) if k else None}")
