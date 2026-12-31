"""Proves that nothing was silently lost when CLAUDE.md was shortened on 2026-12-31.

    python -I docs/reviews/claude-md-shortening-2026-12-31/no_loss_check.py
    python -I docs/reviews/claude-md-shortening-2026-12-31/no_loss_check.py --selftest

OLD is `git show ae3fa02d36b3:CLAUDE.md` (the rulebook before the cut), NEW is the
CLAUDE.md in this tree, REVIEW is docs/reviews/CLAUDE-MD-SHORTENING-2026-12-31.md.
Pass --old / --new / --review to point at other files. Exit 0 only if every check
below holds; every failure is printed, never summarised away.

Checks (each is a way the cut could have lost something without anyone noticing):

 1. UNITS    The old file is split into units (heading, paragraph, blockquote, each
             bullet, each nested bullet) and the units must re-assemble to the whole
             old file, so a gap in the splitter cannot hide a passage.
 2. TABLE    The review document's disposition table has exactly one row per unit,
             in order, whose first words match the unit's, with a disposition of
             kept / condensed / moved.
 3. KEPT     A unit marked `kept` appears verbatim in the new CLAUDE.md.
 4. VERBATIM Every unit marked `condensed` or `moved` is quoted in the review
             document (`#### U<n>` then `> ` lines) and the quotation equals the old
             text, so the removed words survive somewhere that costs nothing per turn.
 5. WHERE    A `kept` or `condensed` row names a section that exists in the new file.
 6. TOKENS   Every backticked span, `--flag`, ALL_CAPS_IDENTIFIER, path-like token and
             ALL-CAPS bold lead-in in the OLD file that is absent from the NEW one is
             named in the review document's "Tokens absent from the new file" section
             with a reason. An unjustified absence fails.
 7. PINNED   Tokens cannot see a rule that is a plain sentence ("Delete this block once a
             run goes green"), so the constraints and owner decisions that must survive
             any shortening are pinned as phrases (PINNED below) and each must still be
             in the new file, and in the old one (a pin that was never there is a typo).

`--selftest` damages in-memory copies of the new file and the review document and
requires each damage to be caught, then requires the undamaged pair to pass: the
check is shown able to fail and able to pass. Standard library only.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

OLD_REF = "ae3fa02d36b3"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DISPOSITIONS = ("kept", "condensed", "moved")
TOKEN_SECTION = "## Tokens absent from the new file"
TABLE_SECTION = "## Disposition table"
PASSAGE_SECTION = "## The old text, passage by passage"

# Phrases (bold markers ignored) that must be in BOTH files. Each is a constraint, an owner
# decision or the trigger that retires a notice; losing one is not a loss of "a command".
PINNED = (
    "no master chat", "names no session id", "One chat builds, and merges its own verified work",
    "At most one other chat reviews", "It reviews and merges nothing", "Report to the owner, not to another chat",
    "Act, don't ask", "Only the owner can", "Parked at the owner's word, 2026-12-28",
    "support mailbox/domain", "Do not raise either until the owner does",
    "A rule against relays cannot be lifted by a relay", "detach_session",
    "Until it has passed twice, work only on what stops it", "Spare usage is not a reason to start work",
    "Worktrees only", "Never `git stash`", "Merge commits only", "Never force-push",
    "Never `--delete-branch`", "Never delete a branch", "Standing authorization",
    "STOP RE-DERIVING IT", "Do not write that it lacks either", "Do not patch the key lookup",
    "Do not ask the owner for the signing key", "a backstop, not the rule",
    "One heavy run at a time", "Take the lock first, then check `docker ps`",
    "Write the owner file with the helper, never by hand", "Never clear a lock you did not take",
    "BEFORE JUDGING A LOCK STALE, READ THE OWNER FILE NOW", "Never edit a script a shell is still running",
    "Killing a runner does not kill its container or release its lock", "CANNOT PASS",
    "NOTHING MERGES UNTIL", "PARTIAL RUN", "Merging on a FAIL means saying in the PR body",
    "take NO lock", "another chat's open PR is not yours to merge", "No branch protection exists",
    "CI IS OFF UNTIL 2027-01-01", "Delete this block once a run goes green",
    "Every chat starts on the newest model", "Opus 5 always runs at extra high effort",
    "Do not start on Opus 5 to be safe", "never ask first, never narrow the task",
    "VERIFY, DO NOT RELAY", "RUN IT, DO NOT REASON IT", "Read AND RUN from",
    "Quote a phrase, never cite a line number", "never cut the caveats",
    "Every published success rate carries an exact Clopper-Pearson 95% interval",
    # restored on the overseer's review, 2026-12-31: guards the first cut had removed
    "Take a PR's branch from the PR:", "Restate nothing from this file but the model and effort",
    "narrow it to the file you are fixing", "`event` separates them",
    "`event=pull_request`", "`event=push`",
)


# ---------------------------------------------------------------- text helpers
def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def strip_quote(line: str) -> str:
    return re.sub(r"^[ \t]*(?:>[ \t]?)+", "", line)


def flat(text: str) -> str:
    """Newline-flatten, drop CRs and blockquote markers: a phrase may wrap or sit in a quote."""
    text = text.replace("\r", "")
    return norm("\n".join(strip_quote(ln) for ln in text.split("\n")))


def unit_body(raw: str) -> str:
    """A unit's text without its own list/quote marker, flattened."""
    first, _, rest = raw.partition("\n")
    first = re.sub(r"^[ \t]*(?:- |> )", "", first)
    return flat(first + "\n" + rest)


def first_words(raw: str, n: int = 8) -> str:
    first = raw.split("\n", 1)[0]
    first = re.sub(r"^[ \t]*(?:- |> )", "", first)
    return " ".join(first.split()[:n])


def units(text: str) -> list[tuple[str, str, str]]:
    """(section, kind, raw) for every heading, paragraph, blockquote and bullet."""
    text = text.replace("\r", "")
    out: list[tuple[str, str, str]] = []
    section, cur = "(top)", None

    def flush() -> None:
        nonlocal cur
        if cur:
            out.append((cur[0], cur[1], cur[2].rstrip()))
            cur = None

    for line in text.split("\n"):
        m = re.match(r"(#{1,2}) (.*)", line)
        if m:
            flush()
            if m.group(1) == "##":
                section = m.group(2)
            out.append((section, "heading", line))
            continue
        if line.strip() == "":
            flush()
            continue
        b = re.match(r"(\s*)- ", line)
        if b:
            flush()
            cur = [section, "bullet2" if b.group(1) else "bullet", line]
            continue
        if cur and cur[1].startswith("bullet") and line.startswith(" "):
            cur[2] += "\n" + line
            continue
        if cur and cur[1] == "para" and line.startswith(">") == cur[2].startswith(">"):
            cur[2] += "\n" + line
            continue
        flush()
        cur = [section, "para", line]
    flush()
    return out


# ------------------------------------------------------------- token extraction
SPAN = re.compile(r"`([^`]+)`")
FLAG = re.compile(r"(?<![\w-])--[A-Za-z][A-Za-z0-9-]*")
IDENT = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")
EXT = (".sh", ".py", ".md", ".env", ".json", ".yml", ".txt")


def path_tokens(span: str) -> list[str]:
    out = []
    for tok in re.split(r"[\s\"'|()<>=;&]+", span):
        tok = tok.strip(".,:")
        if len(tok) > 3 and ("/" in tok or tok.endswith(EXT)) and re.search(r"[A-Za-z]", tok):
            out.append(tok)
    return out


def leadins(flat_text: str) -> list[str]:
    out = []
    for m in re.finditer(r"\*\*(.+?)\*\*", flat_text):
        s = m.group(1)
        letters = re.sub(r"[^A-Za-z]", "", re.sub(r"`[^`]*`", "", s))
        if len(letters) >= 8 and letters.isupper():
            out.append(s)
    return out


def items(flat_text: str) -> dict[str, list[str]]:
    got: dict[str, list[str]] = {k: [] for k in ("span", "flag", "ident", "path", "leadin")}
    seen: set[tuple[str, str]] = set()

    def add(kind: str, v: str) -> None:
        if (kind, v) not in seen:
            seen.add((kind, v))
            got[kind].append(v)

    spans = [s.strip() for s in SPAN.findall(flat_text)]
    for s in spans:
        add("span", s)
    for v in FLAG.findall(flat_text):
        add("flag", v)
    for v in IDENT.findall(flat_text):
        add("ident", v)
    for s in spans:
        for p in path_tokens(s):
            add("path", p)
    for v in leadins(flat_text):
        add("leadin", v)
    return got


def absent(old_flat: str, new_flat: str) -> dict[str, list[str]]:
    o = items(old_flat)
    n_spans = set(items(new_flat)["span"])
    new_plain = new_flat.replace("**", "")
    res: dict[str, list[str]] = {k: [] for k in o}
    for v in o["span"]:
        # present = the same backticked span, or (for a span of 6+ characters) the same
        # text anywhere in the new file, so a command that gained arguments is not "absent"
        if v not in n_spans and not (len(v) >= 6 and v in new_flat):
            res["span"].append(v)
    for k in ("flag", "ident", "path"):
        res[k] = [v for v in o[k] if v not in new_flat]
    # a lead-in is the same rule when only its punctuation moved
    new_key = lead_key(new_plain)
    res["leadin"] = [v for v in o["leadin"] if lead_key(v) not in new_key]
    return res


def lead_key(s: str) -> str:
    return norm(re.sub(r"[.:;,]", "", s.replace("**", "")))


# ------------------------------------------------------------- review-doc parsing
def doc_section(doc: str, heading: str) -> str | None:
    doc = doc.replace("\r", "")
    m = re.search(r"(?m)^" + re.escape(heading) + r"[ \t]*$", doc)
    if not m:
        return None
    rest = doc[m.end():]
    nxt = re.search(r"(?m)^## ", rest)
    return rest[: nxt.start()] if nxt else rest


def table_rows(doc: str) -> list[tuple[int, str, str, str]]:
    sec = doc_section(doc, TABLE_SECTION) or ""
    rows = []
    for ln in sec.split("\n"):
        m = re.match(r"^\|\s*(\d+)\s*\|(.*)\|\s*([a-z]+)\s*\|(.*)\|\s*$", ln)
        if m:
            fw = m.group(2).strip().replace("\\|", "|")
            rows.append((int(m.group(1)), fw, m.group(3), m.group(4).strip()))
    return rows


def passages(doc: str) -> dict[int, str]:
    sec = doc_section(doc, PASSAGE_SECTION) or ""
    out: dict[int, str] = {}
    cur: int | None = None
    buf: list[str] = []

    def close() -> None:
        if cur is not None:
            out[cur] = unit_body("\n".join(buf))

    for ln in sec.replace("\r", "").split("\n"):
        m = re.match(r"^#### U(\d+)\b", ln)
        if m:
            close()
            cur, buf = int(m.group(1)), []
        elif cur is not None and ln.startswith(">"):
            buf.append(ln[2:] if ln.startswith("> ") else ln[1:])
    close()
    return out


# ------------------------------------------------------------------- the checks
def check(old: str, new: str, review: str) -> tuple[list[str], dict[str, int]]:
    bad: list[str] = []
    stats = {"units": 0, "kept": 0, "condensed": 0, "moved": 0, "absent": 0, "unjustified": 0}
    us = units(old)
    stats["units"] = len(us)

    # 1. UNITS
    if norm("\n".join(raw for _, _, raw in us)) != norm(old.replace("\r", "")):
        bad.append("UNITS: the old file's units do not re-assemble to the old file (splitter gap)")

    # 2. TABLE
    rows = table_rows(review)
    if len(rows) != len(us):
        bad.append(f"TABLE: {len(rows)} rows for {len(us)} old units")
    by_n = {n: (fw, disp, where) for n, fw, disp, where in rows}
    if sorted(by_n) != list(range(len(us))):
        bad.append("TABLE: row numbers are not exactly 0..%d" % (len(us) - 1))
    new_flat = flat(new)
    new_headings = {m.group(1).strip() for m in re.finditer(r"(?m)^## (.+)$", new.replace("\r", ""))}
    pas = passages(review)
    for i, (_, _, raw) in enumerate(us):
        if i not in by_n:
            bad.append(f"TABLE: unit U{i} ({first_words(raw)!r}) has no row")
            continue
        fw, disp, where = by_n[i]
        if fw != first_words(raw):
            bad.append(f"TABLE: U{i} first words {fw!r} != old {first_words(raw)!r}")
        if disp not in DISPOSITIONS:
            bad.append(f"TABLE: U{i} disposition {disp!r} is not one of {DISPOSITIONS}")
            continue
        stats[disp] += 1
        body = unit_body(raw)
        # 3. KEPT
        if disp == "kept" and body not in new_flat:
            bad.append(f"KEPT: U{i} is marked kept but is not verbatim in the new file: {body[:70]!r}")
        # 4. VERBATIM
        if disp in ("condensed", "moved"):
            if i not in pas:
                bad.append(f"VERBATIM: U{i} ({disp}) has no `#### U{i}` quotation in the review document")
            elif pas[i] != body:
                bad.append(f"VERBATIM: U{i} quotation differs from the old text: {pas[i][:60]!r} vs {body[:60]!r}")
        # 5. WHERE
        if disp in ("kept", "condensed"):
            m = re.match(r"CLAUDE\.md > (.+?)(?:;|$)", where)
            if not m:
                bad.append(f"WHERE: U{i} ({disp}) does not start `CLAUDE.md > <section>`: {where!r}")
            elif m.group(1).strip() != "header" and m.group(1).strip() not in new_headings:
                bad.append(f"WHERE: U{i} names section {m.group(1)!r}, which the new file does not have")
    extra = sorted(set(pas) - set(by_n))
    if extra:
        bad.append(f"VERBATIM: quotations for units that do not exist: {extra[:5]}")

    # 6. TOKENS
    res = absent(flat(old), new_flat)
    sec = doc_section(review, TOKEN_SECTION)
    if sec is None:
        bad.append(f"TOKENS: no '{TOKEN_SECTION}' section in the review document")
        sec = ""
    sec_flat = norm(sec.replace("\r", ""))
    sec_plain = sec_flat.replace("`", "").replace("**", "")
    for kind, vs in res.items():
        for v in vs:
            stats["absent"] += 1
            if kind == "leadin":
                ok = norm(v).replace("**", "").replace("`", "") in sec_plain
            else:
                ok = ("`" + v + "`") in sec_flat
            if not ok:
                stats["unjustified"] += 1
                bad.append(f"TOKENS: absent and unjustified [{kind}] {v}")

    # 7. PINNED
    new_plain_all = new_flat.replace("**", "")
    old_plain_all = flat(old).replace("**", "")
    for phrase in PINNED:
        if phrase not in old_plain_all:
            bad.append(f"PINNED: {phrase!r} is not in the OLD file (a mistyped pin proves nothing)")
        elif phrase not in new_plain_all:
            bad.append(f"PINNED: {phrase!r} was in the old file and is missing from the new one")
    return bad, stats


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def old_from_git() -> str:
    r = subprocess.run(
        ["git", "show", f"{OLD_REF}:CLAUDE.md"], cwd=ROOT, capture_output=True, timeout=60
    )
    if r.returncode != 0:
        raise SystemExit(f"cannot read {OLD_REF}:CLAUDE.md ({r.stderr.decode(errors='replace').strip()}); pass --old FILE")
    return r.stdout.decode("utf-8").replace("\r", "")


# --------------------------------------------------------------------- selftest
def selftest(old: str, new: str, review: str) -> int:
    ok_bad, _ = check(old, new, review)
    failures = []
    if ok_bad:
        failures.append(f"the undamaged inputs do not pass ({len(ok_bad)} problems): cannot run the self-test")
    rows = table_rows(review)
    kept = [n for n, _, d, _ in rows if d == "kept" and n and len(unit_body(units(old)[n][2])) > 60]
    cond = [n for n, _, d, _ in rows if d == "condensed"]
    spans_present = [s for s in items(flat(old))["span"] if s in set(items(flat(new))["span"]) and len(s) > 12]

    def must_fail(name: str, n: str, r: str, needle: str) -> None:
        bad, _ = check(old, n, r)
        hit = [b for b in bad if needle in b]
        print(f"  {'caught ' if hit else 'MISSED '} {name}: {len(bad)} problem(s)" + (f", e.g. {hit[0][:110]}" if hit else ""))
        if not hit:
            failures.append(name)

    print("self-test: damage in memory, each damage must be caught")
    # a command span deleted from the new file
    victim = spans_present[0]
    must_fail(f"delete the span `{victim}` from the new file", new.replace("`" + victim + "`", "", 1), review, "TOKENS: absent and unjustified")
    # a kept unit edited: corrupt one letter inside that unit's own text in the raw new file
    if kept:
        body = unit_body(units(old)[kept[0]][2])
        words = body.split(" ")
        pat = r"\s+(?:>\s*)?".join(re.escape(w) for w in words)
        hit = re.search(pat, new)
        if hit:
            at = hit.start() + len(words[0]) // 2
            damaged = new[:at] + "#" + new[at + 1:]
            must_fail(f"corrupt one letter of kept unit U{kept[0]}", damaged, review, f"KEPT: U{kept[0]}")
        else:
            failures.append(f"could not locate kept unit U{kept[0]} in the new file to damage it")
    # a table row deleted
    lines = review.split("\n")
    idx = next(i for i, ln in enumerate(lines) if re.match(rf"^\|\s*{cond[0]}\s*\|", ln))
    must_fail(f"delete the table row of U{cond[0]}", new, "\n".join(lines[:idx] + lines[idx + 1:]), f"U{cond[0]}")
    # a quotation altered
    qi = next(i for i, ln in enumerate(lines) if ln.startswith(f"#### U{cond[0]} "))
    qj = next(i for i in range(qi + 1, len(lines)) if lines[i].startswith(">"))
    lines2 = list(lines)
    lines2[qj] = lines2[qj].replace("the", "THE", 1) if "the" in lines2[qj] else lines2[qj] + " altered"
    must_fail(f"alter one word of the quotation of U{cond[0]}", new, "\n".join(lines2), f"U{cond[0]}")
    # a token justification removed: take the first token bullet of the token section and
    # remove it from that section only (the same text may occur earlier in the document)
    cut = review.index(TOKEN_SECTION)
    head_part, tok_part = review[:cut], review[cut:]
    m = re.search(r"(?m)^- `([^`]+)`", tok_part)
    if m:
        must_fail(f"remove the justification of `{m.group(1)}`", new,
                  head_part + tok_part.replace("`" + m.group(1) + "`", "", 1), "TOKENS")
    else:
        failures.append("no token bullet found in the token section to damage")
    # a plain-sentence rule deleted: the CI notice loses its delete-me trigger (the sentence may
    # be wrapped across lines and blockquote markers in the raw file, so find it by its words)
    trig = "Delete this block once a run goes green."
    pat = r"\s+(?:>\s*)?".join(re.escape(w) for w in trig.split(" "))
    if re.search(pat, new):
        must_fail("delete the CI notice's delete-me trigger", re.sub(pat, "", new, count=1), review,
                  "PINNED: 'Delete this block once a run goes green'")
    else:
        failures.append("the delete-me trigger is not in the new file")
    # a whole section of the new file emptied
    must_fail("empty the new file", "# x\n", review, "KEPT")
    if failures:
        print("SELF-TEST FAILED: " + "; ".join(failures))
        return 1
    print("self-test: every damage caught, and the undamaged inputs pass")
    return 0


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = {"--old": None, "--new": str(ROOT / "CLAUDE.md"),
            "--review": str(ROOT / "docs/reviews/CLAUDE-MD-SHORTENING-2026-12-31.md")}
    flags = set()
    i = 0
    while i < len(argv):
        if argv[i] in args and i + 1 < len(argv):
            args[argv[i]] = argv[i + 1]
            i += 2
        elif argv[i] == "--selftest":
            flags.add("selftest")
            i += 1
        else:
            print(__doc__)
            return 64
    old = read(Path(args["--old"])).replace("\r", "") if args["--old"] else old_from_git()
    new = read(Path(args["--new"])).replace("\r", "")
    review = read(Path(args["--review"])).replace("\r", "")
    if "selftest" in flags:
        return selftest(old, new, review)
    bad, st = check(old, new, review)
    print(f"old units: {st['units']} (kept {st['kept']}, condensed {st['condensed']}, moved {st['moved']}); "
          f"tokens absent from the new file: {st['absent']}, unjustified: {st['unjustified']}")
    print(f"new file: {len(new)} characters")
    for b in bad:
        print("  " + b)
    print("NO-LOSS CHECK: " + ("FAIL (%d problem(s))" % len(bad) if bad else "PASS"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
