"""rec.py ID PR "feature" "command" "green saw" "red saw" RESULT ["note"]   -> appends to ../rows.jsonl (a later line with the same ID replaces an earlier one)."""
import json, pathlib, sys
a = sys.argv[1:]
row = dict(id=a[0], pr=a[1], feature=a[2], cmd=a[3], green=a[4], red=a[5], result=a[6], note=a[7] if len(a) > 7 else "")
with open(pathlib.Path(__file__).parent.parent / "rows.jsonl", "a", encoding="utf-8") as f:
    f.write(json.dumps(row, ensure_ascii=False) + "\n")
print("recorded", row["id"], row["result"])
