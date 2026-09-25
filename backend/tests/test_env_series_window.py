"""`_env_series` 窗口自适应 + 覆盖自检（派单 `20260912-0845` · 2026-09-12 立）

派单要求：构造"数据跨度 >200 天"的用例，断言**修复前会漏、修复后不漏**（测试必须能红）。

根因（本文件用**可执行数字**固化，不靠文字描述）：
  `rolling_regime_series(min_periods=60)` ⇒ 序列前 **59 天** `state=None`；
  旧口径固定读「最近 260 个交易日」 ⇒ 有效覆盖 = `260 − 59 = **201 天**`。
  策略数据跨度一旦 >200 天，更早的策略行 join 不到四态，而 `unmatched` 只累加、
  **不报错** ⇒ env_matrix 静默失真（"静默失真"类，最毒）。

五个测点：
  ① 根因量化：旧固定窗口有效覆盖恰为 201 天
  ② **派单核心**：跨度 >200 天时 旧口径漏 / 新口径不漏（红→绿）
  ③ pad 下限守护：`pad < min_periods` 时**换了姿势继续漏** ⇒ 守住 pad 下限
  ④ 接线：`_env_series` 确实把自适应下界作为 `start_date` 传下去（防"改了函数没接上线"）
  ⑤ 【2026-09-12 增 · 派单 `20260912-1230` §一-1】**满窗自检**：凡会被 join 进
     `env_matrix` 的交易日（`>= min(strategy_evolution.trade_date)`），其滚动分位窗口
     必须是**满窗** `window_n == DEFAULT_WINDOW`。

⑤ 的机理（比 ② 更毒的一层）：即使策略最早日"没被整段漏掉"，**下界抬高**仍会把
该日及之后的滚动分位窗口**砍短**（实测固定窗下策略日的 `window_n` 低到 241，
而满窗 = 250）⇒ p25/p75 分位用不足量样本算 ⇒ 四态**判错**（实测固定窗 vs 全历史
参照有 8 天状态不一致，其中 3 天把「退潮」误判成「冰点」、1 天把「高潮」误判成「复苏」）。
`unmatched` 计数**完全不会动**（行 join 上了、只是打错标），所以 ② 那条自检抓不到。
"""
import datetime as dt

from app.services.line_progress_v2 import _env_by_date
from app.services.regime_service import (
    DEFAULT_WINDOW,
    DailyMarketStat,
    rolling_regime_series,
    window_start_for,
)

MIN_PERIODS = 60                          # 与 rolling_regime_series 默认值一致
OLD_FIXED_WINDOW = DEFAULT_WINDOW + 10    # 260：改前写死的窗口口径


def _trading_days(n: int, start: dt.date = dt.date(2024, 1, 1)) -> list[str]:
    """生成 n 个"工作日"日期串（周一~周五；合成用，不查节假日）。"""
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


def _mk_stats(days: list[str]) -> list[DailyMarketStat]:
    """合成日频统计：涨停家数带波动（滚动分位才有意义），涨跌家数比固定 >1。"""
    return [
        DailyMarketStat(trade_date=d, limit_up=10 + (i * 7) % 40, adv=1200, dec=800)
        for i, d in enumerate(days)
    ]


def test_根因_旧固定窗口有效覆盖恰为201天():
    """① 量化根因：260 天窗 − 前 59 天样本不足 = 201 天有效覆盖。"""
    days = _trading_days(320)
    series = rolling_regime_series(_mk_stats(days)[-OLD_FIXED_WINDOW:])

    assert [r["state"] for r in series[:MIN_PERIODS - 1]] == [None] * (MIN_PERIODS - 1)
    covered = [r for r in series if r["state"]]
    assert len(covered) == OLD_FIXED_WINDOW - (MIN_PERIODS - 1)
    assert len(covered) == 201


def test_跨度超200天_旧口径会漏_新口径不漏():
    """② 派单核心测点：策略最早日落在旧窗口有效覆盖之外 ⇒ 旧漏新不漏。"""
    days = _trading_days(320)
    stats = _mk_stats(days)
    # 策略数据最早日 = 第 101 个交易日（跨度 219 天 > 200，正是派单描述的场景）
    min_strategy_date = days[100]

    # ── 旧口径：固定读最近 260 个交易日 ⇒ 该日 join 不上（修复前走的就是这条路径）──
    old_covered = _env_by_date(rolling_regime_series(stats[-OLD_FIXED_WINDOW:]))
    assert min_strategy_date not in old_covered, "旧口径本应漏 join —— 若此处失败说明根因判断有误"

    # ── 新口径：自适应下界 ⇒ 该日能 join 上 ──
    start = window_start_for(min_strategy_date, days)
    assert start == days[0], "往前不足 pad 天时应退到序列开头"
    new_covered = _env_by_date(rolling_regime_series(
        [s for s in stats if s.trade_date >= start]))
    assert min_strategy_date in new_covered


def test_pad下限_小于min_periods时仍会漏():
    """③ 守 pad 下限：pad < min_periods 时策略最早日自身 state=None，换个姿势继续漏。"""
    days = _trading_days(320)
    stats = _mk_stats(days)
    min_strategy_date = days[100]

    small_pad = MIN_PERIODS - 10                      # 50 < 60
    start = window_start_for(min_strategy_date, days, pad=small_pad)
    assert start == days[100 - small_pad + 1]

    covered = _env_by_date(rolling_regime_series(
        [s for s in stats if s.trade_date >= start]))
    assert min_strategy_date not in covered, "pad 太小 ⇒ 仍漏（这条守住 pad 不得调小）"


def test_env_series接线_自适应下界被传给取数层(monkeypatch):
    """④ 防"改了函数没接线"：断言下界确实作为 start_date 进入取数层。"""
    import app.services.regime_service as rs

    seen: dict = {}
    monkeypatch.setattr(rs, "adaptive_window_start", lambda pad=None: "2025-07-23")

    def fake_load(days=rs.DEFAULT_WINDOW + 10, start_date=None):
        seen["start_date"] = start_date
        return []

    monkeypatch.setattr(rs, "_load_recent_stats", fake_load)

    from app.services.line_progress_v2 import _env_series

    assert _env_series() == []
    assert seen["start_date"] == "2025-07-23"


def test_策略交易日必须满窗_改前必红(monkeypatch):
    """⑤ 满窗自检（派单 `20260912-1230` §一-1）：**改前 FAIL / 改后 PASS**。

    断言：`_env_series()` 返回的序列里，凡 `trade_date >= min(策略日)` 的行
    （= 会被 join 进 `env_matrix` 的行），滚动分位窗口必须**满窗** `window_n == DEFAULT_WINDOW`。

    **为什么必须满窗**：`rolling_regime_series` 的 p25/p75 取 `[t-249, t]` 的涨停家数分位，
    `window_n < 250` 说明分位是用**不足量样本**算的 ⇒ 四态判错。而 `unmatched` 计数
    **不会动**（行 join 上了、只是打错标）⇒ 测点② 那条「漏 join」自检抓不到这一层。

    **几何复刻生产库**（2026-09-12 实测）：`min(strategy_evolution.trade_date)=2026-08-17`
    距数据末端 `2026-09-11` 有 **19 个交易日**。此处用合成数据复刻同一几何（`days[-20]`），
    并 monkeypatch 取数层复现「固定窗 = 最近 260 日」与「自适应窗」两条口径：

    - **改前**（`_env_series` 不传 `start_date`）⇒ 固定窗，策略日 `window_n` 落在 241~250
      （生产库实测值域 `[241,243,244,245,247,249,250]`）⇒ **FAIL**
    - **改后**（传 `start_date=adaptive_window_start()`）⇒ 锚日即满窗 ⇒ **PASS**
    """
    import app.services.regime_service as rs
    from app.services.line_progress_v2 import _env_series

    days = _trading_days(400)
    all_stats = _mk_stats(days)
    min_strategy_date = days[-20]                      # 复刻生产库 19 个交易日的尾部间距
    new_start = window_start_for(min_strategy_date, days)

    # 取数层替身：**忠实复现** `_load_recent_stats` 的两条分支语义（见 regime_service.py:216-238）
    def fake_load(days_arg=OLD_FIXED_WINDOW, start_date=None):
        if start_date:
            return [s for s in all_stats if s.trade_date >= start_date]
        return all_stats[-days_arg:]                   # 固定窗 = 最近 days 个交易日

    monkeypatch.setattr(rs, "_load_recent_stats", fake_load)
    monkeypatch.setattr(rs, "adaptive_window_start", lambda pad=None: new_start)

    joined = [r for r in _env_series() if r["trade_date"] >= min_strategy_date]
    assert joined, "环境序列未覆盖任何策略交易日"
    short = sorted({r["window_n"] for r in joined if r["window_n"] != DEFAULT_WINDOW})
    assert short == [], (
        f"策略日滚动分位窗口被砍短：window_n={short}，满窗应恒为 {DEFAULT_WINDOW}；"
        f"样本不足 ⇒ p25/p75 失真 ⇒ env_matrix 落错桶"
    )


