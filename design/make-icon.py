#!/usr/bin/env python3
"""Draw design/icon.png from the colours in design/tokens.json.

A benzene ring (the ligand) sitting in an open binding pocket, paper-white on
the accent green. scripts/apply-design.py runs this when tokens.json has
"icon-generator", so changing the accent colour recolours the icon. To use your
own artwork instead, delete "icon-generator" from tokens.json and replace
design/icon.png.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent


def rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def draw(tokens: dict) -> Image.Image:
    t = tokens["color"]
    ACC, PAPER = rgb(t["accent"]), rgb(t["bg"])
    S = 4096  # drawn large, scaled down for smooth edges
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m = int(S*0.06); d.rounded_rectangle([m, m, S-m, S-m], radius=int(S*0.2), fill=ACC)
    soft = tuple(int(a*0.38 + b*0.62) for a, b in zip(PAPER, ACC))
    def cap(x, y, w, c): d.ellipse([x-w/2, y-w/2, x+w/2, y+w/2], fill=c)
    # Pocket: open "C" cradling the ring from the lower left, round ends.
    cx, cy = S*0.5, S*0.5; pr = S*0.305; pw = S*0.07
    a0, a1 = 100, 350
    d.arc([cx-pr, cy-pr, cx+pr, cy+pr], start=a0, end=a1, fill=soft, width=int(pw))
    for a in (a0, a1):
        r = pr - pw/2
        cap(cx + r*math.cos(math.radians(a)), cy + r*math.sin(math.radians(a)), pw, soft)
    # Ligand: Kekulé benzene, nudged up-right toward the pocket opening.
    hx, hy = cx + S*0.035, cy - S*0.035; hr = S*0.15; hw = S*0.042
    P = [(hx + hr*math.cos(math.radians(90+60*i)), hy + hr*math.sin(math.radians(90+60*i))) for i in range(6)]
    for i in range(6):
        a, b = P[i], P[(i+1)%6]
        d.line([a, b], fill=PAPER, width=int(hw))
    for p in P: cap(*p, hw, PAPER)
    # Three inner double bonds on alternate edges.
    k = 0.66; iw = S*0.032
    for i in (0, 2, 4):
        a, b = P[i], P[(i+1)%6]
        def pull(p): return (hx + (p[0]-hx)*k, hy + (p[1]-hy)*k)
        ia, ib = pull(a), pull(b)
        sh = 0.18  # shorten
        ia2 = (ia[0] + (ib[0]-ia[0])*sh, ia[1] + (ib[1]-ia[1])*sh)
        ib2 = (ib[0] + (ia[0]-ib[0])*sh, ib[1] + (ia[1]-ib[1])*sh)
        d.line([ia2, ib2], fill=PAPER, width=int(iw)); cap(*ia2, iw, PAPER); cap(*ib2, iw, PAPER)
    return img.resize((1024, 1024), Image.Resampling.LANCZOS)


def main() -> None:
    tokens = json.loads((HERE / "tokens.json").read_text(encoding="utf-8"))
    draw(tokens).save(HERE / "icon.png", format="PNG", optimize=True)
    print("[make-icon] wrote design/icon.png")


if __name__ == "__main__":
    main()
