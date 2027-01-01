"""cmpgate.py A.txt B.txt : per-route status codes side by side, and any difference."""
import re, sys
def load(p):
    d = {}
    for l in open(p, encoding="utf-8", errors="replace"):
        m = re.match(r"(\S+)\s+\|\s+(\w+)\s+(\S+).*?->\s+(-?\d+)\s+\|", l)
        if m: d[m.group(1)] = int(m.group(4))
    return d
a, b = load(sys.argv[1]), load(sys.argv[2])
diff = [(k, a.get(k), b.get(k)) for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]
print(f"{len(a)} routes in A, {len(b)} in B; differences: {diff or 'none'}")
