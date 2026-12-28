"""Run Arene Docking locally on a paid tier, with no shipped secret.

    python tests/dev_licensed_run.py enterprise -m docking_pro.api.server
    python tests/dev_licensed_run.py pro -m streamlit run src/docking_pro/ui/app.py

The development path for interactive work (tier hardening, requirement 2). It
arms the same in-process licence issuer the test suite uses: a keypair made in
this process, a real Ed25519 key minted for the requested tier, and the
production verifier checking it. Nothing is written to disk and the key
verifies nowhere else.

It lives under ``tests/`` on purpose. That directory is not in the shipped
image, and ``arm_development_licence_issuer`` refuses any caller inside the
``docking_pro`` package, so a customer pack has no way to reach this from
configuration. Every export made under it carries a DEVELOPMENT LICENCE line.
Someone who can already run code in the container can write the same twenty
lines; that residual is documented in ``license_manager``.

The issuer is module state of this one process. A forked child inherits it; a
*spawned* one does not and runs as Academic. uvicorn's reloader spawns, so for
the API server this turns reload off, and refuses to start where reload is
implied by ``DOCKING_PRO_USE_PREBUILT=false``.
"""

from __future__ import annotations

import os
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))


def main(argv: list[str]) -> int:
    if len(argv) < 3 or argv[0] not in {"pro", "enterprise"} or argv[1] != "-m":
        print(__doc__, file=sys.stderr)
        return 2
    tier, module, rest = argv[0], argv[2], argv[3:]
    if module == "docking_pro.api.server":
        if os.environ.get("DOCKING_PRO_USE_PREBUILT", "true").strip().lower() in {"0", "false", "no", "off"}:
            print(
                "DOCKING_PRO_USE_PREBUILT=false turns on uvicorn reload, which serves from a spawned "
                "child that does not have this process's development licence (it would run as "
                "Academic). Unset it for this launcher.",
                file=sys.stderr,
            )
            return 2
        os.environ["DOCKING_PRO_API_RELOAD"] = "0"
    os.environ["DOCKING_PRO_TIER"] = tier
    os.environ.pop("DOCKING_PRO_LICENSE_KEY", None)

    from license_test_keys import arm_development_issuer

    arm_development_issuer()
    sys.argv = [module, *rest]
    runpy.run_module(module, run_name="__main__", alter_sys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
