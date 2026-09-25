import sqlite3, os, json, sys

sys.stdout.reconfigure(encoding='utf-8')
c = sqlite3.connect(os.path.expanduser('~/.workbuddy/workbuddy.db'))
c.row_factory = sqlite3.Row
for r in c.execute("select thread_id, runs_json, status from automation_runs where thread_id like 'a8482a0e%' order by created_at desc limit 2"):
    print('===', r['thread_id'], '| status', r['status'])
    if not r['runs_json']:
        print('   (runs_json 尚未落库)')
        continue
    for run in json.loads(r['runs_json']):
        print(run.get('output'))
