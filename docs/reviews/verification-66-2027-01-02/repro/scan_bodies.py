import json, io, re, sys
p = sys.argv[1] if len(sys.argv) > 1 else 'merged_prs.json'
d = json.load(io.open(p, encoding='utf-8'))

# Words that, in this repo's PR bodies, indicate the author recorded running something.
KW = r'test|pytest|vitest|suite|merge-check|verif|passed|passing|\bpass\b|\bPASS\b|green|red\b|coverage|cargo|npm run|collected|assert|ran\b|\brun\b|checked|probe'
rx = re.compile(KW, re.I)

no_mention, mention = [], []
for x in sorted(d, key=lambda x: -x['number']):
    b = x['body'] or ''
    (mention if rx.search(b) else no_mention).append(x['number'])

print('total merged:', len(d))
print('bodies with NO verification-word at all:', len(no_mention))
print(sorted(no_mention, reverse=True))
print()
print('control - bodies WITH a verification word:', len(mention), '(first 10)', sorted(mention, reverse=True)[:10])
