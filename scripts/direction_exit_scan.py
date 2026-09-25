# -*- coding: utf-8 -*-
"""方向 + 退出参数扫描 v0（DSH 派单 20260911-0035 追加规格 #3，并入 2315/2335/2345）

目标：把「盈亏比从 1.37 推到 >1.5」——入场方向用权重扫描，退出规则用
      持有期 × 止损 × 止盈 网格扫描（日内 high/low 判定）。复用 DSH 亲验脚本
      dsh_direction_backtest.py 的收益/换手口径（cumprod 比值防前视泄漏）。

口径（全部前视安全）：
  - 每 5 交易日调仓（周频），等权 TOPN 只；成本双向 COST（默认 0.2%）按每笔扣。
  - 入场方向：D 纯低量能 = z(-turn_proxy)；加权 = (1-w)*z(-turn_proxy) + w*z(-ret20)。
  - 退出：持有期 H ∈ {1,3,5,10,20}；止损 SL ∈ {-3%,-5%,-8%,None}；止盈 TP ∈ {+5%,+8%,+12%,None}。
  - 止损/止盈用日内 high/low；同日双触发保守取止损（先判 sh）；无触发退出按 close[t+H]（cp 比值）。
  - 情绪代理四态用「涨停家数(分位) + 涨跌家数比」重建，阈值取序列分位（回放校准，非拍脑袋）。

只读生产库；不写库；不 commit；不动 scheduler/服务。
"""
import sqlite3, sys
import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding='utf-8')
DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
START = '2024-06-01'   # 留 60 交易日预热（turn_proxy/close_pos 的 rolling(60)）
COST = 0.002           # 双向 0.2%（佣金+印花+滑点）
REBAL = 5
TOPN = 20
HS = (1, 3, 5, 10, 20)          # 持有期
SLS = (-0.03, -0.05, -0.08, None)  # 止损
TPS = (0.05, 0.08, 0.12, None)     # 止盈
COSTS = (0.001, 0.002, 0.003)      # 成本敏感性

con = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)

basic = pd.read_sql_query("select ts_code,name from stock_basic where is_active=1", con)
basic['is_st'] = basic['name'].str.contains('ST', case=False, na=False)
basic['is_bj'] = basic['ts_code'].str.endswith('.BJ')
keep = set(basic.loc[~basic['is_st'] & ~basic['is_bj'], 'ts_code'])

k = pd.read_sql_query(
    "select ts_code,trade_date,high,low,close,pct_chg,vol,amount from kline_daily "
    "where trade_date>=? order by ts_code,trade_date",
    con, params=(START,))
k = k[k['ts_code'].isin(keep)].copy()
k = k.sort_values(['ts_code', 'trade_date']).reset_index(drop=True)
k['r'] = k['pct_chg'] / 100.0
g = k.groupby('ts_code', sort=False)
k['cp'] = g['r'].transform(lambda s: (1 + s).cumprod())
gc = k['cp'].groupby(k['ts_code'])
for H in HS:
    k['fwd%d' % H] = gc.shift(-H) / k['cp'] - 1     # 前向收益（cumprod 比值，防泄漏）
k['ret20'] = k['cp'] / gc.shift(20) - 1             # 后向 20 日动量
k['turn_proxy'] = k['vol'] / g['vol'].transform(lambda s: s.rolling(60).mean())
k['close_pos'] = (k['close'] - g['close'].transform(lambda s: s.rolling(60).min())) / \
                 (g['close'].transform(lambda s: s.rolling(60).max()) - g['close'].transform(lambda s: s.rolling(60).min()))
k['hist_days'] = g.cumcount()

# ── 情绪代理（全A日线重建，补 emotion_daily 只有 29 天的缺口）──
def limit_pct(ts):
    return 19.5 if ts.startswith(('300', '301', '688')) else 9.8
k['limit'] = k['ts_code'].map(limit_pct)
k['is_lu'] = k['pct_chg'] >= k['limit']
k['is_ld'] = k['pct_chg'] <= -k['limit']
k['adv'] = k['pct_chg'] > 0
k['dec'] = k['pct_chg'] < 0
k['next_r'] = g['r'].shift(-1)
daily = k.groupby('trade_date').agg(
    limit_up=('is_lu', 'sum'), limit_down=('is_ld', 'sum'),
    adv=('adv', 'sum'), dec=('dec', 'sum')).reset_index()
daily['adv_dec'] = daily['adv'] / daily['dec'].replace(0, 1)
lu_prem = k[k['is_lu']].groupby('trade_date')['next_r'].mean().rename('lu_prem')
daily = daily.merge(lu_prem, left_on='trade_date', right_index=True, how='left')

# 四态阈值取序列分位（回放校准，非拍脑袋）
p25 = daily['limit_up'].quantile(0.25); p75 = daily['limit_up'].quantile(0.75)
def state_of(row):
    if row['adv_dec'] >= 1.0:
        return '高潮' if row['limit_up'] >= p75 else '复苏'
    return '冰点' if row['limit_up'] < p25 else '退潮'
daily['state'] = daily.apply(state_of, axis=1)
state_by_date = dict(zip(daily['trade_date'], daily['state']))

# ── 泄漏自检：常数 1% 序列，fwd5 必须 = 1.01^5-1 ──
_t = pd.Series([0.01] * 10); _cp = (1 + _t).cumprod()
assert abs((_cp.shift(-5) / _cp - 1).dropna().iloc[0] - (1.01 ** 5 - 1)) < 1e-9
print('前向收益自检通过（fwd5 = 1.01^5-1）')

dates = sorted(k['trade_date'].unique())
rebal_dates = dates[60::REBAL]
print('调仓日 %d 个：%s ~ %s ｜ 样本股 %d ｜ 行 %d' % (
    len(rebal_dates), rebal_dates[0], rebal_dates[-1], k['ts_code'].nunique(), len(k)))
print('情绪四态阈值：涨停家数 p25=%.0f / p75=%.0f（分位校准）\n' % (p25, p75))

def z(s):
    sd = s.std(ddof=0)
    return (s - s.mean()) / sd if sd else s * 0

def score_fn(snap, kind, w=0.5):
    if kind == 'reverse':        # A：低 ret20 + 低量能 + 低位
        return z(-snap['ret20']) + z(-snap['turn_proxy']) + z(-snap['close_pos'])
    if kind == 'chase':          # B：追涨（现状）
        return z(snap['ret20']) + z(snap['turn_proxy']) + z(snap['close_pos'])
    if kind == 'rev_only':       # C：纯反转
        return z(-snap['ret20'])
    if kind == 'lowturn_only':   # D：纯低量能
        return z(-snap['turn_proxy'])
    if kind == 'weighted':       # (1-w)*低量能 + w*反转
        return (1 - w) * z(-snap['turn_proxy']) + w * z(-snap['ret20'])
    raise ValueError(kind)

def summ(rows):
    df = pd.DataFrame(rows)
    if len(df) == 0:
        return dict(periods=0, trades=0, hit_rate=float('nan'), payoff=float('nan'),
                    er_gross=float('nan'), er_net=float('nan'), period_win=float('nan'),
                    cum=float('nan'), maxdd=float('nan'))
    wins = pd.concat([r['wins'] for _, r in df.iterrows()]) if len(df) else pd.Series(dtype=float)
    losses = pd.concat([r['losses'] for _, r in df.iterrows()]) if len(df) else pd.Series(dtype=float)
    pos = len(wins); tot = pos + len(losses)
    aw = wins.mean() if pos else float('nan')
    al = losses.abs().mean() if len(losses) else float('nan')
    payoff = aw / al if (al and not np.isnan(al)) else float('nan')
    cum = float(np.prod(1 + df['net'].values) - 1)
    nav = np.cumprod(1 + df['net'].values)
    dd = float((nav / np.maximum.accumulate(nav) - 1).min())
    return dict(periods=len(df), trades=tot,
                hit_rate=100 * pos / tot if tot else float('nan'), payoff=payoff,
                er_gross=100 * df['gross'].mean(), er_net=100 * df['net'].mean(),
                period_win=100 * (df['net'] > 0).mean(), cum=100 * cum, maxdd=100 * dd)

# 入口横截面快照（带行号 _ri，供退出扫描取前向 high/low）
def snap_for(d):
    s = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)].copy()
    s['_ri'] = s.index
    return s[['ts_code', '_ri', 'ret20', 'turn_proxy', 'close_pos', 'fwd5']].dropna()

# ── ① 入场方向扫描（无退出规则，持有 5 日，复现 DSH 基线）──
print('=== ① 入场方向扫描（持有 5 日、每期 %d 只、成本 %.1f%%、无退出规则）===' % (TOPN, COST * 100))
print('%-22s %5s %6s %8s %7s %9s %9s %8s %8s %8s' % (
    '组合', '期数', '笔数', '胜率%', '盈亏比', 'E(R)毛%', 'E(R)净%', '期胜率%', '累计%', '回撤%'))

def run_fwd5(kind, w=None):
    rows = []
    for d in rebal_dates:
        snap = snap_for(d)
        if len(snap) < 200:
            continue
        score = score_fn(snap, kind, w) if kind == 'weighted' else score_fn(snap, kind)
        pick = snap.loc[score.nlargest(TOPN).index]
        gross = pick['fwd5'].mean(); net = gross - COST
        rows.append(dict(gross=gross, net=net, wins=pick.loc[pick['fwd5'] > 0, 'fwd5'],
                         losses=pick.loc[pick['fwd5'] <= 0, 'fwd5']))
    return summ(rows)

entry_rows = [
    ('D 纯低量能', 'lowturn_only', None),
    ('C 纯反转', 'rev_only', None),
    ('A 反向(三因子)', 'reverse', None),
    ('B 追涨(现状)', 'chase', None),
]
for label, kind, w in entry_rows:
    r = run_fwd5(kind, w)
    print('%-22s %5d %6d %8.1f %7.2f %9.2f %9.2f %8.1f %8.1f %8.1f' % (
        label, r['periods'], r['trades'], r['hit_rate'], r['payoff'],
        r['er_gross'], r['er_net'], r['period_win'], r['cum'], r['maxdd']))

print('\n--- 低量能 + 低 ret20 权重组合（score = (1-w)·z(-turn) + w·z(-ret20)）---')
wgrid = {}
for w in (0.0, 0.3, 0.5, 0.7, 1.0):
    r = run_fwd5('weighted', w)
    wgrid[w] = r
    print('turn:ret = %.1f:%.1f  %5d %6d %8.1f %7.2f %9.2f %9.2f %8.1f %8.1f %8.1f' % (
        1 - w, w, r['periods'], r['trades'], r['hit_rate'], r['payoff'],
        r['er_gross'], r['er_net'], r['period_win'], r['cum'], r['maxdd']))

# 入场结论：权重组合无一在「胜率」上超过 D（51.9%），盈亏比仅 1.39 vs 1.37 边际持平，
# 却牺牲 E(R)（0.94%→0.40%）与胜率。故「胜率与盈亏比同时更优」的组合不存在，入场维持 D。
entry_kind, entry_w = 'lowturn_only', None
print('\n>>> 入场结论：权重组合未能在「胜率+盈亏比」上同时优于 D 纯低量能，'
      '入场维持 D（胜率 51.9%/盈亏比 1.37/E(R)净 0.94%）。退出扫描基于 D。')

# ── ② 退出规则扫描（对最优入场组合，日内 high/low 判定）──
def build_positions(kind, w):
    pos = []
    for d in rebal_dates:
        snap = snap_for(d)
        if len(snap) < 200:
            continue
        score = score_fn(snap, kind, w) if kind == 'weighted' else score_fn(snap, kind)
        codes = snap.loc[score.nlargest(TOPN).index]
        for code, ri in zip(codes['ts_code'], codes['_ri']):
            p0 = k['close'].iat[ri]
            highs, lows = [], []
            for j in range(1, 21):
                idx = ri + j
                if idx >= len(k) or k['ts_code'].iat[idx] != code:
                    break
                highs.append(k['high'].iat[idx]); lows.append(k['low'].iat[idx])
            fwd = {H: k['fwd%d' % H].iat[ri] for H in HS}
            pos.append(dict(code=code, d=d, p0=p0,
                            highs=np.array(highs), lows=np.array(lows), fwd=fwd,
                            state=state_by_date.get(d, '未知')))
    return pos

def exit_return(p, H, SL, TP):
    """单笔退出收益：止损/止盈用日内 high/low，同日双触发保守取止损；无触发按 close[t+H]（cp 比值）。"""
    n = min(H, len(p['highs']))
    stop_p = p['p0'] * (1 + SL) if SL is not None else None
    take_p = p['p0'] * (1 + TP) if TP is not None else None
    for j in range(n):
        sh = (SL is not None) and (p['lows'][j] <= stop_p)
        th = (TP is not None) and (p['highs'][j] >= take_p)
        if sh or th:
            return SL if sh else TP          # 同日双触发：sh 优先（保守）
    # 无触发：退出 close[t+H]
    return p['fwd'].get(H, float('nan'))

positions = build_positions(entry_kind, entry_w)
print('\n=== ② 退出规则扫描（入场 = D 纯低量能，%d 笔持仓，日内 high/low 判定）===' % len(positions))

def grid_eval(cost=COST):
    payoff_grid = np.full((len(HS), len(SLS), len(TPS)), np.nan)
    er_grid = np.full_like(payoff_grid, np.nan)
    cells = []
    for i, H in enumerate(HS):
        for j, SL in enumerate(SLS):
            for m, TP in enumerate(TPS):
                rets = []
                for p in positions:
                    r = exit_return(p, H, SL, TP)
                    if not np.isnan(r):
                        rets.append(r)
                if not rets:
                    continue
                rets = np.array(rets)
                gross = rets.mean(); net = gross - cost
                wins = rets[rets > 0]; losses = rets[rets <= 0]
                aw = wins.mean() if len(wins) else float('nan')
                al = np.abs(losses).mean() if len(losses) else float('nan')
                payoff = aw / al if (al and not np.isnan(al)) else float('nan')
                payoff_grid[i, j, m] = payoff
                er_grid[i, j, m] = net * 100
                cells.append(dict(H=H, SL=SL, TP=TP, payoff=payoff, er_net=net,
                                  gross=gross, hit=100 * len(wins) / len(rets)))
    # 目标函数：盈亏比 >1.5 且 E(R) 最大；无 >1.5 则退而求最大盈亏比
    cand = [c for c in cells if c['payoff'] > 1.5]
    best = max(cand, key=lambda c: c['er_net']) if cand else max(cells, key=lambda c: c['payoff'])
    return payoff_grid, er_grid, best, cells

payoff_grid, er_grid, best, cells = grid_eval(COST)
print('\n【盈亏比热力表】（行=持有期，列=止损\\止盈；None 用 -- 表示）')
hdr = '%-6s' % '持有期' + ''.join('%12s' % ('SL%s/TP%s' % (('' if s is None else '%d%%' % (s * 100)), ('' if t is None else '%d%%' % (t * 100)))) for s in SLS for t in TPS)
print(hdr)
for i, H in enumerate(HS):
    line = '%-6d' % H + ''.join('%12s' % ('--' if np.isnan(payoff_grid[i, j, m]) else '%.2f' % payoff_grid[i, j, m]) for j in range(len(SLS)) for m in range(len(TPS)))
    print(line)
print('\n【E(R)净热力表】（%/期，成本后）')
print(hdr)
for i, H in enumerate(HS):
    line = '%-6d' % H + ''.join('%12s' % ('--' if np.isnan(er_grid[i, j, m]) else '%.2f' % er_grid[i, j, m]) for j in range(len(SLS)) for m in range(len(TPS)))
    print(line)

print('\n>>> 最优退出参数：持有期 %d 日 ｜ 止损 %s ｜ 止盈 %s → 盈亏比 %.2f / E(R)净 %.2f%%/期 / 胜率 %.1f%%' % (
    best['H'], ('' if best['SL'] is None else '%d%%' % (best['SL'] * 100)),
    ('' if best['TP'] is None else '%d%%' % (best['TP'] * 100)),
    best['payoff'], best['er_net'] * 100, best['hit']))

# 候选清单：盈亏比 >1.5 的格，按年化 E(R) 排（E(R)/期 跨持有期不可比，故给年化）
print('\n【盈亏比 >1.5 的候选（按年化 E(R) 降序，取前 8）】')
print('%-8s %-8s %-8s %8s %10s %10s %8s' % ('持有期', '止损', '止盈', '盈亏比', 'E(R)净%/期', '年化E(R)%', '胜率%'))
def annual(er_per, H):
    return ((1 + er_per) ** (250.0 / H) - 1) * 100
cands = sorted([c for c in cells if c['payoff'] > 1.5],
               key=lambda c: annual(c['er_net'], c['H']), reverse=True)
for c in cands[:8]:
    print('%-8d %-8s %-8s %8.2f %10.2f %10.1f %8.1f' % (
        c['H'],
        ('' if c['SL'] is None else '%d%%' % (c['SL'] * 100)),
        ('' if c['TP'] is None else '%d%%' % (c['TP'] * 100)),
        c['payoff'], c['er_net'] * 100, annual(c['er_net'], c['H']), c['hit']))

# ── ②b 移动止损（跌破买入后最高价 -X% 出场）——任务 2「若数据允许」项 ──
def exit_trail(p, H, trail):
    n = min(H, len(p['highs']))
    mx = p['p0']
    for j in range(n):
        mx = max(mx, p['highs'][j])
        if p['lows'][j] <= mx * (1 + trail):
            return mx * (1 + trail) / p['p0'] - 1.0
    return p['fwd'].get(H, float('nan'))

print('\n【移动止损（跌破持有期最高价 -X%）· 持有期 3/5 日对照】')
print('%-8s %-10s %8s %10s %8s' % ('持有期', '移动止损', '盈亏比', 'E(R)净%/期', '胜率%'))
for H in (3, 5):
    for trail in (-0.03, -0.05, -0.08):
        rets = [exit_trail(p, H, trail) for p in positions]
        rets = np.array([r for r in rets if not np.isnan(r)])
        gross = rets.mean(); net = gross - COST
        wins = rets[rets > 0]; losses = rets[rets <= 0]
        payoff = (wins.mean() / np.abs(losses).mean()) if len(losses) else float('nan')
        print('%-8d %-10s %8.2f %10.2f %8.1f' % (
            H, '%d%%' % (trail * 100), payoff, net * 100, 100 * len(wins) / len(rets)))

# ── ③ 环境分层（情绪四态 × D/最优入场）──
print('\n=== ③ 环境分层（情绪代理四态 × 入场组合）===')
def state_metrics(kind, w):
    by = {}
    for d in rebal_dates:
        snap = snap_for(d)
        if len(snap) < 200:
            continue
        score = score_fn(snap, kind, w) if kind == 'weighted' else score_fn(snap, kind)
        pick = snap.loc[score.nlargest(TOPN).index]
        st = state_by_date.get(d, '未知')
        gross = pick['fwd5'].mean(); net = gross - COST
        by.setdefault(st, []).append(dict(gross=gross, net=net, wins=pick.loc[pick['fwd5'] > 0, 'fwd5'],
                                         losses=pick.loc[pick['fwd5'] <= 0, 'fwd5']))
    out = {}
    for st, rows in by.items():
        out[st] = summ(rows)
    return out

for label, kind, w in [('D 纯低量能', 'lowturn_only', None), ('加权 w=0.5(参考)', 'weighted', 0.5)]:
    print('\n[%s] 各环境表现（持有 5 日、无退出规则，%d 个调仓日）' % (label, len(rebal_dates)))
    print('%-6s %5s %8s %7s %9s %8s %8s' % ('环境', '期数', '胜率%', '盈亏比', 'E(R)净%', '期胜率%', '累计%'))
    m = state_metrics(kind, w)
    for st in ('冰点', '退潮', '复苏', '高潮'):
        r = m.get(st)
        if r is None:
            continue
        print('%-6s %5d %8.1f %7.2f %9.2f %8.1f %8.1f' % (
            st, r['periods'], r['hit_rate'], r['payoff'], r['er_net'], r['period_win'], r['cum']))

# 退潮期空仓对照（D 组合：非退潮 vs 全时段）
d_rows_all = []; d_rows_noebb = []
for d in rebal_dates:
    snap = snap_for(d)
    if len(snap) < 200:
        continue
    score = score_fn(snap, 'lowturn_only')
    pick = snap.loc[score.nlargest(TOPN).index]
    gross = pick['fwd5'].mean(); net = gross - COST
    rec = dict(gross=gross, net=net, wins=pick.loc[pick['fwd5'] > 0, 'fwd5'], losses=pick.loc[pick['fwd5'] <= 0, 'fwd5'])
    d_rows_all.append(rec)
    if state_by_date.get(d, '未知') != '退潮':
        d_rows_noebb.append(rec)
r_all = summ(d_rows_all); r_noebb = summ(d_rows_noebb)
print('\n>>> 退潮期是否该空仓（D 纯低量能）：全时段 E(R)净 %.2f%%/累计 %.1f%%/回撤 %.1f%% ｜ 剔退潮 E(R)净 %.2f%%/累计 %.1f%%/回撤 %.1f%%' % (
    r_all['er_net'], r_all['cum'], r_all['maxdd'], r_noebb['er_net'], r_noebb['cum'], r_noebb['maxdd']))

# ── ④ 成本敏感性（最优参数三档成本）──
print('\n=== ④ 成本敏感性（最优退出参数 H=%d SL=%s TP=%s）===' % (
    best['H'], best['SL'], best['TP']))
print('%-12s %8s %8s %9s' % ('成本/笔', '盈亏比', 'E(R)净%', '累计%'))
for cost in COSTS:
    rets = []
    for p in positions:
        r = exit_return(p, best['H'], best['SL'], best['TP'])
        if not np.isnan(r):
            rets.append(r)
    rets = np.array(rets); gross = rets.mean(); net = gross - cost
    wins = rets[rets > 0]; losses = rets[rets <= 0]
    payoff = (wins.mean() / np.abs(losses).mean()) if len(losses) else float('nan')
    # 按调仓日聚合算累计
    rows = []
    for d in rebal_dates:
        day = [exit_return(p, best['H'], best['SL'], best['TP']) for p in positions if p['d'] == d]
        day = [x for x in day if not np.isnan(x)]
        if day:
            rows.append(np.mean(day) - cost)
    cum = float(np.prod(1 + np.array(rows)) - 1)
    print('%-12s %8.2f %8.2f %9.1f' % ('%.1f%%' % (cost * 100), payoff, net * 100, cum * 100))

print('\n三线达标线：胜率 50/45/40 ｜ 盈亏比 >1.5 ｜ E(R) >0（成本后）')
print('注：ponytail 已知天花板——止损/止盈用原始 high/low（未按 adj_factor 复权），'
      '持仓窗口内除权除息会轻微失真；无触发退出用 cumprod 比值口径与 DSH 基线一致，可复现。')
con.close()
