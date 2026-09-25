# -*- coding: utf-8 -*-
"""零缺口纯 K 线量价因子（E2 首批 4 个 + 续单补齐 4 个）。

全部因子只用 kline_daily 的 OHLC / pre_close / pct_chg / vol 即可算，无 float_share/分钟线
依赖（零缺口）。分层沿用 financial_factor_service：纯函数可测 + IO 分离（IC 走 compute_factor_ic）。

**收益口径铁律**（`knowledge/decisions/2026-09-11-price-caliber-adjustment.md`）：
`kline_daily.close` 是「前复权快照 + 之后裸价增量」的混合序列，跨除权日用 close 比值会造出假暴跌。
故本模块收益率**一律**用 `Π(1 + pct_chg/100)` 累计净值比值（pct_chg 缺失时退化 `close/pre_close - 1`，
pre_close 已做过除权调整，与 pct_chg 同口径），**禁止** `close[t+w]/close[t] - 1`。
`compute_factor_ic` 返回体带 `caliber` 字段标记口径，防回退。

LICENSE 声明：因子口径出处 = QuantsPlaybook（hugo2046，A股券商金工研报复现库）学习笔记
清单（`00-Inbox/Drafts/2026-09-03-学习装备-claude.md:32-47`），**只读学习不抄码**——
公式思路可借鉴，实现全部自写；研报全名以 QuantsPlaybook 仓库对应目录为准（机构名见各函数 docstring）。

定义公式（各函数 docstring 内详注）：
  上下影线因子 = (high + low - open - close) / pre_close      —— 东吴证券
  动量因子     = Π(1+r)[t-1-N+1 .. t-1] - 1（skip 1 日，r=日收益）—— 开源证券
  振幅因子     = (high - low) / pre_close                       —— 开源证券
  球队硬币因子 = 最近连续同向涨跌日的带符号 streak（按日收益判向）—— 方正证券
  ---- 续单 20260911-2010 补齐 4 个 ----
  MACD 因子        = (DIF - DEA) / close（归一化 HIST）        —— 通用技术指标
  买卖压力因子     = Σ(vol·CLV) / Σ vol（成交量加权收盘位置）  —— 开源证券 资金流代理
  特质波动率因子   = std(市场模型 OLS 残差)                    —— Ang et al. 2006 低波异象
  凸显性 STR 因子  = Σ(δ^k · r) / Σ δ^k（凸显性排序加权）      —— Bordalo et al. 2012
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.kline import KlineDaily
from app.services.factor_admission import admission_check
from app.services.financial_factor_service import _norm_float, _sample_pool, ic_summary, spearman_ic

logger = get_logger("volume_price_factor", "calc")

FACTOR_FIELDS = (
    "upper_lower_shadow", "momentum", "amplitude", "team_coin",
    "macd", "buy_sell_pressure", "idiosyncratic_vol", "salience_str",
)

# 各因子回看窗口/参数（交易日数或无量纲系数）；回放校准只改这里，勿散落硬编码
MOMENTUM_N = 20
MACD_FAST, MACD_SLOW, MACD_SIGNAL = 12, 26, 9
BSP_N = 20          # 买卖压力：成交量加权窗口
IVOL_N = 20         # 特质波动率：市场模型回归窗口
STR_N = 20          # 凸显性：窗口
STR_THETA = 0.1     # 凸显性分母正则项（单位为「百分点」，即 0.1%）
STR_DELTA = 0.7     # 凸显性排序权重衰减（BGS 原文 δ）
QUINTILES = 5       # IC 表五分组组数


# ---------------------------------------------------------------------------
# 纯函数：8 个因子计算（不碰网络与数据库）
# ---------------------------------------------------------------------------

def upper_lower_shadow(high, low, open_, close, pre_close) -> float | None:
    """上下影线因子（东吴证券）：上影减下影，正 = 上影长（空方占优），负 = 下影长（多方占优）。

    上影 = (high - max(open, close)) / pre_close；下影 = (min(open, close) - low) / pre_close；
    两者相减，因 max(open,close)+min(open,close)=open+close，恒等化简为
        (high + low - open - close) / pre_close。
    pre_close 缺失/为 0 返回 None（分母守卫）。
    """
    h, l, o, c, pc = _norm_float(high), _norm_float(low), _norm_float(open_), _norm_float(close), _norm_float(pre_close)
    if h is None or l is None or o is None or c is None or pc in (None, 0.0):
        return None
    return (h + l - o - c) / pc


def amplitude(high, low, pre_close) -> float | None:
    """振幅因子（开源证券）：当日价格波动幅度 (high - low) / pre_close。

    隐含「振幅隐藏结构」的日内基础版；隐藏结构 = 振幅序列均值/波动率需多日序列，
    首批只落日内振幅这一零缺口口径。pre_close 缺失/为 0 返回 None。
    """
    h, l, pc = _norm_float(high), _norm_float(low), _norm_float(pre_close)
    if h is None or l is None or pc in (None, 0.0):
        return None
    return (h - l) / pc


def momentum(rets, n: int = MOMENTUM_N, skip: int = 1, end: int | None = None) -> float | None:
    """动量因子（开源证券）：过去 n 日累计收益，skip=1 跳过最近 1 日（防 A 股短期反转）。

    **入参 `rets` = 日收益序列（小数，= pct_chg/100），不是收盘价序列。** rets[i] 即第 i 日日收益，
    与 `_KSeries.days/closes` 同索引等长。取值：
        momentum = Π(1 + rets[k]) - 1，k ∈ [end-skip-n+1, end-skip]
                 = 净值 cp[end-skip] / cp[end-skip-n] - 1

    **为何不收 `closes`（2026-09-25 口径变更）**：`close` 是「前复权快照 + 之后裸价增量」的混合
    序列，跨除权日用 `closes[end-skip]/closes[end-skip-n]-1` 会把**除权跳空当成真实涨跌**。
    实测 `300803.SZ@2026-09-22`（除权）：真实 `pct_chg=+1.7587%`，close 比值算出 `-29.82%`
    ——**连方向都反**。见模块 docstring 铁律与 `decisions/2026-09-11-price-caliber-adjustment.md`。

    守卫（与原 closes 口径**覆盖范围逐位一致**，仅数据来源变更）：序列长度不足 n+skip+1
    返回 None；窗口内任一 rets 缺失返回 None（**不把 None 当 0%**，否则凭空低估动量）；
    窗口内净值归零/为负返回 None（数据异常标记，非有效因子值）。
    """
    if not rets or end is None:
        end = len(rets) - 1
    i_base, i_end = end - skip - n, end - skip
    if i_base < 0 or i_end < 0 or end >= len(rets):
        return None
    acc = 1.0
    for k in range(i_base + 1, i_end + 1):
        r = _norm_float(rets[k])
        if r is None:
            return None
        acc *= (1.0 + r)
    if acc <= 0.0:
        return None
    return acc - 1.0


def team_coin(rets, end: int | None = None) -> int | None:
    """球队硬币因子（方正证券）：最近连续同向涨跌的带符号 streak（「硬币连抛」动量）。

    **入参 `rets` = 日收益序列（小数，= pct_chg/100），不是收盘价序列。** rets[i] 即第 i 日日收益，
    与 `_KSeries.days/closes` 同索引等长。从 end 日（默认最后一日）往前数连续同号**日收益**，
    返回 符号×连续天数；平盘（收益恰为 0）视为断档，返回 0；不足 2 根返回 None。

    **为何不收 `closes`（2026-09-25 口径变更）**：除权日 `close` 会跳空，用
    `closes[i] > closes[i-1]` 判向会把**除权下跳当成下跌**。实测 `300803.SZ@2026-09-22`（除权）：
    真实收益 `+1.7587%` 系「涨」，close 口径却记成 `-29.82%` 的「跌」——连涨链被无端打断，
    方向被整段翻错。见模块 docstring 铁律与 `decisions/2026-09-11-price-caliber-adjustment.md`。
    """
    if not rets or end is None:
        end = len(rets) - 1
    if end < 1 or end >= len(rets):
        return None

    def _dir(i: int) -> int:
        r = _norm_float(rets[i])
        if r is None:
            return 0
        return 1 if r > 0 else (-1 if r < 0 else 0)

    last = _dir(end)
    if last == 0:
        return 0
    cnt, i = 0, end
    while i >= 1 and _dir(i) == last:  # ponytail: O(streak) 回退，比重建整条 signs 更省
        cnt += 1
        i -= 1
    return last * cnt


# ---------------- 续单补齐：MACD / 买卖压力 / 特质波动率 / 凸显性 STR ----------------

def _ema_series(vals, n: int, warmup: int = 0) -> list[float | None]:
    """指数移动平均序列：E_t = α·x_t + (1-α)·E_{t-1}，α = 2/(n+1)，初值取首个有效 x。

    缺失值（None）处沿用上一有效 E（不中断递推）；前 warmup 根记 None（未预热）。
    """
    a = 2.0 / (n + 1.0)
    out: list[float | None] = []
    prev: float | None = None
    for i, v in enumerate(vals):
        x = _norm_float(v)
        if x is not None:
            prev = x if prev is None else a * x + (1 - a) * prev
        out.append(None if i < warmup else prev)
    return out


def _macd_hist_norm_series(closes, fast: int, slow: int, signal: int) -> list[float | None]:
    """MACD 归一化 HIST 全序列（**一次算完**，供截面循环 O(n) 复用，避免每股每日重算 O(n²)）。

    与 macd_factor 同口径，只是返回整条序列。
    """
    e_f = _ema_series(closes, fast)
    e_s = _ema_series(closes, slow)
    dif = [None if (a is None or b is None) else a - b for a, b in zip(e_f, e_s)]
    dea = _ema_series(dif, signal)
    warmup = slow + signal  # 需 slow 根喂饱慢线、再 signal 根喂饱 DEA 线
    out: list[float | None] = []
    for i in range(len(closes)):
        c = _norm_float(closes[i])
        if i + 1 < warmup or dif[i] is None or dea[i] is None or c in (None, 0.0):
            out.append(None)
        else:
            out.append((dif[i] - dea[i]) / c)
    return out


def macd_factor(closes, end: int | None = None, fast: int = MACD_FAST,
                slow: int = MACD_SLOW, signal: int = MACD_SIGNAL) -> float | None:
    """MACD 因子（指数平滑异同移动平均；通用技术指标，开源证券《技术因子》思路，实现自写）。

    口径：EMA_fast=EMA(close,12)，EMA_slow=EMA(close,26)（递推 α=2/(n+1)，初值=首个有效值）；
    DIF = EMA_fast - EMA_slow；DEA = EMA(DIF, 9)；**因子值 = (DIF - DEA) / close[end]**。
    必须除以收盘价归一化——`2026-09-11-price-caliber-adjustment.md` 铁律②「绝对价格不可作因子」，
    DIF/DEA 量纲是元、跨价格水平不可比（HIST 本身也随价格水平线性放大）。
    序列不足 slow+signal 根、或 close[end] 缺失/为 0 返回 None。
    """
    if not closes:
        return None
    if end is None:
        end = len(closes) - 1
    if end < 0 or end >= len(closes):
        return None
    return _macd_hist_norm_series(closes, fast, slow, signal)[end]


def buy_sell_pressure(highs, lows, closes, vols, rets=None, end: int | None = None,
                      n: int = BSP_N) -> float | None:
    """买卖压力因子（成交量加权收盘位置 CLV；开源证券「资金流/买卖压力」代理口径，实现自写）。

    零缺口：只用日线 OHLCV + 日收益，无需分笔/委买委卖数据。
    单日买压位置（CLV，Close Location Value）：
        p_i = (2·close_i - high_i - low_i) / (high_i - low_i) ∈ [-1, 1]
    收盘越靠近当日最高价 → 主动买盘越强。high_i == low_i（一字板/停牌）时分母为 0，
    退化用当日收益符号代替（涨停 +1、跌停 -1、平 0），使一字板不整日丢样本。
    因子值 = 最近 n 日**成交量加权**均值 Σ(vol_i·p_i) / Σ vol_i —— 放量的买压比缩量的买压信息量大。
    vol 缺失或 ≤0 的交易日跳过；有效日 < 所需最少日（min(n, 可用日)//2）或 Σvol ≤ 0 返回 None
    —— 守卫按「实际可用窗口」而非名义窗口 n 计，否则次新股（历史短于 n）会被整段误杀。
    """
    if end is None:
        end = len(closes) - 1
    if end < 0 or end >= len(closes):
        return None
    lo = max(0, end - n + 1)
    acc = 0.0
    wsum = 0.0
    used = 0
    for i in range(lo, end + 1):
        c, h, l, v = _norm_float(closes[i]), _norm_float(highs[i]), _norm_float(lows[i]), _norm_float(vols[i])
        if c is None or h is None or l is None or v is None or v <= 0.0:
            continue
        if h > l:
            p = (2.0 * c - h - l) / (h - l)
        else:  # 一字板：用当日收益符号代替位置
            r = _norm_float(rets[i]) if rets is not None and i < len(rets) else None
            p = 0.0 if r is None or r == 0.0 else (1.0 if r > 0 else -1.0)
        acc += v * p
        wsum += v
        used += 1
    if used < max(1, min(n, end + 1) // 2) or wsum <= 0.0:
        return None
    return acc / wsum


def _ols_resid_std(xs: list[float], ys: list[float]) -> float | None:
    """一元 OLS 残差标准差（手写，避免 numpy polyfit 在退化输入下的 RankWarning）。

    回归 y = α + β·x，返回 std(resid, ddof=0)；x 方差为 0（市场收益全同）返回 None。
    """
    m = len(xs)
    if m < 2:
        return None
    mx = sum(xs) / m
    my = sum(ys) / m
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx <= 1e-18:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    beta = sxy / sxx
    alpha = my - beta * mx
    ss = sum((y - (alpha + beta * x)) ** 2 for x, y in zip(xs, ys))
    return (ss / m) ** 0.5


def idiosyncratic_vol(rets, market_rets, end: int | None = None, n: int = IVOL_N) -> float | None:
    """特质波动率因子（idiosyncratic volatility, IVOL；Ang et al. 2006 低波异象的 A 股落地）。

    零缺口口径：对每只股票在过去 n 日窗口做**市场模型** OLS 回归
        r_i,t = α + β · r_m,t + ε_i,t ，因子值 = std(ε_i,t)（ddof=0，日频）
    市场收益 r_m,t 取**当日样本池全部股票收益的等权均值**（不依赖指数行情表，保证零缺口）。
    预期方向：特质波动率越高未来收益越低（低波异象）→ 预期 IC 为负。
    窗口内有效配对 < max(5, n·3//4) 或市场收益无方差返回 None。
    """
    if end is None:
        end = len(rets) - 1
    if end < 0 or end >= len(rets):
        return None
    lo = max(0, end - n + 1)
    xs: list[float] = []
    ys: list[float] = []
    for i in range(lo, end + 1):
        ri = _norm_float(rets[i])
        rm = _norm_float(market_rets[i]) if i < len(market_rets) else None
        if ri is None or rm is None:
            continue
        xs.append(rm)
        ys.append(ri)
    if len(xs) < max(5, n * 3 // 4):
        return None
    return _ols_resid_std(xs, ys)


def salience_str(rets, market_rets, end: int | None = None, n: int = STR_N,
                 theta: float = STR_THETA, delta: float = STR_DELTA) -> float | None:
    """凸显性 STR 因子（salience theory；Bordalo-Gennaioli-Shleifer 2012 行为金融口径，实现自写）。

    核心思想：投资者对**偏离参照（市场）越大的极端收益**给予过高权重 → 过度反应 → 未来反转。
    零缺口口径（只用日收益 + 市场等权收益）：
      ① 每日凸显性 σ_t = |r_t - r_m,t| / (|r_t| + |r_m,t| + θ)，θ=0.1
         —— 收益按**百分点**计（即 pct_chg 数值），θ 相应为 0.1 个百分点；θ 是分母正则项，防趋 0。
      ② 窗口 n=20 日内按 σ 降序排名 k=0..m-1，权重 w_t = δ^k（δ=0.7）
         —— 越凸显的交易日权重越高（BGS 原文的凸显性排序权重）。
      ③ STR = Σ(w_t · r_t) / Σ w_t —— 凸显性加权的窗口平均收益（返回**小数**，非百分点）。
    预期方向：STR 越高（极端收益主导、过度反应）→ 未来收益越低 → 预期 IC 为负。
    有效日 < max(5, n·3//4) 或 Σw ≤ 0 返回 None。
    """
    if end is None:
        end = len(rets) - 1
    if end < 0 or end >= len(rets):
        return None
    lo = max(0, end - n + 1)
    pairs: list[tuple[float, float]] = []  # (凸显性 σ, 当日收益小数)
    for i in range(lo, end + 1):
        ri = _norm_float(rets[i])
        rm = _norm_float(market_rets[i]) if i < len(market_rets) else None
        if ri is None or rm is None:
            continue
        rp, rmp = ri * 100.0, rm * 100.0  # 凸显性在百分点尺度上算（θ 的单位即百分点）
        pairs.append((abs(rp - rmp) / (abs(rp) + abs(rmp) + theta), ri))
    if len(pairs) < max(5, n * 3 // 4):
        return None
    pairs.sort(key=lambda t: -t[0])
    acc = 0.0
    wsum = 0.0
    for k, (_, ri) in enumerate(pairs):
        w = delta ** k
        acc += w * ri
        wsum += w
    if wsum <= 0.0:
        return None
    return acc / wsum


# ---------------------------------------------------------------------------
# IC/IR 校验（IO 分离：读 K 线算截面 IC，纯统计复用 financial_factor_service）
# ---------------------------------------------------------------------------

@dataclass
class _KSeries:
    """单只股票：有序交易日 + OHLC/pre_close/vol/pct_chg + 日收益/市场收益（对齐 financial_factor_service._Series）。

    rets/mkts 在序列排序后回填（rets = 日收益小数，mkts = 对齐的市场等权收益）。
    """

    days: list[str]
    opens: list[float]
    highs: list[float]
    lows: list[float]
    closes: list[float]
    pre_closes: list[float]
    vols: list[float]
    pct_chgs: list[float]
    # 排序后回填
    rets: list[float] = field(default_factory=list)
    mkts: list[float] = field(default_factory=list)
    # MACD 归一化 HIST 全序列懒缓存（截面循环里每股只算一次，避免 O(n²)）
    macd_cache: list[float | None] | None = None


def _factor_value(factor_name: str, s: _KSeries, idx: int):
    """按因子名取该股第 idx 日的因子值（纯分发，不落库）。"""
    if factor_name == "upper_lower_shadow":
        return upper_lower_shadow(s.highs[idx], s.lows[idx], s.opens[idx], s.closes[idx], s.pre_closes[idx])
    if factor_name == "amplitude":
        return amplitude(s.highs[idx], s.lows[idx], s.pre_closes[idx])
    if factor_name == "momentum":
        # 口径变更（2026-09-25）：改收 s.rets（日收益）——close 是混合价，跨除权日造假日收益
        return momentum(s.rets, MOMENTUM_N, end=idx)
    if factor_name == "team_coin":
        # 口径变更（2026-09-25）：改收 s.rets——除权跳空会被误判成下跌，streak 方向翻转
        return team_coin(s.rets, end=idx)
    if factor_name == "macd":
        if s.macd_cache is None:
            s.macd_cache = _macd_hist_norm_series(s.closes, MACD_FAST, MACD_SLOW, MACD_SIGNAL)
        return s.macd_cache[idx]
    if factor_name == "buy_sell_pressure":
        return buy_sell_pressure(s.highs, s.lows, s.closes, s.vols, s.rets, end=idx)
    if factor_name == "idiosyncratic_vol":
        return idiosyncratic_vol(s.rets, s.mkts, end=idx)
    if factor_name == "salience_str":
        return salience_str(s.rets, s.mkts, end=idx)
    return None


def _quintile_returns(xs: list[float], ys: list[float], groups: int = QUINTILES):
    """单截面五分组：按因子值升序等分 groups 组，返回 (各组收益均值, 各组收益中位数)。

    index 0 = Q1（最低因子值组）。按「每截面内分组、再跨截面平均」的口径（组合视角，
    比全样本池化更抗截面样本数漂移）。样本数 < groups 无法等分返回 None。

    同时给中位数：A 股高波动组有「彩票效应」右尾，**均值价差会被少数暴涨日翻转符号**
    （实证 idiosyncratic_vol：均值 Q5>Q1 但收益秩 Q1>Q5、中位收益 Q1>Q5），
    中位价差是抗偏度的旁证，两者背离即提示该因子的分组价差不可按均值单独解读。
    """
    n = len(xs)
    if n < groups:
        return None
    order = sorted(range(n), key=lambda i: xs[i])
    means: list[float | None] = []
    medians: list[float | None] = []
    for g in range(groups):
        lo, hi = g * n // groups, (g + 1) * n // groups
        seg = sorted(ys[order[i]] for i in range(lo, hi))
        if not seg:
            means.append(None)
            medians.append(None)
            continue
        means.append(sum(seg) / len(seg))
        m = len(seg)
        medians.append(seg[m // 2] if m % 2 else (seg[m // 2 - 1] + seg[m // 2]) / 2.0)
    return means, medians


def _quintile_summary(qseq: list) -> dict:
    """跨截面五分组汇总：各组收益均值/中位数 + 多空价差（Q5 - Q1，均值与中位各一）。"""
    valid = [q for q in qseq if q]
    empty = {
        "groups": QUINTILES, "mean": [None] * QUINTILES, "median": [None] * QUINTILES,
        "spread": None, "spread_median": None, "n": 0,
    }
    if not valid:
        return empty
    means: list[float | None] = []
    medians: list[float | None] = []
    for g in range(QUINTILES):
        mv = [q[0][g] for q in valid if q[0][g] is not None]
        dv = [q[1][g] for q in valid if q[1][g] is not None]
        means.append(sum(mv) / len(mv) if mv else None)
        medians.append(sum(dv) / len(dv) if dv else None)
    spread = (means[-1] - means[0]) if (means[-1] is not None and means[0] is not None) else None
    spread_m = (medians[-1] - medians[0]) if (medians[-1] is not None and medians[0] is not None) else None
    return {
        "groups": QUINTILES, "mean": means, "median": medians,
        "spread": spread, "spread_median": spread_m, "n": len(valid),
    }


def compute_factor_ic(
    factor_name: str,
    horizons: tuple[int, ...] = (1, 3, 5, 10, 20),
    min_stocks: int = 20,
    db=None,
    limit: int = 300,
) -> dict:
    """对量价因子做每日截面 Spearman rank IC 校验（vs 未来 1/3/5/10/20 日收益）。

    样本池 = 最近交易日成交额前 limit 只沪深活跃股（复用 financial_factor_service._sample_pool，
    排除 .BJ 永久缺口股）；截面日 = 每个交易日（日频因子日频截面，比财务因子的月度截面更细）。

    **收益口径（铁律）**：日收益 r_t = pct_chg/100（缺失时退化 close/pre_close - 1），
    累计净值 cp_t = Π(1+r)；未来 h 日收益 = cp[t+h]/cp[t] - 1。
    **禁止** close 比值（见模块 docstring 与 `decisions/2026-09-11-price-caliber-adjustment.md`）。
    因子值只用当日及之前 K 线（T-1 可见，无未来函数）。

    返回 {"factor", "cross_sections", "min_stocks", "sample_pool", "caliber",
          "horizons": {h: ic_summary(...)}, "quintiles": {h: 五分组汇总},
          "admission": admission_check(horizons)}。
    """
    if factor_name not in FACTOR_FIELDS:
        return {"factor": factor_name, "error": f"未知因子，应为 {FACTOR_FIELDS}"}
    own_db = db is None
    if db is None:
        db = SessionLocal()
    try:
        pool = _sample_pool(db, limit)
        if not pool:
            return {"factor": factor_name, "error": "样本池为空，先补齐 K 线数据"}

        krows = (
            db.query(
                KlineDaily.ts_code, KlineDaily.trade_date, KlineDaily.open,
                KlineDaily.high, KlineDaily.low, KlineDaily.close, KlineDaily.pre_close,
                KlineDaily.pct_chg, KlineDaily.vol,
            )
            .filter(KlineDaily.ts_code.in_(pool))
            .all()
        )
        series: dict[str, _KSeries] = {}
        for ts, td, o, h, l, c, pc, pchg, vol in krows:
            if c is None:
                continue
            s = series.setdefault(ts, _KSeries([], [], [], [], [], [], [], []))
            s.days.append(td)
            s.opens.append(o)
            s.highs.append(h)
            s.lows.append(l)
            s.closes.append(float(c))
            s.pre_closes.append(pc)
            s.vols.append(vol)
            s.pct_chgs.append(pchg)
        for s in series.values():
            order = sorted(range(len(s.days)), key=lambda i: s.days[i])
            s.days = [s.days[i] for i in order]
            s.opens = [s.opens[i] for i in order]
            s.highs = [s.highs[i] for i in order]
            s.lows = [s.lows[i] for i in order]
            s.closes = [s.closes[i] for i in order]
            s.pre_closes = [s.pre_closes[i] for i in order]
            s.vols = [s.vols[i] for i in order]
            s.pct_chgs = [s.pct_chgs[i] for i in order]

        # 日收益：口径铁律——pct_chg/100 优先（pre_close 已除权调整，二者同口径）；
        # 双缺才退化 0.0（无信息日，不制造假收益）
        for s in series.values():
            rets: list[float] = []
            for i in range(len(s.days)):
                pchg = _norm_float(s.pct_chgs[i])
                if pchg is not None:
                    rets.append(pchg / 100.0)
                    continue
                c, pc = _norm_float(s.closes[i]), _norm_float(s.pre_closes[i])
                rets.append((c / pc - 1.0) if (c is not None and pc not in (None, 0.0)) else 0.0)
            s.rets = rets

        # 市场收益 = 当日样本池内全部股票日收益的等权均值（零缺口：不依赖指数行情表）
        mkt_sum: dict[str, float] = {}
        mkt_cnt: dict[str, int] = {}
        for s in series.values():
            for d, r in zip(s.days, s.rets):
                mkt_sum[d] = mkt_sum.get(d, 0.0) + r
                mkt_cnt[d] = mkt_cnt.get(d, 0) + 1
        mkt_ret = {d: mkt_sum[d] / mkt_cnt[d] for d in mkt_sum if mkt_cnt[d]}
        for s in series.values():
            s.mkts = [mkt_ret.get(d) for d in s.days]

        # 累计净值 cp（口径铁律的落点）：前向 h 日收益 = cp[t+h]/cp[t] - 1
        cp: dict[str, list[float]] = {}
        for ts, s in series.items():
            acc = 1.0
            out: list[float] = []
            for r in s.rets:
                acc *= (1.0 + r)
                out.append(acc)
            cp[ts] = out

        all_days = sorted({d for s in series.values() for d in s.days})
        ic_by_h: dict[int, list[float | None]] = {h: [] for h in horizons}
        q_by_h: dict[int, list] = {h: [] for h in horizons}
        for d in all_days:
            # 每个截面日先算好所有股票的因子值 + 索引，再按 horizon 复用（因子只算一次）
            fvs: dict[str, float] = {}
            idxs: dict[str, int] = {}
            for ts, s in series.items():
                idx = bisect.bisect_left(s.days, d)
                if idx >= len(s.days) or s.days[idx] != d:
                    continue
                fv = _factor_value(factor_name, s, idx)
                if fv is None:
                    continue
                fvs[ts] = fv
                idxs[ts] = idx
            for h in horizons:
                xs: list[float] = []
                ys: list[float] = []
                for ts, fv in fvs.items():
                    j = idxs[ts] + h
                    if j >= len(cp[ts]):
                        continue
                    xs.append(fv)
                    ys.append(cp[ts][j] / cp[ts][idxs[ts]] - 1.0)
                if len(xs) >= min_stocks:
                    ic_by_h[h].append(spearman_ic(xs, ys))
                    q = _quintile_returns(xs, ys)
                    if q:
                        q_by_h[h].append(q)

        horizons_summary = {h: ic_summary(ic_by_h[h]) for h in horizons}
        return {
            "factor": factor_name,
            "cross_sections": len(all_days),
            "min_stocks": min_stocks,
            "sample_pool": len(pool),
            "caliber": "cum_net_value(pct_chg)",  # 口径标记：防回退到 close 比值
            "horizons": horizons_summary,
            "quintiles": {h: _quintile_summary(q_by_h[h]) for h in horizons},
            "admission": admission_check(horizons_summary),
        }
    finally:
        if own_db:
            db.close()
