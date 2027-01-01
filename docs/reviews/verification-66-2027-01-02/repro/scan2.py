import json, io, re, sys
# Regenerate the input with:
#   gh pr list --state merged --limit 500 --json number,title,body,mergedAt,headRefName > merged_prs.json
p = sys.argv[1] if len(sys.argv) > 1 else 'merged_prs.json'
d = json.load(io.open(p, encoding='utf-8'))

# POSITIVE: the body reports something that was actually RUN or a test that exists.
POS = re.compile(
    r'\btests?/\S+\.py|\btests?/\S+\.ts|\.test\.tsx?|_test\.py|test_\w+\.py'          # a named test file
    r'|\bpytest\b|\bvitest\b|cargo test|npm (?:run )?test|merge-check|merge_check'      # a runner
    r'|\d+\s+(?:passed|tests? pass|failed)|\bpass(?:ed|es)\b|\bPASS\b'                  # a result
    r'|red without|fails? without|goes? red|turn(?:s|ed)? red|green without'            # a red/green control
    r'|\btest\b.{0,30}\badded\b|\badded\b.{0,30}\btests?\b|new tests?\b|a test that'
    r'|\bI ran\b|\bwas run\b|\bran the\b|exit=\d|exit code \d'
    , re.I)

# NEGATIVE DECLARATION: the body says explicitly that nothing was run.
NEG = re.compile(
    r'no (?:suite|test|tests|code, no test|container)\b[^.]{0,60}|nothing was run|no tests? (?:were |was )?run'
    r'|no test\b|not run\b|no suite leg|no lock taken|docs only|docs-only', re.I)

rows = []
for x in sorted(d, key=lambda x: -x['number']):
    b = (x['body'] or '')
    rows.append((x['number'], x['title'], bool(POS.search(b)), bool(NEG.search(b)), len(b.strip())))

no_pos = [r for r in rows if not r[2]]
print('total merged:', len(rows))
print('bodies with NO positive verification evidence:', len(no_pos))
for n, t, _, neg, ln in no_pos:
    print('  #%-4d len=%-5d neg_declared=%-5s %s' % (n, ln, neg, t[:70]))
print()
print('CONTROL - bodies WITH positive evidence:', len(rows) - len(no_pos))
