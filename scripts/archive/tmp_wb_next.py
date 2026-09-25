import sqlite3, os, datetime

ids = ('a8482a0e-58b9-4597-bded-740b3ff3a032', '8a284f93-bc41-4199-ba70-6286e4f587c0')
c = sqlite3.connect(os.path.expanduser('~/.workbuddy/workbuddy.db'))
c.row_factory = sqlite3.Row
print('== runtime_state ==')
for r in c.execute('select automation_id,last_run_at,last_error,running from automation_runtime_state'):
    if r['automation_id'] not in ids:
        continue
    t = datetime.datetime.fromtimestamp(r['last_run_at'] / 1000).strftime('%H:%M:%S') if r['last_run_at'] else None
    print(' ', r['automation_id'][:12], 'last_run', t, '| running', r['running'], '| err', r['last_error'])
print('== automations ==')
for r in c.execute('select id,name,next_run_at,rrule,status,schedule_type from automations'):
    if r['id'] not in ids:
        continue
    n = r['next_run_at']
    nx = datetime.datetime.fromtimestamp(n / 1000).strftime('%m-%d %H:%M:%S') if isinstance(n, (int, float)) else n
    print(' ', r['name'], '| next', nx, '| rrule', r['rrule'], '| status', r['status'], '|', r['schedule_type'])
