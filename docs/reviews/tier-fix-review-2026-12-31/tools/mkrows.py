"""mkrows.py : rows.jsonl -> markdown table (stdout)."""
import json, pathlib
rows = {}
for l in (pathlib.Path(__file__).parent.parent / "rows.jsonl").read_text(encoding="utf-8").splitlines():
    if l.strip():
        r = json.loads(l); rows[r["id"]] = r
def cell(s): return str(s).replace("|", "\\|").replace("\n", " ")
print("| Row | PR | What a buyer does | Command run | Fixed tree (origin/main 1c17568) | Same command, tree before the fix | Result |")
print("|---|---|---|---|---|---|---|")
for k in sorted(rows, key=lambda x: [int(p) if p.isdigit() else p for p in x.replace('.', ' ').replace('-', ' ').split()]):
    r = rows[k]
    note = f" {r['note']}" if r.get("note") else ""
    print(f"| {cell(r['id'])} | {cell(r['pr'])} | {cell(r['feature'])} | `{cell(r['cmd'])}` | {cell(r['green'])} | {cell(r['red'])} | **{cell(r['result'])}**{cell(note)} |")
