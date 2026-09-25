import sqlite3, os, sys, datetime, json

sys.stdout.reconfigure(encoding='utf-8')
c = sqlite3.connect(os.path.expanduser('~/.workbuddy/workbuddy.db'))
c.row_factory = sqlite3.Row

# B 错峰 +2 分钟（避免 A/B 同分钟撞车）
nxt = int(datetime.datetime.now().timestamp() * 1000) + 17 * 60 * 1000
c.execute('update automations set next_run_at=? where id=?',
          (nxt, '8a284f93-bc41-4199-ba70-6286e4f587c0'))
c.commit()
for r in c.execute("select name,next_run_at,rrule from automations where name like '%轮询%'"):
    print('%-38s next %s | %s' % (r['name'],
          datetime.datetime.fromtimestamp(r['next_run_at'] / 1000).strftime('%H:%M:%S'), r['rrule']))

print('\n== 最近 3 轮输出（验证"窗口外"判定）==')
for r in c.execute('select thread_id,created_at,runs_json from automation_runs order by created_at desc limit 3'):
    ts = datetime.datetime.fromtimestamp(r['created_at'] / 1000).strftime('%H:%M:%S')
    t = r['runs_json'] or ''
    out = t[:240].replace('\n', ' ')
    try:
        d = json.loads(t)
        if d and isinstance(d, list):
            out = str(d[0].get('output'))[:240].replace('\n', ' ')
    except Exception:
        pass
    print(' ', ts, r['thread_id'][:22], '->', out)
