# -*- coding: utf-8 -*-
"""短线攻坚共享底座（claude_shortline_core）

DSH 派单 `PENDING-ISSUE-20260911-0830-claude-shortline-ab` 的公共部分：
把「行情面板 + 特征 + 情绪四态 + 调仓日」一次性算好并缓存，供 (a)(b) 两个分析脚本复用
（避免两个进程各加载 400 万行）。

口径与 DSH 亲验脚本 `scripts/dsh_combo_sensitivity.py` **逐条对齐**（保证可比）：
  - 池子：stock_basic.is_active=1 剔 ST（按当前名，见局限声明）剔北交所（.BJ）
  - 复权：kline_daily.adj_factor **全为 1.0**（实测 3,986,866/3,986,866），后复权不可用 →
    与 DSH 锁档脚本一致地按**原始价**判止损，属已知天花板（见报告「局限」）
  - 前向收益：`cp = cumprod(1+r)` 的比值（防前视泄漏），非 pct_chg 直加
  - 四态：`regime_service.rolling_regime_series`（滚动分位 250 / min_periods 60，**反前视**）
  - 调仓：每 5 交易日，`dates[60::5]`，每期等权 TOPN=20；候选池 `hist_days>=120`
  - 成本：双向 0.2%，用 `exit_rules.exit_return` 单点实现

用法：
    from claude_shortline_core import load_panel
    P = load_panel()          # 首次 ~60s，之后读 pickle 缓存
"""
from __future__ import annotations

import os
import pickle
import sqlite3
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, r'G:\workagent1\stock-tool\backend')
from app.services.regime_service import DailyMarketStat, rolling_regime_series  # noqa: E402
from app.services.exit_rules import exit_return, summarize_exits  # noqa: E402

DB = 'G:/workagent1/stock-tool/data/stock_tool.db'
CACHE_DIR = r'G:\workagent1\stock-tool\.cache'
START = '2024-06-01'      # 与 DSH 亲验脚本一致（预热 60 交易日）
REBAL = 5
TOPN = 20
COST = 0.002
HS = (1, 3, 5, 10, 20)


def _build(start: str = START) -> dict:
    t0 = time.time()
    con = sqlite3.connect('file:%s?mode=ro' % DB, uri=True)
    basic = pd.read_sql_query("select ts_code,name from stock_basic where is_active=1", con)
    basic['is_st'] = basic['name'].str.contains('ST', case=False, na=False)
    basic['is_bj'] = basic['ts_code'].str.endswith('.BJ')
    keep = set(basic.loc[~basic['is_st'] & ~basic['is_bj'], 'ts_code'])

    k = pd.read_sql_query(
        "select ts_code,trade_date,open,high,low,close,pct_chg,vol,amount from kline_daily "
        "where trade_date>=? order by ts_code,trade_date", con, params=(start,))
    k = k[k['ts_code'].isin(keep)].copy()
    k = k.sort_values(['ts_code', 'trade_date']).reset_index(drop=True)

    # 财务因子（时点表，全 A 5017 只；按 ann_date 合并，见 fin_asof）
    fin = pd.read_sql_query(
        "select ts_code,end_date,ann_date,roe,grossprofit_margin,netprofit_margin,"
        "dt_netprofit_yoy,debt_to_assets from financial_factor", con)
    con.close()

    k['r'] = k['pct_chg'] / 100.0
    g = k.groupby('ts_code', sort=False)
    k['cp'] = g['r'].transform(lambda s: (1 + s).cumprod())
    gc = k['cp'].groupby(k['ts_code'])
    for H in HS:
        k['fwd%d' % H] = gc.shift(-H) / k['cp'] - 1          # 前向收益（cumprod 比值，防泄漏）
    k['ret20'] = k['cp'] / gc.shift(20) - 1
    k['turn_proxy'] = k['vol'] / g['vol'].transform(lambda s: s.rolling(60).mean())
    k['vol60'] = g['r'].transform(lambda s: s.rolling(60).std())   # 60 日波动率（低波因子原料）
    k['close_pos'] = (k['close'] - g['close'].transform(lambda s: s.rolling(60).min())) / \
                     (g['close'].transform(lambda s: s.rolling(60).max()) -
                      g['close'].transform(lambda s: s.rolling(60).min()))
    k['hist_days'] = g.cumcount()

    # ── 情绪四态（反前视滚动分位，与 direction_exit_scan 的全样本分位形成对照）──
    k['lim'] = k['ts_code'].map(lambda ts: 19.5 if str(ts).startswith(('300', '301', '688')) else 9.8)
    k['is_lu'] = k['pct_chg'] >= k['lim']
    k['adv'] = k['pct_chg'] > 0
    k['dec'] = k['pct_chg'] < 0
    daily = k.groupby('trade_date').agg(
        limit_up=('is_lu', 'sum'), adv=('adv', 'sum'), dec=('dec', 'sum')).reset_index()
    stats = [DailyMarketStat(trade_date=r.trade_date, limit_up=int(r.limit_up),
                             adv=int(r.adv), dec=int(r.dec)) for r in daily.itertuples()]
    regime = rolling_regime_series(stats, window=250, min_periods=60)
    state_of = {x['trade_date']: x['state'] for x in regime}
    n_none = sum(1 for x in regime if x['state'] is None)
    print('[core] 四态：%d 天已判 ｜ %d 天样本不足(None，保守放行) ｜ %s' % (
        len(regime) - n_none, n_none, time.strftime('%H:%M:%S')))

    # 泄漏自检：常数 1% 序列，fwd5 必须 = 1.01^5-1
    _t = pd.Series([0.01] * 10); _cp = (1 + _t).cumprod()
    assert abs((_cp.shift(-5) / _cp - 1).dropna().iloc[0] - (1.01 ** 5 - 1)) < 1e-9

    code_a = k['ts_code'].to_numpy()
    td_a = k['trade_date'].to_numpy()
    pos = {(code_a[i], td_a[i]): i for i in range(len(k))}
    dates = sorted(set(td_a))
    rebal = dates[60::REBAL]

    print('[core] 面板就绪 %.1fs ｜ 行 %d ｜ 股 %d ｜ 调仓日 %d（%s ~ %s）' % (
        time.time() - t0, len(k), k['ts_code'].nunique(), len(rebal), rebal[0], rebal[-1]))
    return dict(k=k, fin=fin, state_of=state_of, regime=regime, daily=daily,
                rebal=rebal, pos=pos, dates=dates, start=start,
                code_a=code_a, td_a=td_a,
                open_a=k['open'].to_numpy(), high_a=k['high'].to_numpy(),
                low_a=k['low'].to_numpy(), close_a=k['close'].to_numpy(),
                vol_a=k['vol'].to_numpy(), r_a=k['r'].to_numpy())


def load_panel(start: str = START, use_cache: bool = True) -> dict:
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, 'shortline_panel_%s.pkl' % start.replace('-', ''))
    if use_cache and os.path.exists(path):
        with open(path, 'rb') as f:
            P = pickle.load(f)
        print('[core] 读缓存 %s（面板行 %d）' % (path, len(P['k'])))
        return P
    P = _build(start)
    with open(path, 'wb') as f:
        pickle.dump(P, f, protocol=4)
    print('[core] 缓存写入 %s' % path)
    return P


# ── 公共小工具（(a)(b) 两脚本共用，避免重写）─────────────────────────────

def fin_asof(P, d: str) -> pd.DataFrame:
    """时点财务快照：取 ann_date <= d 的**最新一版**（按 ann_date→end_date 排序取末条）。

    反前视关键——绝不能用 end_date <= d 合并（报告期未公告即用 = 用了未来信息）。
    """
    fin = P['fin']
    sub = fin[fin['ann_date'] <= d].sort_values(['ts_code', 'ann_date', 'end_date'])
    return sub.groupby('ts_code', as_index=False).last()


def fwd_path(P, code: str, d: str, n: int = 20):
    """买入后 n 根 bar 的 (open, high, low, close)，遇到停牌/换股即截断。"""
    i0 = P['pos'].get((code, d))
    if i0 is None:
        return None
    code_a = P['code_a']
    idx = [i for i in range(i0 + 1, min(i0 + 1 + n, len(code_a))) if code_a[i] == code]
    if not idx:
        return None
    return (P['close_a'][i0], P['open_a'][idx], P['high_a'][idx],
            P['low_a'][idx], P['close_a'][idx])


def exits_for(P, codes, d: str, stop: float | None, hold: int, cost: float = COST) -> list[float]:
    """按 exit_rules.exit_return 打一批持仓的退出收益（stop=None → 不止损）。"""
    out = []
    for c in codes:
        pth = fwd_path(P, c, d, n=max(hold, 1) + 5)
        if pth is None:
            continue
        e, o, h, lo, cl = pth
        r = exit_return(e, o, h, lo, cl, stop_pct=(stop if stop is not None else -0.99),
                        hold=hold, cost=cost).exit_ret
        out.append(r)
    return out


def summarise(per_period: list[float], trades: list[float]) -> dict:
    """期层面（累计/回撤）+ 笔层面（胜率/盈亏比/E(R)）汇总。成本已含在 exit_ret 内。"""
    if not per_period or not trades:
        return dict(n=0, trades=0, wr=None, payoff=None, er=None, cum=None, dd=None)
    nav = np.cumprod([1 + x for x in per_period])
    m = summarize_exits(trades)
    return dict(n=len(per_period), trades=len(trades), wr=m['win_rate'], payoff=m['payoff'],
                er=m['er'], cum=100 * float(nav[-1] - 1),
                dd=100 * float((nav / np.maximum.accumulate(nav) - 1).min()))
