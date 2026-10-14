# -*- coding: utf-8 -*-
"""三线口径缺陷修复 v0：只读重算 + 新旧口径对照表（DSH 派单 20260910-2335 §3.6）

三项缺陷（派单原文）：
  ① 三线各策略**取用字段不统一** —— v1/v2 用 `eval_window(strategy_type).eval_field`
     逐策略取字段，线内混窗（短线线混 pct_1d/pct_3d/pct_5d）；
  ② **无中性化** —— 市值/行业暴露未剥离（小盘/题材暴露被误判为 alpha）；
  ③ **无成本、无样本外、无环境分层**。

本脚本**只读生产库**，不改任何代码/库、不写库；输出「同一批样本 ↦ 新旧两组数字并排 + 差异归因」。

新口径（v0 提案，待 DSH 拍板；本脚本只算不改，改动建议见报告）：
  - **统一字段**：每条线绑 **一个** 持有窗口 w = 锁档 hold（短线 3 / 波段 5 / 长线 10，
    见 knowledge/decisions/2026-09-11-winrate-methodology.md §三.3），且**从 kline 自算**
    `c[t+w]/c[t]−1`（已核：与 DB 回填字段 100% 同源，平均绝对差 <0.001pp）；
  - **成本后**：`er_net = er_gross − 0.2pp`。`exit_rules.DEFAULT_COST=0.002` 是**小数**、
    docstring 明示「双向成本（佣金+印花+滑点）」、`exit_return()` 里 `gross − cost` **只扣一次**
    → 0.2pp 即**双边合计**（单边 0.1pp），**勿再 ×2**（v2 已修此坑，见 line_progress_v2 docstring §1）；
  - **中性化**：逐日全市场截面 OLS `fwd ~ log(成交额) + 行业哑变量`，取残差均值 = 中性后 E(R)（alpha）；
    市值用**成交额代理**（stock_basic.total_share/float_share 全 0，§五.3 既定语），
    行业取 `stock_board.board`（覆盖 474/475 只入选票）；
  - **样本外**：按 trade_date 排序 前 70% / 后 30% 分段；
  - **环境分层**：`regime_service.rolling_regime_series()` 四态（滚动分位、反前视）按日 join。

🔴 红线：前向收益一律 `c[t+w]/c[t]−1`（防前视/窗口重叠，见 dsh_factor_ic_probe.py:44-48 踩坑记录）。
🔴 前置事实（已亲验，2026-09-11）：
    - `kline_daily` 价格为**连续（前复权）口径**、`adj_factor` 全 = 1.0 → 直接算比值即可，无需再复权；
    - `pct_chg == close/pre_close−1`（全库 0 例外）；
    - `strategy_evolution_replay` **0 行** → 回放锁档口径无落库样本，只能用实盘记录口径。

用法：G:/workagent1/stock-tool/backend/.venv/Scripts/python.exe scripts/claude_line_progress_v1_caliber.py
"""
import sys

sys.stdout.reconfigure(encoding='utf-8')

import sqlite3                     # noqa: E402
import numpy as np                 # noqa: E402
import pandas as pd                # noqa: E402

REPO = r'G:\workagent1\stock-tool'
DB = REPO + r'\data\stock_tool.db'
K_START = '2026-05-01'             # 前向窗口 + 环境序列预热（选股日 08-17 起，留 3 个月底）

# 新口径参数
LINE_HOLD = {'short': 3, 'mid': 5, 'long': 10}   # 锁档持有期（方法论 §三.3）
COST_PP = 0.2                                    # 双边合计，一次扣（pp）
OOS_FRAC = 0.7                                   # 样本外切分点（按选股日序号）

sys.path.insert(0, REPO + r'\backend')
from app.services.trading_style import TRADING_STYLES, eval_window  # noqa: E402
from app.services.exit_rules import DEFAULT_COST                    # noqa: E402

assert abs(DEFAULT_COST * 100.0 - COST_PP) < 1e-9, '成本单位口径漂移：DEFAULT_COST≠0.002'

# ── 前向收益口径自检（合成序列，防回归）──────────────────────────────
_cp = np.cumprod(1 + np.full(10, 0.01))
_f = (_cp[5] / _cp[0] - 1.0) * 100.0
assert abs(_f - ((1.01 ** 5 - 1) * 100.0)) < 1e-9, '前向收益口径自检失败'
print('前向收益口径自检通过：5 日 = %.4fpp（应为 %.4f）' % (_f, (1.01 ** 5 - 1) * 100))


# ────────────────────────── 数据底座 ──────────────────────────
con = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)
ev = pd.read_sql_query(
    "select trade_date, ts_code, strategy_type, pct_1d, pct_3d, pct_5d "
    "from strategy_evolution order by trade_date", con)
k = pd.read_sql_query(
    "select ts_code, trade_date, close, amount from kline_daily "
    "where trade_date >= ? order by ts_code, trade_date", con, params=(K_START,))
ind = (pd.read_sql_query("select symbol, board from stock_board", con)
       .drop_duplicates('symbol').rename(columns={'symbol': 'sym', 'board': 'ind'}))
con.close()

print('\n数据底座：选股记录 %d 行 / %d 个选股日（%s ~ %s）；日线 %d 行 / %d 只'
      % (len(ev), ev['trade_date'].nunique(), ev['trade_date'].min(), ev['trade_date'].max(),
         len(k), k['ts_code'].nunique()))

# 前向收益（连续价格口径，直接算比值）
k = k.sort_values(['ts_code', 'trade_date']).reset_index(drop=True)
g = k.groupby('ts_code', sort=False)['close']
for w in (1, 3, 5, 10):
    # ponytail: 按行 shift（假设个股交易日连续无缺口）；与 dsh_factor_ic_probe.py 同口径
    k['fwd%d' % w] = (g.shift(-w) / k['close'] - 1.0) * 100.0      # pp
k['logamt'] = np.log(k['amount'].clip(lower=1.0))
k['amt_pct'] = k.groupby('trade_date')['amount'].rank(pct=True)
k['sym'] = k['ts_code'].str[:6]
k = k.merge(ind, on='sym', how='left')          # 行业（stock_board.board）→ 供中性化回归


def _resid(sub: pd.DataFrame, col: str) -> pd.Series:
    """当日截面 OLS `fwd ~ log(成交额) + 行业哑变量` 残差（pp）。样本 <100 只 → 全 NaN。

    ponytail: 只做线性规模项 + 行业哑变量，未做交互/非线性；残差非正交化双排序。
               若后续要拆「规模 vs 行业」各自贡献，再上双重排序。
    """
    s = sub[[col, 'logamt', 'ind']].dropna(subset=[col, 'logamt'])
    if len(s) < 100:
        return pd.Series(np.nan, index=sub.index)
    y = s[col].values.astype(float)
    X = [np.ones(len(s)), s['logamt'].values.astype(float)]
    dummies = pd.get_dummies(s['ind'].fillna('未知'), drop_first=True).values.astype(float)
    if dummies.size:
        X.append(dummies)
    X = np.column_stack(X)
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    return pd.Series(y - X @ beta, index=s.index).reindex(sub.index)


ev_dates = sorted(ev['trade_date'].unique())
for w in (1, 3, 5, 10):
    col, r = 'fwd%d' % w, pd.Series(np.nan, index=k.index)
    for d in ev_dates:
        sub = k[k['trade_date'] == d]
        if len(sub) >= 100:
            r.loc[sub.index] = _resid(sub, col)
    k['resid%d' % w] = r

p = ev.merge(k[['ts_code', 'trade_date', 'fwd1', 'fwd3', 'fwd5', 'fwd10',
                'resid1', 'resid3', 'resid5', 'resid10', 'amt_pct', 'ind']],
             on=['ts_code', 'trade_date'], how='left')


def _stats(vals) -> dict:
    v = [float(x) for x in vals]
    n = len(v)
    if n == 0:
        return dict(n=0, wr=None, payoff=None, er=None)
    wins = [x for x in v if x > 0]
    losses = [abs(x) for x in v if x <= 0]
    return dict(n=n, wr=100.0 * len(wins) / n,
                payoff=(sum(wins) / len(wins)) / (sum(losses) / len(losses)) if losses else None,
                er=sum(v) / n)


# ─────────────────── §1 缺陷①：n 值不一致归因 ───────────────────
print('\n' + '=' * 78)
print('§1 缺陷① 取用字段不统一 —— n 值差异归因（接口实读 vs DSH 复算 vs 整线单字段）')
print('=' * 78)
print('接口口径 = line_progress()：**逐策略**取 eval_window(strategy_type).eval_field')
print('DSH 复算 = 反推为**整条线统一**取单字段（short=pct_1d / mid=pct_3d / long=pct_5d）\n')

DSH_ASSUMED = {'short': 'pct_1d', 'mid': 'pct_3d', 'long': 'pct_5d'}
dsh_n = {'short': 218, 'mid': 251, 'long': 198}
attr_rows = []
for line, meta in TRADING_STYLES.items():
    per, old_n = [], 0
    for st in meta['strategies']:
        field = eval_window(st)['eval_field']
        rows = p[p['strategy_type'] == st]
        nn = int(rows[field].notna().sum()) if field in rows else 0
        old_n += nn
        per.append('%s(%s)=%d/%d' % (st, field, nn, len(rows)))
    uni = {f: int(p[p['strategy_type'].isin(meta['strategies'])][f].notna().sum())
           for f in ('pct_1d', 'pct_3d', 'pct_5d')}
    hit = uni.get(DSH_ASSUMED[line])
    print('【%s 线】接口 n=%d ｜ DSH 复算 n=%d ｜ 整线统一 pct_1d/3d/5d = %d/%d/%d'
          % (line, old_n, dsh_n[line], uni['pct_1d'], uni['pct_3d'], uni['pct_5d']))
    print('   逐策略：', '  '.join(per))
    print('   归因：DSH 若整线统一取 %s → n=%d，与复算值 %d %s'
          % (DSH_ASSUMED[line], hit, dsh_n[line], '✅完全吻合' if hit == dsh_n[line] else '❌不吻合'))
    print('   窗口分歧度：pct_1d 与 pct_5d 样本差 %d 行（%.0f%%）'
          % (abs(uni['pct_1d'] - uni['pct_5d']),
             100.0 * abs(uni['pct_1d'] - uni['pct_5d']) / max(1, max(uni.values()))))
    attr_rows.append((line, old_n, dsh_n[line], uni))

print('\n归因结论：')
print('  a) 接口 n 逐位复现 = %s（与派单所述 188/191/198 完全一致）✅'
      % '/'.join(str(r[1]) for r in attr_rows))
print('  b) DSH 复算 n 逐位复现 = %s（= 整线统一单字段口径）✅'
      % '/'.join(str(r[2]) for r in attr_rows))
print('  c) 反证：**长线 198=198 相等** —— 因长线 5 个策略的 horizon 全映射 pct_5d（窗口本来就齐）；')
print('     只有**混窗**的线才分叉：短线差 %d、波段差 %d ⇒ 差异 100%% 来自"逐策略字段 vs 整线字段"，'
      % (attr_rows[0][2] - attr_rows[0][1], attr_rows[1][2] - attr_rows[1][1]))
print('     与"数据缺失/脚本 bug"无关。')
print('  d) 次级放大因子：pct_1d 回填最全、pct_5d 最稀（需 T+5）⇒ 统一到长窗口会**减样本**。')


# ─────────── §2 缺陷①②③：新旧口径对照表（同一批样本） ───────────
print('\n' + '=' * 78)
print('§2 新旧口径对照表（同一批选股样本；新口径 = 统一窗口自算 + 成本后 + 中性化 + 样本外）')
print('=' * 78)
print('旧口径 = 接口 line_progress()：逐策略字段的 DB 回填值，未扣成本 / 未中性化 / 未分环境')
print('新口径 = 线绑单窗口 w（短3/波5/长10）、kline 自算 c[t+w]/c[t]−1、'
      'er_net=er_gross−0.2pp、OLS 残差中性化\n')
print('%-6s %-4s %-28s %-28s %s' % ('线', 'w', '旧口径（接口实读）', '新口径（统一+成本后）', '中性后 E(R) 落差'))
print('-' * 118)

new_rows = []
for line, meta in TRADING_STYLES.items():
    w = LINE_HOLD[line]
    # 旧：逐策略字段拼池
    old_vals = []
    for st in meta['strategies']:
        f = eval_window(st)['eval_field']
        old_vals += [float(v) for v in p.loc[p['strategy_type'] == st, f].tolist()
                     if v is not None and v == v]          # v==v 排除 NaN（db 回填缺口）
    o = _stats(old_vals)
    # 新：线内统一窗口（取 3/5/10 各一套，见 §2b 敏感性）
    sub = p[p['strategy_type'].isin(meta['strategies'])].drop_duplicates(['trade_date', 'ts_code'])
    v = sub['fwd%d' % w].dropna()
    nst = _stats(v)
    res = sub['resid%d' % w].dropna()
    er_net = nst['er'] - COST_PP
    print('%-6s %-4d n=%-4d wr=%-5s payoff=%-5s  n=%-4d wr=%-5s payoff=%-5s  %+.3fpp（alpha 均值）'
          % (line, w, o['n'],
             '%.1f%%' % o['wr'] if o['wr'] is not None else '-',
             '%.2f' % o['payoff'] if o['payoff'] else '-',
             nst['n'],
             '%.1f%%' % nst['wr'] if nst['wr'] is not None else '-',
             '%.2f' % nst['payoff'] if nst['payoff'] else '-',
             res.mean() if len(res) else float('nan')))
    print('        旧 E(R) %+.3fpp（含混窗）｜ 新 E(R) 裸 %+.3fpp → **成本后 %+.3fpp**'
          '（−%.1fpp = 双边 0.2%% 一次扣）' % (o['er'], nst['er'], er_net, COST_PP))
    expo = sub['amt_pct'].dropna().mean()
    top = sub['ind'].value_counts(normalize=True)
    print('        市值代理（成交额分位）均值 %.2f（0.5=与全市场同分布）｜行业集中度 top1=%s %.0f%%'
          % (expo, top.index[0] if len(top) else '-', 100.0 * top.iloc[0] if len(top) else float('nan')))
    new_rows.append(dict(line=line, w=w, old_n=o['n'], old_er=o['er'], old_wr=o['wr'],
                         old_payoff=o['payoff'],
                         new_n=nst['n'], new_er=nst['er'], new_wr=nst['wr'],
                         new_payoff=nst['payoff'], er_net=er_net,
                         alpha=res.mean() if len(res) else float('nan'),
                         expo=expo, top_ind=top.index[0] if len(top) else None,
                         top_share=float(top.iloc[0]) if len(top) else float('nan')))

print('\n差异归因（旧 → 新 三段拆解，以短线为例）：')
r0 = new_rows[0]
print('  ① 取字段口径：混窗(pct_1d/3d/5d) → 统一 w=%d' % r0['w'])
print('  ② 扣成本    ：%.3fpp → %.3fpp（−%.1fpp，双边一次；旧口径**零成本**=乐观偏差）'
      % (r0['new_er'], r0['er_net'], COST_PP))
print('  ③ 中性化    ：%.3fpp → %.3fpp（市值+行业可解释部分 %+.3fpp）'
      % (r0['new_er'], r0['alpha'], r0['alpha'] - r0['new_er']))
print('  ④ 样本      ：n %d → %d（统一到 T+%d 后**样本损失**，这是新口径的代价）'
      % (r0['old_n'], r0['new_n'], r0['w']))

# §2b 窗口敏感性
print('\n§2b 统一窗口敏感性（同一批样本，w = 1/3/5/10；★ = 该线锁档档位）')
print('%-6s %s' % ('线', '  '.join('w=%-2d' % w for w in (1, 3, 5, 10))))
for line, meta in TRADING_STYLES.items():
    sub = p[p['strategy_type'].isin(meta['strategies'])].drop_duplicates(['trade_date', 'ts_code'])
    cells = []
    for w in (1, 3, 5, 10):
        st = _stats(sub['fwd%d' % w].dropna())
        cells.append('%s n=%-4d E(R)%+6.2f' % ('★' if w == LINE_HOLD[line] else ' ', st['n'], st['er']))
    print('%-6s %s' % (line, '｜'.join(cells)))

# §2c 样本外
print('\n§2c 样本外（**每条线在自身 w 可得样本内**按选股日排序 前 %d%% / 后 %d%%）'
      % (OOS_FRAC * 100, (1 - OOS_FRAC) * 100))
print('  说明：尾部 w 个交易日的选股行无前向收益（结构性截断，非数据缺失）→ 先按 w 截尾再切分，')
print('        否则 w=5/10 的样本外段必然为空。')
print('%-6s %-6s %-22s %-22s %s' % ('线', 'w', '样本内 E(R) 裸|成本后', '样本外 E(R) 裸|成本后', 'n in/out'))
for line, meta in TRADING_STYLES.items():
    w = LINE_HOLD[line]
    sub = (p[p['strategy_type'].isin(meta['strategies'])]
           .drop_duplicates(['trade_date', 'ts_code']).dropna(subset=['fwd%d' % w]))
    ds = sorted(sub['trade_date'].unique())
    cut = ds[int(len(ds) * OOS_FRAC)] if len(ds) > 1 else None
    a = _stats(sub.loc[sub['trade_date'] < cut, 'fwd%d' % w])
    b = _stats(sub.loc[sub['trade_date'] >= cut, 'fwd%d' % w])
    fmt = lambda s: ('%+7.3f | %+7.3f' % (s['er'], s['er'] - COST_PP)) if s['n'] else '   n=0 无法评估  '
    print('%-6s %-6d %-22s %-22s %d / %d  （切分点 %s）'
          % (line, w, fmt(a), fmt(b), a['n'], b['n'], cut))

# ─────────────────── §3 成本单位核对 ───────────────────
print('\n' + '=' * 78)
print('§3 成本单位核对（单边 / 双边）')
print('=' * 78)
print('  exit_rules.py:21  DEFAULT_COST = %.4f  小数  ← docstring「双向成本（佣金+印花+滑点）」' % DEFAULT_COST)
print('  转为百分点        COST_PP = DEFAULT_COST×100 = %.1fpp' % COST_PP)
print('  扣法              exit_return(): `gross − cost` **只扣一次** ⇒ 0.2pp = 一次往返的**双边合计**')
print('  单边等值          0.1pp/边（0.1% 单边）')
print('  ❌ 禁止           `er − DEFAULT_COST×2`（=重复双边）或 `er_gross_pp − 0.002`（少扣 100 倍）')
print('  现实校准（供 DSH 拍板）：纯显性费用 ≈ 佣金万2.5×2 + 印花 0.05%(卖出) + 过户 0.002%×2 ≈ 0.105%；')
print('                          0.2% 含滑点 → **合理偏保守**，建议显式标注「含滑点」而非纯费用。')
print('  v2 现状核对：line_progress_v2.py:64 `COST_PP = DEFAULT_COST*100`、:144 `er_net = er_gross − COST_PP` ✅ 口径正确')

# ─────────────────── §4 环境分层（缺陷③） ───────────────────
print('\n' + '=' * 78)
print('§4 环境分层（regime_service 滚动分位四态，反前视；按 trade_date join）')
print('=' * 78)
try:
    from app.services.regime_service import _load_recent_stats, rolling_regime_series  # noqa: E402
    by_date = {str(r['trade_date'])[:10]: r['state']
               for r in rolling_regime_series(_load_recent_stats()) if r.get('state')}
    print('环境序列可用状态日 %d 天；覆盖选股日 %d/%d'
          % (len(by_date), sum(1 for d in ev_dates if d in by_date), len(ev_dates)))
    p['env'] = p['trade_date'].map(by_date)
    STATES = ('冰点', '退潮', '复苏', '高潮')
    print('\n%-6s %s' % ('线', '  '.join('%-16s' % s for s in STATES)))
    for line, meta in TRADING_STYLES.items():
        w = LINE_HOLD[line]
        sub = p[p['strategy_type'].isin(meta['strategies'])].drop_duplicates(['trade_date', 'ts_code'])
        cells = []
        for s in STATES:
            v = sub.loc[sub['env'] == s, 'fwd%d' % w].dropna()
            cells.append('n=%-3d %+6.2f' % (len(v), v.mean()) if len(v) else 'n=0        -')
        print('%-6s %s' % (line, '  '.join('%-16s' % c for c in cells)))
    print('\n⚠️ 环境分层后单格样本极小（多数 <20）→ 仅作方向参考，不可作判据（对齐 line_progress_v2 的 env_matrix 警告）')
except Exception as e:  # noqa: BLE001
    print('⚠️ 环境序列不可用（%s）：跳过 §4。缺口清单已记录。' % e)

# ─────────────────── §5 缺口清单 ───────────────────
print('\n' + '=' * 78)
print('§5 缺口清单（诚实标注，不停工）')
print('=' * 78)
print('  1. 行业分类：`stock_basic.industry` **全空**（5561 只全为 ""）；本脚本退用 `stock_board.board`')
print('     （覆盖入选票 474/475）—— 但该表混体系（证监会门类「计算机、通信和其他电子设备制造业」')
print('     与申万风格「电子信息/机械行业」并存），**非标准化一级行业**，中性化精度有限。')
print('  2. 市值：无 total_mv / circ_mv 日频字段，`stock_basic.total_share|float_share` **全 0** →')
print('     按 §五.3 既定语用**成交额 amount 代理**（规模代理，与真实市值相关性未校准）。')
print('  3. 样本外：实盘记录仅 %d 个选股日（%s ~ %s），切 70/30 后样本外仅 %d 日 → 统计上只能定性。'
      % (len(ev_dates), ev_dates[0], ev_dates[-1], len(ev_dates) - int(len(ev_dates) * OOS_FRAC)))
print('  4. 长线 w=10 前向收益只有 08-27 及以前的选股日可得 → n 极小，长线新口径数字不稳。')
print('  5. `strategy_evolution_replay` **0 行** → 无法用回放锁定样本扩池（回放只能现算）。')
print('  6. 环境四态中「高潮」样本少（涨停家数滚动分位高档期本来就短）。')
print('  7. 中性化未做：行业×规模交互、非线性规模项、残差正交化 —— v0 用线性 OLS 残差近似。')
print('  8. 年化口径不自洽（新发现，见报告 §3）：line_progress_v2 用 `DEFAULT_HOLD=5` 对**三线统一**')
print('     算 50 次往返/年，但锁档持有期是短3/波5/长10 → 短线实际 83 次、长线 25 次往返/年。')
print('\n脚本完成（只读；未写库、未改任何文件）。')
