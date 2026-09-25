import sqlite3, sys, datetime
from collections import defaultdict

sys.stdout.reconfigure(encoding='utf-8')
db = r'G:\workagent1\stock-tool\data\stock_tool.db'
c = sqlite3.connect('file:%s?mode=ro' % db.replace('\\', '/'), uri=True)
c.row_factory = sqlite3.Row

# 三线策略集（对齐 backend/app/services/trading_style.py，只读镜像）
STYLES = {
    'short': ['watch_momentum_limit', 'watch_momentum_volume', 'screener_oversold_bounce', 'dragon_pick'],
    'mid': ['tail_pick', 'rebound_pick', 'screener_breakout'],
    'long': ['value_pick', 'industry_pick'],
}
# 实际库里的 strategy_type 分布（决定上面映射对不对）
print('== strategy_type 分布（strategy_evolution） ==')
for r in c.execute('select strategy_type, count(*) n, sum(case when pct_1d is not null then 1 else 0 end) f1,'
                   ' sum(case when pct_3d is not null then 1 else 0 end) f3,'
                   ' sum(case when pct_5d is not null then 1 else 0 end) f5 from strategy_evolution group by strategy_type order by n desc'):
    print('  %-28s n=%-5d pct1d=%d pct3d=%d pct5d=%d' % (r['strategy_type'], r['n'], r['f1'], r['f3'], r['f5']))

print('\n== 按 trade_date 的样本与已回填数 ==')
for r in c.execute('select trade_date, count(*) n,'
                   ' sum(case when pct_1d is not null then 1 else 0 end) f1,'
                   ' sum(case when pct_3d is not null then 1 else 0 end) f3,'
                   ' sum(case when pct_5d is not null then 1 else 0 end) f5'
                   ' from strategy_evolution group by trade_date order by trade_date'):
    print('  %s  n=%-4d 1d=%-4d 3d=%-4d 5d=%-4d' % (r['trade_date'], r['n'], r['f1'], r['f3'], r['f5']))

print('\n== 全量 pct_1d 分布（已回填） ==')
rows = c.execute('select pct_1d from strategy_evolution where pct_1d is not null').fetchall()
v = [r[0] for r in rows]
if v:
    w = sum(1 for x in v if x > 0)
    print('  n=%d 胜率=%.1f%% 均值=%.2f%% 中位=%.2f%% 最大=%.2f%% 最小=%.2f%%' % (
        len(v), 100 * w / len(v), sum(v) / len(v), sorted(v)[len(v) // 2], max(v), min(v)))
rows3 = [r[0] for r in c.execute('select pct_3d from strategy_evolution where pct_3d is not null')]
if rows3:
    w3 = sum(1 for x in rows3 if x > 0)
    print('  pct_3d: n=%d 胜率=%.1f%% 均值=%.2f%%' % (len(rows3), 100 * w3 / len(rows3), sum(rows3) / len(rows3)))
rows5 = [r[0] for r in c.execute('select pct_5d from strategy_evolution where pct_5d is not null')]
if rows5:
    w5 = sum(1 for x in rows5 if x > 0)
    print('  pct_5d: n=%d 胜率=%.1f%% 均值=%.2f%%' % (len(rows5), 100 * w5 / len(rows5), sum(rows5) / len(rows5)))

print('\n== master_strategy 状态分布 / 权重 ==')
for r in c.execute('select status, count(*) n, avg(weight) w, sum(sample_count) s from master_strategy group by status order by n desc'):
    print('  %-6s n=%-4d 均权重=%.3f 样本合计=%s' % (r['status'], r['n'], r['w'] or 0, r['s']))

print('\n== strategy_skill_weight 现状 ==')
for r in c.execute('select * from strategy_skill_weight order by id desc limit 12'):
    d = dict(r)
    print('  ', {k: d[k] for k in list(d)[:9]})

print('\n== 回放样本库 ==')
print('  strategy_evolution_replay 行数 =', c.execute('select count(*) from strategy_evolution_replay').fetchone()[0])
