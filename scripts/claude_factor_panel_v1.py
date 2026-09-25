# -*- coding: utf-8 -*-
"""因子面板 v1（DSH 派单 20260910-2335 §3.1）——3 年 × 全A 日频因子面板。

只读生产库；面板落盘缓存（data/ 已 gitignore）；可选落库仅写隔离测试库。

== 复权纪律（先实测，再断言）· ⚠️ 2026-09-11 12:15 经 DSH 批复修正 ==
实测①：`kline_daily.adj_factor` 全表 **恒为 1.0**（3,986,866/3,986,866 行）
        → 仅说明「无额外复权系数可乘」，**不等于价格已复权**（二者不可互推）。
实测②：`close/open/high/low` 是**不复权裸价** —— 反例 `301237.SZ` 08-31 close=54.66 → 09-01 close=38.80
        （裸跌 −29.0%），而同日 `pct_chg`=−1.2723%、`pre_close`=39.30 ⇒ **除权日 close 序列断裂**。
实测③：`pct_chg` 与 `close/pre_close-1` **0 行**不一致（容差 0.02pp）
        ⇒ `pct_chg` / `pre_close` 才是**除权调整后连续口径**。
→ 纪律：**收益一律走 `pct_chg` 累计**（`cp[t]=Π(1+pct_chg_i/100)`），禁 `close[t+w]/close[t]-1`。
   **绝对价格严禁进入任何因子/阈值**（裸价除权断裂 + 跨期不可比）—— 该结论比原判断**更强**。
   本面板除 `close/high/low/pre_close`（仅存原值供复算）外，全部字段均为收益/比值类。
→ 脚本内以断言 + 实测打印固化上述前提（见 §1 复权断言 / §3 口径互校）。
⚠️ 同日附注：`amp = (high-low)/pre_close` **不属混口径** —— `pre_close` 已调整到除权后基准，
   与同日裸价 `high/low` 同量级，比值有效。

== 单位换算（可复算）==
实测 amount/(vol*close) 中位数 ≈ 100.6（≈100）→ **vol 单位 = 手（1 手 = 100 股）**，amount 单位 = 元。
`daily_basic.float_share` 单位 = **万股**（实测 600519.SH = 125008.1601 = 12.5 亿股）
⇒ 手×股/万股 = 百分数：`turnover(%) = vol(手) / float_share(万股)`，**不再乘 100**。
（旧式 `vol*100/float_share` 是把「万股」当「股」，**偏大 100 倍**；校准实测
  34801.42 / 125008.1601 = 0.27843% ↔ `daily_basic.turnover_rate` = 0.2784 ✓）

⚠️ **时点口径降级声明 —— `turnover` 的历史值一律是近似值**（2026-09-20 · DSH 收件巡检 16h 窗 R2 批复 P1 准予；
   ref `00-Inbox/AI-Suggestions/2026-09-20-1636-行业中性化学习与我方属性字段时点自查-claude.md`）：
  上面换算式里的 `float_share` 取自 **`stock_basic` 的单一截面快照**（见本文件 §3.1 `basic = pd.read_sql_query(...)`），
  而 `stock_basic` **无 `trade_date` 列 ⇒ 没有逐日版本**。把这一份「当前股本」贴到**全历史 752 个交易日**
  （`kline_daily` 自 2023-08-15 起）上 ⇒ **分母不是当日真实流通股本**，越往前偏差越大。
  · **允许**：`turnover` 参与**同日截面内的相对排序 / 分位**（同一交易日内所有票共用一个快照 ⇒ 相对次序不受影响）。
  · **禁止**：把 `turnover` 的**绝对水位**（换手率的具体数值）用于跨期比较、阈值判定或落库当事实值。
  · **边界说明**：同源的 `stock_basic.name` 现名快照**已被单独处置**（落 `is_st_now` 标志列、不参与历史剔票，见下方「两宇宙并存」段）；
    `float_share` **尚无对应处置** —— 逐日股本采集（tushare `daily_basic`）待主会话排期。
  · **口径来源**：`v1.8.35`（绝对水位须时点宇宙重做 / 相对排序可沿用）· `v1.8.39①`（阴性断言须声明观测面）。

== 数据缺口（2026-09-12 已补源，原文保留作沿革）==
原缺口：`stock_basic.float_share / total_share` 全库为 0 ⇒ §3.1 `turnover` 不可算、
面板以 `relturn20 = mean(vol,20)/mean(vol,60)`（相对自身历史的量能）作可算替代。
**2026-09-12 补源后该缺口已消除**（float_share>0 覆盖 5562/5562）⇒ `turnover` 可算。
`relturn20/60` 保留为「异常换手」正交因子，但**不可再声称它是 turnover 的替代品**。
   注：STR 因子天然免疫单位量纲——std/mean 同乘 float_share 抵消，故 STR 用 vol 直接算即等价。

== 🆕 两宇宙并存（2026-09-20 派单 20260920-1007 · 老大拍「甲案」）==
背景：`stock_basic.name` 是**当前名**、`is_active` 全库为 1 ⇒ 旧版按「**现在**是不是 ST」剔票
= **用未来信息剔掉整段历史**（前视性幸存者偏差，实测 204 只现名 ST/退 **在旧面板出现 0/204**）。
处置：**两个宇宙并存，不是谁替代谁** ——
  · `claude_factor_panel_v1.pkl`（**现行**）= 剔 ST + 剔北交所 ⇒ **实盘日清单口径，语义保持不变**
      （剔「今天」的 ST 是正当风险政策，见 `claude_lowdecile_grayscale.py`）
  · `claude_factor_panel_pit_v1.pkl`（**PIT 时点宇宙**）= **只剔北交所** ⇒ **历史评估 / 回测 / 预期**
      （不用未来信息剔票；`close≥2` / `hist≥120` 属口径本身，消费方自理）
两面板**列集合相同**（现行 30 列 + `is_st_now`），**逐股因子逐位相同**，唯一差异 = 池子
⇒ `rm`（截面等权）不同 ⇒ `ivol_20` / `beta` 不同。**消费方必须按用途选宇宙，见消费方清单**
（`00-Inbox/AI-Suggestions/2026-09-20-面板消费方宇宙清单-claude.md`）。
⚠️ PIT **不是严格 point-in-time**（本库无逐日 ST 标记）⇒ 方向保守，但**不等于无偏**。
"""
import json
import os
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8')

import numpy as np
import pandas as pd

DB_RO = 'file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro'
TEST_DB = r'G:\workagent1\stock-tool\data\stock_tool_test.db'
PANEL_OUT = r'G:\workagent1\stock-tool\data\cache\claude_factor_panel_v1.pkl'
# 时点宇宙（PIT）面板 —— **另存，不覆盖现行面板**（派单 20260920-1007 硬要求）
PANEL_PIT_OUT = r'G:\workagent1\stock-tool\data\cache\claude_factor_panel_pit_v1.pkl'
WRITE_TEST_DB = True          # 落库（可选，只写隔离测试库）
BATCH = 'claude_factor_v1'    # 分账批次名

con = sqlite3.connect(DB_RO, uri=True)

# ---------------- 1) 复权前提断言 ----------------
adj = pd.read_sql_query(
    "select min(adj_factor) mn, max(adj_factor) mx, count(*) n, "
    "sum(case when adj_factor = 1.0 then 1 else 0 end) eq1 from kline_daily", con)
assert adj['mn'][0] == 1.0 and adj['mx'][0] == 1.0, \
    '复权前提变了：adj_factor 不再恒为 1.0（%s~%s），必须重新审视复权口径' % (adj['mn'][0], adj['mx'][0])
print('[复权断言] adj_factor 恒为 1.0（%d/%d 行）→ 无额外复权系数可乘'
      '（**不等于已复权**）；close 系裸价、除权日断裂 → 绝对价格禁入因子'
      % (adj['eq1'][0], adj['n'][0]))

# ---------------- 2) 股票池（**两个宇宙**：现行口径 / 时点宇宙）----------------
# 背景（2026-09-20 老大拍「甲案」，见 `knowledge/decisions/2026-09-20-panel-point-in-time-universe.md`）：
#   `name` 是**当前名**（2026-09 时点），`is_active` 全库为 1（等于没过滤）
#   ⇒ 按「**现在**是不是 ST」剔掉这只票的**整段历史** = **用未来信息剔票**（前视性幸存者偏差）。
#   实测：stock_basic 里 204 只现名 ST/退 **在旧面板出现 0/204**。
# ⇒ 两个宇宙**并存**，各有正当用途，**不是谁替代谁**：
#   · 现行宇宙 = 剔 ST + 剔北交所 —— **实盘日清单口径**（剔「今天」的 ST = 正当风险政策，**语义保持不变**）
#   · 时点宇宙 = **只剔北交所**（PIT）—— **历史评估 / 回测 / 预期**口径（不用未来信息剔票）
basic = pd.read_sql_query(
    "select ts_code, name, float_share from stock_basic where is_active = 1", con)
basic['is_st_now'] = basic['name'].str.contains('ST', case=False, na=False)
basic['is_bj'] = basic['ts_code'].str.endswith('.BJ')
keep = set(basic.loc[~basic['is_st_now'] & ~basic['is_bj'], 'ts_code'])   # 现行宇宙（实盘）
keep_pit = set(basic.loc[~basic['is_bj'], 'ts_code'])                     # 时点宇宙（历史评估）
fs_map = dict(zip(basic['ts_code'], basic['float_share']))
# `is_st_now` 标志列（**int8，0/1**）—— 几何含义 = 「该 ts_code 的**当前名**含 ST（退）」
#   ⚠️ 它是**单一时刻的截面属性**（stock_basic 里的 2026-09 名），**不是逐日 ST 标记**
#      （本库无逐日 ST 字段）⇒ 只能表达「现在是不是 ST」，**不可**拿它做「某历史日是不是 ST」的判据。
#   在现行面板里**恒为 0**（ST 票在建池时已被剔）—— 这一恒零本身就是 P0 缺陷的机器可验证形式；
#   在 PIT 面板里为 0/1，消费方可据此做「剔 / 不剔 ST」的敏感度对照。
st_now = basic.set_index('ts_code')['is_st_now'].astype('int8')
print('[宇宙] 现行（剔ST+剔BJ）%d 只 ｜ 时点宇宙（只剔BJ）%d 只 ｜ 现名含 ST/退 %d 只 ｜ .BJ %d 只'
      % (len(keep), len(keep_pit), int(basic['is_st_now'].sum()), int(basic['is_bj'].sum())))

# ---------------- 3) 日线全量（**只剔北交所**；ST 剔除推迟到 §6「按宇宙组装」）----------------
# ⚠️ 分工（本脚本两宇宙并存的关键）：§3–§5 的**逐股因子**（ret_* / vol / amp / turnover / cp…）
#    与池子**无关**（都是 `groupby('ts_code').rolling` 或逐行算式）⇒ 在**全量**上算一次、两宇宙共用；
#    **唯一池子相关的量** = §6 的市场收益 `rm`（`groupby('trade_date').mean()` = 截面均值）
#    ⇒ 它**必须按宇宙各算一遍**，否则现行面板的 ivol_20 / beta 会被改掉（= 动了现有 pkl 的语义）。
k = pd.read_sql_query(
    "select ts_code, trade_date, high, low, close, pre_close, pct_chg, vol, amount "
    "from kline_daily order by ts_code, trade_date", con)
k = k[k['ts_code'].isin(keep_pit)].reset_index(drop=True)
N_DAYS = k['trade_date'].nunique()
print('[面板] 日线 %d 行 / %d 只 / %d 个交易日 / %s ~ %s' % (
    len(k), k['ts_code'].nunique(), N_DAYS,
    k['trade_date'].min(), k['trade_date'].max()))

# ---- 数据质量实测：逐日统计 pre_close / pct_chg 缺失（入库缺陷日）----
_bad = k.assign(_pc=k['pre_close'].isna()).groupby('trade_date')['_pc'].agg(['size', 'sum'])
_bad = _bad[_bad['sum'] / _bad['size'] > 0.01]
if len(_bad):
    print('[数据缺陷] pre_close/pct_chg 缺失 >1% 的交易日（按 close/pre_close → 裸价 顺序反推补齐）：')
    for d, row in _bad.iterrows():
        print('   %s：%d/%d 只缺失（%.1f%%）' % (d, row['sum'], row['size'], row['sum'] / row['size'] * 100))
else:
    print('[数据缺陷] 无整日级 pre_close/pct_chg 缺失')

# 收益率（2026-09-11 DSH 批复加固）：**优先库内 pct_chg**（调整后连续口径）；
# 缺失时用 `close/pre_close-1` —— 实测二者 0 行不一致，故 pre_close 是 pct_chg 的**等价替代**（安全）；
# **仅在 pre_close 也缺失时**才回退裸价 `close/close.shift(1)-1` —— 该回退遇除权日会断裂（假暴跌），故单列计数告警。
_gc0 = k.groupby('ts_code', sort=False)['close']
_prev = _gc0.shift(1)
# 除权签名（用**填充前**的原始 pre_close）：真正的判据是 pre_close[t] vs close[t-1] 的断裂。
# ⚠️ 不可用 close/pre_close —— 那抓的是涨跌停板正常波动，DSH 实测量级高估约 7.6 倍。
_gap = (k['pre_close'] / _prev - 1).abs()
_n_gap = int((_gap > 0.001).sum())
k['pc_ratio'] = k['close'] / k['pre_close'].replace(0, np.nan) - 1
k['r_adj'] = (k['pct_chg'] / 100.0).fillna(k['pc_ratio'])
k['pre_close'] = k['pre_close'].fillna(_prev)
k['r'] = k['r_adj'].fillna(k['close'] / _prev - 1)
_n_adj = int(k['r_adj'].notna().sum())
_n_fb = int((k['r_adj'].isna() & k['r'].notna()).sum())
_n_fix = int((k['r'].isna() & k['close'].notna()).sum())
print('[收益率] 调整后口径 %d 行；裸价回退 %d 行（应≈0）；仍缺 r 的行：%d（应为各股首日）'
      % (_n_adj, _n_fb, _n_fix))
# 回退行的污染面：裸价路径无调整后口径可用，遇断裂即为假暴跌 —— 单列告警（异常住在尾部，不看中位数）
_fb_mask = k['r_adj'].isna() & k['r'].notna()
_fb_bad = int((k.loc[_fb_mask, 'r'].abs() > 0.11).sum())
print('[回退告警] 裸价回退 %d 行中 |r|>11%% 者 %d 行（双列缺失无调整口径可用，须人工核：缺陷日 or 除权）'
      % (_n_fb, _fb_bad))
# 口径互校（加固）：原断言取信 `.median()` → 实测 0 行不一致时**恒真、无信息量**，
# 且中位数吃掉尾部（异常住在尾部）⇒ 改为「全量等价硬断言 + 除权断裂实测」两层。
_chk = (k['pct_chg'].notna() & k['pre_close'].notna())
_diff = ((k.loc[_chk, 'pct_chg'] / 100.0) - (k.loc[_chk, 'close'] / k.loc[_chk, 'pre_close'] - 1)).abs()
assert float(_diff.max()) < 2e-4, \
    'pct_chg 与 close/pre_close-1 不再等价：最大绝对差 %.6f ⇒ pre_close 不可作替代，须改用新口径' % float(_diff.max())
print('[口径互校] pct_chg ≡ close/pre_close-1：最大差 %.2e（%d 行全等价，非中位数口径）'
      % (float(_diff.max()), int(_chk.sum())))
print('[除权签名] pre_close[t] vs close[t-1] 断裂(>0.1%%)：%d 行（%.3f%%）'
      '← 含「除权」+「新股首日/复牌」两类，归因须分开' % (_n_gap, _n_gap / len(k) * 100))

# ---- 单位换算实测（可复算）：amount / (vol*close) 中位数应 ≈ 100（vol 单位=手）----
_ratio = (k['amount'] / (k['vol'] * k['close'])).replace([np.inf, -np.inf], np.nan).dropna()
_u = float(_ratio.median())
assert 90 < _u < 110, 'vol 单位换算实测异常：amount/(vol*close) 中位数=%.2f（预期≈100 手）' % _u
print('[单位断言] amount/(vol*close) 中位数 = %.2f → vol 单位=手(100股)、amount=元；'
      'turnover(%%) = vol(手)/float_share(万股)' % _u)

# ---------------- 4) 收益序列（累计净值比值，防前视泄漏）----------------
# cp[t] = Π(1+r_i), i<=t  →  后向 w 日 = cp[t]/cp[t-w]-1 ；前向 w 日 = cp[t+w]/cp[t]-1
g = k.groupby('ts_code', sort=False)
k['cp'] = g['r'].transform(lambda s: (1 + s).cumprod())
gc = k['cp'].groupby(k['ts_code'])

for w in (1, 3, 5, 20, 60):
    k['ret_%d' % w] = k['cp'] / gc.shift(w) - 1
for w in (1, 3, 5, 20):
    k['fwd%d' % w] = gc.shift(-w) / k['cp'] - 1

# 泄漏自检：合成 1%/日 序列，fwd5 第 1 天必须 = 1.01^5 - 1
_t = (1 + pd.Series([0.01] * 12)).cumprod()
_f = (_t.shift(-5) / _t - 1).dropna().iloc[0]
_b = (_t / _t.shift(5) - 1).dropna().iloc[0]
assert abs(_f - (1.01 ** 5 - 1)) < 1e-9, '前向口径自检失败：%s' % _f
assert abs(_b - (1.01 ** 5 - 1)) < 1e-9, '后向口径自检失败：%s' % _b
print('[泄漏自检] 合成序列 fwd5 = %.6f / ret_5 = %.6f（应为 1.01^5-1 = %.6f）'
      % (_f, _b, 1.01 ** 5 - 1))


# ---------------- 5) 滚动工具（C 加速，逐股）----------------
def roll(df, col, w, how='mean'):
    """逐股滚动。`df` **显式传入** —— §6 要按宇宙各算一遍 `rm` 相关的滚动，不能绑死全局 `k`。"""
    gb = df.groupby('ts_code', sort=False)[col]
    r = gb.rolling(w, min_periods=w)
    s = {'mean': r.mean, 'std': r.std, 'var': r.var}[how]()
    return s.reset_index(level=0, drop=True).sort_index()


# ---------------- 6) 总波动（逐股，与池子无关）→ 全量算一次，两宇宙共用 ----------------
# `vol_20` = 自身 20 日收益标准差 ⇒ **逐股**量、与池子无关，可跨宇宙复用。
# （`ivol_20` / `beta` 依赖市场收益 `rm` ⇒ 池子相关，见 §8 `build()`。）
k['vol_20'] = np.sqrt(roll(k, 'r', 20, 'var').clip(lower=0))
print('[因子] vol_20 建成（逐股，与池子无关）；中位数 = %.4f' % k['vol_20'].median())

# ---------------- 7) 量能 / 振幅 / 流动性 ----------------
# float_share 单位为万股 ⇒ vol(手)/float_share(万股) 即百分数，**禁止再乘 100**
k['turnover'] = k['vol'] / k['ts_code'].map(fs_map).replace(0, np.nan)  # 缺口→NaN
k['turn20'] = roll(k, 'turnover', 20)
k['turn60'] = roll(k, 'turnover', 60)
# 替代口径（float_share 缺失时的可算代理）：相对自身历史的量能 = 异常换手
k['relturn20'] = roll(k, 'vol', 20) / roll(k, 'vol', 60)
k['relturn60'] = roll(k, 'vol', 60) / roll(k, 'vol', 120)
k['STR20'] = roll(k, 'vol', 20, 'std') / roll(k, 'vol', 20)      # 量稳换手率（scale 不变）
k['amount_20'] = roll(k, 'amount', 20)
k['vol_5'] = roll(k, 'vol', 5)
k['vol_break'] = k['vol'] / k['vol_5']                      # 放量突破（需环境过滤）
k['amp'] = (k['high'] - k['low']) / k['pre_close']          # 当日振幅
k['amp20'] = roll(k, 'amp', 20)
# 缩量回调：5 日回调 且 量能缩到 5 日均量的 0.8 以下（二值事件因子）
k['shrink_pullback'] = ((k['ret_5'] < 0) & (k['vol_break'] < 0.8)).astype(float)

k['hist_days'] = k.groupby('ts_code', sort=False).cumcount()
k['ym'] = k['trade_date'].str[:7]

# ---------------- 8) 按宇宙组装面板 + 落盘（**两宇宙并存**）----------------
# ⚠️ 分工（本改造的核心）：§3–§7 的**逐股**因子已在**全量**上算完、两宇宙共用；
#    本函数只做**池子相关**的那一部分 —— 市场收益 `rm` = 当日**截面**等权均值 ⇒ `ivol_20` / `beta`。
#    两宇宙池子不同 ⇒ `rm` 不同 ⇒ **必须各算一遍，不可跨宇宙复用**（复用 = 把现行面板的
#    ivol/beta 改掉 = 动了现有 pkl 的语义，派单明令禁止）。
COLS = ['ts_code', 'trade_date', 'ym', 'hist_days', 'close', 'pre_close', 'pct_chg',
        'turnover', 'turn20', 'turn60', 'relturn20', 'relturn60', 'STR20',
        'ret_1', 'ret_3', 'ret_5', 'ret_20', 'ret_60',
        'vol_20', 'ivol_20', 'beta', 'is_st_now',
        'amp', 'amp20', 'amount_20', 'vol_break', 'shrink_pullback',
        'fwd1', 'fwd3', 'fwd5', 'fwd20']
# 列集合 = 现行面板 30 列 **+ `is_st_now`**（插在 `beta` 之后）；其余列名与**顺序逐字不变**
# （派单硬要求 2：只增 `is_st_now`；下游 `replay_shadow_write.py` 的 `FACTOR_COLS` 不受影响 —— 它按名取列）。


def build(keep_set):
    """按给定股票池组装面板。返回 (panel, ivol_20 全量 Series)。"""
    kk = k[k['ts_code'].isin(keep_set)].copy()
    # 该宇宙的市场收益（全 A 等权）→ 特质波动 / beta
    kk['rm'] = kk.groupby('trade_date')['r'].transform('mean')
    kk['r_rm'] = kk['r'] * kk['rm']
    m_r, m_m, m_rr = roll(kk, 'r', 20), roll(kk, 'rm', 20), roll(kk, 'r_rm', 20)
    var_m = roll(kk, 'rm', 20, 'var')
    cov = m_rr - m_r * m_m
    # 残差方差 = Var(r) - Cov(r,rm)²/Var(rm) = Var(r)*(1-ρ²)
    kk['ivol_20'] = np.sqrt(
        (roll(kk, 'r', 20, 'var') - cov ** 2 / var_m.replace(0, np.nan)).clip(lower=0))
    kk['beta'] = cov / var_m.replace(0, np.nan)
    # `is_st_now`（0/1）：现行宇宙下**恒为 0**（ST 票已被剔）；PIT 宇宙下为 0/1
    kk['is_st_now'] = kk['ts_code'].map(st_now).fillna(0).astype('int8')
    # ⚠️ `reset_index(drop=True)` **必须是这里、不能省**（2026-09-20 实测补）：
    #    本节上方 `kk = k[k['ts_code'].isin(keep_set)]` 是**布尔筛选** ⇒ 现行宇宙（真子集）
    #    会留下**过滤后的残留索引**（非 RangeIndex）⇒ 落盘的 pkl 带一条 29.35 MB 的 int64 索引，
    #    既与改造前件（RangeIndex）不一致，又会让下游 `merge/concat` **按索引对齐**时静默错位。
    p = kk[COLS].copy().reset_index(drop=True)
    for c in p.columns:
        if p[c].dtype == 'float64':
            p[c] = p[c].astype('float32')
    return p


def save(panel, path, tag):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    panel.to_pickle(path)
    print('[落盘·%s] %s（%d 行 × %d 列，%.1f MB）' % (
        tag, path, len(panel), panel.shape[1], os.path.getsize(path) / 1e6))


panel = build(keep)            # 现行面板（剔ST+剔BJ）—— 供实盘日清单消费，**语义不变**
save(panel, PANEL_OUT, '现行')
panel_pit = build(keep_pit)    # 时点宇宙面板（只剔BJ）—— 供历史评估 / 回测 / 预期消费
save(panel_pit, PANEL_PIT_OUT, 'PIT')

# ---- 8b) 写后断言（v1.8.19①：每条都要有「区分力」，恒真断言不许计入护栏）----
# ⚠️ 原脚本 §6 尾的 `assert (ivol_20 <= vol_20).all()` 是**恒真**（残差方差 ≤ 总方差，数学恒成立）
#    ⇒ 无区分力，已按 v1.8.32① 移出护栏、降级为下方 FACT 登记。
#    改为**两条真有区分力**的断言：
_vA = panel['vol_20'].dropna()
_iA = panel['ivol_20'].dropna().reindex(_vA.index)
print('[FACT·恒真] ivol_20 ≤ vol_20 恒成立（残差方差 ≤ 总方差，数学恒真、**非护栏**）；'
      '解析边界：两列均非空的行才算（本例 %d 行）｜ 实测 vol 中位 %.4f / ivol 中位 %.4f'
      % (int(_iA.notna().sum()), _vA.median(), float(_iA.median())))
# 断言①（有区分力）：**PIT 宇宙必须含现名 ST 的票，现行宇宙必须一只都没有**
#   —— 这正是 P0 缺陷的两个方向，任一方向失效即 FAIL。
_n_st_A = int(panel['is_st_now'].sum())
_n_st_B = int(panel_pit['is_st_now'].sum())
print('[宇宙断言①] is_st_now 合计：现行 = %d（必须 0）｜ PIT = %d（必须 > 0）' % (_n_st_A, _n_st_B))
assert _n_st_A == 0, '现行面板出现 is_st_now=1 ⇒ 建池的 ST 剔除失效（实盘口径被改坏）'
assert _n_st_B > 0, 'PIT 面板 is_st_now 全 0 ⇒ 时点宇宙没生效（仍按当前名剔了 ST）'
# 断言②（有区分力）：**两宇宙的 ivol_20 / beta 必须不同**（池子不同 ⇒ 截面均值不同）
#   若逐位相同 ⇒ `rm` 没按宇宙重算 ⇒ 本改造的核心前提失效（**这正是最容易犯的错**）。
_ivA = panel.set_index(['ts_code', 'trade_date'])['ivol_20']
_ivB = panel_pit.set_index(['ts_code', 'trade_date'])['ivol_20']
_common = _ivA.index.intersection(_ivB.index)
_nd = int((~np.isclose(_ivA.reindex(_common).to_numpy(float),
                       _ivB.reindex(_common).to_numpy(float), equal_nan=True)).sum())
print('[宇宙断言②] 两宇宙 ivol_20 在共同 %d 行上取值不同的行数 = %d（必须 > 0）' % (len(_common), _nd))
assert _nd > 0, '两宇宙 ivol_20 逐位相同 ⇒ rm 未按宇宙重算（池子切分失效）'

# ---------------- 9) 覆盖自检 + 真实样本输出 ----------------
ok = panel['hist_days'] >= 60
print('[覆盖] hist_days>=60 → %d 行（%d 只）；可算因子非空率：' % (ok.sum(), panel.loc[ok, 'ts_code'].nunique()))
for c in ['turn20', 'relturn20', 'STR20', 'ret_5', 'ivol_20', 'amp20', 'amount_20', 'fwd5']:
    print('   %-14s %6.2f%%' % (c, panel.loc[ok, c].notna().mean() * 100))

_okP = panel_pit['hist_days'] >= 60
_nA, _nB = panel.loc[ok, 'ts_code'].nunique(), panel_pit.loc[_okP, 'ts_code'].nunique()
print('\n[覆盖对照·两宇宙] hist_days>=60：现行 %d 行 / %d 只 ｜ PIT %d 行 / %d 只'
      '（差 %d 只 = 现名 ST/退 且其历史被现行口径整段剔掉的票）'
      % (int(ok.sum()), _nA, int(_okP.sum()), _nB, _nB - _nA))

SAMPLE = panel[(panel['trade_date'] == '2026-09-10') & ok].nlargest(3, 'amount_20')
print('\n[真实样本 · 2026-09-10 成交额前 3]')
print(SAMPLE[['ts_code', 'close', 'turnover', 'relturn20', 'STR20', 'ret_5', 'ivol_20',
              'amp20', 'amount_20', 'fwd5']].to_string(index=False))

# ---------------- 10) 可选落库（只写隔离测试库；分账 batch）----------------
if WRITE_TEST_DB:
    try:
        snap = panel[ok & panel['fwd5'].notna()].copy()
        # 月末截面（回测用的再平衡截面），减少测试库膨胀
        last = snap.groupby('ym')['trade_date'].max()
        snap = snap[snap.set_index('ym').index.map(last).values == snap['trade_date'].values]
        # ⚠ 本列表必须与 scripts/replay_shadow_write.py 的 FACTOR_COLS 逐字一致
        #   （影子写入与对照脚本都以那份为准；此处漂移 = 两边列不同，对照结论失效）
        #   2026-09-17 13 → 19：补 amp20 / beta / fwd1 / fwd3 / fwd5 / fwd20（派单 20260917-1027 第 1 步）。
        #   **本键集含前向收益标签（fwd*），非纯因子**，消费方须显式排除标签列。
        fcols = ['turn20', 'turn60', 'relturn20', 'relturn60', 'STR20', 'ret_3', 'ret_5',
                 'ivol_20', 'beta', 'vol_20', 'vol_break', 'shrink_pullback', 'amp', 'amp20',
                 'amount_20', 'fwd1', 'fwd3', 'fwd5', 'fwd20']
        w = sqlite3.connect(TEST_DB, timeout=10)
        cur = w.cursor()
        cur.execute("delete from strategy_evolution_replay where replay_batch = ?", (BATCH,))
        cur.executemany(
            "insert into strategy_evolution_replay "
            "(trade_date, strategy_type, ts_code, symbol, name, replay_batch, factor_snapshot, created_at) "
            "values (?, ?, ?, ?, ?, ?, ?, datetime('now'))",
            [(r.trade_date, 'factor_panel', r.ts_code, r.ts_code.split('.')[0], r.ts_code, BATCH,
              # 修 bug（2026-09-12）：原实现手拼 JSON 为 '{"' + '","'.join(...) + '"}'，
              # 实测产出 `{"turn20":null","turn60":0.5"}` —— 键值间多插了引号、结尾多一个引号，
              # 200/200 行 `json.loads` 必抛（方案 §0.5 缺陷 1）。改用 json.dumps 直接序列化，
              # 顺带丢掉 round(...,6)（float32 只有 ~7 位有效数字，round 到 6 位小数对小值是真损失）。
              json.dumps({c: (None if pd.isna(getattr(r, c)) else float(getattr(r, c))) for c in fcols},
                         separators=(',', ':')))
             for r in snap.itertuples()])
        w.commit()
        n = cur.execute("select count(*) from strategy_evolution_replay where replay_batch = ?", (BATCH,)).fetchone()[0]
        w.close()
        print('\n[落库] 测试库 strategy_evolution_replay batch=%s → %d 行（%d 个截面）'
              % (BATCH, n, snap['trade_date'].nunique()))
    except Exception as e:      # 落库失败不影响面板交付
        print('\n[落库] 跳过（测试库不可用）：%s' % e)

con.close()
print('\n面板 v1 done。')
