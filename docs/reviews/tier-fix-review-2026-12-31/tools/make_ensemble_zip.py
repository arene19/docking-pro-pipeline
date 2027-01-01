"""Build the ensemble ZIPs used by the tier test (row 2.08, 2.08b, 2.08c).

usage: python make_ensemble_zip.py SOURCE.pdb OUT.zip [shift|jitter] [--seed N]

  shift   frame1 = the source, frame2 = x+0.3 A, frame3 = y+0.3 A and z+0.2 A.
          Rigid moves keep every bond length, so flexible receptor prep accepts them.
          This is the ZIP that completed in 110 s (row 2.08).
  jitter  frames 2 and 3 get an independent random +-0.2 A on every atom.
          Bond geometry breaks: the dry run said ok, the job then failed at flexible
          receptor prep ("Explicit valence for atom # 14 C, 5") (row 2.08c).

SOURCE.pdb for the tier test was proteins/raw/6WV3.pdb of the demo station.
"""
import random
import sys
import zipfile


def moved(lines, dx, dy, dz, rng=None, amp=0.0):
    out = []
    for line in lines:
        if line.startswith(("ATOM", "HETATM")):
            x, y, z = float(line[30:38]), float(line[38:46]), float(line[46:54])
            if rng is not None:
                x += rng.uniform(-amp, amp)
                y += rng.uniform(-amp, amp)
                z += rng.uniform(-amp, amp)
            line = f"{line[:30]}{x + dx:8.3f}{y + dy:8.3f}{z + dz:8.3f}{line[54:]}"
        out.append(line)
    return out


def main(argv):
    seed = int(argv[argv.index("--seed") + 1]) if "--seed" in argv else 1
    args = [a for i, a in enumerate(argv) if a != "--seed" and (i == 0 or argv[i - 1] != "--seed")]
    src, out = args[0], args[1]
    mode = args[2] if len(args) > 2 else "shift"
    with open(src, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    if mode == "shift":
        frames = [lines, moved(lines, 0.3, 0, 0), moved(lines, 0, 0.3, 0.2)]
    elif mode == "jitter":
        rng = random.Random(seed)
        frames = [lines, moved(lines, 0, 0, 0, rng, 0.2), moved(lines, 0, 0, 0, rng, 0.2)]
    else:
        raise SystemExit("mode must be shift or jitter")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for i, fl in enumerate(frames, 1):
            zf.writestr(f"frame{i}.pdb", "\n".join(fl) + "\n")
    print("wrote", out, "mode", mode, "frames", len(frames))


if __name__ == "__main__":
    main(sys.argv[1:])
