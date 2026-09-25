import sqlite3, os, shutil, datetime, sys

sys.stdout.reconfigure(encoding='utf-8')
DB = os.path.expanduser('~/.workbuddy/workbuddy.db')
ts = datetime.datetime.now().strftime('%Y%m%d-%H%M')
bak = r'G:\workagent1\automation-backups\workbuddy-%s-pre-15min-interval.db' % ts
shutil.copy2(DB, bak)
print('backup ->', bak, os.path.getsize(bak))

c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row
ids = ('a8482a0e-58b9-4597-bded-740b3ff3a032', '8a284f93-bc41-4199-ba70-6286e4f587c0')
now_ms = int(datetime.datetime.now().timestamp() * 1000)
for r in c.execute('select id,name,rrule,next_run_at from automations'):
    if r['id'] not in ids:
        continue
    old = r['rrule']
    new = 'FREQ=MINUTELY;INTERVAL=15'
    # 下次触发 = 原相位 + 15 分钟（保留 A/B 错峰）
    nxt = r['next_run_at']
    if isinstance(nxt, (int, float)) and nxt < now_ms:
        nxt = now_ms + 15 * 60 * 1000
    c.execute('update automations set rrule=?, next_run_at=?, updated_at=? where id=?',
              (new, nxt, now_ms, r['id']))
    print('%-38s rrule %s -> %s | next %s' % (
        r['name'], old, new,
        datetime.datetime.fromtimestamp(nxt / 1000).strftime('%H:%M:%S')))
c.commit()

print('--- verify ---')
for r in c.execute('select name,rrule,next_run_at from automations'):
    if r['name'].startswith('DSH派单队列轮询'):
        print(' ', r['name'], '|', r['rrule'], '| next',
              datetime.datetime.fromtimestamp(r['next_run_at'] / 1000).strftime('%H:%M:%S'))
