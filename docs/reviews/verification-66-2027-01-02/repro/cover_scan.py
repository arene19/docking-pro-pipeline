"""For each PR, does any file under tests/ (or .claude/hooks/test_*) name a file the PR changed?

A hit is a CANDIDATE, not coverage: the name may appear for another reason.
A miss, with the control below passing, is evidence of absence.
"""
import io, os, re, subprocess, sys

# Regenerate the input with, for each PR number N:
#   echo "### PR $N"; gh pr view $N --json files -q '.files[].path'
txt = io.open(sys.argv[1] if len(sys.argv) > 1 else 'prfiles.txt', encoding='utf-8').read()
blocks = re.split(r'^### PR (\d+)\n', txt, flags=re.M)[1:]
pairs = list(zip(blocks[0::2], blocks[1::2]))

def grep(pattern):
    r = subprocess.run(['git', 'grep', '-rl', '-F', pattern, '--', 'tests/', '.claude/hooks/'],
                       capture_output=True, text=True, errors='replace')
    return [l for l in r.stdout.strip().split('\n') if l.strip()]

# CONTROL: a path that IS read by a test, and one that is read by nothing.
print('CONTROL hit  scripts/release.sh        ->', len(grep('scripts/release.sh')), 'file(s)')
print('CONTROL hit  Dockerfile.wsl            ->', len(grep('Dockerfile.wsl')), 'file(s)')
print('CONTROL miss docs/reviews/NO-SUCH.md   ->', len(grep('docs/reviews/NO-SUCH.md')), 'file(s)')
print()
for n, body in sorted(pairs, key=lambda p: -int(p[0])):
    files = [f.strip() for f in body.strip().split('\n') if f.strip() and not f.startswith('###')]
    hits = {}
    for f in files:
        if re.search(r'(^tests?/|/tests?/|\.test\.|_test\.py|test_.*\.py)', f):
            continue
        h = grep(f)
        if h:
            hits[f] = h
    print('PR %-5s files=%-3d  named by a test: %s' % (n, len(files), hits if hits else 'NONE'))
