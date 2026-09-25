"""A杀反抽战法：妖股/龙头 A 字杀跌后的反抽博弈（观察池模式 + 独立进化）。

战法五段（认证条件固定，只优化进入时机）：
1. 历史主升认证：近 60 交易日内连板≥8 板（或 10 日累计涨幅≥150%）+ 日均成交额放大≥3 倍
   —— 不限龙头，妖股/高热度票同样入池（高辨识度即可）
2. 主升彻底结束：跌破最后 3 个涨停实体低点 + 回撤≥40% + 连续 3 日未创反弹新高
3. 急跌加速：最大回撤 -40%~-60%（含跌停加权）+ 急跌段天数≤15
4. 首次反抽买点：止跌K线 + RSI(14) 超卖上穿 35 + 量能放大≥50%
5. 严格风控：只做第一次反抽；目标 0.382~0.5 分位；持仓≤5 日；破位即止损；不加仓

观察池模式（与"每天全市场选新"不同）：
- 过去满足主升认证的股票（如 一鸣食品）划入观察池持续跟踪，检测"下一次可布局时机"
- 未来新满足认证条件的股票自动入池（added_date=今天，前端标"新入池"）
- 每次运行：全市场扫描新增 + 池内逐只推进状态机（main_up→deep→crash→ready）

独立进化机制（与整体策略 evolution 分开）：
- 每次"可布局"触发记入 rebound_trigger（含回撤/RSI/量比快照），回填 1/3/5 日涨跌
- refine_skills()：按 回撤档位×RSI区间×量比区间 分组统计反抽胜率 → 提炼时机技能
- 进化只调优"进入时机"参数（回撤档位/RSI/量比边界），主升认证策略不做本质改变
"""
import datetime as dt
import json
import threading
import time

import numpy as np
import pandas as pd
from sqlalchemy import or_, select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.indicators.momentum import add_rsi
from app.models.kline import KlineDaily
from app.services.forward_return import forward_return_pct, max_cum_gain_pct

logger = get_logger("rebound", "calc")


# ==================== 当日锁定 + 后台生成（复用 tail_service 范式，2026-09-15）====================
# 背景：A杀反抽原读路径每次缓存过期（600s）都重跑「全市场认证扫描 + 池内状态推进」，
# 大盘页与反抽页重复触发 ⇒ 与盘尾宝/早盘宝统一为「当日锁定」：当天跑一次后只读锁定结果。
# 注：观察池/触发记录/独立进化（refine_skills）仍在该唯一一次运行内完成，口径不变。
def _rebound_cache_path(today: str):
    """A杀反抽当日结果文件（锁定：当天生成后不再重复全市场扫描）。"""
    from app.core.config import DATA_DIR

    d = DATA_DIR / "rebound"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"rebound_{today}.json"


def _load_locked_result(today: str):
    """读当日已锁定的 A杀反抽结果；无则 None。"""
    try:
        p = _rebound_cache_path(today)
        if p.exists():
            with p.open("r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as exc:  # noqa: BLE001
        logger.warning("A杀反抽锁定结果读取失败: %s", exc)
    return None


def _save_locked_result(today: str, result: dict) -> None:
    """落盘当日 A杀反抽结果（当日锁定）。

    空结果不落锁（同盘尾宝 9-04 空手锁死事故口径）：观察池为空是合理结论，
    若落锁则当天无法再生成。_force 内部验证路径不写锁（避免污染当日锁定）。
    """
    if not result.get("watch_pool") and not result.get("today_triggers"):
        logger.info("A杀反抽：%s 空结果，不落锁（当天可重新生成）", today)
        return
    try:
        p = _rebound_cache_path(today)
        p.write_text(json.dumps(result, ensure_ascii=False, default=str), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        logger.warning("A杀反抽锁定结果落盘失败: %s", exc)


# 后台生成去重：同一时刻只允许一个扫描在跑；10 分钟冷却避免空结果时被前端反复触发。
# ponytail: 进程内标志（同早盘宝 _exclusive_generate 口径），多进程部署再换文件锁。
_scan_lock = threading.Lock()
_last_kick_ts = 0.0
_KICK_COOLDOWN_SEC = 600.0


def kick_async_generate(limit: int = 20) -> bool:
    """后台跑一次当日 A杀反抽并落锁，立即返回（不阻塞请求）。

    返回是否真的起了任务：已在跑 / 冷却期内 → False（前端「未就绪不重复触发」的服务端兜底）。
    """
    global _last_kick_ts

    if not _scan_lock.acquire(blocking=False):
        logger.info("A杀反抽：已有生成任务在跑，本次不重复触发")
        return False
    if time.monotonic() - _last_kick_ts < _KICK_COOLDOWN_SEC:
        _scan_lock.release()
        logger.info("A杀反抽：距上次后台生成不足 %.0fs，本次不重复触发", _KICK_COOLDOWN_SEC)
        return False
    _last_kick_ts = time.monotonic()

    def _run() -> None:
        try:
            run_rebound(limit=limit)
        except Exception as exc:  # noqa: BLE001
            logger.warning("A杀反抽后台生成失败: %s", exc)
        finally:
            _scan_lock.release()

    threading.Thread(target=_run, daemon=True).start()
    return True

# ---- 战法参数（认证条件固定）----
LOOKBACK = 60  # 主升认证回看窗口（交易日）
CONSEC_LIMIT_MIN = 8  # 连续涨停≥8板
CUM10_MIN = 150.0  # 10日累计涨幅≥150%
AMOUNT_BOOST_MIN = 3.0  # 日均成交额放大≥3倍
DRAWDOWN_MIN = 40.0  # 距最高回撤≥40%
DRAWDOWN_MAX = 60.0  # 最大回撤上限 60%
DROP_DAYS_MAX = 15  # 急跌段天数≤15
VOL_RATIO_MIN = 1.5  # 量能放大≥50%
RSI_OVERSOLD = 30.0  # RSI 超卖区
RSI_CROSS = 35.0  # RSI 上穿阈值
CRASH_DAILY = 7.0  # 单日跌幅≥7%
MIN_SKILL_SAMPLES = 10  # 时机技能最小样本
SKILL_HIT_3D = 3.0  # 3日达标收益%

# 状态机
ST_MAIN_UP = "main_up"  # 主升结束，等待深跌
ST_DEEP = "deep"  # 已深跌，等待急跌确认
ST_CRASH = "crash"  # 急跌完成，等待止跌
ST_READY = "ready"  # 可布局（买点已触发）


def _limit_threshold(ts_code: str, name: str = "") -> float:
    """涨跌停阈值：创业板/科创板 20%，ST 5%，主板 10%。"""
    if "ST" in name.upper() or name.startswith("*"):
        return 4.8
    code = (ts_code or "").split(".")[0]
    if code.startswith(("300", "301", "688", "689")):
        return 19.5
    return 9.5


def _load_kline(ts_code: str, days: int = 180) -> pd.DataFrame:
    """加载日 K（升序，近 days 个自然日拉取后按交易日取尾部）。"""
    start = (dt.date.today() - dt.timedelta(days=days * 2)).isoformat()
    db = SessionLocal()
    try:
        rows = (
            db.execute(
                select(KlineDaily)
                .where(KlineDaily.ts_code == ts_code, KlineDaily.trade_date >= start)
                .order_by(KlineDaily.trade_date.asc())
            )
            .scalars()
            .all()
        )
    finally:
        db.close()
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(
        [
            {
                "date": r.trade_date,
                "open": r.open,
                "high": r.high,
                "low": r.low,
                "close": r.close,
                "pre_close": r.pre_close,  # 已调整昨收：企业行为的精确判别式（见 _adjust_factors）
                "pct_chg": r.pct_chg,
                "vol": r.vol,
                "amount": r.amount,
            }
            for r in rows
            if r.close
        ]
    )
    if df.empty:
        return df
    df = df.dropna(subset=["close"]).reset_index(drop=True)
    return df.tail(days)


def _candidate_pool() -> list[tuple[str, str, str]]:
    """全市场候选：近 180 自然日内 K 线出现强主升的股票（连板≥6 或 10 日累计≥80%）。

    用 numpy 批量计算，约 5500 只 × 180 日，秒级完成。
    """
    from app.models.stock import StockBasic

    db = SessionLocal()
    try:
        stocks = db.execute(select(StockBasic.ts_code, StockBasic.symbol, StockBasic.name)).all()
        name_map = {ts: (sym, nm or "") for ts, sym, nm in stocks}
        start = (dt.date.today() - dt.timedelta(days=180)).isoformat()
        rows = db.execute(
            select(KlineDaily.ts_code, KlineDaily.pct_chg, KlineDaily.close)
            .where(KlineDaily.trade_date >= start)
            .order_by(KlineDaily.trade_date.asc())
        ).all()
    finally:
        db.close()

    per: dict[str, list[tuple[float, float]]] = {}
    for ts, pct, close in rows:
        if ts in name_map and pct is not None and close is not None:
            per.setdefault(ts, []).append((float(pct), float(close)))
    if not per:
        return []

    pool: list[tuple[str, str, str]] = []
    for ts, vals in per.items():
        if len(vals) < 30:
            continue
        pcts = np.array([v[0] for v in vals], dtype=float)
        code = ts.split(".")[0]
        thr = 19.5 if code.startswith(("300", "301", "688", "689")) else 9.5
        is_limit = pcts >= thr
        best = cur = 0
        for b in is_limit:
            if b:
                cur += 1
                if cur > best:
                    best = cur
            else:
                cur = 0
        # 10 日累计涨幅：一律走「日收益累乘」（派单 20260925-1746 §二）。
        # 原 `closes[i+10]/closes[i]-1` 是**跨除权日的端点比值**（本池是下游所有回弹分析的总闸）。
        # 改口径 = **口径统一（防御性）**、非行为修复：本处判据 `cum_max >= 80` 取极值 ⇒
        # 对除权**免疫**、实测 `0` 翻转（2026-09-25 · 派单 20260925-1820 第 0 项更正；
        # 原「一次除权可凭空 ±50% ⇒ 误入/误踢池」是未实测推理，已被推翻）。
        # 本处 pct_chg 已在 SQL 结果过滤时排除了 None（见上 `per` 构造）⇒ 无退化分支需求。
        # 丢首元素：`pcts[0]` 相对的是序列首日**之前**一日，不属任何 10 日窗口
        cum_max = max_cum_gain_pct((pcts / 100.0)[1:], 10) if len(pcts) > 10 else 0.0
        if best >= 6 or cum_max >= 80.0:
            sym, nm = name_map[ts]
            pool.append((ts, sym, nm))
    return pool


def _find_consec_limits(df: pd.DataFrame, threshold: float) -> int:
    """近 LOOKBACK 日内最大连续涨停数。"""
    window = df.tail(LOOKBACK)
    pct = window["pct_chg"].fillna(0).to_numpy()
    best = cur = 0
    for p in pct:
        if p >= threshold:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best


def _cum10_max(df: pd.DataFrame) -> float:
    """近 LOOKBACK 日内任意 10 个交易日累计涨幅最大值（%）。

    口径（派单 20260925-1746 §二）：一律经 `forward_return.max_cum_gain_pct` →
    `cum_return_pct` 累乘，禁用 `close[i+10]/close[i]-1` 端点比值（口径统一、防御性 ——
    本函数取**极值**、对除权免疫，实测 `0` 翻转；详见 `forward_return.max_cum_gain_pct` docstring）。
    `pct_chg` 缺失（NaN/None）的日子使**该窗口作废**（不把 NULL 当 0%）；
    本函数一律走 `pct_chg` 累乘、不经 `day_ratio`（派单 20260925-1820 §A 起
    `_load_kline` 的 df 已带 `pre_close` 列，本函数口径不变、也不受其影响）。
    """
    window = df.tail(LOOKBACK)
    if len(window) < 11:
        return 0.0
    ratios = [None if p is None or p != p else float(p) / 100.0 for p in window["pct_chg"].tolist()]
    # 丢首元素：`pct_chg[0]` 是窗口首日相对**窗口外**前一日的收益，不属于任何窗口
    # （否则窗口集合整体左移一格、凭空多一个窗口 —— `max_cum_gain_pct` 契约）
    return max_cum_gain_pct(ratios[1:], 10)


def _amount_boost(df: pd.DataFrame, threshold: float) -> tuple[bool, float]:
    """主升认证窗口日均成交额 vs 前 60 日放大倍数。"""
    if len(df) < LOOKBACK * 2:
        return False, 0.0
    recent = df.tail(LOOKBACK)
    prev = df.tail(LOOKBACK * 2).head(LOOKBACK)
    a_recent = recent["amount"].mean() if len(recent) else 0
    a_prev = prev["amount"].mean() if len(prev) else 0
    if a_prev <= 0:
        return False, 0.0
    ratio = a_recent / a_prev
    return ratio >= threshold, round(ratio, 1)


def _last3_limit_low(df: pd.DataFrame, threshold: float) -> float | None:
    """最近 3 个涨停日的实体低点（min(open, close)），从最新日向前找。"""
    tail = df.tail(LOOKBACK)
    lows = []
    for _, r in tail.iloc[::-1].iterrows():
        if (r["pct_chg"] or 0) >= threshold:
            lows.append(min(r["open"], r["close"]))
            if len(lows) == 3:
                break
    return min(lows) if lows else None


def _adjust_factors(window: pd.DataFrame) -> np.ndarray:
    """逐日复权因子 `g[i]`：把该日**原始价**换算到「以窗口末日前复权」的同一基准。

    定义（派单 `20260925-1820` §A 授权口径）：`A_i = A_last · Π_{k>i} 1/(1+r_k)`、
    `A_last = close_last`（前复权锚定最新价）⇒ `g_i = A_i / close_i`，故 `g_last == 1`。
    本函数用**代数等价**的写法算 `g`，把它化成一串「基准换算比」的连乘：

        `g_i = Π_{k>i} pre_close_k / close_{k-1}`      （`pre_close_k/close_{k-1} = (close_k/close_{k-1})/(1+r_k)`）

    **为什么不直接乘 `1+pct_chg/100`（实测，不是偏好）**：`pct_chg` 在库里存到 `4` 位小数
    （即 `close/pre_close-1` 的舍入），其隐含比值与存储端点比值相差 `≤5e-7/日`；60 日链累乘
    后达 `1e-6 ~ 4e-5`（实测无除权票 `Δpeak/peak ≈ 3e-7 ~ 3e-6`、`Δ回撤 ≈ 3e-5pp`）
    ⇒ 无除权窗口的「改前 == 改后」**做不到逐位一致**，过不了本单验收判据 2（`≤1e-9`）。
    改用 `pre_close_k/close_{k-1}`：无企业行为时这两个存储价格**相等**、比值恰为 `1.0`
    ⇒ 连乘仍是 `1.0`、乘 `1.0` 不改任何一位 ⇒ 阴性对照**逐位一致**。有企业行为时两条路
    代数等价（实测最大相对差 `4.5e-6`，即 `pre_close` 两位小数的精度）。
    同时 `pre_close_k != close_{k-1}` 就是**企业行为的精确判别式**（不靠阈值猜）。

    **为什么不是 `high_i * f_i`（`f = A_i/A_last`，派单原文逐字读法）**：`f` 是「最新价的
    折现因子」，把**当日**价格换算到最新基准要乘的是 `g_i = f_i · close_last/close_i`，
    两者差一个 `close_i/close_last`，只有 `close_i == close_last` 时才相等。逐字读法会把
    企业行为前的日内高点**再放大一次**（`002961.SZ` @2026-09-24：`high=21.62`，乘 `f` 得
    `22.79`，真前复权高点 `= high·g = 14.40`）⇒ 回撤从 `-37.3%` 走到 `-40.5%`（甚至跨过
    `-40` 门槛、换掉评分档），**没修在点上**。（三口径并排实测见本单回执 §A.3。）

    **为什么 `high/low` 能这样修**：`high/close` 是**同一条 K 线内**的比值，与整行是否复权
    无关（存储的 OHLC 同源同基准）⇒ `high_adj = (high/close)·A = high·g` 精确成立，不是近似。

    `df` 无 `pre_close` 列（测试夹具等）时退化用 `(close_k/close_{k-1})/(1+pct_chg_k/100)`——
    同一式子的另一写法，**不是第二份复权实现**（`_self_check` 断言两路在真样本上同值）。

    数据缺失：`pre_close`/`close_{k-1}` 缺失或非正、两条路都取不到比值 ⇒ **该日之前**的日子
    无法反推 `g` ⇒ 一律退回 `g = 1`（原始价 = 改动前行为）。**不把 `None` 当 0%**：不假设
    「当日无复权」继续累乘 —— 那是把缺失当已知、会凭空虚造一个因子。
    """
    closes = window["close"].to_numpy(dtype=float)
    n = len(closes)
    g = np.ones(n)
    if n == 0:
        return g
    has_pre = "pre_close" in window.columns
    pres = window["pre_close"].to_numpy(dtype=float) if has_pre else None
    pcts = window["pct_chg"].tolist()
    prod = 1.0
    for i in range(n - 1, 0, -1):
        prev = closes[i - 1]
        loc = None  # `pre_close_i / close_{i-1}`：第 i 日相对第 i-1 日的基准换算比
        if pres is not None and prev > 0 and pres[i] == pres[i] and pres[i] > 0:
            loc = pres[i] / prev
        else:
            p = pcts[i]
            if p is not None and p == p and -100.0 < float(p) < 10000.0 and prev > 0 and closes[i] > 0:
                loc = (closes[i] / prev) / (1.0 + float(p) / 100.0)
        if loc is None:
            break  # 链断 ⇒ 更早的日子整段保持 g=1（不臆造因子）
        prod *= loc
        g[i - 1] = prod
    return g


def _drawdown_info(df: pd.DataFrame) -> tuple[float, float, int, float]:
    """回撤信息：(当前回撤%, 最大回撤%, 急跌段天数, 主升最高价)。

    价格基准：`kline_daily` 存的是**裸价（未复权）**，跨除权日直接比大小会把送股/转增的
    **机械跳空**当成真跌（`002961.SZ` 2026-09-23：前日收 `21.15`，当日 `pre_close` `14.09`
    ——机械 -33.4%，而 `pct_chg` 只有 `-2.56%`）。故 `high/low/close` 一律先乘
    `_adjust_factors` 折到「以窗口末日前复权」的同一基准再比；该基准下**最新价与买入日
    最低价逐位不变**（`g_last == 1`），只是把除权前的价位换到同一把尺子上。

    取 `max/argmax` 一律走 pandas（`skipna`，与改动前一致），不用 `np.max/argmax`：
    后者遇 `NaN` 会返回 `NaN`/`NaN` 位置，是行为回退。
    """
    window = df.tail(LOOKBACK).reset_index(drop=True)
    if window.empty:
        return 0.0, 0.0, 0, 0.0
    g = _adjust_factors(window)
    highs = pd.Series(window["high"].to_numpy(dtype=float) * g)
    lows = pd.Series(window["low"].to_numpy(dtype=float) * g)
    closes = window["close"].to_numpy(dtype=float) * g
    peak = float(highs.max())
    peak_idx = int(highs.idxmax())
    cur_dd = (closes[-1] / peak - 1) * 100 if peak else 0.0
    min_low = float(lows[peak_idx:].min())
    min_idx = int(lows[peak_idx:].idxmin()) + peak_idx
    max_dd = (min_low / peak - 1) * 100 if peak else 0.0
    days = max(0, min_idx - peak_idx)
    return cur_dd, max_dd, days, peak


def _crash_count(df: pd.DataFrame, crash: float, limit: float) -> int:
    """急跌加权计数：单日跌幅≥7% 计 1 次，跌停额外计 1 次（1 次跌停≈2 次急跌）。"""
    tail = df.tail(LOOKBACK)
    n = 0
    for _, r in tail.iterrows():
        p = r["pct_chg"] or 0
        if p <= -crash:
            n += 1
        if p <= -(limit + 0.3):
            n += 1
    return n


def _no_new_high_3d(df: pd.DataFrame) -> bool:
    """连续 3 日未创反弹新高。"""
    if len(df) < 10:
        return False
    tail = df.tail(8)
    highs = tail["high"].to_numpy()
    recent_max = float(highs[-3:].max())
    prev_max = float(highs[:-3].max())
    return recent_max < prev_max


def _detect_pattern(df: pd.DataFrame) -> str:
    """最近一根日线的止跌形态：长下影 / 阳包阴 / 锤头线。"""
    if len(df) < 3:
        return ""
    r = df.iloc[-1]
    o, h, l, c = r["open"], r["high"], r["low"], r["close"]
    body = abs(c - o)
    upper = h - max(o, c)
    lower = min(o, c) - l
    rng = h - l
    if rng <= 0:
        return ""
    if lower >= max(body * 2, rng / 3) and upper <= rng / 3:
        return "长下影"
    prev = df.iloc[-2]
    if c > o and prev["close"] < prev["open"] and c >= prev["open"] and o <= prev["close"]:
        return "阳包阴"
    if body > 0 and lower >= body * 2 and upper <= lower / 3:
        return "锤头线"
    return ""


def _rsi_cross_check(df: pd.DataFrame) -> tuple[float, bool]:
    """RSI(14) 状态 + 是否从超卖区(<30)上穿35（近3日内）。"""
    d = add_rsi(df.copy(), periods=[14])
    rsi = d["rsi14"].dropna()
    if len(rsi) < 3:
        return 0.0, False
    now = float(rsi.iloc[-1])
    crossed = False
    for i in range(max(1, len(rsi) - 3), len(rsi)):
        if float(rsi.iloc[i - 1]) < RSI_OVERSOLD and float(rsi.iloc[i]) >= RSI_CROSS:
            crossed = True
    if not crossed:
        recent_low = float(rsi.tail(5).min())
        if recent_low < RSI_OVERSOLD and RSI_OVERSOLD <= now <= 65:
            crossed = True
    return round(now, 1), crossed


def _volume_ratio(df: pd.DataFrame) -> float:
    """最新量比：当日量 / 前 5 日均量。"""
    if len(df) < 6:
        return 0.0
    vols = df["vol"].tail(6).to_numpy()
    today = vols[-1]
    avg5 = vols[:-1].mean()
    if avg5 <= 0:
        return 0.0
    return round(today / avg5, 2)


def _score(peak_high: float, close: float, rsi: float, vr: float, consec: int, pattern: str) -> float:
    """时机评分（满分 100）。"""
    sc = 40.0
    dd = (close / peak_high - 1) * 100 if peak_high else 0
    if -60 <= dd <= -40:
        sc += 25
    elif dd < -40:
        sc += 18
    else:
        sc += 8
    if vr >= VOL_RATIO_MIN:
        sc += 15 if vr >= 2 else 10
    if pattern:
        sc += 10
    if 30 <= rsi <= 55:
        sc += 10
    elif rsi < 30:
        sc += 5
    if consec >= 8:
        sc += 10
    elif consec >= 6:
        sc += 6
    return round(min(sc, 100), 1)


def _target_stop(peak_high: float, min_low: float, buy_low: float) -> tuple[float, float]:
    """反弹目标（0.382~0.5 分位中值）与止损（买入日最低）。"""
    fall = peak_high - min_low
    t382 = peak_high - fall * 0.382
    t500 = peak_high - fall * 0.5
    target = round((t382 + t500) / 2, 2)
    stop = round(buy_low, 2)
    return target, stop


# ==================== 观察池维护 ====================


def _verify_main_up(df: pd.DataFrame, ts_code: str, name: str) -> dict | None:
    """主升认证（规则 1）：连板≥8 或 10日累计≥150% + 成交额放大≥3 倍。

    认证路径（K线计算 + ZtPool 涨停池佐证，妖股同样入池）：
    - K线口径：近60日连续涨停≥8 或 10日累计涨幅≥150%；
    - ZtPool 口径：近 90 日东财涨停池 zt_days（连板数）≥8 —— 市场公认的高辨识度妖股/龙头，
      即使收盘涨幅口径有出入（炸板/盘中封板）也计入（如 一鸣食品 13 连板）。
    两条路径任一通过且成交额放大≥3 倍即认证。
    """
    thr = _limit_threshold(ts_code, name)
    consec = _find_consec_limits(df, thr)
    cum10 = _cum10_max(df)
    kline_ok = consec >= CONSEC_LIMIT_MIN or cum10 >= CUM10_MIN
    # ZtPool 佐证：近 90 日最大连板数
    zt_days = _ztpool_max_days(ts_code)
    zt_ok = zt_days >= CONSEC_LIMIT_MIN
    if not (kline_ok or zt_ok):
        return None
    amount_ok, ratio = _amount_boost(df, AMOUNT_BOOST_MIN)
    if not amount_ok:
        return None
    return {
        "consec": max(consec, zt_days),  # 取市场口径最大值展示
        "cum10": cum10,
        "amount_ratio": ratio,
        "threshold": thr,
        "zt_days": zt_days,
    }


def _ztpool_max_days(ts_code: str, days: int = 90) -> int:
    """近 N 日东财涨停池该股最大连板数（zt_days）。"""
    from app.models.zt_pool import ZtPool

    symbol = ts_code.split(".")[0]
    start = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    db = SessionLocal()
    try:
        rows = db.execute(
            select(ZtPool.zt_days)
            .where(ZtPool.symbol == symbol, ZtPool.trade_date >= start, ZtPool.zt_days.isnot(None))
        ).scalars().all()
    finally:
        db.close()
    return max(rows) if rows else 0


def _advance_status(df: pd.DataFrame, ts_code: str, name: str) -> dict:
    """推进观察池状态机，返回最新状态与快照。

    main_up → deep(跌破连板区间+回撤≥40%) → crash(急跌-40~-60%+天数≤15) → ready(止跌+RSI上穿+放量)
    """
    thr = _limit_threshold(ts_code, name)
    last_low = _last3_limit_low(df, thr)
    cur_dd, max_dd, drop_days, peak = _drawdown_info(df)
    crash_n = _crash_count(df, CRASH_DAILY, thr)
    nh = _no_new_high_3d(df)
    pattern = _detect_pattern(df)
    rsi, rsi_ok = _rsi_cross_check(df)
    vr = _volume_ratio(df)
    close = float(df["close"].iloc[-1])

    status = ST_MAIN_UP
    broken = last_low is not None and close <= last_low
    deep_ok = cur_dd <= -DRAWDOWN_MIN and not nh
    crash_ok = (-DRAWDOWN_MAX <= max_dd <= -DRAWDOWN_MIN) and drop_days <= DROP_DAYS_MAX and crash_n >= 2
    ready_ok = pattern and rsi_ok and vr >= VOL_RATIO_MIN

    if broken and deep_ok:
        status = ST_DEEP
    if status == ST_DEEP and crash_ok:
        status = ST_CRASH
    if status == ST_CRASH and ready_ok:
        status = ST_READY

    # 最低价必须与 `_drawdown_info` 的 peak **同基准**（否则 `_target_stop` 的 `peak-min_low`
    # 是裸价减复权价 ⇒ 目标价/止损价的绝对价位错）。`g_last == 1` ⇒ 买入日最低价不变。
    _w = df.tail(LOOKBACK).reset_index(drop=True)
    min_low = float(pd.Series(_w["low"].to_numpy(dtype=float) * _adjust_factors(_w)).min())
    buy_low = float(df.iloc[-1]["low"])
    target, stop = _target_stop(peak, min_low, buy_low) if peak else (0.0, 0.0)

    return {
        "status": status,
        "drawdown": round(cur_dd, 1),
        "max_drawdown": round(max_dd, 1),
        "drop_days": drop_days,
        "crash_count": crash_n,
        "rsi": rsi,
        "rsi_ok": rsi_ok,
        "volume_ratio": vr,
        "pattern": pattern,
        "peak_high": round(peak, 2) if peak else None,
        "last_low": round(last_low, 2) if last_low else None,
        "close": close,
        "target_price": target,
        "stop_price": stop,
        "last_trade_date": str(df["date"].iloc[-1])[:10],  # K 线快照最后交易日
    }


def _load_stock_name(ts_code: str, symbol: str) -> str:
    from app.models.stock import StockBasic

    db = SessionLocal()
    try:
        row = db.execute(select(StockBasic).where(StockBasic.ts_code == ts_code)).scalar_one_or_none()
        return (row.name if row and row.name else "") or symbol
    finally:
        db.close()


def run_rebound(limit: int = 20, _force: bool = False, bg: bool = False) -> dict:
    """运行 A杀反抽：全市场扫描新入池 + 池内推进状态机 + 触发记录 + 时机进化。

    核心语义（当日锁定，2026-09-15 起）：当天第一次运行后结果落盘锁定，之后任何调用
    （大盘页/反抽页刷新）都直接返回锁定结果，不重复全市场扫描 —— 与盘尾宝/早盘宝同范式。

    保护：非交易日/9:25 前不产生数据（宁缺毋滥）；_force=True 仅用于内部验证（不读写锁定）。
    bg=True（大盘页轻量预览用）：未锁定时**不在请求里跑全市场扫描**，只触发一次后台生成并
    立即返回 status=generating（响应结构与 pending 一致，前端类型不变）。
    """
    from app.utils.trade_calendar import is_trade_day

    today = dt.date.today().isoformat()
    now = dt.datetime.now().time()
    horizon = {
        "key": "short",
        "label": "短线",
        "advice": "A杀反抽为短线战法（1-5日）：只做妖股/龙头A字杀跌后的第一次反抽，目标 0.382~0.5 分位，持仓≤5日强制平仓，3日未达10%或破买入日低点即止损，不加仓、不博弈新高。",
    }
    if not _force:
        if not is_trade_day(today):
            return {"date": today, "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "is_trade_day": False, "horizon": horizon, "scanned": 0,
                    "watch_pool": _watch_list_all(), "today_triggers": [], "new_added": [],
                    "skills": _load_skills(), "stats": compute_stats()}
        pending = {"date": today, "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                   "is_trade_day": True, "status": "pending", "available_time": "09:25",
                   "horizon": horizon, "scanned": 0,
                   "watch_pool": _watch_list_all(), "today_triggers": [], "new_added": [],
                   "skills": _load_skills(), "stats": compute_stats()}
        if now < dt.time(9, 25):
            return pending

        # 当日锁定：已生成 → 直接返回（不重新全市场扫描）
        locked = _load_locked_result(today)
        if locked is not None:
            logger.info("A杀反抽：%s 已锁定当日结果（观察池 %d 只），直接返回", today, len(locked.get("watch_pool") or []))
            return locked

        # 大盘页轻量预览：未锁定 → 只触发后台生成，请求立即返回未就绪
        if bg:
            kicked = kick_async_generate(limit)
            logger.info("A杀反抽：%s 未锁定，后台生成已触发=%s（本次不在请求里扫描全市场）", today, kicked)
            return {**pending, "status": "generating", "reason": "当日A杀反抽结果后台生成中，稍后刷新"}

    pool = _candidate_pool()
    logger.info("A杀反抽：候选池 %d 只", len(pool))

    # 1. 全市场认证 → 新入池 + 更新已入池
    watch_rows = _load_watch_all()
    watch_by_code = {w.ts_code: w for w in watch_rows}

    new_added: list[dict] = []
    today_triggers: list[dict] = []
    scan_detail = []
    written: dict = {}  # 本轮写过的行 {ts_code: st} —— 供 audit_watch_caliber 对账

    for ts_code, symbol, name in pool:
        try:
            df = _load_kline(ts_code, days=180)
            if len(df) < 40:
                continue
            verify = _verify_main_up(df, ts_code, name)
            if verify is None:
                continue
            # 状态推进
            st = _advance_status(df, ts_code, name)
            if st["peak_high"] is None:
                continue
            is_new = ts_code not in watch_by_code
            _upsert_watch(ts_code, symbol, name, verify, st, today, is_new)
            written[ts_code] = st
            if is_new:
                new_added.append(_watch_dict(ts_code, symbol, name, verify, st, today, True))
            # 触发记录（ready 状态 → 记入时机库）
            if st["status"] == ST_READY:
                trig = _record_trigger(ts_code, symbol, name, verify, st, today)
                if trig:
                    today_triggers.append(trig)
            watch_by_code[ts_code] = True  # 标记已处理
        except Exception as exc:  # noqa: BLE001
            logger.warning("A杀反抽 %s 分析失败: %s", symbol, exc)
            continue

    # 2. 池内其他股票（本轮扫描未命中主升认证的保留原状态，但推进快照）
    # 注：候选池外已入池股票（如已深跌多日）仍需推进 —— 从 DB 兜底再扫一次
    written.update(_refresh_existing_watch(watch_rows, watch_by_code, today))

    # 2b. 口径自洽审计（1853 单 §三.4）：每次刷新打一行，**恒为 0 才绿**
    _cal = audit_watch_caliber(written)
    if _cal["mixed"]:
        logger.warning(
            "A杀反抽 混口径行数 = %d（应恒为 0）· 已核 %d 行 · 明细=%s",
            _cal["mixed"], _cal["checked"], _cal["rows"],
        )
    else:
        logger.info(
            "A杀反抽 混口径行数 = 0 · 已核 %d 行 · 未核 %d 行（未核=写完回读不到）",
            _cal["checked"], _cal["unknown"],
        )

    # 3. 回填触发记录 + 独立进化（时机优化）
    _backfill_triggers()
    refined = refine_skills()
    skills = _load_skills()
    stats = compute_stats()

    # 4. 组装观察池列表（全部，按状态排序）
    watch_list = _watch_list_all()

    result = {
        "date": today,
        "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "horizon": horizon,
        "scanned": len(pool),
        "watch_pool": watch_list,
        "today_triggers": today_triggers,
        "new_added": new_added,
        "skills": skills,
        "refined": refined,
        "stats": stats,
    }
    if not _force:  # 内部验证路径不写锁，避免污染当日锁定
        _save_locked_result(result["date"], result)
    return result


def _load_watch_all() -> list:
    from app.models.rebound_watch import ReboundWatch

    db = SessionLocal()
    try:
        return db.execute(select(ReboundWatch).order_by(ReboundWatch.added_date.desc())).scalars().all()
    finally:
        db.close()


def _upsert_watch(ts_code, symbol, name, verify, st, today, is_new) -> None:
    from app.models.rebound_watch import ReboundWatch

    db = SessionLocal()
    try:
        row = db.execute(select(ReboundWatch).where(ReboundWatch.ts_code == ts_code)).scalar_one_or_none()
        if row is None:
            row = ReboundWatch(
                ts_code=ts_code, symbol=symbol, name=name,
                max_limit_days=verify["consec"], cum10_max=verify["cum10"],
                amount_ratio=verify["amount_ratio"], peak_high=st["peak_high"],
                status=st["status"], added_date=today,
            )
            db.add(row)
        else:
            row.max_limit_days = verify["consec"]
            row.cum10_max = verify["cum10"]
            row.amount_ratio = verify["amount_ratio"]
            row.peak_high = st["peak_high"] or row.peak_high
            row.status = st["status"]
            row.name = name
        row.last_check_date = today
        row.drawdown_now = st["drawdown"]
        row.rsi_now = st["rsi"]
        row.volume_ratio_now = st["volume_ratio"]
        row.pattern_now = st["pattern"]
        row.crash_count = st["crash_count"]
        row.drop_days = st["drop_days"]
        row.target_price = st["target_price"]
        row.stop_price = st["stop_price"]
        row.reasons = json.dumps(
            {
                "consec": verify["consec"],
                "cum10": verify["cum10"],
                "amount_ratio": verify["amount_ratio"],
                "peak_high": st["peak_high"],
            },
            ensure_ascii=False,
        )
        db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("A杀反抽落库失败 %s: %s", ts_code, exc)
    finally:
        db.close()


def _refresh_existing_watch(watch_rows, watch_by_code, today) -> dict:
    """池内未被本轮候选覆盖的股票（可能已深跌多日仍在池内）也推进快照。

    返回本轮**真正写过**的行 `{ts_code: st}`，供 `audit_watch_caliber` 对账（未写过的行不在内）。
    """
    from app.models.rebound_watch import ReboundWatch

    written: dict = {}
    db = SessionLocal()
    try:
        for w in watch_rows:
            if w.ts_code in watch_by_code:
                continue
            try:
                df = _load_kline(w.ts_code, days=180)
                if len(df) < 40:
                    continue
                st = _advance_status(df, w.ts_code, w.name)
                # 守卫 = **四处全比**（不是只看 status/drawdown）：若一行已是混口径而这两项恰好
                # 没变，只看它们会 `continue` ⇒ 该行**永不自愈、且因不在 `written` 里而永不被审计**。
                if (
                    st["status"] == w.status
                    and st["drawdown"] == w.drawdown_now
                    and st["peak_high"] == w.peak_high
                    and st["target_price"] == w.target_price
                    and st["stop_price"] == w.stop_price
                ):
                    continue
                # 🔴 `watch_rows` 是 `_load_watch_all()` 在 `finally` 里 `close()` 之后返回的
                # **游离对象**：改它们、再用**本函数新开的 session** `commit()` **不落库**
                # （2026-09-25 实测：内存里已改成 `7.23/-25.4/main_up`，回读仍是
                # `999.0/-55.0/deep` 一位未变 ⇒ 该分支历史上等于 no-op，含 `peak_high` 之前
                # 就有的 `status/drawdown/target/stop`）。⇒ **必须在本 session 内重新取行再改**
                # （`_upsert_watch` 本就是 select-then-mutate，故它没有这个问题）。
                row = db.execute(
                    select(ReboundWatch).where(ReboundWatch.ts_code == w.ts_code)
                ).scalar_one_or_none()
                if row is None:
                    continue  # 两次查询之间该行被删 ⇒ 跳过，不写
                if st["peak_high"] is None:
                    continue  # 峰值取不到就**整行不写**：只写一半正是本单要治的混口径
                # ⚠ 这四处**必须同批写**（1853 单）：由**同一个 `df`、同一个 60 日窗**算出。
                # 只写一半（峰值留旧、回撤/目标价更新）⇒ 同一行两把尺子 —— 除权日必发生；
                # 「峰值滚出 60 日窗」「窗内创新高」也会发生。
                # 不变量与审计见 `audit_watch_caliber`（`混口径行数` 恒须为 0）。
                row.status = st["status"]
                row.drawdown_now = st["drawdown"]
                row.peak_high = st["peak_high"]
                row.rsi_now = st["rsi"]
                row.volume_ratio_now = st["volume_ratio"]
                row.pattern_now = st["pattern"]
                row.crash_count = st["crash_count"]
                row.drop_days = st["drop_days"]
                row.target_price = st["target_price"]
                row.stop_price = st["stop_price"]
                row.last_check_date = today
                written[w.ts_code] = st
                if st["status"] == ST_READY:
                    _record_trigger(w.ts_code, w.symbol, w.name, None, st, today)
            except Exception:  # noqa: BLE001
                continue
        db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("A杀反抽池内刷新失败: %s", exc)
    finally:
        db.close()
    return written


# 同一行内**必须逐位同源**的四个读数：(库存列名, `_advance_status` 返回键)
_CALIBER_FIELDS = (
    ("peak_high", "peak_high"),
    ("drawdown_now", "drawdown"),
    ("target_price", "target_price"),
    ("stop_price", "stop_price"),
)


def audit_watch_caliber(st_map: dict) -> dict:
    """**不变量审计**：同一行的价格块必须「同刻同源」。

    判据（§二.3）：**逐位相等**，不是近似 —— `st_map` 是写入时用的 `st`，四处同源于
    同一个 `df`、同一个 60 日窗，落库又是 IEEE754 double 往返无损。
    **四处全查**：`peak_high` 单独错（只改一半）、`target/stop` 错（复权基准没跟上）
    与 `dd` 错，三种病**同形**，只查一个必漏。

    为什么需要它：`_refresh_existing_watch` 历史上只写回撤/目标价、**从不回写 `peak_high`**
    ⇒ 该行直到再次进候选池被 upsert 才自洽。**除权日**必然触发；**「峰值滚出 60 日窗」
    或「窗内创新高」**同样触发（本轮实测：`0/16` 行处于混口径，但这三条路都通着）。

    调用点：`run_rebound` 每次刷新后打一行「混口径行数 = N」（`N` 恒为 0 才绿）。
    `st_map` 为空 ⇒ 全 0（没写过任何行，没有可对账的面），**不是绿**，故单列 `checked`。

    ponytail: 逐行一次 `select`（池 ~16 只）；池上千只时改一次 `in_` 批量查。
    """
    from app.models.rebound_watch import ReboundWatch

    mixed: list = []
    unknown: list = []
    checked = 0
    db = SessionLocal()
    try:
        for code, st in (st_map or {}).items():
            row = db.execute(
                select(ReboundWatch).where(ReboundWatch.ts_code == code)
            ).scalar_one_or_none()
            if row is None:
                unknown.append({"ts_code": code, "reason": "写完回读不到该行（落库失败／被并发删）"})
                continue
            bad = [col for col, key in _CALIBER_FIELDS if getattr(row, col) != st.get(key)]
            if bad:
                mixed.append(
                    {
                        "ts_code": code,
                        "fields": bad,
                        "row": {c: getattr(row, c) for c, _ in _CALIBER_FIELDS},
                        "st": {c: st.get(k) for c, k in _CALIBER_FIELDS},
                    }
                )
            else:
                checked += 1
    except Exception as exc:  # noqa: BLE001
        # 审计自己坏掉 ⇒ 不是「没问题」，必须显式报出来（三态，别退化成 0）
        logger.warning("A杀反抽 口径审计执行失败: %s", exc)
        return {"checked": checked, "mixed": -1, "unknown": len(unknown), "rows": [],
                "unknown_rows": unknown, "error": str(exc),
                "as_of": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    finally:
        db.close()
    return {
        "checked": checked,
        "mixed": len(mixed),
        "unknown": len(unknown),
        "rows": mixed,
        "unknown_rows": unknown,
        "as_of": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def _record_trigger(ts_code, symbol, name, verify, st, today) -> dict | None:
    """触发"可布局" → 记入 rebound_trigger（幂等）。

    trigger_date 优先用 K 线快照最后交易日：盘中运行时当日 K 线未入库、
    快照是昨日，若记今天会导致回填 T+N 偏移一天。
    """
    from app.models.rebound_trigger import ReboundTrigger

    trigger_date = (st or {}).get("last_trade_date") or today
    db = SessionLocal()
    try:
        exists = db.execute(
            select(ReboundTrigger).where(
                ReboundTrigger.ts_code == ts_code, ReboundTrigger.trigger_date == trigger_date
            )
        ).scalar_one_or_none()
        if exists:
            return _trigger_dict(exists)
        row = ReboundTrigger(
            ts_code=ts_code, symbol=symbol, name=name, trigger_date=trigger_date,
            close=st["close"], score=_score(st["peak_high"] or 0, st["close"], st["rsi"], st["volume_ratio"],
                                            (verify or {}).get("consec", 0), st["pattern"]),
            drawdown=st["drawdown"], max_drawdown=st["max_drawdown"],
            drop_days=st["drop_days"], crash_count=st["crash_count"],
            rsi=st["rsi"], volume_ratio=st["volume_ratio"], pattern=st["pattern"],
            max_limit_days=(verify or {}).get("consec", 0),
            target_price=st["target_price"], stop_price=st["stop_price"],
        )
        db.add(row)
        db.commit()
        # 观察池触发计数 +1
        from app.models.rebound_watch import ReboundWatch

        w = db.execute(select(ReboundWatch).where(ReboundWatch.ts_code == ts_code)).scalar_one_or_none()
        if w is not None:
            w.trigger_count = (w.trigger_count or 0) + 1
            w.status = ST_READY
            db.commit()
        return _trigger_dict(row)
    except Exception as exc:  # noqa: BLE001
        logger.warning("A杀反抽时机记录失败 %s: %s", ts_code, exc)
        return None
    finally:
        db.close()


def _trigger_dict(t) -> dict:
    return {
        "symbol": t.symbol, "ts_code": t.ts_code, "name": t.name,
        "trigger_date": t.trigger_date, "close": t.close, "score": t.score,
        "drawdown": t.drawdown, "max_drawdown": t.max_drawdown,
        "drop_days": t.drop_days, "crash_count": t.crash_count,
        "rsi": t.rsi, "volume_ratio": t.volume_ratio, "pattern": t.pattern,
        "max_limit_days": t.max_limit_days, "target_price": t.target_price,
        "stop_price": t.stop_price,
        "pct_1d": t.pct_1d, "pct_3d": t.pct_3d, "pct_5d": t.pct_5d, "max_5d": t.max_5d,
    }


def _watch_dict(ts_code, symbol, name, verify, st, today, is_new) -> dict:
    return {
        "symbol": symbol, "ts_code": ts_code, "name": name,
        "status": st["status"], "added_date": today, "is_new": is_new,
        "max_limit_days": verify["consec"], "cum10_max": verify["cum10"],
        "amount_ratio": verify["amount_ratio"], "peak_high": st["peak_high"],
        "drawdown": st["drawdown"], "max_drawdown": st["max_drawdown"],
        "drop_days": st["drop_days"], "crash_count": st["crash_count"],
        "rsi": st["rsi"], "volume_ratio": st["volume_ratio"], "pattern": st["pattern"],
        "target_price": st["target_price"], "stop_price": st["stop_price"],
    }


def _watch_list_all() -> list[dict]:
    from app.models.rebound_watch import ReboundWatch

    db = SessionLocal()
    try:
        rows = db.execute(select(ReboundWatch).order_by(ReboundWatch.status.desc(), ReboundWatch.added_date.desc())).scalars().all()
        order = {ST_READY: 0, ST_CRASH: 1, ST_DEEP: 2, ST_MAIN_UP: 3}
        rows = sorted(rows, key=lambda w: (order.get(w.status, 9), -(w.peak_high or 0)))
        out = []
        for w in rows:
            reasons = {}
            try:
                reasons = json.loads(w.reasons or "{}")
            except Exception:  # noqa: BLE001
                pass
            out.append(
                {
                    "symbol": w.symbol, "ts_code": w.ts_code, "name": w.name,
                    "status": w.status, "added_date": w.added_date,
                    "last_check_date": w.last_check_date,
                    "is_new": w.added_date == dt.date.today().isoformat(),
                    "max_limit_days": w.max_limit_days, "cum10_max": w.cum10_max,
                    "amount_ratio": w.amount_ratio, "peak_high": w.peak_high,
                    "drawdown": w.drawdown_now, "max_drawdown": None,
                    "drop_days": w.drop_days, "crash_count": w.crash_count,
                    "rsi": w.rsi_now, "volume_ratio": w.volume_ratio_now,
                    "pattern": w.pattern_now, "target_price": w.target_price,
                    "stop_price": w.stop_price, "trigger_count": w.trigger_count,
                    "reasons": reasons,
                }
            )
        return out
    finally:
        db.close()


# ==================== 回填与独立进化 ====================


def _backfill_triggers() -> int:
    """回填触发记录 1/3/5 日涨跌（幂等）。"""
    from app.models.rebound_trigger import ReboundTrigger

    db = SessionLocal()
    try:
        rows = db.execute(
            select(ReboundTrigger)
            .where(or_(ReboundTrigger.pct_1d.is_(None), ReboundTrigger.pct_3d.is_(None), ReboundTrigger.pct_5d.is_(None)))
            .order_by(ReboundTrigger.trigger_date.asc())
        ).scalars().all()
        if not rows:
            return 0
        today = dt.date.today().isoformat()
        updated = 0
        for t in rows:
            if t.trigger_date >= today:
                continue
            krows = (
                db.execute(
                    select(KlineDaily)
                    .where(KlineDaily.ts_code == t.ts_code, KlineDaily.trade_date > t.trigger_date)
                    .order_by(KlineDaily.trade_date.asc())
                    .limit(10)
                )
                .scalars()
                .all()
            )
            if not krows:
                continue
            base = t.close or krows[0].pre_close or 0
            if base <= 0:
                continue
            # 复权红线：前向收益一律 Π(1+pct_chg/100) 逐日累乘，禁 close 比值
            # （close 是「前复权快照 + 裸价追加」混合序列，跨除权日造假收益）
            # 🔴 判据守卫（2026-09-14 DSH 立，与 tail/watch 对齐）：**取不到值就不写**。
            # 原为无条件赋值 ⇒ 断网导致 kline 不全时会**把已回填的好数据覆盖成 None**
            # （2026-09-13 实测：evolution_service 因此写坏 09-07 的 104 行）。绝不重演。
            for _n, _attr in ((1, "pct_1d"), (3, "pct_3d"), (5, "pct_5d")):
                _v = forward_return_pct(krows, _n)
                if _v is not None:
                    setattr(t, _attr, _v)
            # max_5d：满 5 个交易日才统计（窗口未满不写，避免低估后不重算）
            if len(krows) >= 5:
                highs = [k.high for k in krows[:5] if k.high]
                if highs:
                    t.max_5d = round((max(highs) / base - 1) * 100, 2)
            updated += 1
        db.commit()
        if updated:
            logger.info("A杀反抽时机回填 %d 条", updated)
        return updated
    except Exception as exc:  # noqa: BLE001
        logger.warning("A杀反抽回填失败: %s", exc)
        return 0
    finally:
        db.close()


def _bucket(v, edges):
    """把数值分桶：edges 为区间边界列表（左闭右开）。"""
    for i in range(len(edges) - 1):
        if edges[i] <= v < edges[i + 1]:
            return f"{edges[i]}-{edges[i+1]}"
    if v >= edges[-1]:
        return f">={edges[-1]}"
    return f"<{edges[0]}"


def refine_skills() -> dict:
    """独立进化：按 回撤档位×RSI×量比 分组提炼反抽时机技能。

    进化只优化"进入时机"（哪个回撤+RSI+量比组合胜率高），认证策略不变。
    """
    from app.models.rebound_skill import ReboundSkill
    from app.models.rebound_trigger import ReboundTrigger

    db = SessionLocal()
    try:
        rows = db.execute(select(ReboundTrigger).where(ReboundTrigger.pct_3d.isnot(None))).scalars().all()
        if not rows:
            return {"skills": 0}
        groups: dict[tuple[str, str, str], list] = {}
        for t in rows:
            if t.max_drawdown is None:
                continue
            band = _bucket(-t.max_drawdown, [0, 40, 50, 60, 999])  # 回撤档位（取正值比较）
            rsi_b = _bucket(t.rsi or 0, [0, 35, 45, 55, 100])
            vr_b = _bucket(t.volume_ratio or 0, [0, 1.5, 2, 10])
            groups.setdefault((band, rsi_b, vr_b), []).append(t)

        now_s = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        updated = 0
        for (band, rsi_b, vr_b), items in groups.items():
            n = len(items)
            wins1 = sum(1 for x in items if (x.pct_1d or 0) > 0)
            wins3 = sum(1 for x in items if (x.pct_3d or 0) > 0)
            wins5 = sum(1 for x in items if (x.pct_5d or 0) > 0)
            hits = sum(1 for x in items if (x.pct_3d or 0) >= SKILL_HIT_3D)
            avg5 = round(sum((x.pct_5d or 0) for x in items) / n, 2)
            wr1 = round(wins1 / n * 100, 1)
            wr3 = round(wins3 / n * 100, 1)
            wr5 = round(wins5 / n * 100, 1)
            hit_rate = round(hits / n * 100, 1)

            if n >= MIN_SKILL_SAMPLES:
                if wr3 >= 55 and hit_rate >= 40:
                    status, weight = "强化", 1.3
                elif wr3 >= 45:
                    status, weight = "稳定", 1.0
                elif wr3 < 40:
                    status, weight = "淘汰", 0.3
                else:
                    status, weight = "观察", 0.8
            else:
                status, weight = "观察", 0.8

            skill_name = f"回撤{band}% × RSI{rsi_b} × 量比{vr_b}"
            desc = f"回撤档{band}%，RSI{rsi_b}，量比{vr_b}：样本{n}，3日胜率{wr3}% / 达标率{hit_rate}% / 5日均收益{avg5}%"
            exist = db.execute(
                select(ReboundSkill).where(
                    ReboundSkill.band == band,
                    ReboundSkill.rsi_bucket == rsi_b,
                    ReboundSkill.vr_bucket == vr_b,
                )
            ).scalar_one_or_none()
            if exist:
                exist.sample_count = n
                exist.win_1d = wr1
                exist.win_3d = wr3
                exist.win_5d = wr5
                exist.avg_5d = avg5
                exist.status = status
                exist.weight = weight
                exist.description = desc
                exist.last_updated = now_s
            else:
                db.add(
                    ReboundSkill(
                        band=band, rsi_bucket=rsi_b, vr_bucket=vr_b,
                        skill_name=skill_name, description=desc,
                        sample_count=n, win_1d=wr1, win_3d=wr3, win_5d=wr5,
                        avg_5d=avg5, status=status, weight=weight, last_updated=now_s,
                    )
                )
            updated += 1
        db.commit()
        if updated:
            logger.info("A杀反抽时机进化：%d 个技能分组", updated)
        return {"skills": updated}
    except Exception as exc:  # noqa: BLE001
        logger.warning("A杀反抽时机进化失败: %s", exc)
        return {"skills": 0, "error": str(exc)}
    finally:
        db.close()


def _load_skills(limit: int = 30) -> list[dict]:
    from app.models.rebound_skill import ReboundSkill

    db = SessionLocal()
    try:
        rows = db.execute(
            select(ReboundSkill).order_by(ReboundSkill.status.desc(), ReboundSkill.sample_count.desc()).limit(limit)
        ).scalars().all()
        return [
            {
                "band": s.band, "rsi_bucket": s.rsi_bucket, "vr_bucket": s.vr_bucket,
                "skill_name": s.skill_name, "description": s.description,
                "sample_count": s.sample_count, "win_3d": s.win_3d, "win_5d": s.win_5d,
                "avg_5d": s.avg_5d, "status": s.status, "weight": s.weight,
                "last_updated": s.last_updated,
            }
            for s in rows
        ]
    finally:
        db.close()


def compute_stats(days: int = 120) -> dict:
    """触发记录胜率统计（整体 + 按回撤档位）。"""
    from app.models.rebound_trigger import ReboundTrigger

    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    db = SessionLocal()
    try:
        rows = db.execute(
            select(ReboundTrigger)
            .where(ReboundTrigger.trigger_date >= cutoff, ReboundTrigger.pct_1d.isnot(None))
        ).scalars().all()
    except Exception:  # noqa: BLE001
        rows = []
    finally:
        db.close()

    if not rows:
        return {"samples": 0, "overall": None, "by_band": []}

    def _win(vals):
        vs = [v for v in vals if v is not None]
        return round(sum(1 for v in vs if v > 0) / len(vs) * 100, 1) if vs else None

    def _avg(vals):
        vs = [v for v in vals if v is not None]
        return round(sum(vs) / len(vs), 2) if vs else None

    overall = {
        "samples": len(rows),
        "win_1d": _win([r.pct_1d for r in rows]),
        "win_3d": _win([r.pct_3d for r in rows]),
        "win_5d": _win([r.pct_5d for r in rows]),
        "avg_3d": _avg([r.pct_3d for r in rows]),
        "avg_5d": _avg([r.pct_5d for r in rows]),
    }

    by_band = []
    for key, lo, hi in (("40-50", -50, -40), ("50-60", -60, -50), ("<60", -999, -60)):
        sub = [r for r in rows if r.max_drawdown is not None and lo < r.max_drawdown <= hi]
        if len(sub) < 3:
            continue
        by_band.append(
            {
                "band": key, "samples": len(sub),
                "win_1d": _win([r.pct_1d for r in sub]),
                "win_3d": _win([r.pct_3d for r in sub]),
                "win_5d": _win([r.pct_5d for r in sub]),
                "avg_5d": _avg([r.pct_5d for r in sub]),
            }
        )
    return {"samples": len(rows), "overall": overall, "by_band": by_band}


def _self_check() -> None:
    """最小自检（无框架）：复权因子链路 —— 无除权**逐位**恒等 / 可反推 / 单调 / 缺失处置。

    真实样本 `002961.SZ`（2026-09-23 除权，`pre_close/前收 = 14.09/21.15 = 0.666194`）末三行：
    `close` `21.46 / 21.15 / 13.73`、`pre_close` `21.46 / 21.46 / 14.09`、
    `pct_chg` `+1.1787% / -1.4445% / -2.555%`。端点比值 `13.73/21.15 = 0.6492` 是**假暴跌**。
    """

    def _w(closes, pcts, pres=None):
        """按 `_drawdown_info` 的入参形状造最小窗口；`pres=None` ⇒ 造无 `pre_close` 列的退化 df。"""
        data = {
            "close": closes,
            "high": [c * 1.01 for c in closes],
            "low": [c * 0.99 for c in closes],
            "pct_chg": pcts,
        }
        if pres is not None:
            data["pre_close"] = pres
        return pd.DataFrame(data)

    # 1) 无企业行为（pre_close == 前一日 close）⇒ g **逐位**为 1.0（不是「约等于」）：
    #    这才使阴性对照「改前 == 改后」逐位成立（乘 1.0 不改任何一位）。
    g0 = _adjust_factors(_w([10.0, 11.0, 12.1], [None, 10.0, 10.0], [None, 10.0, 11.0]))
    assert np.array_equal(g0, np.ones(3)), g0
    # 退化路径（df 无 pre_close，只能走 pct_chg）在同一窗口上只是「约等于」1（浮点累乘 ≤1e-12）
    g0f = _adjust_factors(_w([10.0, 11.0, 12.1], [None, 10.0, 10.0]))
    assert np.allclose(g0f, 1.0, rtol=0, atol=1e-12), g0f

    # 2) 真实除权：g 把企业行为前的价位折到最新基准（<1，即往下折）
    w = _w([21.46, 21.15, 13.73], [1.1787, -1.4445, -2.555], [21.46, 21.46, 14.09])
    g = _adjust_factors(w)
    assert g[-1] == 1.0  # 末日锚：最新价逐位不变
    assert abs(g[1] - 14.09 / 21.15) < 1e-12  # = pre_close(09-23) / close(09-22)
    assert abs(g[0] - 14.09 / 21.15) < 1e-12  # 09-21 与 09-22 同基准（中间无企业行为）
    # 可反推：复权序列必须逐日重现**价格口径**收益 `close_k/pre_close_k`（1e-12 内），
    # 因而与存储 `pct_chg` 一致到它的 4 位小数精度（1e-5 内）
    a = np.array([21.46, 21.15, 13.73]) * g
    assert abs(a[1] / a[0] - 21.15 / 21.46) < 1e-12
    assert abs(a[2] / a[1] - 13.73 / 14.09) < 1e-12
    assert abs(a[1] / a[0] - 1 - (-0.014445)) < 1e-5  # 09-22 真跌 -1.4445%（不是端点 -1.7%）
    assert abs(a[2] / a[1] - 1 - (-0.02555)) < 1e-5  # 09-23 真跌 -2.555%（不是端点 -35.1%）
    # 单调性：向下除权（送股/拆股）把**更早**的价位折得更低 ⇒ g 随 i 单调不减、末日收在 1。
    # 注意这不是通则：合股/反向拆股方向相反，故只对样本断言、不当全局不变量。
    assert g[0] <= g[1] + 1e-12 and g[1] <= g[2]
    # 两路等价：退化路径（无 pre_close，用 pct_chg）与主路径同值到 1e-5（= pct_chg 的 4 位小数）
    gf = _adjust_factors(_w([21.46, 21.15, 13.73], [1.1787, -1.4445, -2.555]))
    assert max(abs(gf[i] - g[i]) for i in range(3)) < 1e-5

    # 3) 缺失处置：一律退回 g=1（原始价），**不把 None 当 0%**
    #    两路都取不到 ⇒ 该日**之前**整段 g=1
    g3 = _adjust_factors(_w([10.0, 11.0, 5.5], [None, None, None]))
    assert np.array_equal(g3, np.ones(3)), g3
    #    中间日两路都缺 ⇒ 只作废它之前的日子（若把 None 当 0% 累乘，g[0] 会是 0.6566 而非 1.0）
    g3b = _adjust_factors(_w([21.46, 21.15, 13.73], [1.1787, None, -2.555], [21.46, None, 14.09]))
    assert g3b[0] == 1.0 and abs(g3b[1] - g[1]) < 1e-12, g3b
    #    pre_close 缺失但 pct_chg 在 ⇒ 走退化路径，不得整段作废
    g3c = _adjust_factors(_w([21.46, 21.15, 13.73], [1.1787, -1.4445, -2.555], [21.46, None, 14.09]))
    assert abs(g3c[0] - g[0]) < 1e-5 and abs(g3c[1] - g[1]) < 1e-5, g3c
    #    缺失在**窗口首日**：该日的比值只服务于窗口外的前一日 ⇒ 窗口内一天都不受影响
    g4 = _adjust_factors(_w([21.46, 21.15, 13.73], [None, -1.4445, -2.555], [None, 21.46, 14.09]))
    assert abs(g4[0] - g[0]) < 1e-12 and abs(g4[1] - g[1]) < 1e-12, g4
    # 脏值（≤-100% 会除零）同样按链断处置：不抛异常，且只作废它**之前**的日子
    g5 = _adjust_factors(_w([10.0, 11.0, 12.0], [None, -150.0, 10.0]))
    assert np.isfinite(g5).all() and g5[0] == 1.0 and g5[2] == 1.0, g5


if __name__ == "__main__":  # ponytail: 自检即测试，python -m app.services.rebound_service 可直接跑
    _self_check()
    print("rebound_service self-check OK")
