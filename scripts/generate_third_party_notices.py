#!/usr/bin/env python3
"""Generate THIRD_PARTY_NOTICES.txt for customer packs.

Run from the repo root inside WSL (Ubuntu), with Docker available:

    .venv/bin/python scripts/generate_third_party_notices.py [--image docking-pro:1.0.4]

What it does:
  * re-runs this file inside the shipped image (``--collect``) to read the
    metadata and license/notice files of every installed Python distribution,
    plus the Debian copyright files of the bundled programs;
  * takes the canonical GPL/LGPL/MPL/Apache texts from the host's
    /usr/share/common-licenses (Debian/Ubuntu ``base-files``), and the MIT and
    BSD-3-Clause texts from a package's own dist-info license file;
  * writes THIRD_PARTY_NOTICES.txt at the repo root.

No license text is typed in by hand. The non-Python component list mirrors
docs/THIRD_PARTY_LICENSES.md and must be kept in step with it.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

PRODUCT = "Arene Docking"
SELF_DIST = {"docking-pro", "docking_pro"}

# ---------------------------------------------------------------- collector
LICENSE_NAME_RE = re.compile(r"(LICEN[CS]E|COPYING|NOTICE|COPYRIGHT)", re.I)
APT_DOCS = {
    "openbabel": "openbabel",
    "autodock-vina": "autodock-vina",
    "openjdk": "openjdk-17-jre-headless",
    "boost": "libboost-all-dev",
    "netcdf": "libnetcdf19",
    "curl": "curl",
}
# Programs only the GPU edition ships (Dockerfile.gpu). Listed in the notices
# only when the scanned image actually contains them.
GPU_ONLY_PROGRAMS = {
    "gnina": "/usr/local/bin/gnina",
}


def collect() -> None:
    import importlib.metadata as md

    out = {"python": [], "apt": {}, "files": {}}
    for dist in md.distributions():
        meta = dist.metadata
        name = (meta.get("Name") or "").strip()
        if not name or name.lower() in SELF_DIST:
            continue
        urls = [u.split(",", 1)[-1].strip() for u in (meta.get_all("Project-URL") or [])]
        lic_files = {}
        for f in dist.files or []:
            parts = Path(str(f)).parts
            if not parts or not parts[0].endswith(".dist-info"):
                continue
            if LICENSE_NAME_RE.search(Path(str(f)).name) or "licenses" in parts:
                try:
                    lic_files[str(Path(*parts[1:]))] = Path(f.locate()).read_text(encoding="utf-8", errors="replace")
                except (OSError, ValueError):
                    pass
        out["python"].append({
            "name": name,
            "version": meta.get("Version") or "",
            "license": (meta.get("License-Expression") or meta.get("License") or "").strip(),
            "classifiers": [c for c in (meta.get_all("Classifier") or []) if c.startswith("License ::")],
            "home": (meta.get("Home-page") or "").strip() or (urls[0] if urls else ""),
            "author": (meta.get("Author") or meta.get("Maintainer") or "").strip(),
            "license_files": lic_files,
        })
    for key, pkg in APT_DOCS.items():
        p = Path("/usr/share/doc") / pkg / "copyright"
        if p.is_file():
            out["apt"][key] = p.read_text(encoding="utf-8", errors="replace")
    for key, path in {
        "p2rank": "/opt/p2rank/LICENSE.txt",
        "adfr": "/opt/adfrsuite/licenses/LICENSE.md",
        "adfr_notices": "/opt/adfrsuite/licenses/THIRD_PARTY_NOTICES.md",
        "adfr_modifications": "/opt/adfrsuite/licenses/MODIFICATIONS.txt",
        "adfr_lgpl2": "/opt/adfrsuite/licenses/COPYING.LESSER",
    }.items():
        if Path(path).is_file():
            out["files"][key] = Path(path).read_text(encoding="utf-8", errors="replace")
    out["programs"] = {key: Path(path).is_file() for key, path in GPU_ONLY_PROGRAMS.items()}
    json.dump(out, sys.stdout)


# ---------------------------------------------------------------- classify
def classify(license_field: str, classifiers: list[str]) -> str:
    text = (license_field[:200] + " " + " ".join(classifiers)).lower()
    if "lesser general public" in text or "lgpl" in text:
        return "LGPL-3.0" if ("v3" in text or "3.0" in text or "lgpl-3" in text) else "LGPL-2.1"
    if "general public license" in text or re.search(r"\bgpl", text):
        return "GPL-3.0" if ("v3" in text or "gpl-3" in text) else "GPL-2.0"
    if "mozilla" in text or "mpl" in text:
        return "MPL-2.0"
    if "apache" in text:
        return "Apache-2.0"
    if re.search(r"\bmit\b", text):
        return "MIT"
    if "bsd" in text:
        return "BSD"
    if not text.strip():
        return "UNDECLARED"
    return "OTHER"


COPYRIGHT_RE = re.compile(r"^\s*(?:\(c\)|©|copyright:?)\s.*", re.I | re.M)
YEAR_RE = re.compile(r"\b(19|20)\d\d\b")
# Lines that belong to license texts or Debian packaging, not to the component.
BOILERPLATE = ("copyright notice", "copyright holder", "copyright owner", "copyright law",
               "free software foundation", "debian.org", "patent claims")


def copyright_lines(texts: list[str], limit: int = 3) -> list[str]:
    seen: list[str] = []
    for t in texts:
        for m in COPYRIGHT_RE.finditer(t):
            line = " ".join(m.group(0).split())
            if line.lower().startswith("copyright:"):  # Debian DEP-5 field
                rest = line.split(":", 1)[1].strip()
                line = rest if rest.lower().startswith(("copyright", "(c)", "©")) else "Copyright " + rest
            if len(line) > 160:
                line = line[:157] + "..."
            low = line.lower()
            if any(s in low for s in BOILERPLATE) or not YEAR_RE.search(line):
                continue
            if line not in seen:
                seen.append(line)
            if len(seen) >= limit:
                return seen
    return seen


# ---------------------------------------------------------------- assemble
COMMON = Path("/usr/share/common-licenses")
COMMON_TEXTS = [
    ("GPL-2.0", "GNU General Public License, version 2", "GPL-2"),
    ("GPL-3.0", "GNU General Public License, version 3 (incorporated by LGPL-3.0)", "GPL-3"),
    ("LGPL-2.1", "GNU Lesser General Public License, version 2.1", "LGPL-2.1"),
    ("LGPL-3.0", "GNU Lesser General Public License, version 3", "LGPL-3"),
    ("MPL-2.0", "Mozilla Public License, version 2.0", "MPL-2.0"),
    ("Apache-2.0", "Apache License, version 2.0", "Apache-2.0"),
]

# Non-Python components shipped in the image / packs (from docs/THIRD_PARTY_LICENSES.md).
BUNDLED = [
    # name, version, license, source, apt/file key
    ("AutoDock Vina (program)", "Debian bookworm package", "Apache-2.0", "https://github.com/ccsb-scripps/AutoDock-Vina", "autodock-vina"),
    ("GNINA (program; GPU edition only)", "1.3.2", "GPL-2.0 (binary links Open Babel; upstream dual GPL-2.0/Apache-2.0)", "https://github.com/gnina/gnina", "gnina"),
    ("ADFR suite (prepare_receptor and its bundled Python 2.7 runtime)", "1.0 (Linux x86_64 tarball, MSMS/MSLIB and UTpackages removed)", "Sannerlab MIT-like Source-Available License 1.0 (no rights for Schrodinger, Inc. and affiliates); bundles GPL-2.0 components (Open Babel 2, PDB2PQR) and the LGPL-2.0 ADCP engine; full texts in Part 6", "https://sannerlab.github.io/software/adfr/", "adfr"),
    ("Open Babel (program and libraries)", "3.1.1", "GPL-2.0", "https://github.com/openbabel/openbabel", "openbabel"),
    ("fpocket (program)", "git HEAD", "MIT", "https://github.com/Discngine/fpocket", None),
    ("P2Rank (program)", "2.5", "MIT", "https://github.com/rdk/p2rank", "p2rank"),
    ("OpenJDK runtime (default-jre-headless)", "17 (Debian bookworm)", "GPL-2.0 with Classpath Exception", "https://openjdk.org/", "openjdk"),
    ("Boost C++ libraries", "1.74 (Debian bookworm)", "BSL-1.0", "https://www.boost.org/", "boost"),
    ("NetCDF", "Debian bookworm", "NetCDF license (BSD-style)", "https://www.unidata.ucar.edu/software/netcdf/", "netcdf"),
    ("curl", "Debian bookworm", "curl license (MIT-style)", "https://curl.se/", "curl"),
    ("Python", "3.11", "PSF-2.0", "https://www.python.org/", None),
    ("Debian base system", "bookworm", "various (see /usr/share/doc/*/copyright in the image)", "https://www.debian.org/", None),
    ("react / react-dom (web UI)", "19.2.7", "MIT", "https://github.com/facebook/react", None),
    ("react-router-dom (web UI)", "7.18.1", "MIT", "https://github.com/remix-run/react-router", None),
    ("3Dmol.js (web UI)", "2.4.2", "BSD-3-Clause", "https://github.com/3dmol/3Dmol.js", None),
    ("Tauri and Rust crates (Windows desktop shell)", "see Cargo.lock", "mostly MIT OR Apache-2.0; MPL-2.0: cssparser, cssparser-macros, selectors, dtoa-short, option-ext; Unicode-3.0; CDLA-Permissive-2.0", "https://tauri.app/", None),
]
DATA_SETS_NOTE = """Arene Docking ships a small number of scientific data files alongside its code.
They are data, not software, and are listed here for the same reason the
programs above are: so a customer can see where every byte came from and under
what terms.

PDB benchmark sets
  Files:     src/docking_pro/validation/benchmark_sets/casf2013_core_subset20.json
             src/docking_pro/validation/benchmark_sets/pdb_ccd_screen_v1.json
  Content:   PDB entry identifiers, Chemical Component Dictionary (CCD)
             component identifiers, and the canonical SMILES and computed
             physicochemical properties of those components. No coordinate
             files are vendored; receptor structures are fetched from RCSB at
             run time.
  Source:    RCSB PDB / wwPDB (https://www.rcsb.org/), via the public search,
             data and GraphQL APIs. Regenerate with
             scripts/build_screening_set.py.
  License:   CC0 1.0 Universal (public domain dedication). The wwPDB released
             all PDB data, the Chemical Component Dictionary included, under
             CC0 1.0: https://www.wwpdb.org/about/usage-policies
  Citation:  Berman, H. M. et al. The Protein Data Bank. Nucleic Acids Res.
             2000, 28, 235-242.

  NOT BUNDLED: DUD-E (dude.docking.org) and LIT-PCBA are widely used
  actives/decoys benchmarks, and neither states redistribution terms we can
  rely on. No DUD-E or LIT-PCBA data ships with Arene Docking. To benchmark
  against a DUD-E target, download it yourself and ingest your own copy with
  scripts/build_screening_set.py --from-dude <target directory>; the resulting
  set file stays on your machine.

Synthetic demonstration data
  Files:     src/docking_pro/benchmark/data/demo_actives_decoys.csv
             src/docking_pro/library_presets/data/*.csv
  Content:   Invented identifiers and scores for workflow demonstration.
  License:   Authored by Arene Docking; no third-party rights.
"""

GPU_NOTE = (
    "GPU edition only: the image is based on nvidia/cuda:12.8.1-cudnn-runtime-ubuntu22.04 and "
    "contains NVIDIA CUDA and cuDNN runtime libraries, which are distributed under NVIDIA's "
    "license agreements (https://docs.nvidia.com/cuda/eula/ and "
    "https://docs.nvidia.com/deeplearning/cudnn/latest/reference/eula.html). They are not "
    "covered by the licenses in this file."
)


def pick_template(pkgs: list[dict], must: list[str]) -> tuple[str, str] | None:
    """Shortest dist-info license file containing all ``must`` phrases."""
    best = None
    for p in pkgs:
        for fname, text in p["license_files"].items():
            if all(m in text for m in must) and len(text) < 3000:
                if best is None or len(text) < len(best[1]):
                    best = (f"{p['name']} {p['version']} ({fname})", text)
    return best


def section(title: str) -> str:
    bar = "=" * 78
    return f"\n{bar}\n{title}\n{bar}\n"


def assemble(data: dict, image: str) -> str:
    pkgs = sorted(data["python"], key=lambda p: p["name"].lower())
    for p in pkgs:
        p["cat"] = classify(p["license"], p["classifiers"])
        p["copyright"] = copyright_lines(list(p["license_files"].values()))
    lines: list[str] = []
    w = lines.append
    w(f"THIRD-PARTY SOFTWARE NOTICES AND INFORMATION — {PRODUCT}")
    w("")
    w(f"{PRODUCT} includes the third-party software listed below. Each component is")
    w("licensed to you by its authors under the license named for it, not by Arene")
    w("Docking. Full texts of the licenses appear once per license type at the end")
    w("of this file; components whose license is not one of those types have their")
    w("own license text reproduced in Part 4.")
    w("")
    w(f"Generated by scripts/generate_third_party_notices.py from the installed")
    w(f"package metadata of the image {image}.")
    w("")
    w("SOURCE CODE FOR GPL AND LGPL COMPONENTS")
    w("The components licensed under the GNU GPL or LGPL (marked [GPL] or [LGPL]) are")
    w("unmodified upstream releases. Their source code is available at the URLs")
    w("listed. To obtain a copy of the exact corresponding source code for the")
    w("versions we distribute, write to arene.docking.support@gmail.com. This offer is")
    w("valid for at least three years from the date you received the software.")
    w("")
    w(GPU_NOTE)

    w(section("PART 1. BUNDLED PROGRAMS, SYSTEM LIBRARIES AND USER INTERFACE"))
    programs = data.get("programs", {})
    for name, ver, lic, src, key in BUNDLED:
        if key in GPU_ONLY_PROGRAMS and not programs.get(key):
            continue
        tag = " [GPL]" if "GPL-2.0" in lic else ""
        w(f"{name}{tag}")
        w(f"  Version:   {ver}")
        w(f"  License:   {lic}")
        w(f"  Source:    {src}")
        texts = []
        if key and key in data["apt"]:
            texts.append(data["apt"][key])
        if key and key in data["files"]:
            texts.append(data["files"][key])
        for c in copyright_lines(texts, 2):
            w(f"  {c}")
        w("")

    w(section(f"PART 2. PYTHON PACKAGES ({len(pkgs)})"))
    for p in pkgs:
        tag = {"GPL-2.0": " [GPL]", "GPL-3.0": " [GPL]", "LGPL-2.1": " [LGPL]", "LGPL-3.0": " [LGPL]"}.get(p["cat"], "")
        declared = p["license"].splitlines()[0][:100] if p["license"] else ""
        if not declared and p["classifiers"]:
            declared = p["classifiers"][0].split("::")[-1].strip()
        w(f"{p['name']} {p['version']}{tag}")
        w(f"  License:   {declared or 'not declared in package metadata'}"
          + (f"  (text: {p['cat']})" if p["cat"] not in ("OTHER", "UNDECLARED") else ""))
        if p["home"]:
            w(f"  Source:    {p['home']}")
        for c in p["copyright"]:
            w(f"  {c}")
        if not p["copyright"] and p["author"]:
            w(f"  Author:    {p['author'][:120]}")
        w("")

    # Apache NOTICE files must be reproduced (Apache-2.0 section 4(d)).
    notices = [(p, f, t) for p in pkgs for f, t in p["license_files"].items()
               if Path(f).name.upper().startswith("NOTICE")]
    w(section("PART 3. NOTICE FILES SHIPPED WITH PACKAGES"))
    if not notices:
        w("(none found)")
    for p, f, t in notices:
        w(f"--- {p['name']} {p['version']}: {f} ---")
        w(t.rstrip())
        w("")

    w(section("PART 4. LICENSE TEXTS FOR COMPONENTS WITH OTHER OR UNDECLARED LICENSES"))
    for p in pkgs:
        if p["cat"] not in ("OTHER", "UNDECLARED"):
            continue
        files = {f: t for f, t in p["license_files"].items() if not Path(f).name.upper().startswith("NOTICE")}
        w(f"--- {p['name']} {p['version']} ---")
        if not files:
            w("No license file is included in this package's distribution metadata. See the")
            w(f"project source: {p['home'] or 'https://pypi.org/project/' + p['name']}")
        for f, t in files.items():
            w(f"[{f}]")
            w(t.rstrip())
        w("")

    w(section("PART 5. FULL LICENSE TEXTS"))
    used = {p["cat"] for p in pkgs} | {"GPL-2.0", "Apache-2.0", "MPL-2.0", "MIT"}
    if "LGPL-3.0" in used:
        used.add("GPL-3.0")
    for spdx, title, fname in COMMON_TEXTS:
        if spdx not in used:
            continue
        text = (COMMON / fname).read_text(encoding="utf-8")
        w(f"\n----- {spdx}: {title} -----\n")
        w(text.rstrip())
    jdk = data["apt"].get("openjdk", "")
    m = re.search(r'"CLASSPATH" EXCEPTION TO THE GPL.*?--- end of LICENSE ---', jdk, re.S)
    if m:
        body = "\n".join(l[2:] if l.startswith("  ") else l for l in m.group(0).splitlines()[:-1])
        body = re.sub(r"^\.\s*$", "", body, flags=re.M)
        w("\n----- Classpath Exception to GPL-2.0 (OpenJDK, from its Debian copyright file) -----\n")
        w(body.rstrip())
    for spdx, must in (("MIT", ["Permission is hereby granted", "WITHOUT WARRANTY"]),
                       ("BSD-3-Clause", ["Redistribution and use", "Neither the name"])):
        tpl = pick_template(pkgs, must)
        if not tpl:
            continue
        w(f"\n----- {spdx} (template text; the copyright line for each component is listed above) -----")
        w(f"(Text as shipped with {tpl[0]}.)\n")
        w(tpl[1].rstrip())
    # The ADFR licence (s.5) requires its text and exclusions in every copy.
    adfr = [(title, data["files"][key]) for key, title in (
        ("adfr", "ADFR suite 1.0 license (LICENSE.md)"),
        ("adfr_notices", "ADFR suite 1.0 third-party notices (THIRD_PARTY_NOTICES.md)"),
        ("adfr_modifications", "Changes made by Arene Docking (MODIFICATIONS.txt)"),
        ("adfr_lgpl2", "GNU Library General Public License 2.0, for the ADCP engine (COPYING.LESSER)"),
    ) if key in data["files"]]
    if adfr:
        w(section("PART 6. ADFR SUITE LICENSE, NOTICES AND MODIFICATIONS (also in /opt/adfrsuite/licenses)"))
        for title, text in adfr:
            w(f"\n----- {title} -----\n")
            w(text.rstrip())
    w(section("PART 7. BUNDLED DATA SETS"))
    w(DATA_SETS_NOTE.rstrip())
    w("")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--collect", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--image", default="docking-pro:1.0.4")
    ap.add_argument("--out", default="THIRD_PARTY_NOTICES.txt")
    args = ap.parse_args()
    if args.collect:
        collect()
        return
    src = Path(__file__).read_text(encoding="utf-8")
    raw = subprocess.run(
        ["docker", "run", "--rm", "-i", "--network", "none", "--entrypoint", "python",
         args.image, "-", "--collect"],
        input=src, capture_output=True, text=True, check=True,
    ).stdout
    text = assemble(json.loads(raw), args.image)
    Path(args.out).write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {args.out}: {len(text.splitlines())} lines")


if __name__ == "__main__":
    main()
