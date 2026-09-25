import sqlite3, sys

sys.stdout.reconfigure(encoding='utf-8')
db = r'G:\workagent1\stock-tool\data\stock_tool.db'
c = sqlite3.connect('file:%s?mode=ro' % db.replace('\\', '/'), uri=True)
c.row_factory = sqlite3.Row

tabs = [r[0] for r in c.execute("select name from sqlite_master where type='table' order by name")]
print('== 表清单 (%d) ==' % len(tabs))
print(', '.join(tabs))

print('\n== evolution_round 结构 ==')
print([d[1] for d in c.execute('PRAGMA table_info(evolution_round)')])
print('== evolution_round 全部行（关键列） ==')
cols = [d[1] for d in c.execute('PRAGMA table_info(evolution_round)')]
for r in c.execute('select * from evolution_round order by round_no'):
    d = dict(r)
    keep = {k: d[k] for k in cols if k in ('round_no', 'trade_date', 'created_at', 'n_samples', 'sample_count', 'note', 'summary')}
    print(' ', keep)
