import sqlite3, os, re, json, datetime

p = os.path.expanduser('~/.workbuddy/workbuddy.db')
c = sqlite3.connect(p)
c.row_factory = sqlite3.Row
for r in c.execute("select thread_id, created_at, runs_json from automation_runs order by created_at desc limit 60"):
    ts = datetime.datetime.fromtimestamp(r['created_at'] / 1000)
    if ts.date() != datetime.date(2026, 9, 10):
        continue
    txt = r['runs_json'] or ''
    if 'C5' not in txt and '自学' not in txt:
        continue
    print('=== %s %s' % (ts.strftime('%H:%M:%S'), r['thread_id'][:12]))
    for m in re.finditer(r'C5|自学', txt):
        s = max(0, m.start() - 200)
        e = min(len(txt), m.end() + 260)
        print('   ...', re.sub(r'\s+', ' ', txt[s:e]))
        print()
