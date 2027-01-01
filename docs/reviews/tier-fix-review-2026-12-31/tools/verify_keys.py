import sys, os, pathlib
sys.path.insert(0, r"C:/Users/Admin/AppData/Local/DockingProBuild/repo/.claude/worktrees/optimistic-edison-82f395/src")
from docking_pro.licensing.license_manager import verify_license
def line(label, key):
    t = verify_license(key.strip()) if key else None
    print(f"{label}: verify_license -> {t}")
sp = pathlib.Path(sys.argv[1])
for n in ("pro.key", "pro-lapsed.key"):
    line(n, (sp / n).read_text())
main_env = pathlib.Path(r"C:/Users/Admin/AppData/Local/DockingProBuild/repo/.env").read_text().splitlines()
ent = next((l.split("=",1)[1].strip().strip('"').strip("'") for l in main_env if l.startswith("DOCKING_PRO_LICENSE_KEY=")), "")
line("main .env DOCKING_PRO_LICENSE_KEY", ent)
