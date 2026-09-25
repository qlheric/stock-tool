import sqlite3, os, shutil

p = os.path.expanduser('~/.workbuddy/workbuddy.db')
out = r'G:\workagent1\stock-tool\scripts\tmp_wb_prompts'
os.makedirs(out, exist_ok=True)
c = sqlite3.connect(p)
c.row_factory = sqlite3.Row
for r in c.execute("select id,name,prompt from automations where name like '%轮询%'"):
    fn = os.path.join(out, r['id'] + '.txt')
    open(fn, 'w', encoding='utf-8').write(r['prompt'] or '')
    print(r['id'], r['name'], len(r['prompt'] or ''), '->', fn)
