# -*- coding: utf-8 -*-
"""情绪代理序列 v1（DSH 派单 20260910-2335 §3.4）

🔴 **2026-09-19 状态：本件已退役（仅留作复现），下游不再读它的产物** ——
   原唯一读者 `scripts/claude_regime_calibration.py` 已改为**默认生产库直读**（链 B 口径，与闸门同源），
   需要复现旧结果时才用 `--csv` 回退（且新自检会如实报「口径与生产库不一致」）。另：
   ① **`limit_up` 口径与生产库不一致**（件⑩ 全窗实测）：本件在 `stock` 池里剔了「**当前名含 ST**」的标的，
      而 ST 限幅 5% 本就进不了 `pct_chg>=9.8` 门槛 ⇒ 该过滤只剔掉了「今天戴帽、历史当日并非 ST」的合法涨停
      ⇒ **745/746 个交易日的 limit_up 比生产库口径偏低 2~5 家**（锚点日 2026-09-10：本件 34 / 生产库 38）。
   ② **2026-09-08 一行的 adv/dec 是残行**（本件 296+68，库内 3256+1863），成因未定，未回填。
   ⇒ 凡要「与闸门同源」的情绪态，一律用 `claude_regime_calibration.py`（默认 DB 模式），**不要再读本件产物**。

在已交付的 `scripts/emotion_proxy_v0.py`（单日、4 条序列）基础上补齐 **6 条全历史序列**，
补 `emotion_daily` 只有 29 行（2026-08-03 起）的缺口。零网络、只读生产库、可全量回放。

── 数据源与字段 ──
  kline_daily: ts_code / trade_date / high / close / pre_close / pct_chg / amount（3,986,866 行，746 交易日）
  stock_basic: name（判 ST）/ list_date（剔上市首日，首日无涨跌幅限制会污染涨停统计）
  emotion_daily + zb_pool: **仅用于交叠期（2026-08-03 起）对账验证**，不参与序列构建

── 池子口径（两条互不可混，写清）──
  breadth 池 = 剔北交所 .BJ               → 用于 涨跌家数比 / 成交额环比（与行情软件"全市场"口径一致）
  stock   池 = 剔北交所 .BJ 且 剔 ST      → 用于 涨停/跌停/连板/炸板/溢价（ST 限幅 5%，混入会算错）
  上市首日  = trade_date == stock_basic.list_date → 从 涨停/跌停/连板/炸板 中剔除（首日无涨跌幅限制）

── 6 条序列（全部由 pct_chg / close / pre_close / high / amount 推导）──
  1) limit_up / limit_down     涨停家数、跌停家数（分板阈值：主板 ±9.8%、创业板/科创板 ±19.5%）
  2) max_height                最高连板高度（同股连续涨停的最大连续天数）
  3) break_rate                炸板率 = 炸板家数 / 触板家数
                               触板 = high ≥ 涨停价；涨停价 = round(pre_close × (1+阈值/100), 2)
                               炸板 = 触板 且 收盘未封（close < 涨停价）
  4) prev_lu_n / prev_lu_prem  昨日涨停家数、昨日涨停股次日的平均涨跌幅（= 连板/溢价效应）
  5) adv_dec                   涨跌家数比 = 上涨家数 / 下跌家数
  6) amt_chg                   全A成交额环比 = 今日 / 上一交易日 − 1

── 已知口径天花板（不做隐藏）──
  · adj_factor 全为 1.0（实测 3,986,866/3,986,866，见 claude_shortline_core 注释）→ pre_close 为原始价，
    涨停价可由 pre_close 直接推；**除权日** pre_close 若与昨收不等，炸板判定会个别失真。
  · ST 按**当前名**判定（历史某日戴帽/摘帽无法还原）→ 涨停家数存在少量口径噪声。
  · 北交所三源均无日K，只能整体排除（团队高频坑 #9）。

运行（Windows cmd）：
    cd G:\\workagent1\\stock-tool
    backend\\.venv\\Scripts\\python.exe scripts\\claude_emotion_proxy_v1.py

产物：logs/claude_emotion_proxy_v1.csv（utf-8，供 claude_regime_calibration.py 复用，避免二次扫 400 万行）
"""
from __future__ import annotations

import os
import sys
import time

sys.stdout.reconfigure(encoding='utf-8')

import numpy as np
import pandas as pd

DB = 'file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro'
OUT = r'G:\workagent1\stock-tool\logs\claude_emotion_proxy_v1.csv'
ANCHOR = '2026-09-10'          # v0 锚点日（v1 必须复现 v0 的数字：涨停 34 / 跌停 13 / 涨跌比 0.21 / 成交额环比 −11.48%）

LIMIT_MAIN, LIMIT_STAR = 9.8, 19.5
STAR = ('300', '301', '688')


def build() -> pd.DataFrame:
    t0 = time.time()
    con = __import__('sqlite3').connect(DB, uri=True)
    basic = pd.read_sql_query("select ts_code,name,list_date from stock_basic", con)
    k = pd.read_sql_query(
        "select ts_code,trade_date,high,close,pre_close,pct_chg,amount from kline_daily "
        "order by ts_code,trade_date", con)
    con.close()
    print('[1/4] 读取完成 %.1fs ｜ kline %d 行 × %d 股 ｜ %s ~ %s' % (
        time.time() - t0, len(k), k['ts_code'].nunique(),
        k['trade_date'].min(), k['trade_date'].max()))

    k = k.merge(basic, on='ts_code', how='left')
    k['is_bj'] = k['ts_code'].str.endswith('.BJ')
    k['is_st'] = k['name'].str.contains('ST', case=False, na=False)
    k = k[~k['is_bj']].copy()                                       # ✅ 北交所必须排除（高频坑 #9）
    # ⚠️ 缺口：stock_basic.list_date **全表为空**（5561/5561），无法按真实上市日剔首日。
    #    退而求其次：用"该股在 kline 里首次出现且非全样本首日"作近似首日（IPO 当日无涨跌幅限制，会污染涨停统计）。
    k['is_ipo_day'] = (k.groupby('ts_code', sort=False).cumcount() == 0) & \
                      (k['trade_date'] > k['trade_date'].min())
    print('[1/4] 剔北交所后 %d 行 ｜ 剔 ST %d 行 ｜ 近似首日 %d 行（list_date 全空，见脚本注释缺口）' % (
        len(k), int(k['is_st'].sum()), int(k['is_ipo_day'].sum())))

    lim = np.where(k['ts_code'].str.startswith(STAR), LIMIT_STAR, LIMIT_MAIN)
    k['lim'] = lim
    stock = ~k['is_st'] & ~k['is_ipo_day']                          # 个股级序列用池
    k['lu'] = stock & (k['pct_chg'] >= k['lim'])
    k['ld'] = stock & (k['pct_chg'] <= -k['lim'])
    k['limit_price'] = (k['pre_close'] * (1 + k['lim'] / 100)).round(2)
    k['touched'] = stock & (k['high'] >= k['limit_price'] - 1e-9)
    k['broken'] = k['touched'] & ~k['lu']                           # 炸板 = 触板未封

    # 最高连板高度：同股内连续涨停的游程（换股 / 断板都重新计段）
    tv = k['trade_date'].to_numpy()
    cv = k['ts_code'].to_numpy()
    lu = k['lu'].to_numpy()
    brk = np.r_[True, (cv[1:] != cv[:-1]) | ~lu[1:]]
    k['streak'] = pd.Series(lu).groupby(np.cumsum(brk)).cumsum().to_numpy()
    k['prev_lu'] = k.groupby('ts_code', sort=False)['lu'].shift(1).fillna(False)  # 昨日是否涨停

    print('[2/4] 派生完成 %.1fs ｜ 开始按日聚合' % (time.time() - t0))
    g = k.groupby('trade_date')
    out = pd.DataFrame({
        'n_stock': g.size(),
        'limit_up': g['lu'].sum(),
        'limit_down': g['ld'].sum(),
        'max_height': g['streak'].max(),
        'touch_cnt': g['touched'].sum(),
        'broken_cnt': g['broken'].sum(),
        'adv': g['pct_chg'].apply(lambda s: (s > 0).sum()),
        'dec': g['pct_chg'].apply(lambda s: (s < 0).sum()),
        'mkt_ret': g['pct_chg'].mean(),                              # 全A等权当日收益（%）
        'amount': g['amount'].sum(),
        'prev_lu_n': g['prev_lu'].sum(),
        'prev_lu_prem': k[k['prev_lu']].groupby('trade_date')['pct_chg'].mean(),  # 昨日涨停股当日平均涨跌幅
    }).sort_index()
    out['break_rate'] = (out['broken_cnt'] / out['touch_cnt'].replace(0, np.nan) * 100).round(2)
    out['adv_dec'] = (out['adv'] / out['dec'].replace(0, np.nan)).round(3)
    out['amt_chg'] = (out['amount'].pct_change() * 100).round(2)
    out['prev_lu_prem'] = out['prev_lu_prem'].round(2)
    out['mkt_ret_next'] = (out['mkt_ret'].shift(-1)).round(3)        # 次日全A等权收益（校准脚本的目标输入）
    out['mkt_ret_next5'] = out['mkt_ret'].rolling(5).mean().shift(-5).round(3)
    out.index.name = 'trade_date'
    print('[3/4] 聚合完成 %.1fs ｜ %d 个交易日' % (time.time() - t0, len(out)))
    return out.reset_index()


def verify_vs_emotion(out: pd.DataFrame) -> None:
    """交叠期对账：自建代理 vs emotion_daily（official 29 行）+ zb_pool 炸板池。"""
    con = __import__('sqlite3').connect(DB, uri=True)
    ed = pd.read_sql_query(
        "select trade_date,true_limit_up,limit_up_count,max_height,prev_limit_up_avg_pct,"
        "up_count,down_count,break_rate from emotion_daily", con)
    zb = pd.read_sql_query("select trade_date,count(*) n from zb_pool group by trade_date", con)
    con.close()
    px = out.rename(columns={'limit_up': 'px_lu', 'max_height': 'px_height',
                             'adv_dec': 'px_adv_dec', 'broken_cnt': 'px_broken'})
    m = ed.merge(px, on='trade_date', how='inner').merge(zb, on='trade_date', how='left')
    if m.empty:
        print('\n[对账] 无可比日期（emotion_daily 与代理无交集）')
        return
    print('\n[4/4] 交叠期对账（%s ~ %s，%d 天）' % (m['trade_date'].min(), m['trade_date'].max(), len(m)))
    print('  %-10s %8s %8s %8s | %6s %6s | %7s %7s' % (
        '日期', '官方真涨停', '代理涨停', '官方家数', '官方板高', '代理板高', '官方涨跌比', '代理涨跌比'))
    for r in m.itertuples():
        off = (r.up_count / r.down_count) if (r.up_count and r.down_count) else float('nan')
        print('  %-10s %8d %8d %8d | %8d %8d | %9.2f %9.2f' % (
            r.trade_date, r.true_limit_up, r.px_lu, r.limit_up_count,
            r.max_height, r.px_height, off, r.px_adv_dec))
    # 相关性汇总（官方 true_limit_up 是本项目最接近的自建口径）
    ok = m.dropna(subset=['true_limit_up', 'px_lu'])
    if len(ok) > 2:
        print('  相关（官方 true_limit_up vs 代理涨停家数）：corr=%.3f ｜ 代理−官方 平均偏差 %+.1f 家' % (
            ok['true_limit_up'].corr(ok['px_lu']), (ok['px_lu'] - ok['true_limit_up']).mean()))
    okh = m.dropna(subset=['max_height', 'px_height'])
    if len(okh) > 2:
        print('  最高连板高度 官方 vs 代理：完全一致 %d/%d 天 ｜ corr=%.3f' % (
            int((okh['max_height'] == okh['px_height']).sum()), len(okh),
            okh['max_height'].corr(okh['px_height'])))
    ok2 = m.dropna(subset=['prev_limit_up_avg_pct', 'prev_lu_prem'])
    if len(ok2) > 2:
        print('  相关（昨日涨停溢价 官方 vs 代理）：corr=%.3f' % (
            ok2['prev_limit_up_avg_pct'].corr(ok2['prev_lu_prem'])))
    zbm = m.dropna(subset=['n'])
    if len(zbm):
        print('  炸板池（官方 zb_pool 家数）vs 代理炸板家数：corr=%.3f ｜ 官方合计 %d / 代理合计 %d' % (
            zbm['n'].corr(zbm['px_broken']), int(zbm['n'].sum()), int(zbm['px_broken'].sum())))


def main() -> None:
    t0 = time.time()
    out = build()
    out.to_csv(OUT, index=False, encoding='utf-8')
    print('[4/4] 序列已写 %s（%d 行 × %d 列）总耗时 %.1fs' % (OUT, len(out), len(out.columns), time.time() - t0))

    a = out[out['trade_date'] == ANCHOR]
    if len(a):
        r = a.iloc[0]
        print('\n=== 锚点日 %s（v0 对照：涨停 34 / 跌停 13 / 涨跌比 0.21 / 成交额环比 −11.48%%）===' % ANCHOR)
        print('涨停家数 %d ｜ 跌停家数 %d ｜ 最高连板 %d ｜ 炸板率 %.1f%%（触板 %d / 炸 %d）' % (
            r['limit_up'], r['limit_down'], r['max_height'], r['break_rate'], r['touch_cnt'], r['broken_cnt']))
        print('昨日涨停 %d 家 → 次日平均溢价 %.2f%% ｜ 涨跌家数比 %.2f（涨 %d / 跌 %d）｜ 成交额环比 %.2f%%' % (
            r['prev_lu_n'], r['prev_lu_prem'], r['adv_dec'], r['adv'], r['dec'], r['amt_chg']))

    print('\n=== 序列全貌（每 60 个交易日抽样 + 近 10 日）===')
    show = out.iloc[::60][['trade_date', 'limit_up', 'limit_down', 'max_height', 'break_rate',
                           'prev_lu_prem', 'adv_dec', 'amt_chg']]
    print(show.to_string(index=False))
    print(out.tail(10)[['trade_date', 'limit_up', 'limit_down', 'max_height', 'break_rate',
                        'prev_lu_prem', 'adv_dec', 'amt_chg']].to_string(index=False))
    verify_vs_emotion(out)
    print('\n完成 %.1fs' % (time.time() - t0))


if __name__ == '__main__':
    main()
