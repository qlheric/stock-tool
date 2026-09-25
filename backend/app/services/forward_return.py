"""前向收益的**复权红线唯一口径** —— `Π(1+pct_chg/100)` 逐日累乘。

## 为什么不能再用 close 比值（2026-09-11 DSH 亲查 · 有量化证据）

`kline_daily.close` 是**混合序列**：「前复权快照（≈2026-07-20 前）+ 之后裸价追加」。
跨除权日取端点比值会**造假收益**，实证（`301237.SZ`）：

| trade_date | close | pct_chg  | pre_close |
|---|---|---|---|
| 2026-08-31 | 54.66 | +0.6074% | 54.33 |
| 2026-09-01 | 38.80 | **-1.2723%** | 39.30 |

- 旧口径 `close[t+1]/close[t]-1` = **-29.02%**（假暴跌；派单原文写「≈-29.0%」，实测 2 位小数）
- 新口径 `Π(1+pct_chg/100)-1` = **-1.27%**（真值）

`pct_chg` 基于**已调整的 `pre_close`**，是库里唯一可靠的收益口径。
`adj_factor` 恒 1.0 是**死列 ≠ 已复权**（不承载复权信息）。

## 实测失真面（`strategy_evolution` 已回填行 · DSH 20:10）

| 口径 | 可比对行 | 失真(>0.5pp) | 最坏一例 |
|---|---|---|---|
| 1 日 | 693 | 5 行(0.7%) | 600989.SH：-1.42% vs +0.29%（1.71pp） |
| 3 日 | 495 | 5 行(1.0%) | 001308.SZ：-3.16% vs -1.20%（1.96pp） |
| 5 日 | 411 | 6 行(1.5%) | 002293.SZ：-1.73% vs +0.74%（**2.47pp**） |

影响面小但**系统性偏**；遇到大除权（-29% 级）会把「假暴跌」直接写进胜率。

## 用法

`rows` 传**选股日之后**按 `trade_date` 升序的 K 线序列（不足 `n` 条返回 `None`，调用方
据此保持「窗口未满不写库」的原语义）：

    val = forward_return_pct(rows, 3)   # 前 3 个交易日的累计收益%（已 round 2 位）

`max_5d`（窗口内最高价口径）**不在本模块**：`high` 同样来自混合序列且无法用 `pct_chg`
还原单日盘中高点，属已知残留（见派单回执「局限与天花板」）。
"""


def _day_ratio(k) -> float | None:
    """单日收益小数（0.01 = +1%）。优先 `pct_chg`，缺失时退化同日 `close/pre_close-1`。

    退化分支只在**同一条 K 线内部**做比值（`pre_close` 已调整），不跨除权日，安全。
    """
    pct = getattr(k, "pct_chg", None)
    if pct is not None:
        return pct / 100.0
    close = getattr(k, "close", None)
    pre = getattr(k, "pre_close", None)
    if close and pre:
        return close / pre - 1.0
    return None


def forward_return_pct(rows, n: int) -> float | None:
    """选股日后第 1..n 个交易日的累计收益（%），逐日累乘 `pct_chg`。

    返回 `None` 表示窗口未满或数据缺失 ⇒ 调用方**不写库**（与原「取不到 K 线就不写」一致）。
    """
    if n <= 0 or len(rows) < n:
        return None
    cp = 1.0
    for k in rows[:n]:
        r = _day_ratio(k)
        if r is None:
            return None
        cp *= 1.0 + r
    return round((cp - 1.0) * 100, 2)


def backward_return_pct(rows, n: int) -> float | None:
    """选股日**之前** n 个交易日的累计涨幅（%）—— 回溯口径，逐日累乘 `pct_chg`。

    与 `forward_return_pct` 是**镜像**：前者取 `rows[:n]`（选股日**之后** N 日），
    本函数取 `rows[-n:]`（含基准日，往历史回溯 N 日）。

    `rows` 须按 `trade_date` **升序**、且**以基准日为最后一条**。等价于旧口径
    `r.close / closes[-n] - 1`，但跨除权日不再假暴跌（2026-09-11 DSH 裁定 B=选(A)）。

    返回 `None` 表示窗口未满或数据缺失 ⇒ 调用方不写库。
    """
    if n <= 0 or len(rows) < n:
        return None
    cp = 1.0
    for k in rows[-n:]:
        r = _day_ratio(k)
        if r is None:
            return None
        cp *= 1.0 + r
    return round((cp - 1.0) * 100, 2)


def _self_check() -> None:
    """最小自检（无框架）：真实除权点 + 逐日累乘 + 窗口未满。"""

    class _K:
        def __init__(self, close, pct_chg=None, pre_close=None):
            self.close, self.pct_chg, self.pre_close = close, pct_chg, pre_close

    # 真实除权点：新口径 -1.27%，旧 close 比值 -29.02%
    assert forward_return_pct([_K(38.80, pct_chg=-1.2723, pre_close=39.30)], 1) == -1.27
    assert round((38.80 / 54.66 - 1) * 100, 2) == -29.02
    # 逐日累乘而非端点
    rows = [_K(0, pct_chg=10.0), _K(0, pct_chg=-10.0), _K(0, pct_chg=5.0)]
    assert forward_return_pct(rows, 3) == round((1.1 * 0.9 * 1.05 - 1) * 100, 2)
    # 窗口未满
    assert forward_return_pct(rows[:1], 3) is None

    # 回溯口径：真实除权点跨 2 日（08-31 → 09-01）
    # 旧 close 端点比值 38.80/54.66-1 = -29.02%（假暴跌）；新口径逐日累乘 ≈ -0.67%
    kv = [_K(54.66, pct_chg=0.6074, pre_close=54.33), _K(38.80, pct_chg=-1.2723, pre_close=39.30)]
    assert backward_return_pct(kv, 2) == round((1.006074 * 0.987277 - 1) * 100, 2)
    assert backward_return_pct(kv, 1) == -1.27
    assert backward_return_pct(kv, 3) is None  # 窗口未满
    # 与 forward 对称：同一序列，取末尾 n 条
    assert backward_return_pct(rows, 3) == forward_return_pct(rows, 3)


if __name__ == "__main__":  # ponytail: 自检即测试，python -m app.services.forward_return 可直接跑
    _self_check()
    print("forward_return self-check OK")
