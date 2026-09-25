# -*- coding: utf-8 -*-
"""⑤ 疑点复核·时间轴：逐个备份库统计 strategy_evolution，锁定 1096->1009 发生在何时。只读。"""
import glob, os, sqlite3, sys
sys.stdout.reconfigure(encoding='utf-8')

files = sorted(glob.glob('G:/workagent1/stock-tool/backups/stock_tool_*.db')) + [
    'G:/workagent1/stock-tool/data/backups/stock_tool_pre_schemafix_20260911.db',
    'G:/workagent1/stock-tool/data/stock_tool.db',
]
print('%-52s %7s %8s %8s %8s  %s' % ('文件', 'count', 'minid', 'maxid', '连续', '各日行数'))
print('-' * 150)
for f in files:
    try:
        con = sqlite3.connect('file:%s?mode=ro' % f, uri=True)
        c = con.cursor()
        c.execute("select count(*),min(rowid),max(rowid) from strategy_evolution")
        n, lo, hi = c.fetchone()
        c.execute("select trade_date,count(*) from strategy_evolution group by trade_date order by trade_date")
        days = ['%s:%d' % (d[5:], k) for d, k in c.fetchall()]
        con.close()
        print('%-52s %7d %8d %8d %8s  %s' % (
            os.path.basename(f) + ' @' + __import__('time').strftime('%m-%d %H:%M',
                __import__('time').localtime(os.path.getmtime(f))),
            n, lo, hi, '是' if hi - lo + 1 == n else '否', ' '.join(days) if len(days) < 25 else
            ('%d 天' % len(days))))
    except Exception as e:
        print('%-52s  ERR %s' % (os.path.basename(f), e))
print('\n注：缺口 87 = 1096-1009；若存在某备份恰为 1096 行即定位到窗口。')
