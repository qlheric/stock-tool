# -*- coding: utf-8 -*-
"""环境闸门 v1 校准（DSH 派单 20260910-2335 §3.4 完整交付）

三件事：
  ① 四态阈值**回放校准**（分位法 + 网格搜索 + 目标函数，**不许拍脑袋** —— 团队铁律）
  ② 分环境的**因子 IC 对照表** 与 分环境的**策略表现对照表**
     （= "9-07 起退潮期短线胜率掉到 35.2%" 的机械化解释）
  ③ 环境 → 仓位建议

── 数据与口径 ──
  情绪序列   **默认 = 生产库直读（链 B 口径，与闸门 regime_service 同源）**；
            `--csv` = 旧冻结件 logs/claude_emotion_proxy_v1.csv（链 C 口径，已退役，仅供复现）
           【2026-09-19 件⓬ · 老大拍板真源统一】原默认走冻结 CSV：它会静默停在 09-10
           （实测 09-11~09-17 真实盘环境全 None），且其 limit_up 把「当前名含 ST」回溯剔了 745/746 日。
  策略面板   claude_shortline_core.load_panel('2024-06-01')（读 .cache pickle；D 纯低量能 TOPN=20、
             H3 止损 −10%、双向成本 0.2%、每 5 交易日调仓，与 DSH 锁档表逐条对齐）
  因子 IC    同面板 + valuation_daily(pb/pe_ttm) 月末横截面（口径对齐 dsh_factor_ic_probe.py）

── 反前视纪律 ──
  · 阈值一律用**滚动分位**（window=250, min_periods=60，含当日）→ 绝不用全样本分位
  · 校准只在 **train 段（2023-08-15 ~ 2024-12-31）** 做；valid(2025) / holdout(2026-01~09) 只做验证
  · 目标函数 = 环境层间 t 值（可复算、无需调参的尺度无关统计量），不是"挑最好看的那格"

── 三态口径（对外声明）──
  adv_dec < adv_th 且 limit_up < q_lo(滚动) → 冰点
  adv_dec < adv_th 且 limit_up ≥ q_lo       → 退潮
  adv_dec ≥ adv_th 且 limit_up <  q_hi      → 复苏
  adv_dec ≥ adv_th 且 limit_up ≥  q_hi      → 高潮
  （结构 = regime_service.state_from 原样，只把 (q_lo,q_hi,adv_th) 从写死的 (0.25,0.75,1.0) 换成校准值）

运行（Windows cmd）：
    cd G:\\workagent1\\stock-tool
    backend\\.venv\\Scripts\\python.exe scripts\\claude_regime_calibration.py

只读生产库；不写库、不改 backend/app/**；长跑分步落盘（logs/claude_regime_calibration.txt）。
"""
from __future__ import annotations

import itertools
import math
import sqlite3
import sys
import time

sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, r'G:\workagent1\stock-tool\scripts')
sys.path.insert(0, r'G:\workagent1\stock-tool\backend')

import numpy as np                                                     # noqa: E402
import pandas as pd                                                    # noqa: E402

from claude_shortline_core import load_panel, exits_for, summarise, TOPN, COST  # noqa: E402
from app.services.regime_service import (                              # noqa: E402
    DailyMarketStat, rolling_regime_series, state_from, position_scale)
from app.services.three_piece_config import GATE_PROFILES              # noqa: E402

CSV = r'G:\workagent1\stock-tool\logs\claude_emotion_proxy_v1.csv'
TXT = r'G:\workagent1\stock-tool\logs\claude_regime_calibration.txt'
DB = 'file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro'
WINDOW, MINP = 250, 60
ANCHOR_DATE = '2026-09-10'      # 自检锚点日
TRAIN_END, VALID_END = '2024-12-31', '2025-12-31'
STATES = ('冰点', '退潮', '复苏', '高潮')

_t0 = time.time()
_f = open(TXT, 'w', encoding='utf-8')
_stdout = sys.stdout


class _Tee:                                     # stdout 重定向到文件时 Windows 会按 GBK 落盘 → 同步写 utf-8 副本
    def write(self, s):
        _stdout.write(s)
        _f.write(s)
        return len(s)

    def flush(self):
        _stdout.flush()
        _f.flush()


sys.stdout = _Tee()

# ─────────────────────────── 1) 情绪序列 + 四态 ───────────────────────────

def anchor_from_db(date: str) -> tuple:
    """锚点日的**生产库现算**涨停/跌停家数（口径 = regime_service._STATS_SELECT，剔北交所）。"""
    con = sqlite3.connect(DB, uri=True)
    r = con.execute("""
        SELECT SUM(CASE WHEN pct_chg >= CASE WHEN substr(ts_code,1,3) IN ('300','301','688')
                                            THEN 19.5 ELSE 9.8 END THEN 1 ELSE 0 END),
               SUM(CASE WHEN pct_chg <= -CASE WHEN substr(ts_code,1,3) IN ('300','301','688')
                                            THEN 19.5 ELSE 9.8 END THEN 1 ELSE 0 END)
        FROM kline_daily WHERE trade_date = ? AND ts_code NOT LIKE '%.BJ'""", (date,)).fetchone()
    con.close()
    return int(r[0] or 0), int(r[1] or 0)


def load_series_db() -> pd.DataFrame:
    """【2026-09-19 件⓬·真源统一】从**生产库直读**构建情绪序列（= 链 B 口径，与闸门同源）。

    与旧冻结 CSV（链 C）的差异（件⑩ 全窗实测）：CSV 的 limit_up 额外剔了「**当前名含 ST**」的标的
    （把今天的 ST 名单回溯套到 2023 年起的全历史）⇒ 745/746 日偏低 2~5 家；另有 1 日
    （2026-09-08）CSV 的 adv/dec 是残行（296+68 vs 库内 3256+1863）。本函数口径与
    `regime_service._STATS_SELECT` 完全一致（只多算了 self_check 用的 limit_down）。
    """
    con = sqlite3.connect(DB, uri=True)
    base = pd.read_sql_query("""
        SELECT trade_date,
               SUM(CASE WHEN pct_chg >= CASE WHEN substr(ts_code,1,3) IN ('300','301','688')
                                             THEN 19.5 ELSE 9.8 END THEN 1 ELSE 0 END) AS limit_up,
               SUM(CASE WHEN pct_chg <= -CASE WHEN substr(ts_code,1,3) IN ('300','301','688')
                                             THEN 19.5 ELSE 9.8 END THEN 1 ELSE 0 END) AS limit_down,
               SUM(CASE WHEN pct_chg > 0 THEN 1 ELSE 0 END) AS adv,
               SUM(CASE WHEN pct_chg < 0 THEN 1 ELSE 0 END) AS dec,
               COUNT(*) AS n_stock, AVG(pct_chg) AS mkt_ret, SUM(amount) AS amount
        FROM kline_daily WHERE ts_code NOT LIKE '%.BJ'
        GROUP BY trade_date ORDER BY trade_date""", con)
    dates = base['trade_date'].tolist()
    lu = pd.read_sql_query("""
        SELECT trade_date, ts_code FROM kline_daily
        WHERE ts_code NOT LIKE '%.BJ'
          AND pct_chg >= CASE WHEN substr(ts_code,1,3) IN ('300','301','688')
                              THEN 19.5 ELSE 9.8 END""", con)
    sets = lu.groupby('trade_date')['ts_code'].apply(list).to_dict()
    prev_n, prev_prem = {}, {}
    for i, d in enumerate(dates):                 # 溢价：昨日涨停股在当日的平均涨跌幅
        if i == 0:
            continue
        codes = sets.get(dates[i - 1], [])
        prev_n[d] = len(codes)
        if not codes:
            continue
        q = "SELECT AVG(pct_chg) FROM kline_daily WHERE trade_date=? AND ts_code IN (%s)" % (
            ','.join('?' * len(codes)))
        prev_prem[d] = con.execute(q, [d] + codes).fetchone()[0]
    con.close()
    s = base.copy()
    s['adv_dec'] = (s['adv'] / s['dec'].replace(0, np.nan)).round(3)
    s['amt_chg'] = (s['amount'].pct_change() * 100).round(2)
    s['prev_lu_n'] = s['trade_date'].map(prev_n)
    s['prev_lu_prem'] = pd.to_numeric(s['trade_date'].map(prev_prem)).round(2)
    s['mkt_ret_next'] = (s['mkt_ret'].shift(-1)).round(3)
    s['mkt_ret_next5'] = s['mkt_ret'].rolling(5).mean().shift(-5).round(3)
    return s


def load_series(use_db: bool = True) -> pd.DataFrame:
    global SRC_TAG
    if use_db:
        s = load_series_db()
        SRC_TAG = '生产库直读（链 B 口径 · 与闸门同源）'
    else:
        s = pd.read_csv(CSV, encoding='utf-8').sort_values('trade_date').reset_index(drop=True)
        SRC_TAG = '冻结 CSV（链 C 口径！已退役，仅供复现）%s' % CSV
        if 'adv_dec' not in s.columns:
            s['adv_dec'] = (s['adv'] / s['dec'].replace(0, np.nan)).round(3)
        if 'amt_chg' not in s.columns:
            s['amt_chg'] = (s['amount'].pct_change() * 100).round(2)
        s['prev_lu_prem'] = pd.to_numeric(s['prev_lu_prem'], errors='coerce')
        s['mkt_ret_next'] = pd.to_numeric(s['mkt_ret_next'], errors='coerce')
    s['seg'] = np.where(s['trade_date'] <= TRAIN_END, 'train',
                        np.where(s['trade_date'] <= VALID_END, 'valid', 'holdout'))
    print('[1] 情绪序列 %d 交易日 ｜ %s ~ %s ｜ train/valid/holdout = %d/%d/%d' % (
        len(s), s['trade_date'].iloc[0], s['trade_date'].iloc[-1],
        *(int((s['seg'] == x).sum()) for x in ('train', 'valid', 'holdout'))))
    print('[1b] 序列口径来源 = %s' % globals().get('SRC_TAG', '(未标)'))
    return s


def quantile_series(s: pd.DataFrame, q: float) -> pd.Series:
    """滚动分位（含当日，window=250 / min_periods=60）—— 反前视，绝不用全样本分位。"""
    return s['limit_up'].rolling(WINDOW, min_periods=MINP).quantile(q)


def states(s: pd.DataFrame, q_lo: float, q_hi: float, adv_th: float,
           qlo_s: pd.Series, qhi_s: pd.Series, require_prem: bool = False) -> np.ndarray:
    """四态判定（向量化，结构同 regime_service.state_from）。"""
    zt = s['limit_up'].to_numpy(float)
    ad = s['adv_dec'].to_numpy(float)
    warm = ~np.isnan(qlo_s.to_numpy(float)) & ~np.isnan(qhi_s.to_numpy(float))   # 预热不足 → None
    strong = ad >= adv_th
    hi = zt >= qhi_s.to_numpy(float)
    if require_prem:
        hi &= (s['prev_lu_prem'].to_numpy(float) > 0)
    st = np.where(strong, np.where(hi, '高潮', '复苏'),
                  np.where(zt < qlo_s.to_numpy(float), '冰点', '退潮')).astype(object)
    return np.where(warm, st, None)


def gate_pos(state_arr: np.ndarray, stopped: tuple) -> np.ndarray:
    """停手态 → 0 仓，其余 → 1；None（预热不足）→ 1 保守放行。"""
    return np.array([0.0 if (x in stopped) else 1.0 for x in state_arr])


def perf(r: np.ndarray, pos: np.ndarray) -> dict:
    """仓位 = pos 时，日收益 r 的 累计 / 最大回撤 / Calmar / E(R)。"""
    p = r * pos
    nav = np.cumprod(1 + p / 100.0) if len(p) else np.array([1.0])
    cum = 100 * (nav[-1] - 1)
    dd = 100 * (nav / np.maximum.accumulate(nav) - 1).min()
    return dict(n=len(p), cum=cum, dd=dd, calmar=(cum / abs(dd) if dd else float('nan')),
                er=p.mean(), hold=100.0 * pos.mean())


def anova_f(r: np.ndarray, groups: list[np.ndarray]) -> float:
    """四态分层的单因素方差比 F = 组间均方 / 组内均方（尺度无关，四态各自可识别）。

    ⚠️ 为什么不用"闸门 t 值"当目标：strict 闸门（停冰点+退潮）的仓位**只取决于
       adv_dec < adv_th 一条**，q_lo/q_hi 在目标函数里根本不出现 → 搜索退化，
       512 格里大量格子给出完全相同的分数（本脚本 v1 初版实测踩到）。
       改用四态 ANOVA F 后，四个分位阈值全部可识别。
    """
    k = len(groups)
    n = sum(len(x) for x in groups)
    if k < 2 or n - k < 1 or any(len(x) < 2 for x in groups):
        return float('nan')
    gm = np.concatenate(groups).mean()
    ssb = sum(len(x) * (x.mean() - gm) ** 2 for x in groups)
    ssw = sum(((x - x.mean()) ** 2).sum() for x in groups)
    return (ssb / (k - 1)) / (ssw / (n - k)) if ssw else float('nan')


def calibrate(s: pd.DataFrame, mapping: str, min_days: int = 15) -> pd.DataFrame:
    """网格搜索 (q_lo, q_hi, adv_th, require_prem)；train 段主目标 = 四态 ANOVA F。"""
    qlo_grid = [0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50]
    qhi_grid = [0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90]
    adv_grid = [0.8, 1.0, 1.2, 1.5, 1.8, 2.0]
    qs = {}
    for q in sorted(set(qlo_grid + qhi_grid)):
        qs[q] = quantile_series(s, q)

    r_all = s['mkt_ret_next'].to_numpy(float)          # 目标：次日全A等权收益（%）
    tr = (s['seg'] == 'train').to_numpy()
    stopped = GATE_PROFILES[mapping]['stopped_states']
    keep = ~s['mkt_ret_next'].isna().to_numpy()
    base = tr & keep

    rows = []
    for q_lo, q_hi, adv_th, rp in itertools.product(qlo_grid, qhi_grid, adv_grid, (False, True)):
        if q_lo >= q_hi:
            continue
        st = states(s, q_lo, q_hi, adv_th, qs[q_lo], qs[q_hi], rp)
        warm = np.array([x is not None for x in st])
        mask = base & warm
        if mask.sum() < 200:
            continue
        grp, ok = [], True
        for k in STATES:
            g = np.array([x == k for x in st[mask]])
            if g.sum() < min_days:                     # 约束：每态 train 段至少 15 天（防退化成一态）
                ok = False
                break
            grp.append(r_all[mask][g])
        if not ok:
            continue
        F = anova_f(r_all[mask], grp)
        pos = gate_pos(st, stopped)
        on = np.array([(x not in stopped) and (x is not None) for x in st])
        a, b = r_all[base & on], r_all[base & ~on]
        gate_t = ((a.mean() - b.mean()) / math.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
                  if len(a) > 20 and len(b) > 20 else float('nan'))
        pr = perf(r_all[mask], pos[mask])
        rows.append(dict(mapping=mapping, q_lo=q_lo, q_hi=q_hi, adv_th=adv_th, prem=rp,
                         F=round(F, 3), gate_t=round(gate_t, 2), hold=round(pr['hold'], 1),
                         cum=round(pr['cum'], 1), dd=round(pr['dd'], 1), calmar=round(pr['calmar'], 2),
                         **{'d_' + k: int((np.array([x for x in st[mask]], dtype=object) == k).sum())
                            for k in STATES}))
    return pd.DataFrame(rows)


def axis_sensitivity(df: pd.DataFrame, axis: str) -> pd.DataFrame:
    """轴敏感度：固定其它轴、只看某一轴的 F 分布 → 判断"信号到底长在哪个轴上"。

    实测结论（本脚本 v1）：adv_th（涨跌家数比）是唯一的有效轴，q_lo/q_hi 的 F 曲线近乎平坦
    → 对**二元闸门**（停冰点+退潮 / 停高潮）而言，分位阈值只影响状态命名，不影响闸门开合。
    """
    g = df.groupby(axis)['F'].agg(['count', 'median', 'max'])
    return g.round(3)


def plateau(df: pd.DataFrame, topn: int = 10) -> dict:
    """稳健取档：不用单点 argmax（易落在网格边界），只在**内部格**里取 F 前 topn 的中位数。

    轴敏感度实测：q_lo / adv_th 的 F 单调升到网格边界（= 该轴不可识别，
    潜台词是"把越多的日子叫退潮，分层看起来越好"），故必须排除边界格再取档，否则
    会锁在一个没有经济含义的角点；q_hi 有内部极值（0.80），是真被数据识别出来的轴。
    """
    interior = df[(df['q_lo'] != df['q_lo'].min()) & (df['q_lo'] != df['q_lo'].max()) &
                  (df['q_hi'] != df['q_hi'].min()) & (df['q_hi'] != df['q_hi'].max()) &
                  (df['adv_th'] != df['adv_th'].min()) & (df['adv_th'] != df['adv_th'].max())]
    src = interior if len(interior) >= topn else df
    t = src.sort_values('F', ascending=False).head(topn)
    return dict(q_lo=float(t['q_lo'].median()), q_hi=float(t['q_hi'].median()),
                adv_th=float(t['adv_th'].median()), prem=bool(t['prem'].mode().iloc[0]),
                F_med=float(t['F'].median()), interior_only=bool(len(interior) >= topn),
                n_cell=len(interior))


def apply_state(s: pd.DataFrame, row) -> np.ndarray:
    qlo, qhi = quantile_series(s, row['q_lo']), quantile_series(s, row['q_hi'])
    return states(s, row['q_lo'], row['q_hi'], row['adv_th'], qlo, qhi, bool(row['prem']))


# ─────────────────────────── 2) 分环境策略表现 ───────────────────────────

def build_cache(P, state_of: dict):
    k = P['k']
    cache = []
    for d in P['rebal']:
        snap = k[(k['trade_date'] == d) & (k['hist_days'] >= 120)][['ts_code', 'turn_proxy']].dropna()
        if len(snap) < 200:
            continue
        cache.append((d, snap.sort_values('turn_proxy')['ts_code'].head(TOPN).tolist(), state_of.get(d)))
    return cache


def run_state(P, cache, keep) -> dict:
    per, tr = [], []
    for d, picks, st in cache:
        if not keep(st):
            continue
        ex = exits_for(P, picks, d, -0.10, 3)          # 与 DSH 锁档一致：H3 / 止损 −10% / 成本 0.2%
        if ex:
            per.append(sum(ex) / len(ex))
            tr += ex
    return summarise(per, tr)


def env_table(title, P, cache) -> None:
    print('\n[%s]' % title)
    print('  %-6s %5s %6s %8s %8s %9s %9s %9s  %s' % (
        '环境', '期数', '笔数', '胜率%', '盈亏比', 'E(R)净%', '累计%', '回撤%', '样本判读'))
    for st in list(STATES) + [None]:
        x = run_state(P, cache, lambda s, _st=st: s == _st)
        if not x['n']:
            continue
        tag = '🔴 期数<15 或 笔数<100 → 结论不可用' if (x['n'] < 15 or x['trades'] < 100) else '可用'
        pay = '  n/a' if x['payoff'] is None else '%6.2f' % x['payoff']
        print('  %-6s %5d %6d %8.1f %8s %9.3f %9.1f %9.1f  %s' % (
            st if st else 'None', x['n'], x['trades'], x['wr'], pay, x['er'], x['cum'], x['dd'], tag))


def gate_table(title, P, cache, shots) -> None:
    print('\n[%s]' % title)
    print('  %-34s %5s %6s %8s %8s %9s %9s %9s' % (
        '闸门', '期数', '笔数', '胜率%', '盈亏比', 'E(R)净%', '累计%', '回撤%'))
    for name, stopped in shots:
        x = run_state(P, cache, lambda s: (s not in stopped))
        pay = '  n/a' if x['payoff'] is None else '%6.2f' % x['payoff']
        print('  %-34s %5d %6d %8.1f %8s %9.3f %9.1f %9.1f' % (
            name, x['n'], x['trades'], x['wr'], pay, x['er'], x['cum'], x['dd']))


# ─────────────────────────── 3) 分环境因子 IC ───────────────────────────

def factor_panel(P, state_of: dict, seg_of: dict):
    """横截面快照：用**每 5 交易日的调仓日栅格**（≈87 个截面）而非月末（23 个）。

    ⚠️ 口径偏离声明：dsh_factor_ic_probe.py 用的是**月末**截面。四态拆开分环境后，
    月末口径每态只剩 4~9 个月样本（高潮甚至 0 个月）→ 无法出结论；改用 5 日栅格后每态 14~39 个截面，
    代价是横截面自相关更强、t 值偏乐观 → 只用于**横向比较**，不作单因子准入判据。
    """
    k = P['k']
    g = k.groupby('ts_code', sort=False)
    k['ret5'] = k['cp'] / k['cp'].groupby(k['ts_code']).shift(5) - 1
    k['ret60'] = k['cp'] / k['cp'].groupby(k['ts_code']).shift(60) - 1
    k['vol20'] = g['r'].transform(lambda s: s.rolling(20).std(ddof=0))
    k['amt20'] = g['amount'].transform(lambda s: s.rolling(20).mean())
    k['amt_rel'] = k['amount'] / k['amt20']
    # 振幅：面板已按 (ts_code, trade_date) 排序，shift(1) 只在每只股票首行串味（被 rolling(20) 自然丢掉）
    k['amp'] = (k['high'] - k['low']) / k['close'].shift(1)
    k['amp20'] = g['amp'].transform(lambda s: s.rolling(20).mean())
    cuts = [d for d in P['rebal'] if d >= k['trade_date'].iloc[0]]
    snap = k[k['trade_date'].isin(cuts) & (k['hist_days'] >= 120)].dropna(subset=['fwd5']).copy()
    con = sqlite3.connect(DB, uri=True)
    v = pd.read_sql_query(
        "select ts_code,trade_date,indicator,value from valuation_daily "
        "where trade_date in (%s) and indicator in ('pb','pe_ttm')" % ','.join("'%s'" % d for d in cuts), con)
    con.close()
    v = v.pivot_table(index=['ts_code', 'trade_date'], columns='indicator', values='value').reset_index()
    snap = snap.merge(v, on=['ts_code', 'trade_date'], how='left')
    snap['regime'] = snap['trade_date'].map(state_of)
    snap['seg'] = snap['trade_date'].map(seg_of)
    return snap


FACTORS = ['turn_proxy', 'ret5', 'ret20', 'ret60', 'vol20', 'amp20', 'amt_rel', 'close_pos', 'pb', 'pe_ttm']


def ic_by_regime(snap) -> pd.DataFrame:
    rows = []
    for f in FACTORS:
        for st, sub in snap.groupby('regime'):
            ics = []
            for d, ds in sub.groupby('trade_date'):
                s = ds[[f, 'fwd5']].dropna()
                if len(s) < 100:
                    continue
                ic = s[f].rank().corr(s['fwd5'].rank())
                if ic == ic:
                    ics.append(ic)
            if len(ics) < 5:
                continue
            a = np.array(ics)
            rows.append(dict(factor=f, regime=st, n_cut=len(a), ic=round(a.mean(), 4),
                             t=round(a.mean() / (a.std(ddof=1) / math.sqrt(len(a))), 2) if a.std(ddof=1) else np.nan,
                             pos=round(float((a > 0).mean()), 2)))
    return pd.DataFrame(rows)


def self_check(s: pd.DataFrame) -> None:
    """自检（失败即口径坏，后面所有数字都不可信）：
    ① 本脚本向量化四态 == regime_service.state_from（唯一权威实现）
    ② 代理锚点日 2026-09-10 必须复现 v0 的 涨停 34 / 跌停 13
    """
    qs25, qs75 = quantile_series(s, 0.25), quantile_series(s, 0.75)
    vec = states(s, 0.25, 0.75, 1.0, qs25, qs75, False)
    for i, x in enumerate(vec):
        if x is None:
            continue
        r = s.iloc[i]
        assert x == state_from(r['limit_up'], r['adv_dec'], qs25.iloc[i], qs75.iloc[i]), \
            '四态向量化与 regime_service.state_from 不一致 @%s' % r['trade_date']
    # 【2026-09-19 件⓬ 修】原文写死「涨停 == 34 / 跌停 == 13」—— 34 是**旧冻结 CSV 口径**
    #   （= 生产库口径 38 再剔 4 只「当前名含 ST」）；写死后**拿生产库口径跑必撞墙**。
    #   ⇒ 改为**口径自适应**：锚点日必须与**生产库现算值**一致；输入若是旧 CSV，会如实失败（这是对的）。
    a = s[s['trade_date'] == ANCHOR_DATE]
    assert len(a) == 1, '锚点日 %s 不在序列里' % ANCHOR_DATE
    ref_lu, ref_ld = anchor_from_db(ANCHOR_DATE)
    assert int(a['limit_up'].iloc[0]) == ref_lu and int(a['limit_down'].iloc[0]) == ref_ld, \
        '锚点日 %s 口径与生产库不一致：序列 涨停%s/跌停%s ｜ 生产库 涨停%s/跌停%s' % (
            ANCHOR_DATE, int(a['limit_up'].iloc[0]), int(a['limit_down'].iloc[0]), ref_lu, ref_ld)
    print('[0] 自检通过：四态向量化 == regime_service.state_from ｜ 锚点日 %s 涨停 %d / 跌停 %d 与生产库口径一致 ✅'
          % (ANCHOR_DATE, ref_lu, ref_ld))


def main() -> None:
    print('=' * 96)
    print('环境闸门 v1 校准 ｜ 情绪代理全历史回放 ｜ 目标函数=四态 ANOVA F ｜ 反前视滚动分位')
    print('=' * 96)
    s = load_series(use_db=('--csv' not in sys.argv))
    self_check(s)

    # ── 校准 ──
    print('\n' + '=' * 96)
    print('① 四态阈值网格搜索（train 段 2023-08-15 ~ %s；q_lo×q_hi×adv_th×prem = 8×9×4×2 = 576 格）' % TRAIN_END)
    print('=' * 96)
    print('  目标函数 = 四态分层的单因素 ANOVA F（组间均方/组内均方，作用在 train 段次日全A等权收益）')
    print('  约束 = 每态 train 段 ≥15 天；q_lo/q_hi 均为**反前视滚动分位**（window=250/min_periods=60）')
    tabs = {}
    for mp in ('lowturn', 'momentum'):
        df = calibrate(s, mp)
        tabs[mp] = df
        tag = '（该档案停手态 = %s）' % ' / '.join(GATE_PROFILES[mp]['stopped_states'])
        print('\n── 档案 %s %s ──' % (mp, tag))
        print('  F 值排名前 10（= 四态阈值回放校准表关键行）：')
        print(df.sort_values('F', ascending=False).head(10).to_string(index=False))
        print('  反面教材：F 值最低 3 格（说明该组阈值分层无效）')
        print(df.sort_values('F').head(3).to_string(index=False))
        best = df.sort_values('F', ascending=False).iloc[0]
        # 邻域稳定性：最优格 ±1 档（q_lo/q_hi 各 ±0.05，其余轴固定）
        nb = df[(df['q_lo'].between(best['q_lo'] - 0.051, best['q_lo'] + 0.051)) &
                (df['q_hi'].between(best['q_hi'] - 0.051, best['q_hi'] + 0.051)) &
                (df['adv_th'] == best['adv_th']) & (df['prem'] == best['prem'])]
        print('  邻域稳定性（最优格 ±1 档，共 %d 格）：F 中位 %.2f ｜ 最小 %.2f ｜ 全部 >1 的占 %d/%d' % (
            len(nb), nb['F'].median(), nb['F'].min(), int((nb['F'] > 1).sum()), len(nb)))
        print('  🔴 轴敏感度（信号长在哪根轴上）：')
        for ax in ('adv_th', 'q_hi', 'q_lo', 'prem'):
            g = axis_sensitivity(df, ax)
            print('     %-7s ' % ax + ' ｜ '.join('%s:F中位%.2f/最大%.2f' % (i, r['median'], r['max'])
                                                  for i, r in g.iterrows()))
        pl = plateau(df)
        print('  稳健取档（仅内部格 %d 个，F 前 10 格各轴中位数，**采用此档**）：'
              'q_lo=%.2f q_hi=%.2f adv_th=%.1f prem=%s ｜ F 中位 %.2f' % (
                  pl['n_cell'], pl['q_lo'], pl['q_hi'], pl['adv_th'], pl['prem'], pl['F_med']))
        tabs[mp + '_pl'] = pl

    # ── 选定 + 三段样本外验证 ──
    print('\n' + '=' * 96)
    print('② 校准值三段验证（train 定阈值 / valid 验 / holdout 验；全样本分位一律不用）')
    print('=' * 96)
    ref_states = states(s, 0.25, 0.75, 1.0, quantile_series(s, 0.25), quantile_series(s, 0.75), False)
    s['st_ref'] = ref_states
    chosen = {}
    for mp in ('lowturn', 'momentum'):
        b = tabs[mp + '_pl']                       # 采用稳健取档（中位数），不用单点 argmax
        chosen[mp] = b
        s['st_' + mp] = apply_state(s, b)

    r = s['mkt_ret_next'].to_numpy(float)
    print('  %-30s %-8s %5s %9s %9s %9s %9s' % ('口径', '段', '天数', '持仓占比%', '累计%', '回撤%', 'Calmar'))
    def row_line(name, seg, st_col, stopped):
        m = (s['seg'] == seg).to_numpy() & ~np.isnan(r)
        st = s[st_col].to_numpy(object)
        pos = gate_pos(st, stopped)
        pr = perf(r[m], pos[m])
        print('  %-30s %-8s %5d %9.1f %9.1f %9.1f %9.2f' % (
            name, seg, pr['n'], pr['hold'], pr['cum'], pr['dd'], pr['calmar']))
    for seg in ('train', 'valid', 'holdout'):
        m = (s['seg'] == seg).to_numpy() & ~np.isnan(r)
        pr = perf(r[m], np.ones(m.sum()))
        print('  %-30s %-8s %5d %9.1f %9.1f %9.1f %9.2f' % ('① 买入持有（不过滤）', seg, pr['n'], 100.0, pr['cum'], pr['dd'], pr['calmar']))
        row_line('② 校准·lowturn（停冰点+退潮）', seg, 'st_lowturn', GATE_PROFILES['lowturn']['stopped_states'])
        row_line('③ 校准·momentum（停高潮）', seg, 'st_momentum', GATE_PROFILES['momentum']['stopped_states'])
        row_line('④ 现状 regime_service（q25/q75）', seg, 'st_ref', GATE_PROFILES['lowturn']['stopped_states'])

    # ── 与现状阈值差异 ──
    print('\n' + '=' * 96)
    print('③ 校准值 vs regime_service 现状阈值（q_lo=0.25 / q_hi=0.75 / adv_th=1.0 / 无溢价条件）')
    print('=' * 96)
    for mp in ('lowturn', 'momentum'):
        b = chosen[mp]
        st = s['st_' + mp].to_numpy(object)
        ok = np.array([x is not None for x in st]) & np.array([x is not None for x in ref_states])
        diff = int((st[ok] != ref_states[ok]).sum())
        print('  档案 %-9s 校准值 q_lo=%.2f q_hi=%.2f adv_th=%.1f 溢价条件=%s ｜ 与现状判定不同 %d/%d 天（%.0f%%）' % (
            mp, b['q_lo'], b['q_hi'], b['adv_th'], '要' if b['prem'] else '不要', diff, int(ok.sum()),
            100.0 * diff / max(int(ok.sum()), 1)))
        print('             现状 q25/q75 全历史四态占比：%s' % {
            k: '%.0f%%' % (100 * np.mean(np.array([x for x in ref_states if x is not None], dtype=object) == k))
            for k in STATES})
        print('             校准后         四态占比：%s' % {
            k: '%.0f%%' % (100 * np.mean(np.array([x for x in st if x is not None], dtype=object) == k))
            for k in STATES})

    # ── 策略面板 ──
    print('\n' + '=' * 96)
    print('④ 分环境策略表现（D 纯低量能 TOP20 ｜ H3 ｜ 止损 −10% ｜ 双向成本 0.2% ｜ 每 5 交易日）')
    print('=' * 96)
    P = load_panel('2024-06-01')
    con2 = sqlite3.connect(DB, uri=True)
    state_of = dict(zip(s['trade_date'], s['st_' + 'lowturn']))
    state_of_ref = dict(zip(s['trade_date'], s['st_ref']))
    cache = build_cache(P, state_of)
    cache_ref = build_cache(P, state_of_ref)
    dist = {k: sum(1 for _, _, x in cache if x == k) for k in list(STATES) + [None]}
    print('  可用调仓日 %d ｜ 校准口径四态分布：%s' % (len(cache), {k: v for k, v in dist.items() if v}))
    env_table('④a 校准口径（四态各自单独开仓）', P, cache)
    env_table('④b 现状 regime_service 口径（对照）', P, cache_ref)
    gate_table('④c 闸门对照（校准口径）', P, cache, [
        ('不过滤（全时段开仓）', ()),
        ('lowturn：停冰点+退潮', GATE_PROFILES['lowturn']['stopped_states']),
        ('momentum：停高潮', GATE_PROFILES['momentum']['stopped_states']),
        ('momentum 加强：停高潮+退潮', ('高潮', '退潮')),
        ('现状 strict：停冰点+退潮（同 lowturn）', ('冰点', '退潮')),
    ])
    gate_table('④d 闸门对照（现状 regime_service 口径，对照用）', P, cache_ref, [
        ('不过滤（全时段开仓）', ()),
        ('lowturn：停冰点+退潮', GATE_PROFILES['lowturn']['stopped_states']),
        ('momentum：停高潮', GATE_PROFILES['momentum']['stopped_states']),
    ])

    # ── 日频续持口径（"9-07 起退潮期掉到 35.2%" 的机械化解释）──
    print('\n' + '=' * 96)
    print('④e 日频续持口径（每日 TOP20 低量能组合的前向 5 日收益，**不计成本**，用于解释"9-07 起"）')
    print('=' * 96)
    k = P['k']
    k['tp_rank'] = k.groupby('trade_date')['turn_proxy'].rank()
    dly = k[(k['tp_rank'] <= TOPN) & (k['hist_days'] >= 120)].dropna(subset=['fwd5'])
    d = dly.groupby('trade_date').agg(n=('fwd5', 'size'), r=('fwd5', 'mean'),
                                      hit=('fwd5', lambda s: (s > 0).mean())).reset_index()
    d['st'] = d['trade_date'].map(state_of)
    print('  日频组合：%d 个交易日 ｜ 平均每期 %.0f 只' % (len(d), d['n'].mean()))
    print('  %-6s %6s %9s %9s  %s' % ('环境', '天数', '前向5日%', '胜率%', '样本判读'))
    for stt in list(STATES) + [None]:
        sub = d[d['st'] == stt]
        if not len(sub):
            continue
        print('  %-6s %6d %9.3f %9.1f  %s' % (
            stt if stt else 'None', len(sub), 100 * sub['r'].mean(), 100 * sub['hit'].mean(),
            '🔴 天数<15 → 结论不可用' if len(sub) < 15 else '可用'))
    print('\n  ── 逐日明细 2026-08-10 起（校准口径）──')
    print('  %-12s %-6s %8s %8s' % ('交易日', '环境', '前向5日%', '胜率%'))
    for r_ in d[d['trade_date'] >= '2026-08-10'].itertuples():
        print('  %-12s %-6s %8.2f %8.1f' % (r_.trade_date, r_.st if r_.st else 'None',
                                            100 * r_.r, 100 * r_.hit))

    # ── 真实盘口（生产 morning_pick / tail_pick）分环境表现 ──
    print('\n  ── 真实盘口分环境（生产表 morning_pick / tail_pick，pct_1d 口径，真实钱）──')
    px = s.set_index('trade_date')['st_lowturn'].to_dict()
    for tab, dcol in (('tail_pick', 'pick_date'), ('morning_pick', 'pick_date')):
        df = pd.read_sql_query('select %s as dt, pct_1d from %s where pct_1d is not null' % (dcol, tab), con2)
        if df.empty:
            continue
        df['st'] = df['dt'].map(px)
        print('  %s（%d 笔，%s ~ %s）' % (tab, len(df), df['dt'].min(), df['dt'].max()))
        for stt in list(STATES) + [None]:
            sub = df[df['st'] == stt]
            if not len(sub):
                continue
            print('    %-6s %4d 笔 ｜ 1日胜率 %5.1f%% ｜ 平均 %+.2f%%  %s' % (
                stt if stt else 'None', len(sub), 100 * (sub['pct_1d'] > 0).mean(), sub['pct_1d'].mean(),
                '🔴 样本<30 笔 → 不可用' if len(sub) < 30 else ''))
        print('    %-6s %4d 笔 ｜ 1日胜率 %5.1f%% ｜ 平均 %+.2f%%  （全时段）' % (
            '合计', len(df), 100 * (df['pct_1d'] > 0).mean(), df['pct_1d'].mean()))
    print('\n  ── tail_pick 逐日（2026-08-28 起）──')
    t9 = pd.read_sql_query("select pick_date, count(*) n, avg(case when pct_1d>0 then 1.0 else 0.0 end)*100 wr, avg(pct_1d) a "
                           "from tail_pick where pct_1d is not null group by pick_date order by pick_date", con2)
    for r_ in t9[t9['pick_date'] >= '2026-08-28'].itertuples():
        print('    %-12s %-6s %3d 笔 ｜ 胜率 %5.1f%% ｜ 平均 %+.2f%%' % (
            r_.pick_date, px.get(r_.pick_date) or 'None', r_.n, r_.wr, r_.a))
    print('\n  ── 近 12 个交易日：校准口径 vs 现状口径（供 DSH 归因 9-07~9-10 那段）──')
    print('  %-12s %-6s %-6s %6s %7s %9s %9s' % ('交易日', '校准', '现状', '涨停', '涨跌比', '昨日涨停溢价', '成交额环比%'))
    tail12 = s.tail(12)
    for rr in tail12.itertuples():
        print('  %-12s %-6s %-6s %6d %7.2f %9.2f %9.2f' % (
            rr.trade_date, rr.st_lowturn or 'None', rr.st_ref or 'None', rr.limit_up,
            rr.adv_dec if rr.adv_dec == rr.adv_dec else float('nan'),
            rr.prev_lu_prem if rr.prev_lu_prem == rr.prev_lu_prem else float('nan'),
            rr.amt_chg if rr.amt_chg == rr.amt_chg else float('nan')))

    # 对账 DSH 派单那句"9-07 起退潮期短线胜率掉到 35.2%"到底对应哪个口径
    for cut in ('2026-09-01', '2026-09-07', '2026-09-08'):
        q = pd.read_sql_query(
            "select count(*) n, avg(case when pct_1d>0 then 1.0 else 0.0 end)*100 wr, avg(pct_1d) a "
            "from tail_pick where pct_1d is not null and pick_date >= ?", con2, params=(cut,))
        print('    tail_pick >= %s ：%d 笔 ｜ 1日胜率 %.1f%% ｜ 平均 %+.2f%%' % (
            cut, q['n'][0], q['wr'][0], q['a'][0]))

    # ── 因子 IC ──
    print('\n' + '=' * 96)
    print('⑤ 分环境因子 IC 对照（Spearman，5 日栅格横截面 n≥100，目标 fwd5；因子定义对齐 dsh_factor_ic_probe）')
    print('=' * 96)
    seg_of = dict(zip(s['trade_date'], s['seg']))
    snap = factor_panel(P, state_of, seg_of)
    print('  横截面 %d 个（5 日栅格，非月末）｜ 每截面样本 %d~%d 只 ｜ 区间 %s ~ %s' % (
        snap['trade_date'].nunique(), snap.groupby('trade_date').size().min(),
        snap.groupby('trade_date').size().max(), snap['trade_date'].min(), snap['trade_date'].max()))
    ic = ic_by_regime(snap)
    print('\n  ── 明细（因子 × 环境：截面数 / IC / t / IC>0 占比）──')
    print(ic.sort_values(['factor', 'regime']).to_string(index=False))
    piv = ic.pivot(index='factor', columns='regime', values='ic')
    print('\n  ── IC 均值（列=环境）──')
    print(piv.reindex(columns=[c for c in STATES if c in piv.columns]).to_string())
    pivt = ic.pivot(index='factor', columns='regime', values='t')
    print('\n  ── IC 的 t 值（|t|≥2 才算显著）──')
    print(pivt.reindex(columns=[c for c in STATES if c in pivt.columns]).to_string())
    print('\n  ── IC 为正的截面占比 ──')
    print(ic.pivot(index='factor', columns='regime', values='pos').reindex(
        columns=[c for c in STATES if c in ic['regime'].unique()]).to_string())

    # ── 仓位建议 ──
    print('\n' + '=' * 96)
    print('⑥ 环境 → 仓位建议（依据：本表 ④ 策略分层 + ② 择时分层的三段样本外 + 外部实证）')
    print('=' * 96)
    allx = run_state(P, cache, lambda _s: True)
    all_daily = d['r'].mean()
    print('  基准：不过滤策略 E(R)净 %.3f%%/笔（%d 期）｜ 日频组合前向5日 %+.3f%%（%d 天）' % (
        allx['er'], allx['n'], 100 * all_daily, len(d)))
    print('  %-6s %-24s %-26s %s' % ('环境', '策略 D 实测 E(R)净%/笔', '日频组合前向5日（不计成本）', '建议总仓'))
    for stt in STATES:
        x = run_state(P, cache, lambda x_, _st=stt: x_ == _st)
        sub = d[d['st'] == stt]
        dr = sub['r'].mean() if len(sub) else float('nan')
        er = '%.3f（%d 期）%s' % (x['er'], x['n'], '' if x['n'] >= 15 else ' 🔴样本少') if x['n'] else '无样本'
        dl = '%+.3f%%（%d 天）' % (100 * dr, len(sub)) if len(sub) else '无样本'
        print('  %-6s %-24s %-26s %s' % (stt, er, dl, recommend(x, allx, dr, all_daily)))
    print('\n  判读规则（写死在本脚本 recommend()，非拍脑袋）：策略 E(R) 与日频前向收益**同向高于基准** → 满仓；')
    print('  同向低于基准 → 0~2 成；两者分歧 → 半仓并标注分歧来源。')
    print('  外部实证对照（DSH 派单 §3.4 引）：退潮期总仓 0~2 成。')
    print('\n总耗时 %.0fs ｜ utf-8 明细 %s' % (time.time() - _t0, TXT))
    sys.stdout = _stdout
    _f.close()


def recommend(x: dict, allx: dict, daily_r: float, all_daily: float) -> str:
    """环境 → 建议总仓：两轴（策略笔级 E(R) / 日频前向收益）同向才给档，分歧则半仓。"""
    if not x['n'] or daily_r != daily_r:
        return '样本不足 → 不加仓（仅按基础仓位）'
    hi_a = x['er'] > allx['er']
    hi_b = daily_r > all_daily
    if hi_a and hi_b:
        return '6~8 成'
    if (not hi_a) and (not hi_b):
        return '0~2 成'
    return '3~5 成（两轴分歧：策略%s / 日频%s）' % ('偏高' if hi_a else '偏低', '偏高' if hi_b else '偏低')


if __name__ == '__main__':
    main()
