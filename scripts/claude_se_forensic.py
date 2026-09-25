# -*- coding: utf-8 -*-
"""⑤ 疑点复核：strategy_evolution 1096 -> 1009 取证（只读两份 db 文件，不写）。"""
import sqlite3, sys
sys.stdout.reconfigure(encoding='utf-8')

def probe(path, label):
    con = sqlite3.connect('file:%s?mode=ro' % path, uri=True)
    c = con.cursor()
    print('\n===== %s =====' % label)
    c.execute("select count(*),min(rowid),max(rowid),min(trade_date),max(trade_date) from strategy_evolution")
    n, lo, hi, d0, d1 = c.fetchone()
    print('count=%d rowid=[%s..%s] 跨度=%d 连续=%s trade_date=[%s..%s]'
          % (n, lo, hi, hi - lo + 1, '是' if hi - lo + 1 == n else '否(有空洞/子集)', d0, d1))
    # 每交易日行数（找异常批次）
    c.execute("select trade_date,count(*) from strategy_evolution group by trade_date order by trade_date")
    rows = c.fetchall()
    print('交易日 %d 个，每日行数：' % len(rows))
    print('   ' + '  '.join('%s:%d' % (d[5:], n) for d, n in rows))
    # 唯一键是否有重复（UNIQUE 约束下应为 0）
    c.execute("select count(*) from (select trade_date,strategy_type,symbol,count(*) k from strategy_evolution "
              "group by 1,2,3 having k>1)")
    print('唯一键重复组数:', c.fetchone()[0])
    c.execute("pragma freelist_count"); print('freelist_count:', c.fetchone()[0])
    # rowid 是否被复用：看 id 与 created_at 的相关性（id 升序时 created_at 是否单调）
    c.execute("select id,created_at,trade_date from strategy_evolution order by id")
    rec = c.fetchall()
    inv = sum(1 for i in range(1, len(rec)) if rec[i][1] < rec[i - 1][1])
    print('id 升序下 created_at 逆序次数（>0 = 存在 rowid 复用迹象）:', inv)
    print('  前 3 条:', rec[:3])
    print('  后 3 条:', rec[-3:])
    con.close()
    return n, lo, hi

probe('G:/workagent1/stock-tool/data/stock_tool.db', '生产库（含 -wal，实时视图）')
probe('G:/workagent1/stock-tool/data/backups/stock_tool_pre_schemafix_20260911.db',
      '02:59:07 备份（wal=0，冻结快照）')
probe('G:/workagent1/stock-tool/data/stock_tool_test.db', '测试库（对照）')

print('\n===== 算术检查 =====')
print('行号 98 起、1096 行的连续段 → max rowid 应为 98+1096-1 =', 98 + 1096 - 1)
print('行号 98 起、1009 行的连续段 → max rowid 应为 98+1009-1 =', 98 + 1009 - 1)
print('差额 =', 1096 - 1009, '行（若 02:36 的 1096 也是从 rowid 98 起的连续段，'
      '则尾部删除 87 行刚好同时解释「数量」与「max rowid=1106」）')
