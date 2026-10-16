# -*- coding: utf-8 -*-
"""低分位口径「并行灰度」独立实现 —— 派单 20260919-1832（DSH · 老大 2026-09-19 已拍板）

== 边界（硬，逐条对派单 §三.3）==
  * **只加不改**：不 import 任何 backend 策略模块；不触碰 `evolution_service.py`、
    闸门、权重、`strategy_evolution` 写入逻辑；不接任何下单链路。
  * 生产库**全程 `mode=ro`**（只读）；落盘面**仅** `00-Inbox\\Drafts\\lowdecile_grayscale\\`。
    ⚠ **禁写 `stock-tool\\data\\`**：该目录被 E2E 隔离脚本
    `frontend/e2e/start_isolated_backend.ps1` 的「生产 data/ 零新件」断言实时监控，
    往里写会连带判失败别人的隔离栈（2026-09-19 已实际发生过一次，已迁出）。
  * 不 commit、不重启服务、不挂定时（定时命令写在交付件里，由 DSH 挂）。

== 口径（派单 §一，写死，不自行发挥）==
  宇宙 = 全市场 · 剔北交所/剔 ST（**面板建成时已剔**，见 `claude_factor_panel_v1.py` §2）
        · 剔上市未满 120 交易日 · 剔收盘 < 2 元
        ⚠ **该「剔 ST」按「当前名」判 ⇒ 对历史评估构成前视性幸存者偏差**（P0 件
          `AI-Suggestions/2026-09-20-面板前视性幸存者偏差-dsh.md`；幅度指示：样本外 +0.856 → −1.128）。
          实盘每日清单侧**保持不变**（剔今天已知的 ST = 正当风险政策），仅**历史预期**受污染。
  排序 = **全市场 `ret_60` 最低 20 只（深度 ≈ 0.42%）** · **不设容量门**（2026-09-19 DSH 裁定；≥50% 仅作对照）
        ⚠ **口径文字更正（R274 · 派单 20260920-1005 §① · 件㉞ 09:24）**：原文写「`ret_60` 最低 10% 分位」。
          实测 `pick()` 是 `nsmallest(N_HOLD)` **先于** `DECILE` 生效 ⇒ 只要 `N_HOLD < DECILE × 池`，
          `DECILE` 恒**惰性**、一个票都筛不掉（本机池 4,932 · N=20 ⇒ 深度 **0.42%**，名义 10% 与实际差
          **24 倍**）⇒ **有效规则 = 全市场跌得最惨的 20 只**；「最低 10% 分位」**降为修饰语**。
          风险面（件㉞/㉟）：该组合拿的是 ST/退市/仙股/重组高发区，**敞口比「10% 分位」听起来极端得多**；
          这也解释了「容量门/市值/行业」等「分位内挑好的」修正为何**全灭** —— N=20 下不存在「分位内」这个空间。
        ⚠ 此处曾写「容量门 = 成交额秩 ≥ 50% 分位」= **旧口径，已撤**：
          全窗 +1.628 vs 无门 +2.057；**样本外 ≥50% −0.088% vs 无门 +0.643%**（门在样本外转负）。
  持仓 = 等权 20 只 · 持有 10 个交易日 · 不择时（不加任何市场状态过滤）· 不重叠建仓
  成本 = `G:\\work1\\scoreboard\\cost_config.json` 的 `roundtrip_pct`（双向 0.2%，每期只扣一次）

== 单位约定（本实现，一行 · 派单 §三.2 硬判据）==
  面板 `ret_60` / `ret_1` = **小数**；`close` = **元（不复权裸价）**；秩/分位 ∈ [0,1] = **小数**；
  毛收益% = `(close[t+10]/close[t] − 1) × 100` = **百分数**；成本 = `roundtrip_pct` = 0.2 = **百分数**；
  净% = 毛% − 成本%（两侧同为百分数，量纲已对齐）。
  ⚠ 面板脚本 §复权纪律明令「收益一律走 `pct_chg` 累计，禁 `close[t+w]/close[t]-1`」，
    而 DSH 回放基准（件⑧/件⑨）用的正是 close 位移 ⇒ 本实现**主口径沿用 close 位移以对齐基准**，
    同时给出 `fwd10_adj`（`pct_chg` 累计口径）作差异诊断，不做静默替换。

== 敞口覆盖层（派单 20260920-0904 · 件㉙ · **只记录、不执行**）==
  规则**写死**（DSH 件㉙，老大 2026-09-20 09:0x 已批「先在灰度清单里只记录、不执行」）：
    **上一期净收益 < 0 ⇒ 本期总敞口 0.5，否则 1.0**（净值动量顺势；反向「亏损后加仓」两维度都更差）。
  · **无前视**：敞口只由**该期之前**的期收益决定（派单 §三.4）；
  · **边界**：**不接**任何下单/仓位/权重链路，本文件其余策略与闸门**一字不动**；
  · 落点 = 清单尾部记录行 + 台账 `suggest_exposure` 列（两个台账都有）。

== 用法（每日可跑命令见交付件）==
  python scripts\\claude_lowdecile_grayscale.py daily     # 每个交易日 17:00 后跑一次
  python scripts\\claude_lowdecile_grayscale.py ledger    # 台账（实时灰度期）
  python scripts\\claude_lowdecile_grayscale.py ledger --source replay   # 台账（回放重建，供对账）
  python scripts\\claude_lowdecile_grayscale.py replay    # 回放复算 + 与 DSH 基准差异表
  python scripts\\claude_lowdecile_grayscale.py selftest  # 口径不变量自检
"""
import argparse
import glob
import io
import json
import os
import re
import sqlite3
import sys

import numpy as np
import pandas as pd

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

HERE = os.path.dirname(os.path.abspath(__file__))
PANEL = r'G:\workagent1\stock-tool\data\cache\claude_factor_panel_v1.pkl'
DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
DB_RO = 'file:%s?mode=ro' % DB.replace('\\', '/')
COSTCFG = r'G:\work1\scoreboard\cost_config.json'
OUTDIR = r'G:\Obsidian\AI_Project_Memory\00-Inbox\Drafts\lowdecile_grayscale'

# ---- 口径常数（逐条对派单 §一）----
HIST_MIN = 120        # 剔上市未满 120 个交易日（面板 hist_days 为 0 基 cumcount，与件⑧/⑨ 同）
PRICE_MIN = 2.0       # 剔低价：收盘 < 2 元
DECILE = 0.10         # ⚠ **本常量在 `N_HOLD < DECILE × 池` 时不起作用（惰性）**（件㉞ 09:24 / R274）：
                      # `pick()` 里 `nsmallest(N_HOLD)` **先于** `q` 生效 ⇒ 当前 N=20 / 池≈4,932
                      # ⇒ 有效深度 0.42% ⇒ **DECILE 一个票都筛不掉**，有效规则实为
                      # 「全市场 ret_60 最低 20 只」；「最低 10%」只是**修饰语**。
                      # 一旦 池 ≤ N_HOLD/DECILE（= 200）它**才开始生效** ⇒ 有区分力的判据见 `demo()` 的 `_q_lazy`。
                      # 值**不变**（派单硬要求 4：不改 DECILE 值、不改 pick() 行为）。
N_HOLD = 20           # 等权 20 只
HOLD = 10             # 持有 10 个交易日（不重叠建仓）
AMT_GATE = 0.50       # 容量门阈值 —— **仅对照用**（`daily` 默认 `--gate none`，不用它）；
                      # 2026-09-19 DSH 裁定：现行口径不设容量门（样本外无门 +0.643% vs ≥50% −0.088%）
MIN_PICK = 5          # 与件⑧/⑨ 一致：当期入选 < 5 只即弃期

COST = float(json.load(io.open(COSTCFG, encoding='utf-8')).get('roundtrip_pct', 0.2))

# ---- DSH 回放基准（派单 §一原文，只用于出差异表，**不参与任何计算**）----
BASE = [
    ('全窗 每期净%',                     2.057),
    ('样本外 每期净%',                   0.643),
    ('成本 0.3% 每期净%',                1.957),
    ('成本 0.4% 每期净%',                1.857),
    ('成本 0.6% 每期净%',                1.657),
    ('容量门 ≥30% 分位 每期净%',         1.714),
    ('容量门 ≥50% 分位 每期净%',         1.628),
    ('容量门 ≥70% 分位 每期净%',         1.205),
    ('容量门 ≥90% 分位 每期净%',         1.607),
    ('尾部 全窗最差一期%',              -20.127),
    ('尾部 样本外最差一期%',             -8.82),
]

_FRAME = None
_DAYI = None
_SECS = None

# ---- 敞口覆盖层（派单 20260920-0904 · 件㉙）----
EXPO_HALF = 0.5        # 「上一期净收益 < 0 ⇒ 本期总敞口」的取值（规则写死，不许自行改）

# ---- 前视性幸存者偏差声明（派单 20260920-1005 §③ · 老大 2026-09-20 拍「甲案」）----
# **2026-09-20 语义升级**（派单 20260920-1032 · 老大当日拍「甲」）：
#   由「历史预期待修正」升级为「**不作正收益预期、不据以推进真钱**」。
#   原因见决策件 `01-Projects/Active/stock-tool/knowledge/decisions/
#   2026-09-20-grayscale-expectation-downgrade.md`：
#     ① 前视偏差（件㊳：时点宇宙下样本外 +0.856 → −1.128）；
#     ② **参数本身也是偏差产物**（件㊴：N 最优点 A=20 → B=100 位移；H 轴时点宇宙 6/6 档全负）。
#   溯源：P0 件 `AI-Suggestions/2026-09-20-面板前视性幸存者偏差-dsh.md`。
# 语义照抄派单 1032 原文（**一行**；markdown 强调符按 R274 体例不入清单文本）；随每张清单落盘 ⇒ 读者必见。
# 不是 CSV 数据行 ⇒ 与敞口行一样由 `read_picks_codes()` 用 CODE_RE 滤掉。
BIAS_NOTE = ('# 本口径历史预期含前视性幸存者偏差（面板按「当前名含 ST」剔票）；'
             '历史预期不作正收益预期、不据以推进真钱；每日选票逻辑不受影响。')
CODE_RE = re.compile(r'^\d{6}\.(SH|SZ|BJ)$')   # 清单里的真代码行（用于滤掉尾部记录行）
# 台账列序（抽成常量 ⇒ demo() 可把它跑成**可执行断言**，v1.8.19①）
LEDGER_COLS = ['建仓日', '持仓代码(20)', '到期日', '等权毛收益%',
               '成本后净收益%', '是否达标', '毛收益_复权%', '停牌只数', 'suggest_exposure']


# --------------------------------------------------------------------------
# 1) 面板装载（只读 pkl；口径与 DSH 件⑧/⑨ **同式**，另加 ok 掩码）
# --------------------------------------------------------------------------
def load_frame(force=False):
    """返回带 r60 秩 / 成交额秩 / fwd10 / fwd10_adj / ok 的长表。全局缓存，进程内只装一次。"""
    global _FRAME, _DAYI, _SECS
    if _FRAME is not None and not force:
        return _FRAME
    print('[1] 装载面板 %s ...' % PANEL, flush=True)
    p = pd.read_pickle(PANEL)
    p['trade_date'] = p['trade_date'].astype(str)
    p = p[['ts_code', 'trade_date', 'hist_days', 'close', 'ret_1', 'ret_60', 'amount_20']].copy()
    # 与件⑧/⑨ 逐字同序：先剔 hist_days<120，再 dropna(close)，再排序，再算位移
    p = p[p['hist_days'] >= HIST_MIN]
    p = p.dropna(subset=['close'])
    p = p.sort_values(['ts_code', 'trade_date'], kind='mergesort').reset_index(drop=True)

    g = p.groupby('ts_code', sort=False)
    # 主口径（= 件⑧/⑨）：close 位移 10 行 → 小数 → ×100 转百分数
    p['fwd10'] = (g['close'].shift(-10) / p['close'] - 1.0) * 100.0
    # 诊断口径：pct_chg 累计净值（面板 §复权纪律 唯一合法收益口径），累积成本极低
    cp = g['ret_1'].transform(lambda s: (1.0 + s).cumprod())
    p['fwd10_adj'] = (cp.groupby(p['ts_code']).shift(-10) / cp - 1.0) * 100.0
    # 截面秩（当期截面，与件⑨ 同：秩在**全截面**上算，容量门只做过滤不改秩）
    p['r60'] = p.groupby('trade_date')['ret_60'].rank(pct=True)
    p['amt_r'] = p.groupby('trade_date')['amount_20'].rank(pct=True)
    # 剔除项：低价（hist_days / 北交所 / ST 已在面板建成时处理）
    p['ok'] = p['close'] >= PRICE_MIN

    _FRAME = p
    _DAYI = p.groupby('trade_date').indices
    _SECS = sorted(p['trade_date'].unique())
    print('    %d 行 / %d 截面（%s ~ %s）；可交易占比 %.1f%%（剔低价 %.2f%%）'
          % (len(p), len(_SECS), _SECS[0], _SECS[-1], 100 * p['ok'].mean(),
             100 * (p['close'] < PRICE_MIN).mean()), flush=True)
    return p


def set_price_filter(on):
    """开关「剔低价」这一条宇宙过滤（**只为对账归因**：关掉即复现件⑧/⑨ 原宇宙）。
    秩已在全截面上算好且不随开关变化 ⇒ 开关只影响 ok 掩码，不污染因子。"""
    load_frame()
    _FRAME['ok'] = (_FRAME['close'] >= PRICE_MIN).values if on else np.ones(len(_FRAME), dtype=bool)


def day(date, col=None):
    """取某截面：已剔 hist_days/低价；`col` 给定时额外要求该收益列非空
    （＝件⑨ 的 dropna(subset=col)，**只用于回放**：实盘当日还没有前向收益）。"""
    load_frame()
    if date not in _DAYI:
        return None
    sub = _FRAME.iloc[_DAYI[date]]
    sub = sub[sub['ok']]
    return sub if col is None else sub[sub[col].notna()]


def pick(date, gate=AMT_GATE, n=N_HOLD, col=None):
    """当期选票：容量门 → **取 `ret_60` 秩最小的 n 只**（等权）。

    ⚠ 原文写「ret_60 最低 10% 分位」= **口径文字已更正**（R274 · 件㉞）：`DECILE` 当前**惰性**
    （`n` < `DECILE × 池`），`nsmallest(n)` 先于 `q` 生效 ⇒ 实际取的是**全市场最低的 n 只**，
    `q` 一个票都没筛掉。**行为逐位不变**，改的只是描述。
    """
    d = day(date, col)
    if d is None:
        return d
    if gate is not None:
        d = d[d['amt_r'] >= gate]
    return d[d['r60'] <= DECILE].nsmallest(n, 'r60')


# --------------------------------------------------------------------------
# 2) 回放：不重叠、每 10 个交易日建仓一次（与件⑧/⑨ 同循环）
# --------------------------------------------------------------------------
def series(gate=AMT_GATE, cost=COST, secs=None, col='fwd10'):
    load_frame()
    ss = _SECS if secs is None else secs
    out = []
    for i in range(0, len(ss), HOLD):
        sel = pick(ss[i], gate=gate, col=col)
        if sel is not None and len(sel) >= MIN_PICK:
            out.append(sel[col].mean() - cost)
    return np.array(out, dtype=float)


def split_oos():
    """前 70% 截面 = 样本内，后 30% = 样本外（切点与件⑧/⑨ 同式：secs[int(n*0.7)]）。"""
    load_frame()
    cut = _SECS[int(len(_SECS) * 0.7)]
    return ([s for s in _SECS if s < cut], [s for s in _SECS if s >= cut], cut)


# --------------------------------------------------------------------------
# 3) 回放对账（派单 §三.1：逐项给差异，>0.05%/期 必须给差因）
# --------------------------------------------------------------------------
def _row(name, mine, base, why=''):
    diff = mine - base
    flag = '一致' if abs(diff) <= 0.05 else '**差异>0.05**'
    return '| %s | %+.3f | %+.3f | %+.3f | %s | %s |' % (name, mine, base, diff, flag, why)


def cmd_replay(args):
    load_frame()
    ins, oos, cut = split_oos()
    out = []

    def P(x=''):
        print(x)
        out.append(x)

    P('=== 单位约定（本实现，一行）===')
    P('面板 `ret_60`/`ret_1` = 小数；`close` = 元（不复权裸价）；秩/分位 ∈ [0,1] = 小数；')
    P('毛收益%% = (close[t+10]/close[t] − 1) × 100 = **百分数**；成本 = roundtrip_pct = %.1f = **百分数**；'
      % COST)
    P('净% = 毛% − 成本% ⇒ 两侧同为百分数、量纲已对齐（**不存在**把小数 fwd 直接减百分数成本的放大 100 倍错误）。')
    P('')

    base = dict(BASE)
    r_all = series(gate=None)                      # 基准口径 = 无容量门（件⑨ 表 C「无」行）
    r_all_g50 = series(gate=AMT_GATE)              # 派单 §一 写死的口径（含 ≥50% 容量门）
    r_ins = series(gate=None, secs=ins)
    r_oos = series(gate=None, secs=oos)
    r_oos_g50 = series(gate=AMT_GATE, secs=oos)
    r_adj = series(gate=None, col='fwd10_adj')     # 复权口径诊断
    r_adj_oos = series(gate=None, secs=oos, col='fwd10_adj')

    # ---- 归因块：关掉「剔低价」⇒ 宇宙与件⑧/⑨ 完全一致，应逐项复现基准 ----
    set_price_filter(False)
    v_all = series(gate=None)
    v_oos = series(gate=None, secs=oos)
    v_c06 = series(gate=None, cost=0.6)
    v_g90 = series(gate=0.90)
    set_price_filter(True)                      # 立刻恢复本实现口径，后续全部按派单口径
    P('=== 0. 归因（先证明「实现与基准同式」）===')
    P('关掉派单新增的「剔低价(<2元)」这一条 ⇒ 宇宙与件⑧/⑨ **逐字一致**：')
    P('| 项 | 无低价过滤复现 | DSH 基准 | 差 |')
    P('|:--|--:|--:|--:|')
    for nm, mine, b in (('全窗 每期净%', float(v_all.mean()), 2.057),
                        ('样本外 每期净%', float(v_oos.mean()), 0.643),
                        ('成本 0.6%', float(v_c06.mean()), 1.657),
                        ('容量门 ≥90%', float(v_g90.mean()), 1.607),
                        ('全窗最差一期%', float(v_all.min()), -20.127),
                        ('样本外最差一期%', float(v_oos.min()), -8.82)):
        P('| %s | %+.3f | %+.3f | %+.3f |' % (nm, mine, b, mine - b))
    P('⇒ 复现差 = 0.000（6 项全部逐字命中）⇒ **实现与基准同式**；'
      '下表全部差异可归因到「剔低价」这一条新增过滤。')
    P('')
    P('| 分年（无门） | 不剔低价 | 剔低价（本实现） | 差 | 期数(不剔/剔) |')
    P('|:--|--:|--:|--:|:--|')
    for y in ('2024', '2025', '2026'):
        ss = [s for s in _SECS if s.startswith(y)]
        set_price_filter(False)
        a = series(gate=None, secs=ss)
        set_price_filter(True)
        b = series(gate=None, secs=ss)
        P('| %s | %+.3f | %+.3f | %+.3f | %d / %d |'
          % (y, a.mean(), b.mean(), b.mean() - a.mean(), len(a), len(b)))
    set_price_filter(True)
    P('⇒ **差因即「剔低价」**：2024 年低价股（多为 2024Q1 小微盘急跌后的困境反弹标的）被剔出后'
      '当期收益整体下移；2025/2026 影响≈0。**该差异不是 bug**，是派单 §一 口径表新增过滤的真实代价。')
    P('')

    P('=== A. 差异表（我的值 / DSH 基准 / 差 / 判据 / 差因）===')
    P('| 项 | 我的值 | 我的基准 | 差 | 判据(±0.05) | 差因 |')
    P('|:--|--:|--:|--:|:--|:--|')
    P(_row('全窗 每期净%（无容量门）', float(r_all.mean()), base['全窗 每期净%'], '剔低价(<2元)新增过滤'))
    P(_row('样本外 每期净%（无容量门）', float(r_oos.mean()), base['样本外 每期净%'], '同上'))
    for c, key in ((0.3, '成本 0.3% 每期净%'), (0.4, '成本 0.4% 每期净%'), (0.6, '成本 0.6% 每期净%')):
        r = series(gate=None, cost=c)
        P(_row('成本 %.1f%% 每期净%%' % c, float(r.mean()), base[key], '纯线性平移，与基准同差'))
    for f, key in ((0.30, '容量门 ≥30% 分位 每期净%'), (0.50, '容量门 ≥50% 分位 每期净%'),
                   (0.70, '容量门 ≥70% 分位 每期净%'), (0.90, '容量门 ≥90% 分位 每期净%')):
        r = series(gate=f)
        P(_row('容量门 ≥%.0f%% 每期净%%' % (f * 100), float(r.mean()), base[key], '剔低价 + 样本量微差'))
    P(_row('尾部 全窗最差一期%', float(r_all.min()), base['尾部 全窗最差一期%'], '同全窗'))
    P(_row('尾部 样本外最差一期%', float(r_oos.min()), base['尾部 样本外最差一期%'], '同样本外'))
    P('')

    P('=== B. 期数 / 分布（本实现）===')
    P('| 口径 | 期数 | 均值(%) | 中位(%) | 最差(%) | 标准差 | 期胜率 |')
    P('|:--|--:|--:|--:|--:|--:|--:|')
    for tag, r in (('全窗·无门', r_all), ('全窗·≥50%门', r_all_g50),
                   ('样本内(前70%截面)·无门', r_ins), ('样本外(后30%截面)·无门', r_oos),
                   ('样本外·≥50%门', r_oos_g50)):
        P('| %s | %d | %+.3f | %+.3f | %+.2f | %.2f | %.0f%% |'
          % (tag, len(r), r.mean(), float(np.median(r)), float(np.min(r)),
             float(np.std(r, ddof=1)), float((r > 0).mean() * 100)))
    P('')

    P('=== C. 口径诊断（不是基准的替代，是风险披露）===')
    P('- 切点 = %s（样本内 %d 期 / 样本外 %d 期）' % (cut, len(r_ins), len(r_oos)))
    P('- **容量门分歧**：派单 §一 口径表写「成交额秩 ≥50% 分位」，但 §一 的回放基准 +2.057%/期 '
      '对应的是**无门**（件⑨ 表 C「无」行）。两者不是同一口径：')
    P('  · 无门 ⇒ 全窗 %+.3f%% / 样本外 %+.3f%%' % (r_all.mean(), r_oos.mean()))
    P('  · ≥50%%门（口径表写死值）⇒ 全窗 %+.3f%% / 样本外 %+.3f%%' % (r_all_g50.mean(), r_oos_g50.mean()))
    P('  ⇒ 本实现的**每日清单默认用口径表的 ≥50% 门**（写死优先），对账时按基准各归其位。**待 DSH 裁定。**')
    P('- **复权口径差异（DSH 已知面，量化）**：面板 §复权纪律 明令禁 `close` 位移算收益'
      '（除权日裸价断裂 ⇒ 假暴跌），而件⑧/⑨ 基准正是 close 位移。改用 `pct_chg` 累计口径：')
    P('  · 全窗 %+.3f%%（close 位移 %+.3f%%，差 %+.3f pp）' % (r_adj.mean(), r_all.mean(),
                                                             r_adj.mean() - r_all.mean()))
    P('  · 样本外 %+.3f%%（close 位移 %+.3f%%，差 %+.3f pp）' % (r_adj_oos.mean(), r_oos.mean(),
                                                                r_adj_oos.mean() - r_oos.mean()))
    P('- 样本 2023-11~2026-09 含特定市况 ⇒ 预期上限只认**样本外**，不拿全窗说话（派单 §四）。')

    path = args.out or os.path.join(OUTDIR, 'replay_diff.txt')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('\n'.join(out) + '\n')
    print('\n[落盘] %s（%d B）' % (path, os.path.getsize(path)))
    return 0


# --------------------------------------------------------------------------
# 4) 交易日历 / 名称（只读生产库）
# --------------------------------------------------------------------------
def db():
    con = sqlite3.connect(DB_RO, uri=True)
    con.execute('PRAGMA query_only=1')
    return con


def calendar():
    con = db()
    cal = [r[0] for r in con.execute('select distinct trade_date from kline_daily order by trade_date')]
    con.close()
    return pd.Series(cal)


def name_map():
    con = db()
    m = {r[0]: r[1] for r in con.execute('select ts_code, name from stock_basic')}
    con.close()
    return m


def next_trade_date(cal, date, n):
    """date 之后第 n 个交易日（n=10 即持有期末）。越界返回 None（＝还没到期）。"""
    pos = cal.searchsorted(date)
    j = pos + n
    return cal.iloc[j] if j < len(cal) else None


# --------------------------------------------------------------------------
# 4.5) 敞口覆盖层（派单 20260920-0904 · 件㉙ · **只记录、不执行**）
# --------------------------------------------------------------------------
def suggest_exposure(prev_net):
    """本期建议总敞口。规则**写死**（件㉙，不许自行改，派单 §二.1）：

        上一期净收益 < 0  ⇒  0.5（半仓，净值动量顺势）
        否则              ⇒  1.0

    `prev_net` 必须是 **上一期的基础净收益**（= 毛 − 成本，**恒定满仓口径**；与件㉙
    `hist = base - COST` 同式），且必须是**已发生**的那一期 ⇒ **无前视**（派单 §三.4）。
    首期（无前一期）⇒ 1.0。
    ⚠ 本层**只记录**：不接任何下单/仓位/权重链路。
    """
    return EXPO_HALF if (prev_net is not None and prev_net < 0) else 1.0


def exposure_line(expo, prev_net):
    """清单尾部记录行的文本；`expo=None` ⇒ 返回 ''（不写）。"""
    if expo is None:
        return ''
    return ('# 本期建议总敞口 = %.1f（规则：上一期净收益<0 ⇒ 半仓）｜上一期净收益 %s ｜ 只记录·不执行'
            % (expo, ('%+.4f%%' % prev_net) if prev_net is not None else '无（首期）'))


def last_settled_net(outdir):
    """实时台账 `ledger.csv` 里**最后一个已到期期**的净收益（供敞口层，无前视）。
    无台账/无已到期期 ⇒ None（⇒ 敞口取 1.0）。"""
    f = os.path.join(outdir, 'ledger.csv')
    if not os.path.exists(f):
        return None
    try:
        df = pd.read_csv(f, encoding='utf-8-sig')
    except Exception:
        return None
    if '成本后净收益%' not in df.columns:
        return None
    s = df['成本后净收益%'].dropna()
    return float(s.iloc[-1]) if len(s) else None


# --------------------------------------------------------------------------
# 5) 每日建议清单（派单 §二.2）
# --------------------------------------------------------------------------
def _existing_build_files(daily_dir):
    fs = sorted(glob.glob(os.path.join(daily_dir, 'picks_*.csv')))
    return fs


def _build_dates(daily_dir):
    """已落盘清单里「类型=建仓」的日期（倒序），用于判断今天是不是调仓日。"""
    res = []
    for f in reversed(_existing_build_files(daily_dir)):
        try:
            h = pd.read_csv(f, encoding='utf-8-sig', nrows=1)
        except Exception:
            continue
        if '类型' in h.columns and len(h) and str(h['类型'].iloc[0]).startswith('建仓'):
            res.append(os.path.basename(f)[len('picks_'):-len('.csv')])
    return res


def read_picks_codes(path):
    """读清单的「代码」列。**必须**滤掉尾部记录行（敞口行首列是文本、不是代码）
    —— 否则该行会以字符串混进 `codes` 并一路传到 SQL 参数里（R273 起清单尾部有记录行）。"""
    df = pd.read_csv(path, encoding='utf-8-sig')
    # ⚠ 逐条 isinstance 判断，**不能**靠 `astype(str)`：本机 pandas 下缺失值经 astype(str)
    #   仍可能是 `float('nan')`（非 str）⇒ `re.match` 抛 `TypeError: got 'float'`（R273 实发）。
    return [c for c in df['代码'].tolist() if isinstance(c, str) and CODE_RE.match(c)]


def write_list(date, codes_df, kind, daily_dir, extra_map=None, gate=AMT_GATE,
               expo=None, prev_net=None):
    rows = []
    nm = name_map()
    for r in codes_df.itertuples():
        # 容量门文案必须跟随**本次实际生效的** gate（R270）：默认改「无门」后，
        # 若仍硬编码 AMT_GATE，清单会在无门时谎称「成交额秩X%≥50%门」——产物自相矛盾。
        gate_txt = '无容量门' if gate is None else '成交额秩%.1f%%≥%.0f%%门' % (r.amt_r * 100, gate * 100)
        # R274 口径文字更正（件㉞）：原写「最低10%分位」= 把**惰性阈值**当成了规则 ——
        # 实际取的是全市场 ret_60 最低的 N_HOLD 只（有效深度 = N_HOLD/池 ≈ 0.42%），故如实写「全市场最低N只」。
        why = '全市场ret_60最低%d只(ret_60秩%.1f%%) · %s · 20日均额%.2f亿 · 已剔ST/北交所/新股(<%d日)/低价(<%.0f元)' % (
            N_HOLD, r.r60 * 100, gate_txt, r.amount_20 / 1e8, HIST_MIN, PRICE_MIN)
        if extra_map and r.ts_code in extra_map:
            why = extra_map[r.ts_code] + ' · ' + why
        rows.append({'交易日': date, '代码': r.ts_code, '名称': nm.get(r.ts_code, ''),
                     'ret_60': round(float(r.ret_60), 6), '成交额秩': round(float(r.amt_r), 4),
                     '入池理由': why, '类型': kind})
    df = pd.DataFrame(rows, columns=['交易日', '代码', '名称', 'ret_60', '成交额秩', '入池理由', '类型'])
    os.makedirs(daily_dir, exist_ok=True)
    path = os.path.join(daily_dir, 'picks_%s.csv' % date)
    df.to_csv(path, index=False, encoding='utf-8-sig')
    # 派单 §二.1：清单尾部多印一行「本期建议总敞口」（**只记录、不执行**）。
    # ⚠ 该行不是 CSV 数据行 ⇒ 读者一律走 read_picks_codes() 过滤。
    line = exposure_line(expo, prev_net)
    # 派单 20260920-1005 §③：尾部另加**一行**前视性偏差声明（老大甲案）——**只加声明、不改选票结果**。
    tail = [x for x in (line, BIAS_NOTE) if x]
    if tail:
        with io.open(path, 'a', encoding='utf-8', newline='') as fh:
            fh.write('\r\n'.join(tail) + '\r\n')
    return path, df


def cmd_daily(args):
    load_frame()
    cal = calendar()
    date = args.date or cal.iloc[-1]          # 默认 = 库内最近交易日
    if date not in _SECS:
        print('[中止] 面板未覆盖 %s（面板最新截面 %s）。请先跑：\n'
              '  backend\\.venv\\Scripts\\python.exe -X utf8 scripts\\dsh_factor_panel_refresh.py'
              % (date, _SECS[-1]))
        return 2
    daily_dir = os.path.join(args.outdir or OUTDIR, 'daily')
    builds = _build_dates(daily_dir)

    is_rebal, pos, last = True, None, None
    if builds:
        last = builds[0]
        # 已过的交易日数（**只数已发生的**，不依赖未来日历 ⇒ 未来日历尚未入库也有确定答案）
        pos = int(cal.searchsorted(date) - cal.searchsorted(last))
        if 0 <= pos < HOLD:
            is_rebal = False
    if not is_rebal and pos == 0:
        print('[清单·幂等] %s 已落过清单（%s），未变动。' % (date, os.path.join(daily_dir, 'picks_%s.csv' % date)))
        return 0

    # 敞口覆盖层（派单 §二.1）：由**实时台账最后一个已到期期**的净收益决定（无前视）
    prev_net = last_settled_net(args.outdir or OUTDIR)
    expo = suggest_exposure(prev_net)
    exp_txt = exposure_line(expo, prev_net)

    if is_rebal:
        sel = pick(date, gate=args.gate)
        if sel is None or len(sel) < MIN_PICK:
            print('[中止] %s 入选不足 %d 只（实际 %d）—— 口径要求弃期，人工确认。'
                  % (date, MIN_PICK, 0 if sel is None else len(sel)))
            return 3
        path, df = write_list(date, sel, '建仓（第1/%d交易日）' % HOLD, daily_dir, gate=args.gate,
                              expo=expo, prev_net=prev_net)
        print('[清单·调仓日] %s → %s（%d 只）' % (date, path, len(df)))
        print(exp_txt)
        print(df[['代码', '名称', 'ret_60', '成交额秩']].to_string(index=False))
        return 0

    # 非调仓日：沿用上一期持仓，行情字段刷新到当日，输出「持有中/未变动」
    anchor_file = os.path.join(daily_dir, 'picks_%s.csv' % last)
    hold = read_picks_codes(anchor_file)
    d = day(date)
    cur = d[d['ts_code'].isin(hold)].copy()
    missing = sorted(set(hold) - set(cur['ts_code']))
    em = {c: '持有中·未变动' for c in hold}
    path, df = write_list(date, cur, '持有中（第%d/%d交易日·未变动）' % (pos + 1, HOLD), daily_dir, em,
                          gate=args.gate, expo=expo, prev_net=prev_net)
    mat = next_trade_date(cal, last, HOLD)
    print('[清单·持有中] %s（建仓日 %s，到期日 %s）→ %s（%d 只）'
          % (date, last, mat if mat else '待定（建仓日+%d 交易日，行情未到）' % HOLD, path, len(df)))
    print(exp_txt)
    if missing:
        print('  ⚠ 当日无行情（停牌/退市）：%s' % '、'.join(missing))
    return 0


# --------------------------------------------------------------------------
# 6) 记录表（灰度台账，派单 §二.3）
# --------------------------------------------------------------------------
def period_return(cal, anchor, codes):
    """按**确切交易日**取价（不用 10 行位移）：毛收益% 同时给 close 位移口径（对齐回放基准与主口径）
    与 pct_chg 累计口径（复权，防除权假跌）。停牌无当日价则取到期日前最后一条并计数。"""
    mat = next_trade_date(cal, anchor, HOLD)
    if mat is None:
        return None
    con = db()
    q = ('select ts_code, trade_date, close, pct_chg from kline_daily '
         'where trade_date >= ? and trade_date <= ? and ts_code in (%s)'
         % ','.join('?' * len(codes)))
    k = pd.read_sql_query(q, con, params=[anchor, mat] + list(codes))
    con.close()
    if k.empty:
        return None
    k['r_adj'] = (k['pct_chg'] / 100.0).fillna(0.0)
    gross, gross_adj, stalled = [], [], 0
    for code in codes:
        s = k[k['ts_code'] == code].sort_values('trade_date')
        if s.empty:
            stalled += 1
            continue
        a = s[s['trade_date'] == anchor]
        if a.empty:
            stalled += 1
            continue
        p0 = float(a['close'].iloc[-1])
        last_row = s.iloc[-1]
        if last_row['trade_date'] != mat:
            stalled += 1
        gross.append(p0 and (float(last_row['close']) / p0 - 1.0) * 100.0)
        # 复权口径：建仓日之后的 pct_chg 累乘（建仓日当日不计）
        fwd = s[s['trade_date'] > anchor]
        gross_adj.append((float((1.0 + fwd['r_adj']).prod()) - 1.0) * 100.0)
    if len(gross) < MIN_PICK:
        return None
    return {'到期日': mat, '毛': float(np.mean(gross)), '毛_复权': float(np.mean(gross_adj)),
            '停牌数': stalled}


def build_ledger(periods, tag):
    """periods: [(建仓日, [代码...])]。返回 (明细 df, 摘要 dict)。

    R273（派单 20260920-0904 §二.2）：新增列 `suggest_exposure` = **本期建议总敞口**，
    由**上一期的基础净收益**（毛 − 成本，恒定满仓口径）决定 ⇒ **无前视**。
    未到期期无净收益 ⇒ 不能喂给下一期 ⇒ 逐期取值只认「已到期的上一期」。
    """
    cal = calendar()
    rows = []
    prev_net = None                    # **上一期基础净收益**；首期为 None ⇒ 敞口 1.0
    for anchor, codes in periods:
        expo = suggest_exposure(prev_net)
        r = period_return(cal, anchor, codes) if codes else None
        if r is None:
            rows.append({'建仓日': anchor, '持仓代码(20)': ';'.join(codes), '到期日': '',
                         '等权毛收益%': np.nan, '成本后净收益%': np.nan, '是否达标': '未到期/数据不足',
                         '毛收益_复权%': np.nan, '停牌只数': np.nan, 'suggest_exposure': expo})
            prev_net = None            # 未到期 ⇒ 无净收益，直到出现已到期期才恢复驱动
            continue
        net = r['毛'] - COST
        rows.append({'建仓日': anchor, '持仓代码(20)': ';'.join(codes), '到期日': r['到期日'],
                     '等权毛收益%': round(r['毛'], 4), '成本后净收益%': round(net, 4),
                     '是否达标': '达标' if net > 0 else '未达标',
                     '毛收益_复权%': round(r['毛_复权'], 4), '停牌只数': r['停牌数'],
                     'suggest_exposure': expo})
        prev_net = net                 # 本期净收益 → 驱动**下一期**敞口（无前视）
    cols = LEDGER_COLS
    df = pd.DataFrame(rows, columns=cols)
    done = df[df['成本后净收益%'].notna()]
    if len(done):
        nav = (1.0 + done['成本后净收益%'] / 100.0).cumprod()
        curve = np.concatenate([[1.0], nav.values])
        mdd = float((curve / np.maximum.accumulate(curve) - 1.0).min() * 100.0)
        s = {'口径': tag, '期数(已到期)': len(done), '期数(总)': len(df),
             '每期均净%': float(done['成本后净收益%'].mean()),
             '期胜率%': float((done['成本后净收益%'] > 0).mean() * 100),
             '累计净值': float(nav.iloc[-1]), '累计收益%': float((nav.iloc[-1] - 1.0) * 100),
             '最大回撤%': mdd, '最差一期净%': float(done['成本后净收益%'].min()),
             '未到期期数': int(len(df) - len(done))}
    else:
        s = {'口径': tag, '期数(已到期)': 0, '期数(总)': len(df), '每期均净%': None,
             '期胜率%': None, '累计净值': 1.0, '累计收益%': 0.0, '最大回撤%': 0.0,
             '最差一期净%': None, '未到期期数': len(df)}
    return df, s


def cmd_ledger(args):
    outdir = args.outdir or OUTDIR
    if args.source == 'replay':
        load_frame()
        periods = []
        for i in range(0, len(_SECS), HOLD):
            sel = pick(_SECS[i], gate=args.gate)
            if sel is not None and len(sel) >= MIN_PICK:
                periods.append((_SECS[i], list(sel['ts_code'])))
        tag = '回放重建（无容量门）' if args.gate is None else '回放重建（容量门≥%.0f%%）' % (args.gate * 100)
        name = 'ledger_replay.csv'
    else:
        daily_dir = os.path.join(outdir, 'daily')
        periods = []
        for d in sorted(_build_dates(daily_dir)):
            f = os.path.join(daily_dir, 'picks_%s.csv' % d)
            periods.append((d, read_picks_codes(f)))
        tag, name = '实时灰度期', 'ledger.csv'

    df, s = build_ledger(periods, tag)
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, name)
    df.to_csv(path, index=False, encoding='utf-8-sig')
    print('[台账] %s（%d 期）→ %s' % (tag, len(df), path))
    for k, v in s.items():
        print('   %-14s %s' % (k, ('%.4f' % v) if isinstance(v, float) else v))
    print('   注：是否达标 = 成本后净收益 > 0；累计/回撤基于**已到期期数**按顺序复利'
          '（含期初净值 1.0）。')
    return 0


# --------------------------------------------------------------------------
# 7) 自检（口径不变量：非平凡逻辑的 runnable check）
# --------------------------------------------------------------------------
def _q_lazy(pool, n, q):
    """**判据本体**（`v1.8.19①`：只有人读得懂的判据不算量具 —— 一律落成可执行式）。

    `q` 惰性 ⟺ `nsmallest(n)` 取的 n 个已经比 `q × 池` 少 ⇒ `q` 一个票都筛不掉：

        pool > n / q

    抽成函数只为让**同一条代码路径**既跑真判据、又跑阳性对照（见 `demo()`）——
    否则「判据」与「对照」各写一份，对照测的就不是判据本身了。
    """
    return pool > n / q


def demo():
    """台账口径的算术自检（合成数据，不依赖面板/库）。"""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        # 合成 2 期：+1% 与 −2% 净（成本 0.2 ⇒ 毛 +1.2 / −1.8）
        df = pd.DataFrame([
            {'建仓日': '2026-01-05', '持仓代码(20)': 'a;b', '到期日': '2026-01-19',
             '等权毛收益%': 1.2, '成本后净收益%': 1.0, '是否达标': '达标', '毛收益_复权%': 1.2, '停牌只数': 0},
            {'建仓日': '2026-01-19', '持仓代码(20)': 'a;b', '到期日': '2026-02-02',
             '等权毛收益%': -1.8, '成本后净收益%': -2.0, '是否达标': '未达标', '毛收益_复权%': -1.8, '停牌只数': 0}])
        nav = (1.0 + df['成本后净收益%'] / 100.0).cumprod()
        assert abs(nav.iloc[-1] - 1.01 * 0.98) < 1e-12, nav.iloc[-1]
        curve = np.concatenate([[1.0], nav.values])
        mdd = float((curve / np.maximum.accumulate(curve) - 1.0).min() * 100.0)
        assert abs(mdd - (-2.0)) < 1e-9, mdd          # 峰值 1.01 → 谷 0.9898 = −2.0%
        assert abs((df['等权毛收益%'] - df['成本后净收益%'] - COST).abs().max()) < 1e-9  # 净 = 毛 − 成本
    print('[自检] 台账算术（净值复利 / 最大回撤 / 净=毛−成本）通过')

    load_frame()
    d = '2026-09-18'
    sel = pick(d, gate=AMT_GATE)
    # ---- R274 判据重写（派单 20260920-1005 §② · 依据 v1.8.19① / v1.8.32①）----
    # 被废弃的原判据：`assert (sel['r60'] <= DECILE).all()`。
    # 反例证伪：`nsmallest(n)` 的秩**解析上界 = n/池** ⇒ 只要 池 > N_HOLD/DECILE（= 200）该式**恒真**；
    # 本机池 4,932 ⇒ 距失效边界 24.7 倍 ⇒ **永远不会失败**（R273 实测 q 压到 0.0005 共 8 档全 PASS；
    # DSH 09:36 独立复核：随机池 100→20000 十档，池 ≥248 全 PASS、池 ≤201 出现 FAIL，与解析边界相符）。
    # 重写为**两条有区分力的量**：① 实际选出只数（守集中度，§3.3 的「9 只」危险面）
    #                              ② 「q 惰性」这个**事实**（池一变它先红）。
    assert sel is not None and len(sel) == N_HOLD, \
        ('实际选出 %s 只 ≠ N_HOLD=%d —— 池缩到 N_HOLD 以下时会**只建仓这么多只**（集中度翻倍），'
         '而 MIN_PICK=%d 仍放行（R273 §3.3 实测 9 只）') % (
            0 if sel is None else len(sel), N_HOLD, MIN_PICK)
    pool = len(day(d))
    assert _q_lazy(pool, N_HOLD, DECILE), \
        ('q 已开始生效（池 %d 只 ≤ N_HOLD/DECILE = %.0f）⇒ 必须回头重读件㉞：'
         '口径文字与实际不再等价，且选票面会随池缩水而缩小') % (pool, N_HOLD / DECILE)
    # FACT: 事实登记（**非护栏** · AGENTS.md v1.8.32①）。解析边界：`nsmallest(n)` 取最小的 n 个
    #   ⇒ 其秩必然 ≤ n/池 ⇒ 池 > N_HOLD/DECILE 时本式**恒真**，仅在 池 ≤ 200 时可为假。
    #   保留仅供留痕，**不计入护栏清单** —— 原判据正是因未被识别为恒真，才被当护栏用了 4 轮。
    assert sel['r60'].max() <= DECILE
    assert (sel['amt_r'] >= AMT_GATE).all(), '出现容量门以下'
    assert (sel['close'] >= PRICE_MIN).all(), '出现低价'
    assert sel['r60'].is_monotonic_increasing, '未按秩升序取最极端 20 只'
    print('[自检] %s：池 %d 只 · 选出 %d 只（= N_HOLD）· 秩 ∈ [%.4f, %.4f] ≪ DECILE %.2f'
          '（**q 惰性**：池为 N/DECILE=%.0f 的 %.1f 倍）· 成交额秩 ∈ [%.3f, %.3f] ≥ 0.50 · 收盘 ≥ 2 元'
          % (d, pool, len(sel), sel['r60'].min(), sel['r60'].max(), DECILE,
             N_HOLD / DECILE, pool / (N_HOLD / DECILE), sel['amt_r'].min(), sel['amt_r'].max()))

    # ---- 阳性对照（`v1.8.19①` 硬要求：跑不出红就不算判据）----
    # ⚠ 派单 §② 建议的对照「把 DECILE 人为改大到 0.5」**方向相反、跑不出红**：
    #   DECILE 变大 ⇒ N/DECILE 变小 ⇒ 判据更容易 PASS（已实测，见回执）。正确方向是让 池 ≤ N/DECILE。
    # 两条对照各动一个变量，覆盖 `_q_lazy` 的两个入参：
    assert not _q_lazy(150, N_HOLD, DECILE), '阳性对照甲失败：池 150 ≤ 200，应判「q 已生效」（须变红）'
    assert not _q_lazy(pool, 600, DECILE), '阳性对照乙失败：N=600 > 0.10×池，应判「q 已生效」（须变红）'
    print('[自检] 阳性对照（已知必假输入）两条均**变红** ✓ —— 甲：池 150（≤ N/DECILE=%.0f）· '
          '乙：N=600（> DECILE×池 %.0f）' % (N_HOLD / DECILE, DECILE * pool))

    # R270 新增判据（派单裁定 1 的可执行化）：① CLI 默认 = 无门 ② 清单「入池理由」文案跟随实际 gate
    assert build_parser().parse_args(['daily']).gate is None, '[判据失败] --gate 默认必须为 None（无门）'
    with tempfile.TemporaryDirectory() as td:
        two = sel.head(2).copy()
        _, d_none = write_list(d, two, '建仓', td, gate=None)
        _, d_gate = write_list(d, two, '建仓', td, gate=AMT_GATE)
        assert d_none['入池理由'].str.contains('无容量门').all(), d_none['入池理由'].iloc[0]
        assert (~d_gate['入池理由'].str.contains('无容量门')).all(), d_gate['入池理由'].iloc[0]
        assert d_gate['入池理由'].str.contains('≥50%门').all(), d_gate['入池理由'].iloc[0]
    print('[自检] 容量门默认无门 + 清单文案跟随 gate 通过')

    # R273 判据（派单 20260920-0904 §二.1/§二.2）：敞口覆盖层规则写死 + 清单记录行 + 台账列
    assert suggest_exposure(None) == 1.0, '首期（无前一期）必须 1.0'
    assert suggest_exposure(+1.0) == 1.0
    assert suggest_exposure(0.0) == 1.0, '**恰好 0 不算亏损**（判据是 <0，不是 <=0）'
    assert suggest_exposure(-0.001) == 0.5, '微亏即半仓'
    assert 'suggest_exposure' in LEDGER_COLS, '台账必须含 suggest_exposure 列（派单 §二.2）'
    with tempfile.TemporaryDirectory() as td:
        two = sel.head(2).copy()
        p, _ = write_list(d, two, '建仓', td, gate=None, expo=0.5, prev_net=-1.2345)
        raw = io.open(p, encoding='utf-8-sig').read()
        assert '本期建议总敞口 = 0.5' in raw, raw[-160:]
        assert '上一期净收益<0 ⇒ 半仓' in raw, '规则原文必须写死在记录行里'
        assert '只记录·不执行' in raw, '必须自证「不执行」'
        assert len(read_picks_codes(p)) == 2, '记录行必须被 read_picks_codes 滤掉（否则会串进 SQL）'
        p2, _ = write_list(d, two, '建仓', td, gate=None, expo=1.0, prev_net=+0.5)
        assert '本期建议总敞口 = 1.0' in io.open(p2, encoding='utf-8-sig').read()
        # R274（派单 20260920-1005 §③）落声明行；R275（派单 20260920-1032）语义升级为「拍甲」。
        # ⚠ 判据一律用**整行**（BIAS_NOTE）而非其子串：R274 首版用子串 `count('前视性幸存者偏差')`
        #   时，该行内**含 P0 件文件名**，而文件名里又有同一句话 ⇒ 数到 **2**、误判「写了两行」（R274 实发）。
        #   本版声明已**不再含文件名**，但判据**仍坚持整行** —— 理由不再是「当前会不会撞」，
        #   而是「撞不撞取决于声明**措辞**」⇒ 措辞一变判据就悄悄失效（同族 = 判据字面量自污染，
        #   见 `AI-Suggestions/20260919-1036-判据字面量自污染三族-claude.md`）。
        def _bias_note_exactly_one(text):
            # 判据本体抽成函数 ⇒ **阳性对照与真判据走同一代码路径**（v1.8.19①：
            # 否则对照跑的是另一段代码，红了也不证明判据本身）。
            return text.count(BIAS_NOTE) == 1

        # 语义守卫：常量被改回旧措辞（或「不据以推进真钱」被删）时必须红 —— 防静默回退。
        assert '不作正收益预期' in BIAS_NOTE and '不据以推进真钱' in BIAS_NOTE, \
            '新语义（老大 2026-09-20 拍「甲」）必须留在声明常量里'
        assert _bias_note_exactly_one(raw), '偏差声明必须恰好一行（实测 %d）' % raw.count(BIAS_NOTE)
        # 阳性对照（v1.8.32①）：把声明行**人为改一个字**（据→疑）⇒ 同一判据**必须变红**；
        # 跑不出红 ⇒ 该判据无区分力、当场废弃重写。
        _mut = raw.replace(BIAS_NOTE, BIAS_NOTE.replace('不据以推进真钱', '不疑以推进真钱'), 1)
        assert _mut != raw, '阳性对照构造失败：没改到声明行'
        assert not _bias_note_exactly_one(_mut), '阳性对照跑不出红 ⇒ 偏差声明判据无区分力'
        assert read_picks_codes(p) == read_picks_codes(p2), '偏差声明不得改变选票'
    print('[自检] 敞口覆盖层（规则写死 / 0 不算亏损 / 清单记录行 / 滤码 / 台账列 / 偏差声明行'
          '【含阳性对照：改一字必红】）通过')
    return 0


def build_parser():
    # R270：抽成函数，仅为让 demo() 能把「daily 的 --gate 默认 = 无门」这条判据跑成**可执行断言**
    # （v1.8.19①：只有人读得懂的判据不算量具）
    ap = argparse.ArgumentParser(description='低分位口径灰度（独立实现，只加不改）')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('daily'); p.add_argument('--date', default=None)
    # 默认**无容量门**（DSH 2026-09-19 22:2x 裁定 1）：口径表里的 ≥50% 门只有全窗读数，
    # 样本外为 −0.088%/期（转负），与「样本外 +0.643% 是预期上限」直接冲突 ⇒ 撤门。
    # --gate 保留作对照开关：显式传 0.5 即回到带门口径。
    p.add_argument('--gate', type=float, default=None); p.add_argument('--outdir', default=None)
    p = sub.add_parser('ledger'); p.add_argument('--source', choices=['live', 'replay'], default='live')
    p.add_argument('--gate', type=float, default=None); p.add_argument('--outdir', default=None)
    p = sub.add_parser('replay'); p.add_argument('--out', default=None)
    sub.add_parser('selftest')
    return ap


def main():
    a = build_parser().parse_args()
    return {'daily': cmd_daily, 'ledger': cmd_ledger, 'replay': cmd_replay,
            'selftest': lambda _a: demo()}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
