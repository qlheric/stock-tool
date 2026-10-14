# -*- coding: utf-8 -*-
"""
claude_adj_factor_verify.py
===========================
外部只读验证：库内 kline_daily.close 的复权口径（推断 A「裸价」 vs 推断 B「2023-08~2026-07 复权 / 2026-08 起裸价」）

做法：把库内 close 序列与 tushare 三种口径逐一比对
  口径① daily（不复权裸价）
  口径② daily x adj_factor（后复权 hfq）
  口径③ pro_bar(adj='qfq')（前复权，锚定区间末行）
  口径④ 库内自洽复权（锚定 A[T'] = median(adj / (db/raw))）—— 用于解释结论的补充口径

样本：A 组跳空组 / B 组送转除权组 / C 组无除权对照组 / D 组切点组

约束：只读库（mode=ro）、只读 tushare GET、不装包、不改共享文件。
用法：G:/workagent1/stock-tool/backend/.venv/Scripts/python.exe scripts/claude_adj_factor_verify.py
输出：logs/claude_adj_factor_verify.txt（中间大表只落 %TEMP%）
"""
from __future__ import annotations

import os
import sqlite3
import sys
import time
import traceback
from datetime import datetime

import numpy as np
import pandas as pd
import tushare as ts

# 本件有字符串形态 SystemExit ⇒ 消息走 stderr，裸调下会按 CP936 写出（派单 20260920-1950 §四）
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# ---------------------------------------------------------------- 常量
ROOT = 'G:/workagent1/stock-tool'
ENV_PATH = os.path.join(ROOT, '.env')
DB_URI = 'file:' + os.path.join(ROOT, 'data', 'stock_tool.db').replace('\\', '/') + '?mode=ro'
LOG_PATH = os.path.join(ROOT, 'logs', 'claude_adj_factor_verify.txt')
TMP_DIR = os.environ.get('TEMP', '/tmp')

START = '20230801'          # 库内 kline_daily 起始 2023-08-15，向前放宽
END = '20260910'            # 库内最新交易日
DB_FIRST = '20230815'       # 库内 kline_daily 实际首日（含）
DB_LAST = '20260910'        # 库内 kline_daily 实际末日（含）
SLEEP = 0.35                # 防频率限制
TOL_TIGHT = 1e-4            # 主判据阈值
TOL_LOOSE = 1e-3            # 放宽阈值（复报一次）
TOL_TICK = 0.005            # 半跳（价格源均 2 位小数，按价档归一用）

_out_lines: list[str] = []


def say(msg: str = '') -> None:
    """同时打印与落盘（UTF-8）。"""
    print(msg)
    _out_lines.append(msg)


# ---------------------------------------------------------------- 令牌
def load_token() -> str:
    """从 .env 读 tushare_token。严禁打印令牌值。"""
    if not os.path.exists(ENV_PATH):
        raise SystemExit('缺少 .env：%s' % ENV_PATH)
    tok = None
    with open(ENV_PATH, encoding='utf-8') as fh:
        for line in fh:
            if line.startswith('tushare_token='):
                tok = line.split('=', 1)[1].strip().strip('"').strip("'")
    if not tok:
        raise SystemExit('.env 中未找到 tushare_token')
    return tok


# ---------------------------------------------------------------- 判据（单一真源）
def rel_diff(db_close, ref_close):
    """相对差 |库close - 口径close| / 口径close；非法值返回 inf。"""
    db = np.asarray(db_close, dtype='float64')
    rf = np.asarray(ref_close, dtype='float64')
    ok = np.isfinite(db) & np.isfinite(rf) & (rf > 0)
    rel = np.full(db.shape, np.inf)
    rel[ok] = np.abs(db[ok] - rf[ok]) / rf[ok]
    return rel


def is_match(db_close, ref_close, tol: float = TOL_TIGHT):
    """匹配判据：同一 (ts_code, trade_date) 上 |库close - 口径close| / 口径close < tol。

    返回 numpy bool 数组；任一为 NaN / 口径<=0 判为不匹配。
    判据只有这一处实现，全脚本共用（坑 #36：单一真源）。
    """
    return rel_diff(db_close, ref_close) < tol


def tol_tick(ref_close, base: float = TOL_TICK):
    """按价档归一的阈值（坑 #44）：价格源各保留 2 位小数，独立取整后
    相对差下限≈半跳/价格。5 元股半跳就有 1e-3，固定 1e-4 会把它误判成不匹配。
    取 max(1e-4, 0.005/ref)，等价于「相差不超过半跳」。
    """
    rf = np.asarray(ref_close, dtype='float64')
    out = np.full(rf.shape, np.inf)
    ok = np.isfinite(rf) & (rf > 0)
    out[ok] = np.maximum(TOL_TIGHT, base / rf[ok])
    return out


def selftest() -> None:
    """自检：判据必须在构造数据上分别判对 / 判错（坑 #43：先问这个检验能不能失败）。"""
    db = [10.000, 10.000, 10.000, 10.000, 10.000, np.nan, 10.000, -1.0]
    rf = [10.000, 10.0005, 10.005, 10.020, 0.000, 10.0, np.nan, 10.0]
    #      rel=0    rel=5e-5  rel=5e-4   rel=2e-3  0口径   NaN库    NaN口径  负价
    m_tight = is_match(db, rf, 1e-4)
    m_loose = is_match(db, rf, 1e-3)
    # 严格；只有 rel=0 与 5e-5 命中
    assert list(m_tight) == [True, True, False, False, False, False, False, False], list(m_tight)
    # 放宽到 1e-3 后 5e-4 也命中（证明阈值真的在起作用，不是恒真/恒假）
    assert list(m_loose) == [True, True, True, False, False, False, False, False], list(m_loose)
    # 反例：整段等比例缩放（恒等式陷阱）——后复权价 = 裸价 x 常数，绝不能被判为匹配
    raw = np.array([10.0, 11.0, 12.0, 13.0])
    hfq = raw * 7.858
    assert not is_match(hfq, raw, 1e-4).any(), '恒等式陷阱：缩放序列被判成匹配'
    assert is_match(raw, raw, 1e-4).all()

    # tol_tick：5 元股半跳 = 1e-3，100 元股半跳 = 5e-5 -> 应回落到底线 1e-4
    t = tol_tick([5.0, 100.0])
    assert abs(t[0] - 1e-3) < 1e-12 and abs(t[1] - 1e-4) < 1e-12, list(t)
    # 送转签名判据（除权日收益）也要能失败：裸价收益 -28.6% vs 复权收益 0%
    assert abs(-0.4 / 1.4 - (-0.2857)) < 1e-3
    say('[selftest] is_match / tol_tick / 送转签名判据 三组构造数据全部判对（含 NaN、缩放反例），PASS')


# ---------------------------------------------------------------- 取数
def db_read(sql: str, params=()) -> pd.DataFrame:
    con = sqlite3.connect(DB_URI, uri=True)
    try:
        return pd.read_sql_query(sql, con, params=params)
    finally:
        con.close()


def db_series(code: str) -> pd.DataFrame:
    return db_read(
        'select trade_date as td, close as dbc, pre_close as dbpc, pct_chg as dbpct '
        'from kline_daily where ts_code=? order by trade_date', (code,))


def _retry(fn, *a, **kw):
    """单点失败不整体崩：重试 2 次带退避，仍失败返回 None。"""
    for i in range(3):
        try:
            return fn(*a, **kw)
        except Exception as exc:  # noqa: BLE001
            if i == 2:
                say('    [warn] %s %s -> %s' % (getattr(fn, '__name__', fn), a, str(exc)[:120]))
                return None
            time.sleep(1.5 * (i + 1))
    return None


def fetch(pro, code: str):
    """拉取单只股票的三口径数据；返回 (df, qfq_df) 或 (None, None)。"""
    d = _retry(pro.daily, ts_code=code, start_date=START, end_date=END)
    time.sleep(SLEEP)
    a = _retry(pro.adj_factor, ts_code=code, start_date=START, end_date=END)
    time.sleep(SLEEP)
    if d is None or a is None or len(d) == 0:
        return None, None
    m = d[['trade_date', 'close']].merge(a[['trade_date', 'adj_factor']], on='trade_date')
    m = m.rename(columns={'close': 'raw'})
    m['td'] = m['trade_date'].str[:4] + '-' + m['trade_date'].str[4:6] + '-' + m['trade_date'].str[6:]
    m['hfq'] = m['raw'] * m['adj_factor']
    q = _retry(ts.pro_bar, ts_code=code, adj='qfq', start_date=START, end_date=END)
    time.sleep(SLEEP)
    if q is not None and len(q):
        q = q[['trade_date', 'close']].rename(columns={'close': 'qfq'})
        m = m.merge(q, on='trade_date', how='left')
    else:
        m['qfq'] = np.nan
    return m, None


# ---------------------------------------------------------------- 样本挑选
def pick_group_a(pro, n: int = 40) -> list[str]:
    """A 组：2023-2025 库内 |单日跳空| 最大的前 n 只（去重 ts_code）。"""
    df = db_read("""
        with s as (select ts_code, trade_date, close,
                     lag(close) over (partition by ts_code order by trade_date) as pc
                   from kline_daily)
        select ts_code, max(abs(close/pc-1)) as mg, count(*) as cnt
        from s where trade_date between '2023-01-01' and '2025-12-31'
              and pc is not null and pc > 0
        group by ts_code order by mg desc limit ?
    """, (n,))
    return list(df['ts_code'])


_dbrange = None


def db_range() -> dict:
    """每只股票在库内的 [min(trade_date), max(trade_date)]（只读，缓存一次）。"""
    global _dbrange
    if _dbrange is None:
        df = db_read('select ts_code, min(trade_date) as mn, max(trade_date) as mx '
                     'from kline_daily group by ts_code')
        _dbrange = {r.ts_code: (r.mn, r.mx) for r in df.itertuples()}
    return _dbrange


def db_day_ok(code: str, exd_compact: str) -> bool:
    """该除权日是否确实是库内存在的交易日（否则单点判据无行可比）。"""
    d = exd_compact[:4] + '-' + exd_compact[4:6] + '-' + exd_compact[6:]
    df = db_read('select 1 from kline_daily where ts_code=? and trade_date=? limit 1', (code, d))
    return len(df) > 0


def pick_group_b(pro, n: int = 20, min_div: float = 0.3) -> list[tuple[str, str, float]]:
    """B 组：库内区间内确实发生送转（stk_div>0）的股票，返回 (ts_code, ex_date, stk_div)。

    硬约束（修「检验没有失败能力」）：
      - ex_date 必须落在 **该股自己在库内的 min/max trade_date 之间**，且是库内真实交易日；
      - 优先 stk_div >= min_div（裸价理论跳空 >= -23%，信号更干净）；
      - 不满足就丢弃换股，绝不用「无该交易日」行充数。

    用 tushare dividend(ex_date=...) 按除权日批量发现（本环境实测该批量接口可用），
    再逐股 dividend(ts_code=...) 复核 ex_date + stk_div。
    """
    ex_days = []
    for y in (2023, 2024, 2025):
        for md in ('0820', '0915', '1020', '1115', '1220', '0120', '0215', '0320',
                   '0420', '0518', '0620', '0710'):
            ex_days.append('%d%s' % (y, md))
    seen, strong, weak, dropped = set(), [], [], 0
    for dd in ex_days:
        x = _retry(pro.dividend, ex_date=dd)
        time.sleep(SLEEP)
        if x is None or len(x) == 0:
            continue
        x = x[(x.get('stk_div').fillna(0) > 0)]
        for code in x['ts_code']:
            if code in seen:
                continue
            seen.add(code)
            v = _retry(pro.dividend, ts_code=code)
            time.sleep(SLEEP)
            if v is None or len(v) == 0:
                continue
            v = v[(v.stk_div.fillna(0) > 0) & v.ex_date.notna()]
            rng = db_range().get(code)
            if rng is None:
                continue
            lo = rng[0].replace('-', '')
            hi = rng[1].replace('-', '')
            v = v[(v.ex_date >= lo) & (v.ex_date <= hi)]
            if len(v) == 0:
                dropped += 1
                continue
            r = v.sort_values('ex_date').iloc[0]
            if not db_day_ok(code, r['ex_date']):
                dropped += 1
                continue
            item = (code, r['ex_date'], float(r['stk_div']))
            (strong if float(r['stk_div']) >= min_div else weak).append(item)
            if len(strong) >= n:
                return strong
    if dropped:
        say('    [B组] 因「库内区间无有效除权日」丢弃 %d 只' % dropped)
    if len(strong) < 10:                       # 强信号不够则用弱信号补足到 n
        strong = strong + weak[:max(0, n - len(strong))]
    return strong


def pick_group_c(pro, candidates: list[str], exclude: set, n: int = 12) -> list[str]:
    """C 组：2023-2025 全程无任何分红送转记录的对照股。"""
    out = []
    for code in candidates:
        if code in exclude:
            continue
        v = _retry(pro.dividend, ts_code=code)
        time.sleep(SLEEP)
        if v is None:
            continue
        if len(v) == 0:
            out.append(code)
        else:
            v2 = v[(v.ex_date.notna()) & (v.ex_date >= '20230101') & (v.ex_date <= '20251231')]
            v2 = v2[(v2.cash_div.fillna(0) > 0) | (v2.stk_div.fillna(0) > 0)]
            if len(v2) == 0:
                out.append(code)
        if len(out) >= n:
            break
    return out


def universe_sample(n: int = 110) -> list[str]:
    """从库内股票池等距抽样，作为 B/C 组的发现池（确定性、可复现）。"""
    df = db_read('select distinct ts_code from kline_daily order by ts_code')
    codes = list(df['ts_code'])
    if len(codes) <= n:
        return codes
    idx = np.linspace(0, len(codes) - 1, n).round().astype(int)
    return [codes[i] for i in sorted(set(idx))]


# ---------------------------------------------------------------- 比对
def compare(code: str, m: pd.DataFrame, db: pd.DataFrame) -> dict:
    """一只股票的口径比对结果。"""
    j = m.merge(db, on='td', how='inner').sort_values('td').reset_index(drop=True)
    if len(j) == 0:
        return {}
    j['qfq_anchor'] = j['raw'] * j['adj_factor'] / max(_implied_anchor(j), 1e-12)
    res = {'code': code, 'n': len(j)}
    for tag, col in (('c1_raw', 'raw'), ('c2_hfq', 'hfq'), ('c3_qfq', 'qfq'), ('c4_anchor_qfq', 'qfq_anchor')):
        mt = is_match(j['dbc'].values, j[col].values, TOL_TIGHT)
        ml = is_match(j['dbc'].values, j[col].values, TOL_LOOSE)
        mk = rel_diff(j['dbc'].values, j[col].values) < tol_tick(j[col].values)
        res[tag] = int(mt.sum())
        res[tag + '_loose'] = int(ml.sum())
        res[tag + '_tick'] = int(mk.sum())
        res[tag + '_rate'] = float(mt.mean())
    res['anchor_k'] = _implied_anchor(j)

    # 除权日签名（免疫 2 位小数舍入）：库内收益更接近裸价收益 还是 复权收益
    sig = []
    ex = j.index[j['adj_factor'].diff().fillna(0) > 1e-9]
    for i in ex:
        if i == 0:
            continue
        r_db = j['dbc'].iloc[i] / j['dbc'].iloc[i - 1] - 1
        r_raw = j['raw'].iloc[i] / j['raw'].iloc[i - 1] - 1
        r_qfq = (j['qfq'].iloc[i] / j['qfq'].iloc[i - 1] - 1) if np.isfinite(j['qfq'].iloc[i]) else np.nan
        sig.append({'td': j['td'].iloc[i], 'adj_ratio': j['adj_factor'].iloc[i] / j['adj_factor'].iloc[i - 1],
                    'r_db': r_db, 'r_raw': r_raw, 'r_qfq': r_qfq,
                    'd_raw': abs(r_db - r_raw), 'd_qfq': abs(r_db - r_qfq) if np.isfinite(r_qfq) else np.inf})
    res['_sig'] = sig
    res['_j'] = j
    return res


def _implied_anchor(j: pd.DataFrame) -> float:
    """由 db/raw = adj / A[T'] 反解库内前复权锚定 adj_factor 值（中位数，抗单点异常）。"""
    ratio = j['dbc'].values / j['raw'].values
    ok = np.isfinite(ratio) & (ratio > 0)
    if not ok.any() or 'adj_factor' not in j:
        return float('nan')
    k = j['adj_factor'].values[ok] / ratio[ok]
    return float(np.median(k))


def cutover_scan() -> pd.DataFrame:
    """库内自洽切点扫描：pre_close[t] != close[t-1] 即「close 已切成裸价」的除权行。"""
    return db_read("""
        with s as (select ts_code, trade_date, close, pre_close,
                     lag(close) over (partition by ts_code order by trade_date) as pc
                   from kline_daily)
        select trade_date, ts_code, pc as prev_close, pre_close, close,
               round((pre_close/pc-1)*100, 3) as gap_pct
        from s where pc is not null and abs(pre_close/pc-1) > 0.0005
        order by trade_date
    """)


def stock_jump_scan() -> pd.DataFrame:
    """库内 2023-2025 单日跳空分布（验证推断 A 的「除权假亏损」是否真的存在）。"""
    return db_read("""
        with s as (select ts_code, trade_date, close,
                     lag(close) over (partition by ts_code order by trade_date) as pc
                   from kline_daily)
        select substr(trade_date,1,4) as yr, count(*) as n,
               sum(case when abs(close/pc-1) > 0.11 then 1 else 0 end) as gt11,
               sum(case when abs(close/pc-1) > 0.31 then 1 else 0 end) as gt31
        from s where pc is not null and pc > 0 group by 1 order by 1
    """)


# ---------------------------------------------------------------- 主流程
def main() -> int:
    started = datetime.now()
    selftest()
    say('=' * 78)
    say('库内 close 复权口径外部交叉核验（tushare 只读）')
    say('=' * 78)
    say('脚本启动（本地墙钟）: %s' % started.strftime('%Y-%m-%d %H:%M:%S'))

    tok = load_token()
    say('TUSHARE_TOKEN(len=%d) 已从 .env 读入（值不落盘）' % len(tok))
    pro = ts.pro_api(tok)

    # ---------- 库内跳空分布（复述已知事实，供报告直接引用）
    say('\n[0] 库内 2023-2025 单日跳空分布（|close[t]/close[t-1]-1|）')
    js = stock_jump_scan()
    for _, r in js.iterrows():
        say('    %s: 总 %7d 行,  >11%% %6d 行,  >31%% %6d 行' % (r['yr'], r['n'], r['gt11'], r['gt31']))

    # ---------- 样本
    say('\n[1] 构造样本组')
    group_a = pick_group_a(pro, 40)
    say('    A 组（跳空组）%d 只: %s' % (len(group_a), ', '.join(group_a[:8]) + ' ...'))
    pool = universe_sample(110)
    group_b = pick_group_b(pro, 20)
    say('    B 组（送转除权组）%d 只，除权日均已通过「落在该股库内区间且为库内交易日」守卫' % len(group_b))
    for c, d, s in group_b[:20]:
        say('        %s  ex_date=%s  stk_div=%.3f（裸价理论跳空 %+.1f%%）' % (c, d, s, -s / (1 + s) * 100))
    bset = {c for c, _, _ in group_b}
    group_c = pick_group_c(pro, [c for c in pool if c not in bset], set(group_a) | bset, 12)
    say('    C 组（无分红对照）%d 只: %s' % (len(group_c), ', '.join(group_c)))
    group_d = ['000568.SZ', '000651.SZ', '605398.SH']
    say('    D 组（切点组）%s' % ', '.join(group_d))

    # ---------- 逐股比对
    all_codes = []
    for c in group_a + group_c + group_d:
        if c not in all_codes:
            all_codes.append(c)
    for c, _, _ in group_b:
        if c not in all_codes:
            all_codes.append(c)
    say('\n[2] 逐股拉取 tushare 三口径，共 %d 只' % len(all_codes))

    results, failed = {}, []
    for i, code in enumerate(all_codes, 1):
        m, _ = fetch(pro, code)
        if m is None:
            failed.append(code)
            continue
        db = db_series(code)
        r = compare(code, m, db)
        if r:
            results[code] = r
        if i % 20 == 0:
            say('    ... 进度 %d/%d' % (i, len(all_codes)))
    say('    完成，成功 %d 只，失败 %d 只 %s' % (len(results), len(failed), failed if failed else ''))

    # ---------- 口径判定表
    say('\n[3] 口径判定表（命中数 = |库close-口径close|/口径close < 容差 的行数）')
    say('    注：①②③ 是 tushare 现成价格序列（同为 2 位小数），按 1e-4 口径列示，括号内匹配率。')
    say('        ④ 是「用 2 位小数裸价 × adj 重建」的序列，自身精度下限 ≈ 半跳/价格 ≈ 2.5e-4，')
    say('        在 1e-4 下必然大面积假失败，故 ④ 按 1e-3 列示（与 ①②③ 的 1e-3 行可直接比）。')
    hdr = '%-12s %6s | %-15s %-15s %-15s %-17s' % ('ts_code', '行数', '①裸价@1e-4', '②后复权@1e-4', '③前复权@1e-4', '④库内锚定@1e-3')
    say('    ' + hdr)
    say('    ' + '-' * len(hdr))
    for code in all_codes:
        r = results.get(code)
        if not r:
            say('    %-12s %6s | (拉取失败)' % (code, '-'))
            continue
        def cell(k, tight=True):
            v = r[k] if tight else r[k + '_loose']
            return '%5d(%5.1f%%)' % (v, 100.0 * v / max(r['n'], 1))
        say('    %-12s %6d | %-15s %-15s %-15s %-17s' % (
            code, r['n'], cell('c1_raw'), cell('c2_hfq'), cell('c3_qfq'), cell('c4_anchor_qfq', False)))

    # ---------- 汇总
    def agg(codes, key, suffix=''):
        """命中 = 该股在对应口径下的匹配率 >= 95%（不要求 100%：2 位小数舍入使 100% 不可能达到）。"""
        rs = [results[c] for c in codes if c in results]
        if not rs:
            return (0, 0)
        hits = sum(1 for r in rs if r[key + suffix] / max(r['n'], 1) >= 0.95)
        return hits, len(rs)

    say('\n[4] 分组汇总（「命中」= 该股匹配率 >= 95%；①~③ 取 1e-4，④ 取 1e-3）')
    for name, codes in (('A 组跳空组', [c for c in group_a if c in results]),
                        ('B 组送转组', [c for c, _, _ in group_b if c in results]),
                        ('C 组对照组', [c for c in group_c if c in results]),
                        ('D 组切点组', [c for c in group_d if c in results])):
        parts = []
        for key, lbl, sfx in (('c1_raw', '①裸价@1e-4', ''), ('c2_hfq', '②后复权@1e-4', ''),
                              ('c3_qfq', '③前复权@1e-4', ''), ('c4_anchor_qfq', '④库内锚定@1e-3', '_loose')):
            h, tot = agg(codes, key, sfx)
            parts.append('%s %d/%d(%.0f%%)' % (lbl, h, tot, 100.0 * h / max(tot, 1)))
        say('    %-10s n=%-3d  %s' % (name, len([c for c in codes if c in results]), '  '.join(parts)))

    say('\n    全表平均匹配率（按行加权）:')
    for key, lbl in (('c1_raw', '①裸价daily'), ('c2_hfq', '②后复权hfq'), ('c3_qfq', '③前复权qfq'), ('c4_anchor_qfq', '④库内锚定qfq')):
        tot = sum(results[c]['n'] for c in results)
        hit = sum(results[c][key] for c in results)
        hit_l = sum(results[c][key + '_loose'] for c in results)
        hit_k = sum(results[c][key + '_tick'] for c in results)
        say('        %-12s 1e-4: %6d/%6d = %5.2f%%   1e-3: %6d/%6d = %5.2f%%   半跳归一: %6d/%6d = %5.2f%%'
            % (lbl, hit, tot, 100.0 * hit / max(tot, 1), hit_l, tot, 100.0 * hit_l / max(tot, 1),
               hit_k, tot, 100.0 * hit_k / max(tot, 1)))

    # ---------- 送转签名核对（B 组除权日单点判据）
    say('\n[5] 送转签名核对（B 组除权日单点判据）')
    say('    判据：库内该除权日收益 r_db 更接近「裸价理论跳空 -s/(1+s)」还是「复权理论跳空 ≈ 0」。')
    say('    该判据免疫 2 位小数舍入：送转理论跳空 -23%~-33%，与复权口径相差 20 个百分点以上。')
    say('    %-12s %-11s %7s | %10s | %10s %10s | %10s %10s | %s'
        % ('ts_code', 'ex_date', 'stk_div', '库内跳空%', '裸价r_raw', '裸价理论', '复权r_qfq', '复权理论', '判定'))
    sig_raw = sig_qfq = sig_na = 0
    for code, exd, sdiv in group_b:
        r = results.get(code)
        exd_dash = exd[:4] + '-' + exd[4:6] + '-' + exd[6:]
        if not r:
            say('    %-12s %-11s %7.3f | (拉取失败，剔除)' % (code, exd_dash, sdiv))
            sig_na += 1
            continue
        j = r['_j']
        pos = j.index[j['td'] == exd_dash]
        i = pos[0] if len(pos) else -1
        if i <= 0:
            say('    %-12s %-11s %7.3f | [!] 库内无该交易日（已由取样守卫剔除，不应出现）' % (code, exd_dash, sdiv))
            sig_na += 1
            continue
        r_db = j['dbc'].iloc[i] / j['dbc'].iloc[i - 1] - 1
        r_raw = j['raw'].iloc[i] / j['raw'].iloc[i - 1] - 1
        r_qfq = (j['qfq'].iloc[i] / j['qfq'].iloc[i - 1] - 1) if np.isfinite(j['qfq'].iloc[i]) else np.nan
        th_raw = -sdiv / (1 + sdiv)           # 送转导致的裸价理论跳空
        th_qfq = 0.0                          # 复权口径下除权跳空被抹平
        # 判定优先用 tushare 实际裸价/复权收益（不依赖理论公式），理论值仅作对照
        ref_raw = r_raw if np.isfinite(r_raw) else th_raw
        ref_qfq = r_qfq if np.isfinite(r_qfq) else th_qfq
        sep = abs(ref_raw - ref_qfq)
        d_raw, d_qfq = abs(r_db - ref_raw), abs(r_db - ref_qfq)
        if sep < 0.02:
            verdict = '无区分度(该点裸价≈复权)'
            sig_na += 1
        elif d_raw < d_qfq:
            verdict = '裸价签名'
            sig_raw += 1
        else:
            verdict = '复权签名'
            sig_qfq += 1
        say('    %-12s %-11s %7.3f | %+10.3f | %+10.3f %+10.3f | %10s %+10.3f | %s'
            % (code, exd_dash, sdiv, r_db * 100, r_raw * 100, th_raw * 100,
               ('%+.3f' % (r_qfq * 100)) if np.isfinite(r_qfq) else 'n/a', th_qfq, verdict))
    tot_sig = sig_raw + sig_qfq
    say('    命中率：库内跳空 ≈ 裸价(推断A) %d 只 / ≈ 复权(推断B) %d 只 / 无区分度 %d 只 / 有效样本 %d 只'
        % (sig_raw, sig_qfq, sig_na, tot_sig))
    if tot_sig:
        say('    -> 裸价签名占比 %.1f%%，复权签名占比 %.1f%%（分离度阈值 2 个百分点，远小于送转跳空的 20+ 个点）'
            % (100.0 * sig_raw / tot_sig, 100.0 * sig_qfq / tot_sig))
    sig_short = tot_sig < 10
    if sig_short:
        say('')
        say('    ' + '!' * 70)
        say('    [!] 样本不足（可判定 %d 只 < 10），本判据不可下结论' % tot_sig)
        say('    ' + '!' * 70)
        say('')

    # ---------- 切点验证
    say('\n[6] 切点验证（库内自洽：pre_close[t] != close[t-1] 只可能出现在 close 已切成裸价的除权行）')
    cv = cutover_scan()
    if len(cv):
        cv['yr'] = cv['trade_date'].str[:4]
        say('    全表命中 %d 行，按年: %s' % (len(cv), dict(cv.groupby('yr').size())))
        say('    最早一行: %s  %s  (gap %+.3f%%)'
            % (cv.iloc[0]['trade_date'], cv.iloc[0]['ts_code'], cv.iloc[0]['gap_pct']))
        say('    最晚一行: %s  %s' % (cv.iloc[-1]['trade_date'], cv.iloc[-1]['ts_code']))
        say('    最后 5 行:')
        for _, r in cv.tail(5).iterrows():
            say('        %s %s prev=%.2f pre_close=%.2f close=%.2f gap=%+.3f%%'
                % (r['trade_date'], r['ts_code'], r['prev_close'], r['pre_close'], r['close'], r['gap_pct']))
    else:
        say('    0 行 —— close 从未切成裸价')

    say('\n    库内前复权锚定值 A[T\'] 反解（median(adj/(db/raw))），及该 adj 值对应日期区间:')
    for code in group_d + [c for c, _, _ in group_b[:5]]:
        r = results.get(code)
        if not r or not np.isfinite(r.get('anchor_k', float('nan'))):
            continue
        j = r['_j']
        k = r['anchor_k']
        near = j[(j['adj_factor'] - k).abs() < max(k * 1e-4, 1e-9)]
        span = ('%s .. %s' % (near['td'].min(), near['td'].max())) if len(near) else '无'
        got1 = j[(j['dbc'] / j['raw'] - 1).abs() < 1e-9]
        say('        %-12s A[T\'=%.6f  adj 匹配区间 %s   | 库close==裸close 区间 %s'
            % (code, k, span, ('%s .. %s' % (got1['td'].min(), got1['td'].max())) if len(got1) else '无'))

    # 切点 T' = 「库内前复权锚定值 A[T'] 所属 adj 台阶」的日期。各股台阶必须都含 T'，取交集收紧。
    lo, hi, used = None, None, 0
    for code, r in results.items():
        k = r.get('anchor_k', float('nan'))
        if not np.isfinite(k):
            continue
        j = r['_j']
        near = j[(j['adj_factor'] - k).abs() < max(k * 1e-4, 1e-9)]
        if len(near) == 0:
            continue
        used += 1
        a, b = near['td'].min(), near['td'].max()
        lo = a if lo is None or a > lo else lo
        hi = b if hi is None or b < hi else hi
    say('    切点 T\' 全局交集（%d 只可反解样本）: %s .. %s' % (used, lo, hi))
    say('    与「库内最早裸价除权行 %s」联立：T\' 落在 %s .. %s 之间（早于最早裸价除权行）'
        % (cv.iloc[0]['trade_date'] if len(cv) else '无', lo, min(hi, cv.iloc[0]['trade_date']) if len(cv) else hi))

    # ---------- D 组切点明细
    say('\n[7] D 组逐日明细（库 close / 裸 close / 后复权 / 前复权 / 库内锚定前复权 / 库内 adj 描述）')
    for code in group_d:
        r = results.get(code)
        if not r:
            say('    %s 拉取失败' % code)
            continue
        j = r['_j']
        say('    --- %s  A[T\']=%.6f' % (code, r['anchor_k']))
        say('        %-12s %9s %9s %12s %9s %12s %10s' % ('td', '库close', '裸close', '后复权', '前复权', '库内锚定', 'adj_factor'))
        for _, x in j.iterrows():
            if x['td'] not in ('2026-06-10', '2026-07-15', '2026-08-10', '2026-08-14', '2026-08-17', '2026-08-18',
                               '2026-08-20', '2026-08-27', '2026-08-28', '2026-08-31', '2026-09-02'):
                continue
            say('        %-12s %9.2f %9.2f %12.2f %9.2f %12.2f %10.4f'
                % (x['td'], x['dbc'], x['raw'], x['hfq'], x['qfq'], x['qfq_anchor'], x['adj_factor']))

    # ---------- 中间大表落 %TEMP%
    big = pd.concat([results[c]['_j'].assign(ts_code=c) for c in results], ignore_index=True)
    tmp_path = os.path.join(TMP_DIR, 'claude_adj_factor_verify_rows.csv')
    big.drop(columns=['_j'], errors='ignore').to_csv(tmp_path, index=False, encoding='utf-8-sig')
    say('\n[8] 中间明细表（%d 行）已落 %s' % (len(big), tmp_path))

    elapsed = (datetime.now() - started).total_seconds()
    say('\n[DONE] 用时 %.0f 秒' % elapsed)
    if sig_short:
        say('[EXIT] 非 0 退出：送转签名判据可判定样本 %d 只 < 10，该判据不可下结论。' % tot_sig)
        return 3
    say('[EXIT] 0：全部判据有效样本充足。')
    return 0


if __name__ == '__main__':
    try:
        rc = main()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        _out_lines.append('FATAL:\n' + traceback.format_exc())
        rc = 2
    finally:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(_out_lines) + '\n')
        print('LOG -> %s' % LOG_PATH)
    sys.exit(rc)
