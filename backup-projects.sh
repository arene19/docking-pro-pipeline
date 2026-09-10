#!/usr/bin/env bash
# Snapshot proteins, ligands, configs, runs, and results into backups/
# without deleting anything.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p workspaces runs results backups
stamp="$(date +%Y%m%d_%H%M%S)"
dest="backups/arene-projects-${stamp}.zip"
python3 - <<PY
import zipfile
from pathlib import Path
root = Path(".")
dest = Path("${dest}")
with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
    for folder in ("workspaces", "runs", "results"):
        base = root / folder
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if path.is_file():
                zf.write(path, path.as_posix())
print(dest)
PY
echo "Backup saved: ${dest}"
