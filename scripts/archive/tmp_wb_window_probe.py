import sqlite3, os, sys, re

sys.stdout.reconfigure(encoding='utf-8')
c = sqlite3.connect(os.path.expanduser('~/.workbuddy/workbuddy.db'))
c.row_factory = sqlite3.Row
for r in c.execute("select name,prompt from automations where name like '%轮询%'"):
    p = r['prompt'] or ''
    print('=' * 24, r['name'], 'len', len(p))
    for m in re.finditer(r'窗口', p):
        s = max(0, m.start() - 300)
        e = min(len(p), m.end() + 300)
        print('  ...', p[s:e].replace('\n', ' | '))
        print()
