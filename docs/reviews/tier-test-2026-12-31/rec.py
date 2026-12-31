"""usage: python rec.py <section> <id> "<feature>" "<clicked>" "<saw>" <PASS|FAIL|NOT RUN|NOTE> "<command>"
Appends one JSON line to results.jsonl (same id+section replaces the earlier line when mkreport runs)."""
import json, sys, time, pathlib
a = sys.argv[1:8]
if len(a) == 6: a = a[:3] + ['(no click, API only)'] + a[3:]
sec, rid, feat, clicked, saw, verdict, cmd = a
assert verdict in ("PASS", "FAIL", "NOT RUN", "NOTE"), verdict
p = pathlib.Path(__file__).with_name("results.jsonl")
with p.open("a", encoding="utf-8") as f:
    f.write(json.dumps(dict(ts=time.strftime("%H:%M:%SZ", time.gmtime()), sec=sec, id=rid, feature=feat,
                            clicked=clicked, saw=saw, verdict=verdict, cmd=cmd)) + "\n")
print("recorded", sec, rid, verdict)
