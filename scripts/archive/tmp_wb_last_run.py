import sqlite3, os, datetime, json, sys

sys.stdout.reconfigure(encoding='utf-8')
c = sqlite3.connect(os.path.expanduser('~/.workbuddy/workbuddy.db'))
c.row_factory = sqlite3.Row
for r in c.execute('select thread_id,created_at,runs_json,result_success,status from automation_runs order by created_at desc limit 2'):
    ts = datetime.datetime.fromtimestamp(r['created_at'] / 1000).strftime('%H:%M:%S')
    print('===', ts, r['thread_id'], '| status', r['status'], '| success', r['result_success'])
    txt = r['runs_json'] or ''
    try:
        data = json.loads(txt)
        for run in data:
            print('   cwd', run.get('cwd'), 'success', run.get('success'))
            print('   output:', str(run.get('output'))[:1500])
    except Exception:
        print('   raw:', txt[:1500])
print('--- runtime_state A ---')
for x in c.execute('select automation_id,last_run_at,running,last_error from automation_runtime_state'):
    if x['automation_id'].startswith('a8482a0e'):
        print(dict(x))
