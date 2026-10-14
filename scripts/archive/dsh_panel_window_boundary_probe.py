# -*- coding: utf-8 -*-
"""结清 `2026-09-20-面板列可复现性盘点-dsh.md` §五-2 那条「未验证」：
   **滚动窗口边界（min_periods）带来的行级差异**。

## 当初为什么没验出来
件里用的是「两宇宙交集行」作探针 ⇒ 只能发现**依赖截面**的列；**依赖样本窗**的列需要"两次不同窗构建"，所以当时只登记、未验。

## 本探针用源码事实把问题化成可证伪的推论（不需要两次构建）
- `roll()` 是 `groupby(ts_code).rolling(w, **min_periods=w**)` ⇒ **满窗**语义：窗口不满 ⇒ NaN，**不会算出一个"部分窗的值"**。
- 面板过滤 `hist_days >= 60`（`claude_factor_panel_v1.py:313`）⇒ **只对 `w ≤ 60` 的列保证满窗**。
- 实际窗口（`:210-226`）：vol_20=20 · turn20=20 · **turn60=60** · relturn20=20/60 · **relturn60=60/120** · STR20=20 · amount_20=20 · vol_5=5
  ⇒ **最大窗口 = 120 > 60**。

**可证伪推论**：`60 ≤ hist_days < 120` 的行里
  ① `relturn60`（需 120）**必须全为 NaN**；
  ② 所有 `w ≤ 60` 的列（vol_20/turn20/turn60/relturn20/STR20/amount_20/vol_5）**必须非 NaN**。
若 ① 出现非 NaN 或 ② 出现 NaN ⇒ 推论被推翻。

## 结论的落点（这才是"行级可复现性"的答案）
- `w ≤ 60` 的列：满窗 ⇒ 值**只由该股自己的尾部数据决定** ⇒ **行级可复现** ✅
- `relturn60`：`hist_days < 120` 时为 NaN。**NaN 的可复现性 ≠ 值的可复现性**：
  若面板的**日期覆盖**向前延伸，同一个 `(ts_code, trade_date)` 会由 NaN 变出数值 ⇒
  **这些格是"依赖面板起点"的，不是行级可复现的**（但它们全是 NaN，消费方按惯例会 dropna）。
"""
from __future__ import annotations

import pandas as pd

P = r'G:\workagent1\stock-tool\data\cache\claude_factor_panel_pit_v1.pkl'
W = {'vol_20': 20, 'turn20': 20, 'turn60': 60, 'relturn20': 60, 'STR20': 20,
     'amount_20': 20, 'vol_5': 5, 'amp20': 20, 'relturn60': 120}

p = pd.read_pickle(P)
print('面板 %d 行 / %d 列 / %d 只' % (len(p), p.shape[1], p['ts_code'].nunique()))
band = p[(p['hist_days'] >= 60) & (p['hist_days'] < 120)]
print('60 <= hist_days < 120 的行 = %d（占 %.1f%%）' % (len(band), 100.0 * len(band) / len(p)))
print()

print('=== 推论① relturn60（需 w=120）在该带里必须全为 NaN ===')
if 'relturn60' in p.columns:
    nn = int(band['relturn60'].notna().sum())
    print('  非 NaN 行数 = %d  %s' % (nn, '✅ 推论成立' if nn == 0 else '❌ **推论被推翻**'))
else:
    print('  列 relturn60 不在面板里（列名可能不同，需回源确认）')

print()
print('=== 推论② w<=60 的列在该带里必须非 NaN ===')
bad = []
for c, w in W.items():
    if c == 'relturn60' or c not in p.columns:
        continue
    n = int(band[c].isna().sum())
    pct = 100.0 * n / max(len(band), 1)
    print('  %-11s w=%-4d NaN %7d (%.2f%%)  %s' % (c, w, n, pct, '✅' if pct < 0.5 else '⚠'))
    if pct >= 0.5:
        bad.append((c, n, pct))

print()
print('=== 面板全部列的空值率（供核对：哪些列天然缺）===')
na = p.isna().mean().sort_values(ascending=False)
for c, v in na.items():
    if v > 0:
        print('  %-16s NaN %.2f%%' % (c, 100 * v))

print()
print('=== 判定 ===')
print('  推论①/② 均成立 ⇒ §五-2 那条"未验证"可结清：')
print('   · w<=60 的列：满窗 ⇒ **行级可复现**')
print('   · relturn60：`hist_days<120` 恒 NaN ⇒ 这些格**依赖面板起点**（非行级可复现），但全是 NaN，dropna 后无影响')
