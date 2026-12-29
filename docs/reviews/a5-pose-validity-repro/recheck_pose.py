"""Replay the pose-validity CHECK alone, on a pose produced by prove_in_image.py.

This is the able-to-fail control. ``prove_in_image.py`` proves that a real
flexible docking run reaches every check inside a given image; on its own that
is a green light with nothing to compare it to. Running THIS script on the same
pose file, with the same receptor and box, against the pre-fix image must come
back red -- which is what shows the check can fail and that the artefact, not
the inputs, is what changed.

    docker run --rm --network none --name <job>-<tag> \
      -v "<out>:/out" -e HOME=/tmp -w /app <image> \
      python /w/docs/reviews/a5-pose-validity-repro/recheck_pose.py /out/proof-context.json

Prints the check map and exits 0 when every expected check ran, 1 when any did
not. The exit status is the claim; read the printed set either way.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(f"usage: {argv[0]} <proof-context.json>", file=sys.stderr)
        return 2
    context = json.loads(Path(argv[1]).read_text(encoding="utf-8"))

    from docking_pro.pipeline.pose_validity import CHECK_NAMES, check_pose_from_pdbqt

    print(f"[where] build mode: "
          f"{Path('/app/.docking_pro_build_mode').read_text(encoding='utf-8').strip()}")
    print(f"[input] pose      : {context['pose_pdbqt']} "
          f"({context['begin_res_blocks']} BEGIN_RES block(s))")
    print(f"[input] receptor  : {context['receptor_path']}")
    print(f"[input] box       : centre={context['box_center']} size={context['box_size']}")

    result = check_pose_from_pdbqt(
        context["pose_pdbqt"],
        reference_smiles=context["reference_smiles"],
        receptor_path=context["receptor_path"],
        box_center=context["box_center"],
        box_size=context["box_size"],
    )
    ran = {name for name, verdict in result.checks.items() if verdict is not None}
    expected = set(CHECK_NAMES) - set(context["expected_skips"])

    print("\n[checks] " + "; ".join(f"{k}={result.checks.get(k)}" for k in CHECK_NAMES))
    print(f"[checks] ran      : {sorted(ran)}")
    print(f"[checks] expected : {sorted(expected)}")
    print(f"[checks] valid={result.valid} failures={result.failures}")
    print(f"[checks] notes={result.notes}")

    if ran != expected:
        print(
            f"\nRED: missing={sorted(expected - ran)} unexpected={sorted(ran - expected)}",
            file=sys.stderr,
        )
        return 1
    print(f"\nGREEN: {len(ran)} of {len(CHECK_NAMES)} checks ran; valid={result.valid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
