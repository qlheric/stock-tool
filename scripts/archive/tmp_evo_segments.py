import sqlite3, sys
from collections import defaultdict

sys.stdout.reconfigure(encoding='utf-8')
db = r'G:\workagent1\stock-tool\data\stock_tool.db'
c = sqlite3.connect('file:%s?mode=ro' % db.replace('\\', '/'), uri=True)
c.row_factory = sqlite3.Row

STYLES = {
    'short': (['morning', 'screener_oversold_bounce', 'screener_breakout',
               'screener_momentum_mid', 'watch_reversal_oversold'], 'pct_1d'),
    'mid': (['tail', 'screener_pullback', 'screener_trend_follow',
             'screener_momentum_mid', 'screener_quality_growth'], 'pct_3d'),
    'long': (['screener_value_pick', 'screener_quality_growth',
              'screener_bottom_reversal', 'industry', 'microdragon'], 'pct_5d'),
}

rows = list(c.execute('select trade_date, strategy_type, pct_1d, pct_3d, pct_5d from strategy_evolution'))

def metrics(vals):
    n = len(vals)
    if not n:
        return None
    wins = [v for v in vals if v > 0]
    losses = [abs(v) for v in vals if v <= 0]
    aw = sum(wins) / len(wins) if wins else 0
    al = sum(losses) / len(losses) if losses else 0
    return {
        'n': n, 'wr': 100 * len(wins) / n,
        'payoff': (aw / al) if al > 0 else None,
        'er': sum(vals) / n,
    }

# 时间段（按 trade_date）
SEGS = [('第1段 8-17~8-28', '2026-08-17', '2026-08-31'),
        ('第2段 8-31~9-04', '2026-08-31', '2026-09-05'),
        ('第3段 9-07~9-10', '2026-09-07', '2026-09-11')]

print('=== 三线分时段表现（按各线达标字段）===')
for line, (sts, field) in STYLES.items():
    print('\n-- %s (%s) --' % (line, field))
    for name, lo, hi in SEGS:
        vals = [r[field] for r in rows if r['strategy_type'] in sts and r[field] is not None and lo <= r['trade_date'] < hi]
        m = metrics(vals)
        if m:
            print('   %-16s n=%-4d 胜率=%5.1f%%  盈亏比=%s  E(R)=%+.2f%%' % (
                name, m['n'], m['wr'],
                ('%.2f' % m['payoff']) if m['payoff'] is not None else '—', m['er']))
        else:
            print('   %-16s 无数据' % name)
    vals = [r[field] for r in rows if r['strategy_type'] in sts and r[field] is not None]
    m = metrics(vals)
    print('   %-16s n=%-4d 胜率=%5.1f%%  盈亏比=%s  E(R)=%+.2f%%（全量，对齐接口）' % (
        '全量', m['n'], m['wr'], ('%.2f' % m['payoff']) if m['payoff'] is not None else '—', m['er']))

print('\n=== 目标差距 ===')
TARGET = {'short': 50.0, 'mid': 45.0, 'long': 40.0}
for line, (sts, field) in STYLES.items():
    vals = [r[field] for r in rows if r['strategy_type'] in sts and r[field] is not None]
    m = metrics(vals)
    if m:
        print('  %-6s 胜率 %5.1f%% → 目标 %.0f%%  差 %+.1f pt | 盈亏比 %s → 目标 1.50  差 %s | E(R) %+.2f%% → 需 >0' % (
            line, m['wr'], TARGET[line], TARGET[line] - m['wr'],
            ('%.2f' % m['payoff']) if m['payoff'] is not None else '—',
            ('%+.2f' % (1.5 - m['payoff'])) if m['payoff'] is not None else '—', m['er']))

print('\n=== 回填进度（决定样本可用性）===')
for r in c.execute('select trade_date, count(*) n,'
                   ' sum(case when pct_1d is not null then 1 else 0 end) f1,'
                   ' sum(case when pct_3d is not null then 1 else 0 end) f3,'
                   ' sum(case when pct_5d is not null then 1 else 0 end) f5'
                   ' from strategy_evolution group by trade_date order by trade_date desc limit 8'):
    print('  %s n=%-4d 已回填 1d=%-4d 3d=%-4d 5d=%-4d' % (r['trade_date'], r['n'], r['f1'], r['f3'], r['f5']))
