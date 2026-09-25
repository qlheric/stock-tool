import sqlite3, os, datetime

c = sqlite3.connect(os.path.expanduser('~/.workbuddy/workbuddy.db'))
c.row_factory = sqlite3.Row
print('== tables ==')
print([r[0] for r in c.execute("select name from sqlite_master where type='table'")])
print('== sessions cols ==')
print([d[1] for d in c.execute('PRAGMA table_info(sessions)')])
print('== 最近 8 个 session ==')
cols = [d[1] for d in c.execute('PRAGMA table_info(sessions)')]
tcol = 'created_at' if 'created_at' in cols else cols[0]
for r in c.execute('select * from sessions order by %s desc limit 8' % tcol):
    d = dict(r)
    ts = d.get(tcol)
    try:
        ts = datetime.datetime.fromtimestamp(ts / 1000).strftime('%m-%d %H:%M:%S')
    except Exception:
        pass
    print(' ', ts, '|', str(d.get('title'))[:70], '|', d.get('id', '')[:12] if d.get('id') else '')
print('== outbox 最近 5 ==')
print([d[1] for d in c.execute('PRAGMA table_info(automation_delivery_outbox)')])
for r in c.execute('select * from automation_delivery_outbox order by rowid desc limit 5'):
    print(' ', str(dict(r))[:300])
