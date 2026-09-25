"""市场环境四态服务（regime_service）—— 2026-09-11 立

用途：把"情绪四态 → 仓位系数"做成生产可用件，供选股入口（morning/tail/screener）调用。

口径来源与裁决（2026-09-10/11 亲验 + Claude Code 扫描 + DSH 裁决）：
  - 四态判据：涨跌家数比≥1 时 涨停家数≥p75 → 高潮，否则 复苏；涨跌家数比<1 时 涨停家数<p25 → 冰点，否则 退潮
  - 阈值取**分位**，不用拍脑袋固定值（DSH 原 ad-hoc 阈值口径把 41% 天数判成退潮，已作废）
  - 🔴 **反前视硬要求**：p25/p75 必须用**截至当日（含当日）的滚动窗口**计算，绝不能用全样本分位
    （回测里用全样本 = 用了未来数据；本模块提供 rolling 版，并提供 full_sample 版**仅供对照**）
  - 仓位系数：冰点 0.0 / 退潮 0.0 / 复苏 1.0 / 高潮 1.0（strict 模式=D 方案，本项目采用）
    `ice_only` 模式只剔冰点（累计最大化 B 方案，留档）；`off` 不过滤
  - 实证（2 年、周频、含 0.2% 成本、D 低量能组合）：
      不过滤        E(R)净 +0.94%/期  盈亏比 1.37  累计 +105.9%  回撤 −24.2%
      剔冰点        E(R)净 +1.15%/期  盈亏比 1.52  累计 +111.2%  回撤 −16.8%
      剔冰点+退潮    E(R)净 +1.48%/期  盈亏比 1.64  累计 +92.0%   回撤 −12.0%

设计原则：**纯函数 + 数据源解耦**（输入日频市场统计，输出状态序列），便于单测与回放；
        实时取数只做一层薄封装（get_market_state），不把 DB 逻辑写进判定核心。
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Iterable, Sequence

# 涨停判定阈值（按板块）
LIMIT_PCT_MAIN = 9.8
LIMIT_PCT_STAR = 19.5          # 300/301/688（创业板/科创板）
STAR_PREFIXES = ("300", "301", "688")

DEFAULT_WINDOW = 250           # 滚动分位窗口（约 1 年交易日）

STATE_ICE = "冰点"
STATE_EBB = "退潮"
STATE_RECOVER = "复苏"
STATE_CLIMAX = "高潮"

POSITION_SCALE_STRICT = {STATE_ICE: 0.0, STATE_EBB: 0.0, STATE_RECOVER: 1.0, STATE_CLIMAX: 1.0}
POSITION_SCALE_ICE_ONLY = {STATE_ICE: 0.0, STATE_EBB: 1.0, STATE_RECOVER: 1.0, STATE_CLIMAX: 1.0}
POSITION_SCALE_OFF = {STATE_ICE: 1.0, STATE_EBB: 1.0, STATE_RECOVER: 1.0, STATE_CLIMAX: 1.0}

MODE_SCALES = {
    "strict": POSITION_SCALE_STRICT,
    "ice_only": POSITION_SCALE_ICE_ONLY,
    "off": POSITION_SCALE_OFF,
}


def limit_pct(ts_code: str) -> float:
    """按代码前缀返回涨停阈值（%）。"""
    return LIMIT_PCT_STAR if str(ts_code).startswith(STAR_PREFIXES) else LIMIT_PCT_MAIN


@dataclass(frozen=True)
class DailyMarketStat:
    """单日市场统计（判定四态的原料）。"""
    trade_date: str
    limit_up: int          # 涨停家数（含一字/开板后回封，按 pct_chg 阈值）
    adv: int               # 上涨家数
    dec: int               # 下跌家数

    @property
    def adv_dec(self) -> float:
        return self.adv / self.dec if self.dec else float("inf")


def state_from(limit_up: float, adv_dec: float, p25: float, p75: float) -> str:
    """四态判定（唯一权威实现，回放/实时共用）。"""
    if adv_dec >= 1.0:
        return STATE_CLIMAX if limit_up >= p75 else STATE_RECOVER
    return STATE_ICE if limit_up < p25 else STATE_EBB


def _quantile(sorted_vals: Sequence[float], q: float) -> float:
    """线性插值分位（与 pandas quantile 默认一致，避免额外依赖）。"""
    n = len(sorted_vals)
    if n == 0:
        return float("nan")
    if n == 1:
        return float(sorted_vals[0])
    pos = (n - 1) * q
    lo = int(pos)
    hi = min(lo + 1, n - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1 - frac) + sorted_vals[hi] * frac


def rolling_regime_series(
    stats: Iterable[DailyMarketStat],
    window: int = DEFAULT_WINDOW,
    min_periods: int = 60,
) -> list[dict]:
    """按时间升序输入日频统计，输出每日四态（**滚动分位，反前视**）。

    第 t 日的 p25/p75 只用 [t-window+1, t] 的涨停家数（含当日）计算。
    前 min_periods 个交易日样本不足 → state=None（闸门不生效，保守放行）。
    """
    stats = sorted(list(stats), key=lambda s: s.trade_date)
    out: list[dict] = []
    lus = [float(s.limit_up) for s in stats]
    for i, s in enumerate(stats):
        lo = max(0, i - window + 1)
        hist = sorted(lus[lo:i + 1])
        if len(hist) < min_periods:
            out.append({"trade_date": s.trade_date, "state": None, "limit_up": s.limit_up,
                        "adv_dec": round(s.adv_dec, 3), "p25": None, "p75": None,
                        "window_n": len(hist)})
            continue
        p25 = _quantile(hist, 0.25)
        p75 = _quantile(hist, 0.75)
        out.append({"trade_date": s.trade_date, "state": state_from(s.limit_up, s.adv_dec, p25, p75),
                    "limit_up": s.limit_up, "adv_dec": round(s.adv_dec, 3),
                    "p25": round(p25, 1), "p75": round(p75, 1), "window_n": len(hist)})
    return out


def full_sample_regime_series(stats: Iterable[DailyMarketStat]) -> list[dict]:
    """⚠️ 仅供对照/回测复现用：用**全样本**分位（含未来信息，禁止用于实盘判定）。

    与 rolling 版对比可量化"用了未来数据"会改变多少次判定——这是反前视自检的一部分。
    """
    stats = sorted(list(stats), key=lambda s: s.trade_date)
    lus = sorted(float(s.limit_up) for s in stats)
    p25, p75 = _quantile(lus, 0.25), _quantile(lus, 0.75)
    return [{"trade_date": s.trade_date,
             "state": state_from(s.limit_up, s.adv_dec, p25, p75),
             "limit_up": s.limit_up, "adv_dec": round(s.adv_dec, 3),
             "p25": round(p25, 1), "p75": round(p75, 1), "window_n": len(lus)}
            for s in stats]


def position_scale(state: str | None, mode: str = "strict") -> float:
    """状态 → 仓位系数。state=None（样本不足）→ 1.0 保守放行。"""
    table = MODE_SCALES.get(mode)
    if table is None:
        raise ValueError(f"unknown env_gate_mode: {mode}（可选 strict / ice_only / off）")
    if state is None:
        return 1.0
    return table[state]


def allow_new_positions(state: str | None, mode: str = "strict") -> bool:
    """是否允许开新仓。"""
    return position_scale(state, mode) > 0.0


# ───────────────────────── 实时取数薄封装（不影响上面纯函数的可测性）─────────────────────────

# 日频聚合 SQL 主体：两种下界口径共用，差别只在 WHERE（`{where}` 处）
_STATS_SELECT = """
        SELECT trade_date,
               SUM(CASE WHEN pct_chg >= CASE WHEN substr(ts_code,1,3) IN ('300','301','688')
                                             THEN 19.5 ELSE 9.8 END THEN 1 ELSE 0 END) AS limit_up,
               SUM(CASE WHEN pct_chg > 0 THEN 1 ELSE 0 END) AS adv,
               SUM(CASE WHEN pct_chg < 0 THEN 1 ELSE 0 END) AS dec
        FROM kline_daily
        WHERE {where}
          AND ts_code NOT LIKE '%.BJ'
        GROUP BY trade_date ORDER BY trade_date
"""
# 固定窗口口径（改前行为，保留向后兼容）：最近 days 个交易日
_WHERE_FIXED = """trade_date >= (SELECT MIN(trade_date) FROM (
              SELECT DISTINCT trade_date FROM kline_daily ORDER BY trade_date DESC LIMIT :days))"""
# 自适应窗口口径：显式下界
_WHERE_START = "trade_date >= :start_date"


def window_start_for(min_strategy_date: str | None,
                     trading_days: Sequence[str],
                     pad: int = DEFAULT_WINDOW + 10) -> str | None:
    """自适应窗口下界（**纯函数**，与取数解耦，便于单测）。

    取「`<= min_strategy_date` 的交易日里最后 pad 个」中最早的那个；不足 pad 则取最早一天。
    返回 None 表示无法确定（调用方回退固定窗口）。
    """
    if not min_strategy_date:
        return None
    prior = [d for d in trading_days if d <= min_strategy_date]
    if not prior:
        return None
    return prior[-pad] if len(prior) > pad else prior[0]


def adaptive_window_start(pad: int = DEFAULT_WINDOW + 10) -> str | None:
    """窗口自适应下界（只读取数薄封装）—— 2026-09-12 立（派单 20260912-0845）。

    口径：`MIN(strategy_evolution.trade_date)` 再**往前推 pad 个交易日**作为下界，
    下界计算委托纯函数 `window_start_for`。

    pad 必须 ≥ rolling 的 `min_periods`（60），否则最早那批策略行会因分位窗口
    样本不足而 `state=None`、**仍被 join 漏掉**——只是换个姿势的静默失真。
    默认 `DEFAULT_WINDOW + 10 = 260` ≥ min_periods，且与旧固定窗口同量级。

    返回：下界交易日（`YYYY-MM-DD`，与 kline_daily 同格式）；
         策略表为空 / 无可用 kline → None（调用方回退固定窗口，与改前行为一致）。
    """
    from sqlalchemy import text
    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        anchor = db.execute(text("SELECT MIN(trade_date) FROM strategy_evolution")).scalar()
        if not anchor:
            return None
        anchor = str(anchor)[:10]
        # SQL 侧只取 anchor 之前的最近 pad 个交易日（行数极少），窗口逻辑仍在纯函数里
        rows = db.execute(text(
            "SELECT DISTINCT trade_date FROM kline_daily WHERE trade_date <= :anchor"
            " ORDER BY trade_date DESC LIMIT :pad"
        ), {"anchor": anchor, "pad": pad}).fetchall()
        return window_start_for(anchor, sorted(str(r[0])[:10] for r in rows), pad)
    finally:
        db.close()


def _load_recent_stats(days: int = DEFAULT_WINDOW + 10,
                       start_date: str | None = None) -> list[DailyMarketStat]:
    """从生产库读取市场统计（只读）。

    `start_date` 给定时以其为下界（**窗口自适应**，见 `adaptive_window_start`）；
    未给定时沿用「最近 days 个交易日」的固定窗口（改前口径，向后兼容）。
    """
    from sqlalchemy import text
    from app.core.database import SessionLocal

    if start_date:
        sql = text(_STATS_SELECT.format(where=_WHERE_START))
        params: dict = {"start_date": start_date}
    else:
        sql = text(_STATS_SELECT.format(where=_WHERE_FIXED))
        params = {"days": days}
    db = SessionLocal()
    try:
        rows = db.execute(sql, params).fetchall()
        return [DailyMarketStat(trade_date=r[0], limit_up=int(r[1] or 0),
                                adv=int(r[2] or 0), dec=int(r[3] or 0)) for r in rows]
    finally:
        db.close()


def _daily_publish_time() -> dt.time:
    """当日 K 线发布刻 —— **唯一口径来源** = `app.collectors.jobs.DAILY_KLINE_PUBLISH_TIME`。

    懒导入：`collectors.jobs` 依赖较重（调度器/采集器），放模块顶层有循环依赖风险。
    """
    try:
        from app.collectors.jobs import DAILY_KLINE_PUBLISH_TIME as _t
        return _t
    except Exception:                       # 导入失败用同值兜底，**不新造第二份口径**
        return dt.time(16, 50)


def _data_complete(date_str: str, publish: dt.time | None = None,
                   now: dt.datetime | None = None) -> bool:
    """某交易日的数据是否「已发布完成」：**非当日 → 视为完成；当日 → 须已过发布刻**。

    见 `get_market_state` 的「发布完成护栏」段（件⑬ · 2026-09-19）。
    """
    now = now or dt.datetime.now()
    if date_str != now.date().isoformat():
        return True
    return now.time() >= (publish or _daily_publish_time())


def get_market_state(date: str | None = None, window: int = DEFAULT_WINDOW,
                     mode: str = "strict") -> dict:
    """实时接口：返回指定日期（默认最近交易日）的四态与仓位系数。

    返回值含 `is_rolling=True` 标记，便于审计"未用全样本分位"。

    **窗口口径（2026-09-12 改 · 派单 `20260912-1230` §一-3）**：与 `line_progress_v2._env_series`
    对齐 —— 下界统一由 `adaptive_window_start()` 决定（同一自适应函数，**不再有第二份窗口逻辑**），
    取其结果作为 `start_date` 传下去；`adaptive_window_start()` 返回 None（无策略数据/无 kline）时
    `_load_recent_stats` 自动回退固定窗，与改前行为一致。

    改前病灶（固定窗 = 最近 `window+10` 个交易日）两处：
      ① **窗口被砍短 ⇒ 状态判错**：日期贴着窗口头部时 `rolling_regime_series` 的 `window_n < window`
         （分位用不足量样本算）。实测生产库 `get_market_state('2026-08-06')` 固定窗返回**复苏**，
         全历史参照是**高潮**（`window_n=234`）；自适应窗修正为高潮（`window_n=250`）。
      ② **越界静默回落到最新态**：`date` 早于序列首日时 `hit` 为空，旧代码 `row = series[-1]`，
         会拿**最新交易日**的环境给一个历史日期打标且不报错。实测 `get_market_state('2024-12-02')`
         固定窗/自适应窗**都**返回 `2026-09-11` 的"冰点"（全历史参照 = 高潮）。
         现改为**显式返回 state=None**（沿用本模块既有语义：样本不足 → `scale=1.0` 保守放行），
         并在 `reason` 里写明越界，防"静默失真"。

     病灶 ③（**2026-09-19 件⑬ 修 · 老大拍板**）：**当日行情盘中逐步入库 ⇒ 半成品被判成"当日环境"**。
         实测 `regime_gate_shadow` 1117 行：09-14~09-18 **五个交易日全部同日两态**
         （09-17 同日同策略 10 条判「高潮」拦 / 9 条判「冰点」放，而完整数据下 09-17 实为**冰点**）
         ⇒ 拦/放的分界是"评估时刻"而不是"环境"。现加**发布完成护栏**：未过
         `DAILY_KLINE_PUBLISH_TIME` 时，当日不作为"当日环境"，**回落到上一个已完整发布的交易日**，
         并在返回值里给 `data_as_of` / `requested` / `publish_guard` 三个**可审计**字段（**不静默**）。
    """
    start = adaptive_window_start(pad=window + 10)
    stats = _load_recent_stats(window + 10, start_date=start)
    series = rolling_regime_series(stats, window=window)
    if not series:
        return {"state": None, "scale": 1.0, "allow": True, "reason": "无市场统计数据",
                "is_rolling": True, "mode": mode}
    if date:
        hit = [x for x in series if x["trade_date"] <= date]
        if not hit:
            # 越界：不给"最新态冒充历史态"，按样本不足保守放行
            return {"trade_date": date, "state": None, "scale": 1.0, "allow": True,
                    "reason": f"{date} 早于环境窗口下界 {series[0]['trade_date']}（样本不足，保守放行）",
                    "is_rolling": True, "mode": mode, "window_start": series[0]["trade_date"]}
    else:
        hit = list(series)
    # 🔴 【2026-09-19 件⑬ 护栏 · 老大拍板】当日行情**未发布完成前**不得作为"当日环境"：
    #    实测 `regime_gate_shadow` 1117 行 —— 09-14~09-18 **五个交易日全部同日两态**；
    #    最硬一条 = 09-17 同一天、同策略 `screener_breakout` **10 条判「高潮」(拦) / 9 条判「冰点」(放)**，
    #    而完整数据下 09-17 实为**冰点** ⇒ 拦/放的分界是"评估时刻"而不是"环境"。
    #    根因 = 当日行情盘中**逐步入库**（半成品日行情）；且 `state_from` 的 `adv_dec >= 1.0` 硬阈值
    #    把"拦"与"放"分成只差 **0.023** 的两支（09-17 实测 0.977）。
    #    ⇒ 未过发布刻时**回落到上一个已完整发布的交易日**，并在返回值里显式标注（可审计、不静默）。
    publish = _daily_publish_time()
    complete = [x for x in hit if _data_complete(x["trade_date"], publish)]
    if not complete:
        return {"trade_date": date, "state": None, "scale": 1.0, "allow": True,
                "reason": "窗内所有交易日的数据均未发布完成（样本不足，保守放行）",
                "is_rolling": True, "mode": mode, "window_start": series[0]["trade_date"]}
    row = complete[-1]
    publish_guard = None
    if row["trade_date"] != hit[-1]["trade_date"]:
        publish_guard = (
            "当日(%s)行情未发布完成（发布刻 %s，当前 %s）→ 回落至上一完整交易日 %s"
            % (hit[-1]["trade_date"], publish.strftime("%H:%M"),
               dt.datetime.now().strftime("%H:%M"), row["trade_date"]))
    scale = position_scale(row["state"], mode)
    out = {**row, "scale": scale, "allow": scale > 0.0, "mode": mode, "is_rolling": True,
           "window_start": series[0]["trade_date"], "window_n": row["window_n"],
           "data_as_of": row["trade_date"], "requested": date}
    if publish_guard:
        out["publish_guard"] = publish_guard
        out["reason"] = publish_guard
    return out
