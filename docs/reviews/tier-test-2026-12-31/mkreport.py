import json, pathlib, collections
p = pathlib.Path(__file__).with_name("results.jsonl")
rows = collections.OrderedDict()
for line in p.read_text(encoding="utf-8").splitlines():
    if line.strip():
        d = json.loads(line); rows[(d["sec"], d["id"])] = d
bysec = collections.OrderedDict()
for (sec, rid), d in rows.items(): bysec.setdefault(sec, []).append(d)
def esc(s): return str(s).replace("|", "\\|").replace("\n", " ").strip()
for sec, lst in sorted(bysec.items()):
    print(f"### {sec}\n")
    print("| ID | Feature | What I clicked | What I saw | Result | Command |")
    print("|---|---|---|---|---|---|")
    for d in lst:
        print(f"| {esc(d['id'])} | {esc(d['feature'])} | {esc(d['clicked'])} | {esc(d['saw'])} | **{d['verdict']}** | `{esc(d['cmd'])}` |")
    print()
c = collections.Counter(d["verdict"] for d in rows.values())
print("<!-- counts:", dict(c), "-->")
