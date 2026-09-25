import sqlite3, os, json, datetime

p = os.path.expanduser('~/.workbuddy/workbuddy.db')
c = sqlite3.connect(p)
c.row_factory = sqlite3.Row

print('== tables ==')
print([r[0] for r in c.execute("select name from sqlite_master where type='table'")])
for t in ('automations', 'automation_runs', 'automation_runtime_state'):
    try:
        print(t, [d[1] for d in c.execute('PRAGMA table_info(%s)' % t)])
    except Exception as e:
        print(t, 'ERR', e)

print('\n== automations ==')
for r in c.execute('select * from automations'):
    d = dict(r)
    keep = {k: v for k, v in d.items() if k in ('id', 'name', 'is_active', 'enabled', 'cron', 'schedule_json', 'owner_user_id', 'owner_status', 'model_id', 'updated_at')}
    print(json.dumps(keep, ensure_ascii=False, default=str))

print('\n== runtime_state ==')
for r in c.execute('select * from automation_runtime_state'):
    print(json.dumps(dict(r), ensure_ascii=False, default=str)[:900])

print('\n== runs today ==')
cols = [d[1] for d in c.execute('PRAGMA table_info(automation_runs)')]
tscol = 'created_at' if 'created_at' in cols else ('started_at' if 'started_at' in cols else cols[0])
q = 'select * from automation_runs order by %s desc limit 40' % tscol
for r in c.execute(q):
    print(json.dumps(dict(r), ensure_ascii=False, default=str)[:500])
