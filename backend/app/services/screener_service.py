"""选股器服务：条件评估 + 内置策略。

数据基础：indicator_daily（指标缓存）+ kline_daily（K线）。
条件评估为纯内存计算（逐只读取后评估），全市场约 2000 只有指标，秒级完成。
"""
import datetime as dt

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.indicator import IndicatorDaily
from app.models.kline import KlineDaily
from app.models.stock import StockBasic
from app.services.forward_return import cum_return_pct, day_ratio
from app.services.indicator_service import kline_to_df
from app.indicators import compute_all

logger = get_logger("screener", "calc")


def _is_new_stock(stock: StockBasic, days: int = 60) -> bool:
    """次新股判断（上市不足 days 天）。上市初期无涨跌停限制，波动异常。"""
    try:
        if not stock.list_date:
            return False
        ld = dt.date.fromisoformat(stock.list_date)
        return (dt.date.today() - ld).days <= days
    except (ValueError, TypeError):
        return False

# ---------------- 内置策略模板 ----------------
# horizon: 适配交易周期（short=短线 / mid=波段中线 / long=长线，可组合）
STRATEGIES: dict[str, dict] = {
    "breakout": {
        "name": "强势突破",
        "desc": "放量突破60日新高 + 均线多头排列",
        "conditions": ["breakout_60d", "volume_surge", "ma_bullish"],
        "horizon": {"key": "short_mid", "label": "短线/波段", "advice": "放量突破动量强，短线（1-10日）快进快出为主；突破回踩不破可升级为波段持有"},
    },
    "pullback": {
        "name": "回踩低吸",
        "desc": "上升趋势中缩量回踩MA20企稳",
        "conditions": ["ma_bullish", "pullback_ma20", "volume_shrink"],
        "horizon": {"key": "mid", "label": "波段/中线", "advice": "上升趋势中的低吸位，适合波段持有（10-60日），回踩企稳分批，破MA20止损"},
    },
    "bottom_reversal": {
        "name": "底部反转",
        "desc": "超卖 + 放量阳线 + KDJ金叉 + 新闻非利空（反转需基本面确认）",
        "conditions": ["rsi_oversold", "volume_surge", "kdj_golden_cross", "news_not_negative"],
        "horizon": {"key": "mid_long", "label": "中线/长线", "advice": "底部区域反转，适合中线（1-3月）布局，需基本面确认；反弹至压力位减仓"},
    },
    "trend_follow": {
        "name": "趋势跟随",
        "desc": "多头排列 + MACD金叉 + 站上MA20",
        "conditions": ["ma_bullish", "macd_golden_cross", "price_above_ma20"],
        "horizon": {"key": "mid", "label": "波段/中线", "advice": "均线多头趋势确认，适合波段/中线持有（10-60日），沿趋势操作，跌破MA20离场"},
    },
    "oversold_bounce": {
        "name": "超跌反弹",
        "desc": "RSI超卖 + KDJ超卖区金叉",
        "conditions": ["rsi_oversold", "kdj_golden_cross"],
        "horizon": {"key": "short", "label": "短线", "advice": "超卖反弹仅做短线（1-5日）快进快出，反弹到压力位/5日线即减，不恋战"},
    },
    # ---- 基本面/动量因子策略（多因子体系补充，数据源：财务/估值/K线派生）----
    "value_pick": {
        "name": "价值精选",
        "desc": "低PB + 合理PE + 高ROE + 新闻非利空（格雷厄姆/巴菲特价值质量 + 排雷）",
        "conditions": ["pb_low", "pe_reasonable", "roe_good", "news_not_negative"],
        "horizon": {"key": "long", "label": "中长线", "advice": "低估值+高质量，适合中长线（1-3月+）持有：估值修复+业绩驱动，破位或基本面恶化止损，宁缺毋滥"},
    },
    "quality_growth": {
        "name": "质优成长",
        "desc": "高ROE + 净利高增长 + 高毛利 + 新闻非利空（巴菲特护城河 + 林奇PEG + 排雷）",
        "conditions": ["roe_good", "profit_growth", "margin_good", "news_not_negative"],
        "horizon": {"key": "mid_long", "label": "中线/长线", "advice": "质量+成长双击，适合中线（1-3月）持有：增速与估值匹配（PEG<1.5）更佳，增速证伪离场"},
    },
    "momentum_mid": {
        "name": "中期动量",
        "desc": "12月动量为正 + 均线多头 + 低波动（动量延续 + 风控）",
        "conditions": ["momentum_12m", "ma_bullish", "volatility_low"],
        "horizon": {"key": "mid", "label": "波段/中线", "advice": "中期动量延续，适合波段（10-60日）：趋势保持持有，跌破MA20离场，高波动回避"},
    },
}

STRATEGY_LIST = [
    {"id": k, **v} for k, v in STRATEGIES.items()
]

# 策略自我进化：每日记录这些策略的选股结果（收盘后扫描，K 线已定，公平回填）
CORE_EVOLUTION_STRATEGIES = [
    "breakout", "pullback", "bottom_reversal", "trend_follow", "oversold_bounce",
    "value_pick", "quality_growth", "momentum_mid",
]

# ---------------- 行业精选：获胜潜质条件集 ----------------
#
# "获胜潜质"慎重选定的原则（保证胜率，宁缺毋滥）：
# 1. 只用"趋势 + 量能 + 突破"方向确认类因子 —— 项目数据验证：趋势跟随/
#    回踩低吸/突破新高等策略的胜率逻辑建立在上升趋势确认上；
# 2. 坚决不放追高炒作因子（涨停/连板/高换手）—— 涨停板胜率低、回撤大，
#    违背项目"少亏 > 选股"的核心理念（微龙战法第④步"低关注度"过滤同理）；
# 3. 至少命中 2 条潜质条件才进初选（质量门槛），再经深度精选
#    （六维信号 + 趋势共振）二次筛选排序。
POTENTIAL_CONDITIONS: list[tuple[str, str]] = [
    ("ma_bullish", "均线多头"),
    ("price_above_ma20", "站上MA20"),
    ("macd_golden_cross", "MACD金叉"),
    ("breakout_60d", "突破60日新高"),
    ("pullback_ma20", "回踩MA20低吸"),
    ("volume_surge", "放量确认"),
]
POTENTIAL_CONDITION_IDS = [c[0] for c in POTENTIAL_CONDITIONS]
POTENTIAL_LABELS = dict(POTENTIAL_CONDITIONS)
MIN_POTENTIAL_HITS = 2  # 至少命中 2 条潜质（宁缺毋滥）


def is_excluded(name: str) -> bool:
    """**选股排除名单**：ST/退市/新股上市首日(N/C) 排除 —— 炒作高风险、波动异常，少亏优先。

    **2026-09-23 DSH 裁定（派单 `20260923-1500` §一）：拆名，不合并。**
    这里判的是「选股排除名单」（4 个前缀），而 `emotion_service.is_st_by_name` 判的是「是否 ST」
    （原名 `is_st_5pct`，2026-09-24 因 ST 5% 档整体废除而改名）—— **同名不同概念**，
    不是同一概念的两份实现。
    机械读数（`stock_basic` 全表 5,567 行）：emotion 判 204 / 本函数判 208 / 仅本函数 4
    （`C信诺维`/`C沈鼓`/`N中塑股份`/`N世纪`，全为 N/C 新股）。
    ⇒ 若按「以 emotion 为准修这里」，等于**把 N/C 新股与退市股放回选股池 = 静默改选股结果**，
    且 `tests/test_industry_screener.py:72-78` 已锁定现语义（改则必红）。

    **语义与行为本次零变更**（纯改名 + 加注释），仅供调用方按「排除」语意引用。
    """
    return name.startswith(("ST", "*ST", "退", "N", "C"))


# 兼容别名：旧私有名保留（**新代码一律用 `is_excluded`**）。实现单点在上面。
# 2026-09-24（派单 `20260924-0024` §四.2「同步引用点」）：本文件两处内部调用点与
# `replay_service.py:107/124` 已切到 `is_excluded`；别名**不可删** ——
# `tests/test_quant_adapters.py:125` 仍按旧名断言「与 `is_excluded` 同一实现」。
_is_st = is_excluded


def list_industries() -> list[dict]:
    """行业列表（新浪行业，StockBoard）：有指标历史 + 活跃 + 非ST 的成分股数，按数量降序。"""
    from app.models.board import StockBoard

    db = SessionLocal()
    try:
        valid = _get_ts_codes_with_indicator(db)
        valid6 = {tc.split(".")[0] for tc in valid}
        stock_map = {
            r.symbol: r
            for r in db.execute(select(StockBasic).where(StockBasic.is_active == 1)).scalars().all()
        }
        counts: dict[str, int] = {}
        for row in db.execute(select(StockBoard)).scalars().all():
            st = stock_map.get(row.symbol)
            if st and row.symbol in valid6 and not is_excluded(st.name):
                counts[row.board] = counts.get(row.board, 0) + 1
        result = [{"industry": k, "count": v} for k, v in counts.items()]
        result.sort(key=lambda r: r["count"], reverse=True)
        return result
    finally:
        db.close()


def run_industry_screener(industry: str, limit: int = 10) -> dict:
    """行业精选：行业内满足"获胜潜质"条件的股票 → 深度精选排序。

    初选：命中潜质条件 ≥ MIN_POTENTIAL_HITS 只（含潜质标签）；
    精选：_refine 六维信号 + 趋势共振（方向优先 → refine_score）。
    """
    from app.models.board import StockBoard

    db = SessionLocal()
    try:
        # 🔴 P0-a 前置闸（2026-09-16）：指标未就绪 ⇒ 显式失败，绝不退化成「0 命中」
        assert_indicator_ready(db)
        valid = _get_ts_codes_with_indicator(db)
        valid6 = {tc.split(".")[0] for tc in valid}
        stock_map = {
            r.symbol: r
            for r in db.execute(select(StockBasic)).scalars().all()
        }
        board_symbols = [
            row.symbol
            for row in db.execute(select(StockBoard).where(StockBoard.board == industry)).scalars().all()
        ]

        candidates: list[dict] = []
        scanned = 0
        market_date = _latest_market_date(db)  # 🔴 停牌闸用，见 _fresh_bar_ok
        for sym in board_symbols:
            stock = stock_map.get(sym)
            if not stock or not stock.is_active or sym not in valid6:
                continue
            if _is_new_stock(stock) or is_excluded(stock.name):
                continue
            scanned += 1
            klines, indicators = _load_data(db, stock.ts_code)
            if not klines or not indicators:
                continue
            # 🔴 2026-09-14：当日必须有行情（停牌股不得入选），见 _fresh_bar_ok
            if not _fresh_bar_ok(klines[-1].trade_date, market_date):
                continue

            hits: list[str] = []
            for cid in POTENTIAL_CONDITION_IDS:
                ok, desc = eval_condition(cid, klines, indicators)
                if ok:
                    hits.append(f"{POTENTIAL_LABELS[cid]}（{desc}）")
            if len(hits) < MIN_POTENTIAL_HITS:
                continue
            k = klines[-1]
            candidates.append(
                {
                    "ts_code": stock.ts_code,
                    "symbol": stock.symbol,
                    "name": stock.name,
                    "industry": industry,
                    "close": k.close,
                    "pct_chg": k.pct_chg,
                    "trade_date": k.trade_date,
                    "hits": hits,
                    "score": len(hits),
                }
            )

        candidates.sort(key=lambda r: r["score"], reverse=True)
        preliminary = candidates[: max(limit, 20)]
        logger.info(
            "行业精选 %s：扫描 %d 只，潜质命中 %d 只，进入精选",
            industry, scanned, len(preliminary),
        )
        # ⑪ 埋点：行业入口单独标 source，便于分入口回放
        refined = _refine(preliminary, top_n=min(limit, 10), source=f"industry_{industry}")
        # 进化记录 stype="industry"、板块=该行业名（与 master_strategy 分组口径一致）；
        # 两级架构：读 (env, board=industry, "industry") L1 板块级权重，无则回退链到 L2 总兜底。
        try:
            from app.services.master_strategy_service import get_strategy_weight
            from app.services.market_environment_service import get_market_environment

            env = "全部"
            try:
                env = get_market_environment().get("env", "全部")
            except Exception:  # noqa: BLE001
                pass
            applied = 0
            for item in refined:
                w = get_strategy_weight(environment=env, strategy_type="industry", board=industry)
                if abs(w - 1.0) > 0.01:
                    rs_score = item.get("refine_score")
                    if rs_score is not None:
                        item["refine_score"] = round(rs_score * w, 1)
                        item["weight"] = w
                        applied += 1
            if applied:
                logger.info("行业精选 %s 应用板块级进化权重 %d 只（环境 %s）", industry, applied, env)
        except Exception as exc:  # noqa: BLE001
            logger.warning("行业精选 %s 权重应用失败: %s", industry, exc)
        return {
            "strategy": f"行业精选 · {industry}",
            "industry": industry,
            "horizon": {"key": "mid", "label": "波段/中线", "advice": "行业精选基于趋势+量能潜质条件，适配波段/中线（10-60日）：行业资金面改善期分批布局，破位止损。"},
            "results": refined,
            "total": len(refined),
            "preliminary_count": len(preliminary),
            "scanned": scanned,
            "ts": dt.datetime.now().isoformat(timespec="seconds"),
        }
    finally:
        db.close()

# ---------------- 条件评估 ----------------

def _get_ts_codes_with_indicator(db, min_bars: int = 60) -> list[str]:
    """取有足够指标历史的股票（次新股上市初期指标不足，趋势判断不可靠）。"""
    from sqlalchemy import func

    rows = (
        db.execute(
            select(IndicatorDaily.ts_code, func.count())
            .group_by(IndicatorDaily.ts_code)
            .having(func.count() >= min_bars)
        )
        .all()
    )
    return [r[0] for r in rows]


def _load_data(db, ts_code: str, kline_limit: int = 120, ind_limit: int = 60):
    """加载单只股票的 K 线与指标（升序）。"""
    krows = (
        db.execute(
            select(KlineDaily)
            .where(KlineDaily.ts_code == ts_code)
            .order_by(KlineDaily.trade_date.desc())
            .limit(kline_limit)
        )
        .scalars()
        .all()
    )
    irows = (
        db.execute(
            select(IndicatorDaily)
            .where(IndicatorDaily.ts_code == ts_code)
            .order_by(IndicatorDaily.trade_date.desc())
            .limit(ind_limit)
        )
        .scalars()
        .all()
    )
    if not krows:
        return None, None
    klines = list(reversed(krows))
    indicators = {r.trade_date: r for r in reversed(irows)}
    return klines, indicators


def _latest_market_date(db) -> str | None:
    """全市场最新交易日 = `kline_daily` 的最大 `trade_date`。"""
    from sqlalchemy import func

    return db.execute(select(func.max(KlineDaily.trade_date))).scalar()


class IndicatorNotReady(RuntimeError):
    """指标未就绪：`kline_daily` 已进新 bar，而 `indicator_daily` 还没算到该日。

    🔴 2026-09-16 P0（DSH 亲历现场 16:58 实测）：`run_screener(strategy_id='value_pick')`
    初选 0 / 精选 0，而同刻数据面完全正常（`valuation_daily` 09-15 覆盖 5,549 只）——
    根因就是 **`kline_daily` MAX=2026-09-16（15:35 posttrade 刚写）> `indicator_daily`
    MAX=2026-09-15**：`_load_data` 取到的最后一根 bar 在 `indicators` 字典里查不到
    ⇒ `eval_condition` 对**每一只**返回 `(False, "无指标")` ⇒ **全策略 0 命中**。
    窗口 = 日常 **15:35 → 20:30**（现指标任务跑完为止），即老大报的「点选股不显示内容」同源。

    为何必须**显式失败**而不是返回 0 命中：0 命中是**合法业务结果**（行情差时应有），
    与「数据没准备好」在出口上无法区分 ⇒ 前端显示空白、记录层写空、缓存按数据版本键落盘，
    故障被静默吞掉。故此处**抛出**：API 层转 `code 502`、调用层 catch 后不记录。
    """


def assert_indicator_ready(db) -> tuple[str | None, str | None]:
    """指标就绪前置闸（两入口共用）：返回实测 `(kline_max, indicator_max)`。

    判据 = `kline MAX > indicator MAX` ⇒ **未就绪**（另有：kline 有数据而 indicator 全空，
    同属「指标未就绪」，一并拦）。`trade_date` 是 `String(10)` 的 ISO 日期 ⇒ 直接字符串比较。
    日界容忍：两值相等即就绪（盘前 kline 与 indicator 同为上一交易日，正常出票）。
    """
    from sqlalchemy import func

    k_max = db.execute(select(func.max(KlineDaily.trade_date))).scalar()
    i_max = db.execute(select(func.max(IndicatorDaily.trade_date))).scalar()
    if k_max and (not i_max or k_max > i_max):
        msg = (
            # 用 ASCII 箭头而非「⇒」：Windows GBK 日志出口会把它写成 ⇒ 转义（实测）
            f"指标未就绪：kline_daily MAX={k_max} > indicator_daily MAX={i_max or '(空)'}，"
            f"最后一根 bar 无对应指标 -> 拒绝出票（不是「0 命中」）"
        )
        # 两个日期值必须进日志（DSH 派单 P0-a 明确要求），便于排障时一眼看出窗口
        logger.warning("选股前置闸拦下：%s", msg)
        raise IndicatorNotReady(msg)
    return k_max, i_max


def _fresh_bar_ok(last_bar_date: str, market_date: str | None) -> bool:
    """🔴 2026-09-14 DSH：候选股「最后一根 bar 的日期」必须 == 全市场最新交易日。

    事故事实（库内实测，`scripts/dsh_deadrow_mechanism.py` 可复跑）：
    `_load_data` **不接收日期参数**，永远取该股最新 120 根 bar ⇒ 对**停牌股**它就是
    **停牌前的陈旧 bar**；条件照样命中 ⇒ 选中 ⇒ 而记录层盖「当天」⇒
    该股当天根本没有行情 ⇒ 前瞻收益无从算起 ⇒ `strategy_evolution` 里 **341 行（28.8%）死行**
    （209 行选股日 > 该股最后一根 bar、132 行落在两段 bar 之间；涉及 24 只；陈旧 bar 落后 1~52 天）。
    这些行**永久不可测**（源里同样没有那几天），且每轮回填都被重算 = 永久无效功。
    更实际的是：**停牌股买不进**，混在选股结果里直接浪费操作位。

    口径说明：用「== 全市场最新交易日」而**不是**「== today」——
    后者会让盘前调用（此时全市场最新交易日 = 上一交易日）把正常结果一起清零；
    前者盘前盘后都成立。
    """
    return bool(market_date) and last_bar_date == market_date


def eval_condition(cond: str, klines: list, indicators: dict, params: dict | None = None,
                   fundamental: dict | None = None) -> tuple[bool, str]:
    """评估单条条件。返回 (是否命中, 描述)。

    fundamental: 财务/估值因子 dict（factor_service.load_fundamentals 产出），
    供基本面条件（ROE/毛利率/负债率/增速/PE/PB/PEG）使用；缺字段返回 False。
    """
    params = params or {}
    if len(klines) < 25:
        return False, "数据不足"

    k = klines[-1]
    today = indicators.get(k.trade_date)
    if today is None:
        return False, "无指标"

    # 数据不完整时安全返回
    if k.close is None:
        return False, "数据缺失"

    # 昨日指标（用于金叉/死叉判断）
    prev_date = klines[-2].trade_date if len(klines) >= 2 else None
    prev = indicators.get(prev_date) if prev_date else None

    close = k.close or 0
    up = k.high or 0
    down = k.low or 0

    # ---------------- 基本面因子（质量/价值/成长；factor_service 数据） ----------------
    f = fundamental or {}
    if cond == "roe_good":
        roe = f.get("roe")
        if roe is None:
            return False, "无财务数据"
        return bool(roe >= 15), f"ROE {roe:.1f}%≥15（质量）"
    if cond == "margin_good":
        gm = f.get("gross_margin")
        if gm is None:
            return False, "无财务数据"
        return bool(gm >= 30), f"毛利率 {gm:.1f}%≥30"
    if cond == "debt_low":
        dr = f.get("debt_ratio")
        if dr is None:
            return False, "无财务数据"
        return bool(dr < 60), f"负债率 {dr:.1f}%<60"
    if cond == "profit_growth":
        py = f.get("profit_yoy")
        if py is None:
            return False, "无财务数据"
        return bool(py >= 20), f"净利增速 {py:+.1f}%≥20（成长）"
    if cond == "revenue_growth":
        ry = f.get("revenue_yoy")
        if ry is None:
            return False, "无财务数据"
        return bool(ry >= 15), f"营收增速 {ry:+.1f}%≥15"
    if cond == "pe_reasonable":
        pe = f.get("pe_ttm")
        if pe is None or pe <= 0:
            return False, "无有效PE"
        return bool(pe <= 50), f"PE {pe:.1f}≤50（价值）"
    if cond == "pb_low":
        pb = f.get("pb")
        if pb is None or pb <= 0:
            return False, "无有效PB"
        return bool(pb < 3), f"PB {pb:.2f}<3（价值）"
    if cond == "peg_low":
        peg = f.get("peg")
        if peg is None or peg <= 0:
            return False, "无有效PEG"
        return bool(peg < 1.5), f"PEG {peg:.2f}<1.5（估值成长匹配）"
    if cond == "net_profit_positive":
        eps = f.get("eps")
        if eps is None:
            return False, "无财务数据"
        return bool(eps > 0), "净利润为正（排雷）"

    # ---------------- 新闻情绪因子（非交易日新闻更新可积累，次日选股参考） ----------------
    if cond == "news_not_negative":
        # 排雷为主：仅排除"明确利空"；无新闻数据默认中性通过（不误杀数据覆盖不全的股票）
        label = f.get("news_label") or ""
        score = f.get("news_sentiment")
        if not label and score is None:
            return True, "无新闻（默认中性）"
        if label == "利空":
            return False, f"最新新闻利空（情绪{score or 0:+.0f}）"
        return (True, f"最新新闻{label or '中性'}") if label else (True, "最新新闻中性")
    if cond == "news_positive":
        # 追利好（谨慎使用：确认性利好、非单边炒作）；情绪分 > 30 且非利空
        label = f.get("news_label") or ""
        score = f.get("news_sentiment")
        if score is None:
            return False, "无新闻数据"
        ok = (score > 30 and label != "利空") or label == "利好"
        return bool(ok), f"新闻情绪{score:+.0f}（{label or '中性'}）"

    # ---------------- K 线派生因子（动量/波动/趋势强度） ----------------
    if cond == "momentum_12m":
        # 12-1 月动量（2026-08-29 D8② 口径修正）：收益区间 [T-250, T-20]，剔除近 20 交易日。
        # 依据：A 股短期反转为主（5-20 日反转 IC 0.04-0.05，一年动量 RankIC -0.46%），
        # 全程 12 月动量被近 1 个月反转污染 → 剔除后动量信号更干净（投资理论学习 8-29）。
        # 数据不足时退化为"最早可用近似"（与旧逻辑同精神）。
        # ⚠ 口径修正（2026-09-25 派单 20260925-1716 §一.1）：原用端点**裸 close 比值**，
        #   而 kline_daily.close 是「前复权快照 + 之后裸价追加」的混合序列（adj_factor 恒 1.0，
        #   不承载复权信息）⇒ 跨除权日造假暴跌 ⇒ 合格票被误判「动量不足」剔除。
        #   现改为逐日累乘 pct_chg（复权口径）；**窗口端点一列未动**（仍 [-start_gap-1, -end_gap-1]）。
        end_gap = min(20, len(klines) - 2)
        end_close = klines[-end_gap - 1].close if end_gap > 0 else close
        start_gap = min(end_gap + 250, len(klines) - 1)
        base = klines[-start_gap - 1].close
        if not base or base <= 0 or not end_close or end_close <= 0:
            return False, "数据不足"
        seg = klines[-start_gap:-end_gap] if end_gap > 0 else klines[-start_gap:]
        mom = cum_return_pct([day_ratio(x) for x in seg])
        if mom is None:
            return False, "数据不足"
        return bool(mom > 0), f"12-1月动量 {mom:+.1f}%（动量）"
    if cond == "volatility_low":
        # 20 日波动率：近 20 日**复权日收益**标准差（%）
        # ⚠ 口径修正（2026-09-25 派单 20260925-1716 §一.1）：原用 close[i]/close[i-1]，
        #   除权点会造出一个假巨幅收益 ⇒ 波动率虚高 ⇒ 判「不够低波」误剔除。
        #   窗口与旧式一致：仍是最近 20 个交易日的日收益（klines[-20:]）。
        rets = [day_ratio(x) for x in klines[-20:]]
        if len(rets) < 15 or any(r is None for r in rets):
            return False, "数据不足"
        import statistics

        vol = statistics.pstdev([r * 100 for r in rets])
        return bool(vol < 3.5), f"20日波动率 {vol:.1f}%<3.5（风控）"
    if cond == "trend_strength":
        # 60 日相对强度：近 60 日涨幅 > 15%（趋势确认）
        # ⚠ 口径修正（2026-09-25 派单 20260925-1716 §一.1）：同 momentum_12m，改复权口径。
        idx = min(60, len(klines) - 1)
        base = klines[-idx - 1].close
        if not base or base <= 0:
            return False, "数据不足"   # 基准日数据缺失（数据可得性判据不变，只换收益口径）
        gain = cum_return_pct([day_ratio(x) for x in klines[-idx:]])
        if gain is None:
            return False, "数据不足"
        return bool(gain > 15), f"60日涨幅 {gain:+.1f}%（趋势强度）"

    # ---------------- 技术面因子（原有一致） ----------------
    if cond == "ma_bullish":
        ok = (
            today.ma5 and today.ma10 and today.ma20 and today.ma60
            and today.ma5 > today.ma10 > today.ma20 > today.ma60
        )
        return bool(ok), "均线多头排列"
    if cond == "ma_bearish":
        ok = (
            today.ma5 and today.ma10 and today.ma20 and today.ma60
            and today.ma5 < today.ma10 < today.ma20 < today.ma60
        )
        return bool(ok), "均线空头排列"
    if cond == "price_above_ma20":
        return bool(today.ma20 and close > today.ma20), f"收盘{close:.2f}站上MA20({today.ma20 or 0:.2f})"
    if cond == "price_below_ma20":
        return bool(today.ma20 and close < today.ma20), "收盘跌破MA20"
    if cond == "macd_golden_cross":
        ok = prev and prev.macd_dif is not None and today.macd_dif is not None and today.macd_dea is not None \
            and prev.macd_dif <= prev.macd_dea and today.macd_dif > today.macd_dea
        return bool(ok), "MACD金叉"
    if cond == "macd_dead_cross":
        ok = prev and prev.macd_dif is not None and today.macd_dif is not None and today.macd_dea is not None \
            and prev.macd_dif >= prev.macd_dea and today.macd_dif < today.macd_dea
        return bool(ok), "MACD死叉"
    if cond == "kdj_golden_cross":
        ok = prev and prev.kdj_k is not None and today.kdj_k is not None and today.kdj_d is not None \
            and prev.kdj_k <= prev.kdj_d and today.kdj_k > today.kdj_d
        return bool(ok), "KDJ金叉"
    if cond == "rsi_oversold":
        threshold = params.get("threshold", 30)
        return bool(today.rsi14 is not None and today.rsi14 < threshold), f"RSI14={today.rsi14:.1f}超卖" if today.rsi14 is not None else "RSI超卖"
    if cond == "rsi_overbought":
        threshold = params.get("threshold", 70)
        return bool(today.rsi14 is not None and today.rsi14 > threshold), f"RSI14={today.rsi14:.1f}超买" if today.rsi14 is not None else "RSI超买"
    if cond == "volume_surge":
        ratio = params.get("ratio", 2.0)
        return bool(today.vol_ratio is not None and today.vol_ratio >= ratio), f"量比{today.vol_ratio:.1f}放量" if today.vol_ratio is not None else "放量"
    if cond == "volume_shrink":
        ratio = params.get("ratio", 0.8)
        return bool(today.vol_ratio is not None and 0 < today.vol_ratio <= ratio), f"量比{today.vol_ratio:.1f}缩量" if today.vol_ratio is not None else "缩量"
    if cond == "breakout_60d":
        days = params.get("days", 60)
        if len(klines) <= days:
            return False, "数据不足"
        window = klines[-days - 1 : -1]
        prev_high = max((x.high or 0) for x in window)
        return bool(close > prev_high), f"突破{prev_high:.2f}创{days}日新高"
    if cond == "breakout_20d":
        days = params.get("days", 20)
        if len(klines) <= days:
            return False, "数据不足"
        window = klines[-days - 1 : -1]
        prev_high = max((x.high or 0) for x in window)
        return bool(close > prev_high), f"突破{prev_high:.2f}创{days}日新高"
    if cond == "pullback_ma20":
        # 收盘在 MA20 附近（±3%），且未跌破
        if not today.ma20:
            return False, "无MA20"
        dist = abs(close - today.ma20) / today.ma20
        return bool(dist <= 0.03 and close >= today.ma20 * 0.97), f"回踩MA20({today.ma20:.2f}±3%)"
    if cond == "green_candle":
        return bool(close > (k.open or 0)), "收阳线"
    return False, f"未知条件 {cond}"


# ---------------- 当日结果缓存（2026-09-15 二刀：选股器「秒开」） ----------------
# 语义（对齐 tail_service「当日锁定」范式，见 tail_service._load_locked_result）：
#   同一 (策略/条件集, limit, 交易日, 数据版本) 的结果落盘，同键重复调用直接返回缓存，
#   不再重跑全市场条件评估 + 六维精选。判据：第二次调用 < 200 ms 且结果逐字段一致。
# 数据版本 = **参与计算的各表最新日期**拼接 —— 任一表出现新数据，键即变化、缓存自然失效。
#   DSH 派单指定 kline_daily + indicator_daily 两表；实测 `_refine → signal_service.get_signal`
#   还会读 stock_news / financial_metric / valuation_daily 三表 ⇒ 只取前两表会在新闻或
#   估值更新后返还过期结果，故一并纳入（超集，只增不减）。
_CACHE_VERSION_SOURCES: tuple[tuple[str, str], ...] = (
    ("kline", "SELECT MAX(trade_date) FROM kline_daily"),
    ("indicator", "SELECT MAX(trade_date) FROM indicator_daily"),
    ("news", "SELECT MAX(publish_time) FROM stock_news"),
    # financial_metric 用 report_date（无 end_date 列；写错过一次，靠下面 try 兜住没炸）
    ("financial", "SELECT MAX(report_date) FROM financial_metric"),
    ("financial_factor", "SELECT MAX(end_date) FROM financial_factor"),
    ("valuation", "SELECT MAX(trade_date) FROM valuation_daily"),
)

# 版本串记忆化：(时刻, 值)。`indicator_daily` 无 trade_date 索引 ⇒ 单次 MAX 全表扫 153 ms，
# 5 次查询 ~160 ms 直接把「< 200 ms」判据吃光。版本只用于**判定缓存是否失效**，容许
# 最多 60 s 滞后（采集任务按点跑、预计算 15:45 固定）⇒ 60 s TTL 换掉这段扫描。
_VERSION_TTL = 60.0
_VERSION_MEMO: dict = {"at": 0.0, "val": ""}


def _data_version(db) -> str:
    """参与选股计算的各表最新日期拼接串（任一表更新 ⇒ 版本变化）；60 s 内复用。"""
    import time as _time

    from sqlalchemy import text

    now = _time.monotonic()
    if _VERSION_MEMO["val"] and now - _VERSION_MEMO["at"] < _VERSION_TTL:
        return _VERSION_MEMO["val"]

    parts = []
    for name, sql in _CACHE_VERSION_SOURCES:
        try:
            v = db.execute(text(sql)).scalar()
        except Exception:  # noqa: BLE001  表缺失/字段变更不应阻断选股
            v = None
        parts.append(f"{name}={v or ''}")
    val = "|".join(parts)
    _VERSION_MEMO.update(at=now, val=val)
    return val


def _cache_key(strategy_id: str, conds: list[str], limit: int,
               market_date: str, version: str) -> str:
    """缓存键：策略/条件集 + limit + 交易日 + 数据版本。

    条件集**排序后**入键 ⇒ 同一组条件的书写顺序不同也命中同一缓存。
    limit 必须入键：它同时决定初选截断 `results[:max(limit,30)]` 与精选 `top_n=min(limit,10)`。
    """
    import hashlib

    raw = f"{strategy_id}|{','.join(sorted(conds))}|{limit}|{market_date}|{version}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _cache_path(key: str):
    from app.core.config import DATA_DIR

    d = DATA_DIR / "screener"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"screen_{key}.json"


def _load_cached(key: str) -> dict | None:
    """读当日缓存结果；无则 None。"""
    import json

    p = _cache_path(key)
    try:
        if p.exists():
            with p.open("r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as exc:  # noqa: BLE001
        logger.warning("选股缓存读取失败（回退实算）: %s", exc)
    return None


def _save_cached(key: str, result: dict) -> None:
    """落盘缓存结果。

    与 tail_service 的「空结果不落锁」**有意不同**：该处空手锁死是因为键只含日期、
    数据源稍后可恢复（9-04 事故）；此处键含**数据版本**，同一版本下空结果可复现、
    不存在「恢复后取不回」的问题 ⇒ 空结果同样落缓存（否则热门策略 0 命中时每次点击
    都白跑一遍全市场，秒开判据落空）。
    """
    import json

    try:
        p = _cache_path(key)
        p.write_text(json.dumps(result, ensure_ascii=False, default=str), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        logger.warning("选股缓存落盘失败（不影响本次返回）: %s", exc)


def run_screener(
    strategy_id: str = "",
    conditions: list[str] | None = None,
    limit: int = 50,
    use_cache: bool = True,
) -> dict:
    """运行选股。strategy_id 与 conditions 二选一。

    use_cache=True 时命中当日缓存直接返回（秒开）；False 强制实算并覆盖缓存
    （收盘后预计算任务与手工排障用）。
    """
    db = SessionLocal()
    try:
        if strategy_id and strategy_id in STRATEGIES:
            conds = STRATEGIES[strategy_id]["conditions"]
            strategy_name = STRATEGIES[strategy_id]["name"]
        elif conditions:
            conds = conditions
            strategy_name = "自定义条件"
        else:
            return {"strategy": "", "results": [], "total": 0, "scanned": 0}

        # 🔴 P0-a 前置闸（2026-09-16）：指标未就绪 ⇒ **不产出、不缓存、不记录**，
        # 直接抛错。位置在缓存读写**之前**：未就绪时既不得读旧键、更不得落新键。
        assert_indicator_ready(db)

        market_date = _latest_market_date(db)  # 停牌闸用（见 _fresh_bar_ok）；缓存键也用
        cache_key = ""
        if use_cache:
            try:
                cache_key = _cache_key(strategy_id, conds, limit, market_date or "", _data_version(db))
                hit = _load_cached(cache_key)
                if hit is not None:
                    logger.info("选股缓存命中 %s（key=%s，命中 %d 只，直接返回）",
                                strategy_name, cache_key, hit.get("total"))
                    return hit
            except Exception as exc:  # noqa: BLE001  缓存故障一律回退实算，不得阻断选股
                logger.warning("选股缓存检查失败（回退实算）: %s", exc)
                cache_key = ""

        ts_codes = _get_ts_codes_with_indicator(db)
        stock_map = {
            r.ts_code: r
            for r in db.execute(select(StockBasic)).scalars().all()
        }

        # 板块口径：统一用 StockBoard（新浪/巨潮/东财）。StockBasic.industry 未填充、
        # 与进化分组用的 StockBoard 口径不一致——选股/进化必须同口径，否则板块级进化会分裂。
        from app.models.board import StockBoard as _StockBoard

        board_map = {
            r.symbol: r.board
            for r in db.execute(select(_StockBoard)).scalars().all()
        }

        # 多因子：批量加载财务/估值（ROE/毛利率/负债率/增速/PE/PB/PEG），供基本面条件使用
        # 2026-09-15 DSH：**只在条件真的用到基本面/估值时才加载** —— 原实现无条件加载，而
        #   load_fundamentals 的估值查询曾拉全表 756 万行（实测 156.5 秒，占整次选股 ~90%）；
        #   5/8 内置策略（breakout / pullback / trend_follow / oversold_bounce / momentum_mid）根本不需要。
        _FUND_CONDS = {"profit_growth", "revenue_growth", "pe_reasonable", "pb_low", "peg_low",
                       "net_profit_positive", "roe_good", "margin_good"}
        fundamentals = {}
        if any(c in _FUND_CONDS for c in conds):
            try:
                from app.services.factor_service import load_fundamentals

                fundamentals = load_fundamentals(ts_codes)
            except Exception as exc:  # noqa: BLE001
                logger.warning("基本面因子加载失败（技术因子继续）: %s", exc)
        else:
            # 不加载基本面，但新闻条件仍需新闻批量缓存（实测 0.1 秒，顺手带上）
            try:
                from app.services.factor_service import _load_news_batch

                _load_news_batch(ts_codes)
            except Exception:  # noqa: BLE001
                pass

        # 终极进化参数：读取进化出的最优因子参数（如 RSI 阈值），合并默认后按条件传入
        evolved_cond_params: dict[str, dict] = {}
        try:
            from app.services.strategy_evolve_params import _COND_DEFAULTS, get_strategy_params

            master_type = f"screener_{strategy_id}" if strategy_id and not strategy_id.startswith("screener_") else strategy_id
            ep = get_strategy_params(master_type) if master_type else {}
            for cond, defaults in _COND_DEFAULTS.items():
                ev = ep.get(cond)
                if isinstance(ev, dict):
                    evolved_cond_params[cond] = {**defaults, **ev}
        except Exception as exc:  # noqa: BLE001
            logger.warning("进化参数加载失败（用默认参数）: %s", exc)

        results = []
        scanned = 0
        # market_date 已在函数开头取（缓存键复用同一值，避免同一次调用两次查库口径漂移）
        for ts_code in ts_codes:
            stock = stock_map.get(ts_code)
            if not stock or not stock.is_active:
                continue
            scanned += 1
            # 过滤次新股：上市初期无涨跌停限制，波动异常，趋势指标不可靠
            if _is_new_stock(stock):
                continue
            klines, indicators = _load_data(db, ts_code)
            if not klines or not indicators:
                continue
            # 🔴 2026-09-14：当日必须有行情（停牌股不得入选），见 _fresh_bar_ok
            if not _fresh_bar_ok(klines[-1].trade_date, market_date):
                continue

            hits = []
            for c in conds:
                ok, desc = eval_condition(c, klines, indicators,
                                          params=evolved_cond_params.get(c),
                                          fundamental=fundamentals.get(ts_code))
                if ok:
                    hits.append(desc)
            if hits:
                k = klines[-1]
                results.append(
                    {
                        "ts_code": ts_code,
                        "symbol": stock.symbol,
                        "name": stock.name,
                        "industry": board_map.get(stock.symbol, stock.industry or ""),
                        "close": k.close,
                        "pct_chg": k.pct_chg,
                        "trade_date": k.trade_date,
                        "hits": hits,
                        "score": len(hits),
                    }
                )

        results.sort(key=lambda r: (r["score"], r["pct_chg"] or 0), reverse=True)
        # 初选取最多 30 只，交给深度精选层二次筛选（≤10）
        preliminary = results[: max(limit, 30)]
        logger.info("选股初选 %s：扫描 %d 只，命中 %d 只，进入精选", strategy_name, scanned, len(preliminary))

        # ⑪ 埋点 source 与下方 shadow_strategy 同口径（screener_<id> / screener_custom）
        refined = _refine(preliminary, top_n=min(limit, 10),
                          source=f"screener_{strategy_id}" if strategy_id else "screener_custom")
        # 三件套接入①：方向过滤影子（先影子后切换，默认不改对外输出）。
        # 组装 turn_map → apply_direction_filter → 落 shadow_pick；DIR_FILTER_ACTIVE=True 才切换。
        try:
            from app.services.shadow_service import apply_direction_shadow, switch_output
            from app.services.three_piece_config import DIR_FILTER_ACTIVE

            shadow_strategy = f"screener_{strategy_id}" if strategy_id else "screener_custom"
            kept = apply_direction_shadow(shadow_strategy, refined, "refine_score")
            if DIR_FILTER_ACTIVE:
                refined = switch_output(kept, "refine_score")
        except Exception as exc:  # noqa: BLE001
            logger.warning("选股器 %s 方向过滤影子失败（放行）: %s", strategy_id, exc)
        # 策略自我进化闭环：应用中枢权重（强化>1 加分 / 淘汰<1 减分，宁缺毋滥）
        try:
            from app.services.master_strategy_service import get_strategy_weight
            from app.services.market_environment_service import get_market_environment

            env = "全部"
            try:
                env = get_market_environment().get("env", "全部")
            except Exception:  # noqa: BLE001
                pass
            # 中枢规范名：screener_breakout（进化记录用全名）
            master_type = f"screener_{strategy_id}" if strategy_id and not strategy_id.startswith("screener_") else strategy_id
            # 两级架构（2026-08-28）：按个股所属板块读权重（L1 板块级；无则回退链到 L2 总兜底）
            applied = 0
            for item in refined:
                symbol = str(item.get("symbol") or "").split(".")[0]
                bd = board_map.get(symbol, "全部")
                w = get_strategy_weight(environment=env, strategy_type=master_type, board=bd)
                if abs(w - 1.0) > 0.01:
                    rs_score = item.get("refine_score")
                    if rs_score is not None:
                        item["refine_score"] = round(rs_score * w, 1)
                        item["weight"] = w
                        applied += 1
            if applied:
                logger.info("选股器 %s 应用板块级进化权重 %d 只（环境 %s）", strategy_id, applied, env)
        except Exception as exc:  # noqa: BLE001
            logger.warning("选股器 %s 权重应用失败: %s", strategy_id, exc)
        out = {
            "strategy": strategy_name,
            "results": refined,
            "total": len(refined),
            "preliminary_count": len(preliminary),
            "scanned": scanned,
            "ts": dt.datetime.now().isoformat(timespec="seconds"),
        }
        # 落缓存（含 `ts`）：命中时原样返回第一次的 `ts` ⇒ 两次调用**逐字段一致**（判据要求）
        if cache_key:
            _save_cached(cache_key, out)
        return out
    finally:
        db.close()


def precompute_screener_cache() -> dict:
    """收盘后预计算 8 个内置策略并落缓存（供 15:45 定时任务调用）。

    顺序执行而非并发：选股内部是 SQLite 全表读，并发只会互相抢锁。
    单策略失败不影响其余（返回 {策略: 命中数}，失败记 -1）。
    """
    out: dict[str, int] = {}
    for sid in CORE_EVOLUTION_STRATEGIES:
        try:
            r = run_screener(strategy_id=sid)
            out[sid] = r.get("total", 0)
        except Exception as exc:  # noqa: BLE001
            logger.warning("预计算 %s 失败: %s", sid, exc)
            out[sid] = -1
    logger.info("选股缓存预计算完成：%s", out)
    return out


def _refine(preliminary: list[dict], top_n: int = 10, source: str = "") -> list[dict]:
    """深度精选：对初选结果用六维信号+趋势共振二次筛选，合并初选行情与板块。

    `source` 仅透传给影子埋点（⑪，2026-09-20）标注调用入口，不参与选股逻辑。
    """
    from app.services.refine_service import refine_stocks
    from app.services.board_service import get_board

    refined = refine_stocks(preliminary, top_n=top_n, source=source)
    # 初选信息映射（行情/行业/当日涨跌）
    pre_map = {r["symbol"]: r for r in preliminary}
    merged = []
    for r in refined:
        pre = pre_map.get(r["symbol"], {})
        merged.append(
            {
                **r,
                "industry": pre.get("industry", ""),
                "close": pre.get("close"),
                "pct_chg": pre.get("pct_chg"),
                "trade_date": pre.get("trade_date", ""),
                "board": get_board(r["symbol"]),  # 所属板块（新浪/巨潮映射）
            }
        )
    return merged
