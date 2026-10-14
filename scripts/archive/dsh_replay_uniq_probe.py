# -*- coding: utf-8 -*-
# author: DSH   (2026-09-20 · 本会话创建 · 供空闲审计识别)
"""只读探针：回放库 UNIQUE 键跨宇宙撞键 —— 是"已发生"还是"仅潜伏"。
观测面声明（v1.8.39）：
  ① 覆盖窗口 = 库内 strategy_evolution_replay 的**全部现存行**（单刻快照）
  ② 读数域 = 内容面（行数/键集/日期集）；连接用 URI mode=ro，**元数据面 `-shm` 仍会被触碰**
"""
import sqlite3, json, os

DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
T = 'strategy_evolution_replay'
print('库 =', DB, ' 存在 =', os.path.exists(DB), ' 大小 =',
      os.path.getsize(DB) if os.path.exists(DB) else 0)

con = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)
c = con.cursor()

print('\n=== 1) 表上真实的 UNIQUE 约束（不是我从模型文件推的）===')
row = c.execute("select sql from sqlite_master where name=?", (T,)).fetchone()
if row is None:
    print('   表不存在'); raise SystemExit(0)
sql = row[0]
print('   建表 SQL:', ' '.join(sql.split())[:400])
print('   含 UNIQUE (trade_date, strategy_type, symbol) =',
      'UNIQUE (trade_date, strategy_type, symbol)' in sql)

print('\n=== 2) 全表与按批次 ===')
tot = c.execute('select count(*) from %s' % T).fetchone()[0]
print('   全表行数 =', tot)
rows = c.execute(
    "select replay_batch, count(*), count(distinct trade_date), count(distinct symbol), "
    "min(trade_date), max(trade_date) from %s group by 1 order by 1" % T).fetchall()
print('   %-22s %8s %6s %8s  %s ~ %s' % ('replay_batch', '行', '截面', '标的', '起', '止'))
for b, n, nd, ns, lo, hi in rows:
    print('   %-22s %8d %6d %8d  %s ~ %s' % (repr(b), n, nd, ns, lo, hi))

print('\n=== 3) 键唯一性实测（UNIQUE 生效的证据；有输出即违反）===')
dup = c.execute(
    "select trade_date, strategy_type, symbol, count(*) c from %s "
    "group by 1,2,3 having c>1 limit 10" % T).fetchall()
print('   重复键组数(前10) =', dup if dup else '0 组 ⇒ 键唯一成立')

print('\n=== 4) 撞键签名：同一 trade_date 被多个批次覆盖时，后写的批是否被"削短" ===')
per = c.execute(
    "select trade_date, replay_batch, count(*) from %s group by 1,2 order by 1,2" % T).fetchall()
from collections import defaultdict
byd = defaultdict(dict)
for d, b, n in per:
    byd[d][b] = n
multi = {d: v for d, v in byd.items() if len(v) > 1}
print('   同一日期被多批次覆盖的截面数 =', len(multi))
for d, v in list(multi.items())[:8]:
    items = sorted(v.items())
    mx = max(v.values()); mn = min(v.values())
    flag = '  ★ 有批次被削短' if mn < mx else '  （各批等长，未见削短）'
    print('   %s: %s%s' % (d, items, flag))

print('\n=== 5) 宇宙分布（批次名推宇宙）===')
def uni(b):
    b = b or ''
    for t in ('pit', 'cur'):
        if b.startswith(t):
            return t
    return 'legacy/无标记'
from collections import Counter
print('  ', dict(Counter(uni(b) for b, *_ in rows)))

con.close()
print('\n[完成] 本次为只读查询；-shm 元数据面可能被触碰（v1.8.39②）')
