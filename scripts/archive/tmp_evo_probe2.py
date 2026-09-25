import sqlite3, sys, datetime, json

sys.stdout.reconfigure(encoding='utf-8')
db = r'G:\workagent1\stock-tool\data\stock_tool.db'
c = sqlite3.connect('file:%s?mode=ro' % db.replace('\\', '/'), uri=True)
c.row_factory = sqlite3.Row

def show(t, cols=None, order=None, limit=8, where=None):
    print('\n== %s ==' % t)
    info = [d[1] for d in c.execute('PRAGMA table_info(%s)' % t)]
    print(' cols:', info)
    q = 'select * from %s' % t
    if where:
        q += ' where ' + where
    if order:
        q += ' order by ' + order
    q += ' limit %d' % limit
    try:
        for r in c.execute(q):
            d = dict(r)
            s = json.dumps(d, ensure_ascii=False, default=str)
            print('  ', s[:400])
    except Exception as e:
        print('  ERR', e)

show('strategy_evolution', order='id desc', limit=6)
show('financial_factor', order='id desc', limit=6)
show('strategy_evolution_replay', order='id desc', limit=4)
show('master_strategy', order='id desc', limit=5)

print('\n== 计数 ==')
for t in ('strategy_evolution', 'strategy_evolution_replay', 'financial_factor', 'master_strategy',
          'morning_pick', 'tail_pick', 'strategy_skill_weight'):
    try:
        print(' ', t, c.execute('select count(*) from %s' % t).fetchone()[0])
    except Exception as e:
        print(' ', t, 'ERR', e)
