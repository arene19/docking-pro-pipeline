# How to re-run the probes in `../../VERIFICATION-66-ITEMS-2027-01-02.md`

Run everything from a detached worktree of `origin/main`. `<tree>` below is that worktree.

| script | what it answers | how to run |
|---|---|---|
| `repro_20_23a.py` | rows #20 and #23(a): the `pdb_id` KeyError, and `T1` resolving to `T10`'s receptor | `python -I repro_20_23a.py <tree>` |
| `repro_45.py` | row #45: two `plot_binding_affinities` calls on two threads write the same figure into both files | `python -I repro_45.py <tree>` |
| `scan_bodies.py` | a loose first pass over merged PR bodies (kept because it shows why the loose pass is useless: 3 hits) | `python -I scan_bodies.py merged_prs.json` |
| `scan2.py` | the scan the document uses: which merged PR bodies carry positive verification evidence | `python -I scan2.py merged_prs.json` |
| `cover_scan.py` | for each PR, whether any file under `tests/` or `.claude/hooks/` names a file it changed | `python -I cover_scan.py prfiles.txt` |

Regenerate the two inputs:

```bash
gh pr list --state merged --limit 500 --json number,title,body,mergedAt,headRefName > merged_prs.json

: > prfiles.txt
for n in <PR numbers>; do
  echo "### PR $n" >> prfiles.txt
  gh pr view "$n" --json files -q '.files[].path' >> prfiles.txt
done
```

Each script prints its own controls first. `repro_45.py` needs `matplotlib`, `pandas` and
`Pillow`; the figure sizes move a few pixels between runs, and what matters is that the two files
differ in the serial case and are identical in the concurrent one.

`cover_scan.py`'s hit lists are **candidates, not coverage** — a test naming a file may name it for
another reason. A miss is evidence of absence only because the script's controls pass.
