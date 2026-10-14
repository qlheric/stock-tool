"""市场情绪周期引擎：涨停池 + 连板 + 晋级率 + 赚钱效应。

核心思想（游资心法）：A股超短的胜率主要由"情绪周期"决定，而非个股本身。
同样一只涨停股，在高潮期买胜率 70%，退潮期买胜率 20%。

情绪四阶段：
- 冰点：涨停极少、连板断层、昨日涨停今日大面 → 空仓/观望
- 回暖：涨停数回升、出现连板、昨日涨停今日转正 → 试探性建仓
- 高潮：涨停潮、高标连板、昨日涨停今日普遍溢价 → 积极做多
- 退潮：涨停减少、高标炸板、昨日涨停今日闷杀 → 减仓离场

数据来源（全部免费，无需新数据源）：
- 涨停池：从 K 线精确涨停价识别（close == 前收×(1+阈值) 按 0.01 取整；主板10%/创业科创20%/北交30%）
- 昨日涨停今日表现：涨停池 + 次日 K 线
- 连板高度：连续涨停天数
- 活跃度/涨跌家数：乐咕 stock_market_activity_legu
"""
import datetime as dt
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.emotion import EmotionDaily
from app.models.kline import KlineDaily
from app.models.stock import StockBasic

logger = get_logger("emotion", "calc")


def _limit_pct(symbol: str) -> float:
    """涨停阈值（按市场区分）。"""
    if symbol.startswith(("30", "68")):
        return 0.20
    if symbol.startswith(("8", "4", "92")):
        return 0.30
    return 0.10


def is_st_by_name(name: str) -> bool:
    """**按证券简称判是否 ST**（供 `_limit_pct_for` 与引擎 `is_st_map`）。

    **2026-09-24 改名（派单 `20260924-0024` §四.2）**：原名 `is_st_5pct` ——
    该名字表达的「ST = 涨跌停 5% 档」**已被规则废除**（沪深主板 ST 2026-07-06 起 5% → 10%，
    分层后与所属板块普通股同档，见 `market_rules.limit_pct` docstring）⇒ 名字会立刻过期、
    误导后来者，故改为**不含档位语义**的 `is_st_by_name`。**语义与行为本次零变更**（纯改名）。

    **2026-09-23 DSH 裁定（派单 `20260923-1500` §一）**：原实现是**子串匹配**
    （`"ST" in name.upper()`）⇒ `is_st_by_name("TEST") == True`，**真实缺陷**（当前库内零实际命中，
    属潜伏）。改为**前后缀锚定**，杜绝「名里带 ST 子串」被误判。

    前缀含 `S*ST`：历史「未股改」标记（当前 `stock_basic` 全表 0 只，零成本兜住这类老标签；
    若不写，将来出现即静默退回子串判断那一类错）。

    **实测口径**：`stock_basic` 全表 5,567 行，旧/新判定均 204 只、**分歧 0**
    （`00-Inbox/Drafts/20260923-r383-isst-anchor-census-claude.py`，可复跑）
    ⇒ 锚定修正是**纯潜伏缺陷修复、零行为变更**。

    ⚠️ **调用方注意**：本函数自 2026-09-24 起**不再表示「5% 档」**，且 `is_st` 对涨跌停档位
    已是 no-op。正当用途只剩「按名判 ST 身份」这一类（如 `_calc_limit_up_pool` 剔除 ST 计数）。
    """
    return (name or "").upper().startswith(("ST", "*ST", "S*ST"))


# 兼容别名：旧私有名保留，**实现单点在上面**（勿再复制一份判断逻辑 —— 同一事实两处口径
# 就会「改一处 = 没改」，v1.8.71①）。**新代码一律用 `is_st_by_name`**。
# 现状登记（2026-09-24 全仓 grep）：本别名当前**零引用**（内外调用点均已切到新名）；
# 按「删除三铁律·先查引用」保留一个 patch 位，不删。
_is_st = is_st_by_name


def _limit_pct_for(name: str, symbol: str) -> float:
    """个股涨停阈值 —— **只按板块分档**（`name` 保留为兼容旧签名，**不再参与判定**）。

    **2026-09-24：ST 5% 档整体废除**（依据见 `market_rules.limit_pct` docstring；
    派单 `20260924-0024` §二「两处同形」）—— 本函数与 `market_rules.limit_pct` 是
    **同一条口径的两处落地**，必须同批改（v1.8.71①：改一处 = 没改）。
    改前这里是 `if is_st_by_name(name): return 0.05` ⇒ ST 股的真实涨跌停判定全错。

    `name` 参数**保留不删**：`_detect_limit_up` / `_detect_limit_down` 两处调用点与
    `tests/test_quant_review_r365.py:28` 均按双参签名调用，删参会直接 TypeError。
    """
    return _limit_pct(symbol)


def _limit_price(pre_close: float, threshold: float, symbol: str) -> Decimal:
    """精确涨/跌停价 = pre_close × (1 + 阈值)，按 0.01 取整（Decimal，禁用内建 round）。

    涨/跌停共用：**跌停传负阈值**（如 -0.10），1 + (-0.10) = 0.90。取整方向见下（涨跌同一方向规则）。

    取整方式分板（2026-09-22 r334 派单实测：以官方 zt_pool 全窗口 08-03…09-21 成员反推）：
    - 北交所（8/4/92 开头）：向下截断 ROUND_DOWN。22 家官方池北交所成员中 13 家只被截断
      命中、0 家只被 half-up 命中（如 920427 前收 8.49×1.3=11.037 → 11.03）。
    - 其它板（含 ST）：half-up ROUND_HALF_UP。主板 2090 家官方池成员中 1012 家只被 half-up
      命中、仅 1 家只被截断命中（603221 08-06 close 24.76≠涨停价 24.77，单例数据不一致）。
    - 禁用内建 round()：round(4.85*1.1, 2)==5.33，而真涨停价 5.34（002453 华软科技 09-18）。
    """
    price = Decimal(str(pre_close)) * (Decimal("1") + Decimal(str(threshold)))
    rounding = ROUND_DOWN if symbol.startswith(("8", "4", "92")) else ROUND_HALF_UP
    return price.quantize(Decimal("0.01"), rounding=rounding)


def _base_price(db, k, symbol: str) -> float | None:
    """涨停判定的基准价（昨收）。

    正常直接用 k.pre_close。**停牌复牌（K 线源在「上一交易日该股无 K 线」时把 pre_close
    留空）回退到最近可得收盘价** —— 不回退会把复牌首日的真涨停整只漏掉。实测回退值与
    官方池逐票精确对上（3/3：301390 经纬股份 09-17→45.0、600301 华锡有色 09-21→49.97、
    600825 新华传媒 09-21→5.84）。新股上市首日无更早收盘 → None（判据不适用，不套阈值）。
    db 为 None（如 emotion_factor_batch 纯函数调用）时不回退，行为与改前一致。
    """
    if k.pre_close and k.pre_close > 0:
        return k.pre_close
    if db is None:
        return None
    return db.execute(
        select(KlineDaily.close)
        .where(KlineDaily.ts_code == k.ts_code, KlineDaily.trade_date < k.trade_date)
        .order_by(KlineDaily.trade_date.desc())
        .limit(1)
    ).scalar_one_or_none()


def _detect_limit_up(k, name: str, db=None) -> bool:
    """判断某日 K 线是否涨停：close == 当日精确涨停价（见 _limit_price）。

    全仓唯一涨停判据（r334 派单 §三.5）。边界显式处理、不静默套阈值：
    - 停牌复牌 / 无昨收：pre_close 空 → 回退最近可得收盘价；无更早收盘 → 不判（见 _base_price）。
    - 新股上市首日无涨跌幅限制：无基准价 → False，不套 10%。创业板/科创板上市前 5 个交易日
      无涨跌幅限制：窗口内实测 0 例误报（28 只新股前 5 日仅 920268 百迈科第 2 日命中，
      官方池同日亦收录），未加 list_date 守卫。
    - 除权除息：基准价即当日 pre_close（交易所除权口径）；实测窗口 close/pre_close 复算与
      pct_chg 不一致行数 = 0、adj_factor 恒为 1.0，窗口内无除权事件。
    - 退市整理期：按普通股同档（主板 10% / 创科 20%），无独立档位可套。
    - B 股：K 线内未出现 900/200 前缀标的（实测近 6 日 0 只），阈值分档不覆盖。
    """
    if not k.close:
        return False
    symbol = k.ts_code.split(".")[0]
    base = _base_price(db, k, symbol)
    if not base:
        return False
    return Decimal(str(k.close)) == _limit_price(base, _limit_pct_for(name, symbol), symbol)


def _calc_limit_up_pool(db, trade_date: str) -> dict:
    """计算某交易日涨停池（含 ST 剔除、真实涨停）。"""
    krows = (
        db.execute(
            select(KlineDaily, StockBasic)
            .join(StockBasic, StockBasic.ts_code == KlineDaily.ts_code)
            .where(KlineDaily.trade_date == trade_date)
        )
        .all()
    )
    if not krows:
        return {"count": 0, "true_count": 0, "symbols": [], "names": {}}

    symbols = []
    names = {}
    true_count = 0
    for k, stock in krows:
        if _detect_limit_up(k, stock.name or "", db):
            symbols.append(k.ts_code)
            names[k.ts_code] = stock.name or ""
            if not is_st_by_name(stock.name or ""):
                true_count += 1

    return {
        "count": len(symbols),
        "true_count": true_count,
        "symbols": symbols,
        "names": names,
    }


def _calc_prev_limit_up_performance(db, trade_date: str) -> dict:
    """昨日涨停股今日表现（赚钱效应核心指标）。"""
    prev_date = _prev_trade_date(db, trade_date)
    if not prev_date:
        return {"count": 0, "avg_pct": None, "win_rate": None}

    prev_pool = _calc_limit_up_pool(db, prev_date)
    if not prev_pool["symbols"]:
        return {"count": 0, "avg_pct": None, "win_rate": None}

    # 今日 K 线（昨日涨停股）
    today_pcts = []
    for ts_code in prev_pool["symbols"]:
        k = db.execute(
            select(KlineDaily).where(KlineDaily.ts_code == ts_code, KlineDaily.trade_date == trade_date)
        ).scalar_one_or_none()
        if k and k.pct_chg is not None:
            today_pcts.append(k.pct_chg)

    if not today_pcts:
        return {"count": prev_pool["count"], "avg_pct": None, "win_rate": None}

    avg = sum(today_pcts) / len(today_pcts)
    win = sum(1 for p in today_pcts if p > 0) / len(today_pcts) * 100
    return {
        "count": prev_pool["count"],
        "avg_pct": round(avg, 2),
        "win_rate": round(win, 1),
    }


def _detect_limit_down(k, name: str, db=None) -> bool:
    """判断某日 K 线是否跌停：close == 当日精确跌停价（见 _limit_price，**阈值取负**）。

    与 _detect_limit_up（:89）同构（r363 派单）—— 弃旧 0.2% 容差口径：
    - 停牌复牌 / 无昨收：pre_close 空 → 回退最近可得收盘价（见 _base_price）；无更早收盘 → 不判。
    - 口径对照（金标准 = 官方 dt_pool，2026-09-03…09-22 共 119 家）：现行容差口径
      **多报 99 家**，精确价口径 **命中 119/119、漏报 0、多报 14**（与 up 侧同形的"官方池为子集"残差）。
    """
    if not k.close:
        return False
    symbol = k.ts_code.split(".")[0]
    base = _base_price(db, k, symbol)
    if not base:
        return False
    return Decimal(str(k.close)) == _limit_price(base, -_limit_pct_for(name, symbol), symbol)


def _calc_prev_limit_down_performance(db, trade_date: str) -> dict:
    """昨日深跌股今日表现（亏钱效应三档：跌超5%/7%/跌停，镜像 _calc_prev_limit_up_performance）。

    对标 vibe loss_effect 三档：昨日跌超 5% / 7% / 跌停 的股票，今日 avg_pct / win_rate。
    三档为累积口径（跌停 ⊂ 跌超7% ⊂ 跌超5%，vibe deep_loss_5_count 含全部），非互斥分桶。
    纯读、不落库、不写表（calc_emotion 取 limit_down 档 avg_pct 落库到 prev_limit_down_avg_pct）。
    返回 {prev_date, deep_loss_5: {count, avg_pct, win_rate}, deep_loss_7: {...}, limit_down: {...}}。
    """
    tiers = ("deep_loss_5", "deep_loss_7", "limit_down")
    empty = {t: {"count": 0, "avg_pct": None, "win_rate": None} for t in tiers}
    prev_date = _prev_trade_date(db, trade_date)
    if not prev_date:
        return {"prev_date": None, **empty}

    # 昨日全市场 K 线（含名称，供 ST/市场跌停阈值判定）
    krows = (
        db.execute(
            select(KlineDaily, StockBasic)
            .join(StockBasic, StockBasic.ts_code == KlineDaily.ts_code)
            .where(KlineDaily.trade_date == prev_date)
        )
        .all()
    )
    tier_symbols = {"deep_loss_5": [], "deep_loss_7": [], "limit_down": []}
    for k, stock in krows:
        if k.pct_chg is None:
            continue
        if k.pct_chg <= -5.0:
            tier_symbols["deep_loss_5"].append(k.ts_code)
        if k.pct_chg <= -7.0:
            tier_symbols["deep_loss_7"].append(k.ts_code)
        if _detect_limit_down(k, stock.name or "", db):
            tier_symbols["limit_down"].append(k.ts_code)

    result = {"prev_date": prev_date}
    for tier in tiers:
        today_pcts = []
        for ts_code in tier_symbols[tier]:
            k = db.execute(
                select(KlineDaily).where(KlineDaily.ts_code == ts_code, KlineDaily.trade_date == trade_date)
            ).scalar_one_or_none()
            if k and k.pct_chg is not None:
                today_pcts.append(k.pct_chg)

        if not today_pcts:
            result[tier] = {"count": len(tier_symbols[tier]), "avg_pct": None, "win_rate": None}
        else:
            avg = sum(today_pcts) / len(today_pcts)
            win = sum(1 for p in today_pcts if p > 0) / len(today_pcts) * 100
            result[tier] = {"count": len(tier_symbols[tier]), "avg_pct": round(avg, 2), "win_rate": round(win, 1)}
    return result


def _calc_max_height(db, trade_date: str) -> int:
    """计算市场最高连板数（连续涨停天数）。"""
    # 简化：查当日涨停股，往前数连续涨停天数，取最大值
    pool = _calc_limit_up_pool(db, trade_date)
    max_h = 0
    for ts_code in pool["symbols"]:
        h = _consecutive_limit_ups(db, ts_code, trade_date)
        if h > max_h:
            max_h = h
    return max_h


def _consecutive_limit_ups(db, ts_code: str, trade_date: str) -> int:
    """连续涨停天数（从 trade_date 往前数）。"""
    stock = db.execute(select(StockBasic).where(StockBasic.ts_code == ts_code)).scalar_one_or_none()
    name = stock.name if stock else ""
    # 取最近 30 天 K 线
    krows = (
        db.execute(
            select(KlineDaily)
            .where(KlineDaily.ts_code == ts_code, KlineDaily.trade_date <= trade_date)
            .order_by(KlineDaily.trade_date.desc())
            .limit(30)
        )
        .scalars()
        .all()
    )
    count = 0
    for k in krows:
        if _detect_limit_up(k, name, db):
            count += 1
        else:
            break
    return count


def _prev_trade_date(db, trade_date: str) -> str | None:
    """上一个交易日。"""
    r = db.execute(
        select(KlineDaily.trade_date)
        .where(KlineDaily.trade_date < trade_date)
        .order_by(KlineDaily.trade_date.desc())
        .limit(1)
    ).scalar_one_or_none()
    return r


def _calc_promotion_rate(db, trade_date: str) -> float | None:
    """晋级率 = 今日涨停中昨日也涨停的比例。"""
    today_pool = _calc_limit_up_pool(db, trade_date)
    prev_date = _prev_trade_date(db, trade_date)
    if not prev_date or not today_pool["symbols"]:
        return None

    prev_pool = _calc_limit_up_pool(db, prev_date)
    if not prev_pool["symbols"]:
        return None

    promoted = set(today_pool["symbols"]) & set(prev_pool["symbols"])
    return round(len(promoted) / len(prev_pool["symbols"]) * 100, 1)


def _emotion_phase(score: float, prev_avg: float | None, promotion: float | None,
                   limit_down: int | None = None, up: int | None = None, down: int | None = None) -> tuple[str, str]:
    """情绪周期判定（含硬性降档：跌停潮/涨跌比极差时直接冰点，不被分数掩盖）。"""
    if score >= 75:
        phase = "高潮"
        label = "情绪高潮，积极做多但防高标炸板"
    elif score >= 55:
        phase = "回暖"
        label = "情绪回暖，可试探性建仓"
    elif score >= 35:
        phase = "震荡"
        label = "情绪震荡，控制仓位"
    else:
        phase = "退潮"
        if prev_avg is not None and prev_avg < 0:
            label = "情绪退潮，昨日涨停闷杀，减仓离场"
        else:
            label = "情绪冰点，空仓观望"

    # 细化：赚钱效应为负且晋级率低 → 冰点
    if prev_avg is not None and prev_avg < -2:
        phase = "退潮"
        label = "情绪退潮，昨日涨停闷杀，减仓离场"

    # 硬性降档（极端恐慌优先，宁缺毋滥——不让分数掩盖冰点）：
    # 跌停潮（≥50）或 涨跌比极差（<0.2）→ 直接冰点；跌停多（≥20）或 涨跌比差（<0.35）→ 退潮
    panic_down = limit_down is not None and limit_down >= 50
    extreme_ratio = up is not None and down is not None and (up + down) > 0 and up / (up + down) < 0.2
    if panic_down or extreme_ratio:
        phase = "冰点"
        label = f"情绪冰点：跌停{limit_down or '--'}只、涨跌比极差，空仓观望（勿抄底）"
    elif (limit_down is not None and limit_down >= 20) or (
        up is not None and down is not None and (up + down) > 0 and up / (up + down) < 0.35
    ):
        if phase in ("回暖", "高潮"):
            phase = "退潮"
            label = "情绪退潮：跌停潮/涨跌比差，减仓离场（勿追高）"

    return phase, label


def _adjust_score(score: float, break_rate: float | None, promote_rate: float | None) -> float:
    """官方炸板率/晋级率对情绪分的增量微调（钳制 0-100）。

    不改变原有分数组成（赚钱效应40/连板高度25/晋级率20/涨跌家数15），仅在结果上加减：
    - 炸板率 >=40 减 8、>=30 减 5、<=15 加 3
    - 晋级率 >=50 加 4、<=10 减 4
    """
    adjusted = score
    if break_rate is not None:
        if break_rate >= 40:
            adjusted -= 8
        elif break_rate >= 30:
            adjusted -= 5
        elif break_rate <= 15:
            adjusted += 3
    if promote_rate is not None:
        if promote_rate >= 50:
            adjusted += 4
        elif promote_rate <= 10:
            adjusted -= 4
    return max(0.0, min(100.0, adjusted))


def _official_pool_stats(db, trade_date: str) -> dict:
    """官方涨停四池当日统计（炸板率/晋级率/分层晋级率），无数据返回空 dict。

    复用 market_struct_service.tier_promotion 计算分层晋级率，与梯队面板逻辑一致。
    """
    from app.models.zt_pool import DtPool, YztPool, ZbPool, ZtPool
    from app.services.market_struct_service import tier_promotion

    zt_rows = db.execute(select(ZtPool).where(ZtPool.trade_date == trade_date)).scalars().all()
    zb_rows = db.execute(select(ZbPool).where(ZbPool.trade_date == trade_date)).scalars().all()
    dt_rows = db.execute(select(DtPool).where(DtPool.trade_date == trade_date)).scalars().all()
    yzt_rows = db.execute(select(YztPool).where(YztPool.trade_date == trade_date)).scalars().all()

    # 四表当日均无数据 → 空 dict（不抛异常）
    if not zt_rows and not zb_rows and not dt_rows and not yzt_rows:
        return {}

    official_zt = len(zt_rows)
    official_zb = len(zb_rows)
    official_dt = len(dt_rows)

    # 炸板率 = 炸板 / (涨停 + 炸板)
    break_rate = None
    if official_zt + official_zb > 0:
        break_rate = round(official_zb / (official_zt + official_zb) * 100, 1)

    # 晋级率 = 昨日涨停股今日再涨停的比例（分板阈值：20cm 板 19.8、30cm 板 29.8、主板 9.8）
    # 修复：原扁平 9.8 会把 20cm 板（创业板/科创板）9.8%~19.8% 的涨幅误判晋级，系统性高估晋级率。
    def _limit_pct(symbol: str) -> float:
        s = str(symbol or "")
        if s.startswith(("300", "301", "688")):
            return 19.8
        if s.startswith(("4", "8", "92")):
            return 29.8
        return 9.8

    promote_rate = None
    if yzt_rows:
        promoted = sum(1 for r in yzt_rows if (r.pct or 0) >= _limit_pct(r.symbol))
        promote_rate = round(promoted / len(yzt_rows) * 100, 1)

    # 分层晋级率：今日 N 板 ∩ 昨日 N-1 板 / 昨日 N-1 板
    tier = {}
    if zt_rows:
        prev_date = (
            db.execute(
                select(ZtPool.trade_date)
                .where(ZtPool.trade_date < trade_date)
                .order_by(ZtPool.trade_date.desc())
                .limit(1)
            )
            .scalar_one_or_none()
        )
        if prev_date:
            yday_rows = (
                db.execute(select(ZtPool).where(ZtPool.trade_date == prev_date))
                .scalars()
                .all()
            )
            today = [{"symbol": r.symbol, "limit_days": r.limit_days or 1} for r in zt_rows]
            yday = [{"symbol": r.symbol, "limit_days": r.limit_days or 1} for r in yday_rows]
            tier = tier_promotion(today, yday)

    return {
        "official_zt": official_zt,
        "official_zb": official_zb,
        "official_dt": official_dt,
        "break_rate": break_rate,
        "promote_rate": promote_rate,
        "tier_promotion": tier or None,
    }


def _stored_activity(db, trade_date):
    """A 方案（2026-10-01 立项 · 派单 `20261001-1425` §一）：历史日复算优先读库内已存输入。

    乐咕三列不可回溯（见 `_get_activity` 头注）⇒ 历史日复算走实时路径会退化成"缺列留空"，
    随调用时刻漂移（实测同一日 `62.0` → `69.0`）。本函数令历史日**优先读 `emotion_daily`
    当日已存行**（＝写库当时的口径记录，"库内固化输入"），读不到 / 命中脏值豁免才回落现状路径。

    返回 `(activity_dict, source)`：
      · `({}, "")`             —— 闸门不适用（无参 / 今日）或库内该行无可用乐咕输入
      · `({}, "db-rejected")`  —— 命中脏值豁免判据（E1/E2/E4）⇒ **拒用库值**，回落重算路径
      · `({...}, "db")`        —— 命中且通过豁免：乐咕形状五元组

    **闸门**（派单 §2.2 · 无参路径零影响）：仅 `trade_date` 非空且 ≠ 今天时读库。
    **只读**：本函数不写库；`activity_source` 仅接口返回（`EmotionDaily` 无该列，白名单自动忽略）。
    """
    if not trade_date:
        return {}, ""
    day = str(trade_date)[:10]
    if day == dt.date.today().isoformat():
        return {}, ""
    # E4（立项 §五 指定）：09-07~09-11 五行污染段 ⇒ 一律拒用库值（逐字段重算待 DSH 另批）
    if "2026-09-07" <= day <= "2026-09-11":
        return {}, "db-rejected"
    _cols = (
        EmotionDaily.limit_up_count, EmotionDaily.limit_down_count,
        EmotionDaily.up_count, EmotionDaily.down_count, EmotionDaily.activity,
    )
    row = db.execute(
        select(*_cols).where(EmotionDaily.trade_date == trade_date)
    ).first()
    if row is None:
        return {}, ""
    limit_up, limit_down, up, down, act = row
    # 三列缺任一 ⇒ 无可用输入（宁缺毋滥，不拿 0 冒充）
    if up is None or down is None:
        return {}, ""
    # E1：全市场涨跌家数不可能同时为 0（A 类假快照，实测 8 行）
    if up == 0 and down == 0:
        return {}, "db-rejected"
    # E2：与**相邻**交易日五元组逐位相同 = 实时快照被回填（乐咕跨日不可能相同，B 类 17 行）
    #     必须同时比 prev 与 next —— 只比 prev 会让一串相同值里的**首个**日漏网
    #     （实测 08-03 与 08-04…08-13 五元组全同，只比 prev 时 08-03 被当成"有效库值"固化）
    _neigh = (
        db.execute(select(*_cols).where(EmotionDaily.trade_date < trade_date)
                   .order_by(EmotionDaily.trade_date.desc()).limit(1)).first(),
        db.execute(select(*_cols).where(EmotionDaily.trade_date > trade_date)
                   .order_by(EmotionDaily.trade_date.asc()).limit(1)).first(),
    )
    for _p in _neigh:
        if _p is not None and tuple(_p) == (limit_up, limit_down, up, down, act):
            return {}, "db-rejected"
    payload = {"涨停": limit_up, "跌停": limit_down, "上涨": up, "下跌": down, "活跃度": act}
    return {k: v for k, v in payload.items() if v is not None}, "db"


def _get_activity(trade_date: str | None = None) -> dict:
    """乐咕市场活跃度（涨跌家数/涨停/跌停/活跃度）。

    ⚠️ **乐咕历史不可回溯**：`ak.stock_market_activity_legu()` **不接受 trade_date**，
    返回的是「取数当刻」的**实时快照** —— 一旦被写进历史日就是造假。实测两处铁证：
      · 2026-08-03~08-13 连续 9 日五元组完全相同（涨停63/跌停13/上涨2322/下跌2720/活跃44.6）；
      · 2026-09-22 真值 67.0·回暖、2026-09-28 真值 9.0·冰点，均被后来的实时快照覆写成 57.0/40.0。

    故：`trade_date` 非空且 ≠ 今天（`date.today().isoformat()`）⇒ **不调用乐咕、直接返回 `{}`**
    （宁缺毋滥：缺列写 NULL / 缺省，绝不拿实时值冒充历史值）。
    `trade_date` 为 `None`（2026-09-29 DSH 裁定：**未传参 = "实时"取数意图**）或等于今天
    ⇒ **维持原行为**（正常取数）。
    """
    if trade_date:
        today = dt.date.today().isoformat()
        if str(trade_date)[:10] != today:
            logger.info(
                "乐咕活跃度不可回溯（trade_date=%s 非今日 %s）⇒ 不取数，乐咕列留空",
                trade_date, today,
            )
            return {}
    try:
        import akshare as ak

        df = ak.stock_market_activity_legu()
        return {str(row["item"]): row["value"] for _, row in df.iterrows()}
    except Exception as exc:  # noqa: BLE001
        logger.warning("乐咕活跃度获取失败: %s", exc)
        return {}


def _legu_snapshot_date(activity: dict | None) -> str | None:
    """从乐咕五元组里取「统计日期」的日期部分（`YYYY-MM-DD`）；取不到返回 `None`。

    乐咕返回表的**末行** `item='统计日期'`、`value` 形如 `'2026-10-08 15:00:00'`。
    [`r512` 堵源用] 该值是判断「快照属于哪个交易日」的唯一依据（乐咕接口不接受 trade_date）。
    """
    if not activity:
        return None
    v = activity.get("统计日期")
    if not v:
        return None
    s = str(v).strip()
    return s[:10] if len(s) >= 10 else None


def calc_emotion(trade_date: str | None = None) -> dict:
    """计算市场情绪周期（返回完整指标）。"""
    # 2026-09-29 DSH 裁定：乐咕取数判据**按传入参数判定**，与结果标注日解耦。
    #   · 调用方未传参（live 路径：早盘宝 morning_service:357 / 尾盘宝 tail_service:737 /
    #     资金效应闸门 money_effect_gate:80 传今日 / 定时任务 / API）⇒ 取数意图 = "实时" ⇒ 取乐咕；
    #     盘中解析出的标注日仍是昨日（最新 K 线日），但那是**标注**，不是取数判据 —— 写入侧由
    #     `save_emotion_if_ready`（trade_date < today ⇒ 不落库）拦住，不会污染历史行。
    #   · 调用方传了显式日期 ⇒ 透传该日期（历史日 ⇒ `_get_activity` 直接返回 `{}`，不取乐咕）。
    #   · 结果里的 `trade_date` 标注仍按原逻辑（无参时解析到最新 K 线日）**不变**。
    _activity_date = trade_date
    db = SessionLocal()
    try:
        if trade_date is None:
            trade_date = db.execute(
                select(KlineDaily.trade_date).order_by(KlineDaily.trade_date.desc()).limit(1)
            ).scalar_one_or_none()
        if not trade_date:
            return {"error": "无 K 线数据"}

        # 涨停池
        pool = _calc_limit_up_pool(db, trade_date)
        # 昨日涨停今日表现
        prev_perf = _calc_prev_limit_up_performance(db, trade_date)
        # 昨日跌停今日表现（亏钱效应三档，任务18 P0-1：取 limit_down 档 avg_pct 落库）
        prev_down_perf = _calc_prev_limit_down_performance(db, trade_date)
        # 连板高度
        max_height = _calc_max_height(db, trade_date)
        # 晋级率
        promotion = _calc_promotion_rate(db, trade_date)
        # 官方涨停四池统计（增量键，无数据时为空 dict）
        official = _official_pool_stats(db, trade_date)
        # 活跃度（乐咕）：按**传入参数**判定取数意图（见函数头注释）——
        # 未传参 ⇒ 视作实时 ⇒ 取乐咕；显式历史日 ⇒ _get_activity 返回空（乐咕不可回溯）
        # A 方案（派单 `20261001-1425` §一.2）：历史日**优先读库内固化输入**（可复现）；
        #   读不到才回落乐咕实时路径。无参/今日路径被 `_stored_activity` 闸门短路 ⇒ 零影响。
        activity, activity_source = _stored_activity(db, _activity_date)
        if not activity:
            activity = _get_activity(_activity_date)
            activity_source = "live" if activity else (activity_source or "none")

        # 【r512 堵源 · DSH 裁定 `20261004-0255` §一.1】
        # 乐咕快照自带「统计日期」= 该快照**实际属于哪个交易日**。它必须与本行**标注日**同源：
        #   不同源 ⇒ 这是"另一个交易日"的实时值（08-14/08-17/08-18/08-24/09-01 错位行的成因，
        #   另有 08-03~08-13 连续 9 日五元组雷同）⇒ **拒用快照**（宁缺毋滥，绝不拿别日的值冒充本日）。
        # 拒用后走 `else` 分支：涨停家数用 K 线口径兜底，乐咕三列留 `None`；同时把该快照日透传到
        # `result["legu_snapshot_date"]`，由落库闸 `save_emotion_if_ready` 再拦一道（该行**不落库**）。
        # 注：`_stored_activity`（库内固化输入）与显式历史日路径都不含该键 ⇒ 本闸对其为空操作。
        _snap_date = _legu_snapshot_date(activity)
        if _snap_date and _snap_date != str(trade_date)[:10]:
            logger.warning(
                "乐咕快照日(%s) != 本行标注日(%s) ⇒ 拒用快照（宁缺毋滥）",
                _snap_date, trade_date,
            )
            activity = {}
            activity_source = "legu-date-mismatch"

        # 安全整数转换：乐咕 value 是 float（如 3437.0），int("3437.0") 会 ValueError → float 中转
        def _safe_int(v, default: int) -> int:
            try:
                return int(float(str(v).replace(",", "").strip()))
            except (TypeError, ValueError):
                return default

        if activity:
            limit_up_count = _safe_int(activity.get("涨停"), pool["count"])
            # 2026-09-29 DSH（老大令"改并重启"）：三列默认值由 0 改 None（宁缺毋滥）。
            #   原先缺键 ⇒ 0 ⇒ 下游读成"跌停 0 家 / 涨跌比 50% 正常"，是更坏的假数据；
            #   公式与标签侧均已有 None 守卫（`limit_down is not None`、`_map_big_face(None)`）。
            limit_down_count = _safe_int(activity.get("跌停"), None)
            up_count = _safe_int(activity.get("上涨"), None)
            down_count = _safe_int(activity.get("下跌"), None)
            # 2026-10-03 DSH：缺键默认值由 0 改 None（宁缺毋滥，与上三列同口径）。
            #   库内固化输入（`_stored_activity`）会**滤掉值为 None 的键** ⇒ activity 列为 NULL 的行
            #   返回的 dict 里没有 "活跃度" ⇒ 原 `.get("活跃度", 0)` 把"缺失"写成 0.0，
            #   即"0% 活跃度 = 极端冰点"的假读数（实测 8 个对齐日复算全变 0.0）。
            activity_pct = activity.get("活跃度")
        else:
            # 乐咕不可得（历史日不可回溯 / 当日取数失败）：
            #   涨停家数用 K 线口径兜底（pool["count"]，本就来自 K 线，可复算）；
            #   乐咕三列（上涨/下跌/活跃度）**留空 None，绝不用 0 冒充**
            #   —— 0 会被下游读成"跌停 0 家、涨跌比 50% 正常"，是更坏的假数据
            #      （实测 09-21 涨停 114 家的真高潮日被写成 up=0/down=0/activity=0.0）。
            limit_up_count = pool["count"]
            # 2026-09-29 DSH（老大令"改并重启"）：跌停家数由 0 改 None —— 与上三列同口径。
            #   原边界理由（"改动会扩大爆炸半径"）已由本日实测推翻必要性：今日真值 17、
            #   09-28 真值 60/127 都曾被写成 0，喂给公式与统计 ⇒ 系统性偏乐观。
            limit_down_count = None
            up_count = None
            down_count = None
            activity_pct = None
        if isinstance(activity_pct, str):
            # 2026-10-03：**空串也算"缺"**（宁缺毋滥），与上四列同口径。
            #   原 `float(x.replace("%","") or 0)` 把空串写成 0.0 ⇒ 落库即
            #   "0% 活跃度 = 极端冰点"的假读数（乐咕实时源取数不全时 value 可能为空串）。
            #   `or 0` 只对空串兜底，对非数字串仍会 ValueError（行为不变）。
            _s = activity_pct.replace("%", "").strip()
            activity_pct = float(_s) if _s else None

        # 情绪综合分（0-100）
        score = 0.0
        # 1. 赚钱效应（昨日涨停今日表现）权重最高 40
        if prev_perf.get("avg_pct") is not None:
            avg = prev_perf["avg_pct"]
            if avg >= 3:
                score += 40
            elif avg >= 1:
                score += 30
            elif avg >= 0:
                # R1（2026-10-01 立项 · 派单 `20261001-0905` §三）：
                # `prev_avg@0.00` 跨点 3 日赚钱效应差额 −0.23pp、四方向全劣、CI 上界 +0.68pp
                # ⇒ 本档步长 +12 → +4。**旧值留底**：改前本行 = `score += 20`
                score += 12
            elif avg >= -2:
                score += 8
            else:
                score += 0
        else:
            score += 15  # 无昨日涨停（可能是冰点或首日）

        # 2. 连板高度 25
        if max_height >= 5:
            score += 25
        elif max_height >= 3:
            score += 18
        elif max_height >= 2:
            score += 12
        elif max_height >= 1:
            score += 6

        # 3. 晋级率 20
        if promotion is not None:
            if promotion >= 50:
                score += 20
            elif promotion >= 30:
                score += 13
            elif promotion >= 15:
                score += 7
            else:
                score += 2
        else:
            score += 8

        # 4. 涨跌家数 15（涨跌比极差时为负分——冰点不应只给 0）
        #    up/down 为 None（乐咕不可得）时按既有"缺失"分支处理（+7），不做 0 冒充
        if (up_count or 0) + (down_count or 0) > 0:
            up_n, down_n = up_count or 0, down_count or 0
            ratio = up_n / (up_n + down_n)
            if ratio >= 0.7:
                score += 15
            elif ratio >= 0.5:
                score += 10
            elif ratio >= 0.35:
                score += 5
            elif ratio >= 0.25:
                score += 0
            elif ratio >= 0.15:
                score -= 8
            else:
                score -= 15  # 涨跌比 <0.15 极端恐慌
        else:
            score += 7

        # 5. 跌停家数惩罚（跌停潮 = 恐慌冰点，必须体现）
        if limit_down_count is not None:
            if limit_down_count >= 100:
                score -= 25
            elif limit_down_count >= 50:
                score -= 18
            elif limit_down_count >= 20:
                score -= 10
            elif limit_down_count >= 10:
                score -= 5

        # 官方炸板率/晋级率增量微调（不影响原有分数组成）
        score = _adjust_score(
            score, official.get("break_rate"), official.get("promote_rate")
        )
        phase, label = _emotion_phase(
            score, prev_perf.get("avg_pct"), promotion,
            limit_down=limit_down_count, up=up_count, down=down_count,
        )

        result = {
            "trade_date": trade_date,
            "limit_up_count": limit_up_count,
            "limit_down_count": limit_down_count,
            "true_limit_up": pool["true_count"],
            "max_height": max_height,
            "prev_limit_up_count": prev_perf.get("count", 0),
            "prev_limit_up_avg_pct": prev_perf.get("avg_pct"),
            "prev_limit_up_win_rate": prev_perf.get("win_rate"),
            # 亏钱效应（昨日跌停今日平均涨幅，任务18 P0-1 落库列）
            "prev_limit_down_avg_pct": prev_down_perf["limit_down"]["avg_pct"],
            "promotion_rate": promotion,
            "emotion_score": round(score, 1),
            "emotion_phase": phase,
            "label": label,
            "activity": round(activity_pct, 1) if isinstance(activity_pct, (int, float)) else None,
            # A 方案（仅接口返回；`EmotionDaily` 无此列 ⇒ `save_emotion` 白名单自动忽略，不写库）
            "activity_source": activity_source,
            # 乐咕快照自带的「统计日期」（仅接口返回，不落库；r512 堵源审计键）
            #   与 `trade_date` 不同 ⇒ 该行不得落库（`save_emotion_if_ready` 强校验）
            "legu_snapshot_date": _snap_date,
            "up_count": up_count,
            "down_count": down_count,
            # 官方涨停四池增量键（仅接口返回，不落库）
            "official_zt_count": official.get("official_zt"),
            "official_zb_count": official.get("official_zb"),
            "official_dt_count": official.get("official_dt"),
            "official_break_rate": official.get("break_rate"),
            "official_promote_rate": official.get("promote_rate"),
            "official_tier_promotion": official.get("tier_promotion"),
        }
        return result
    finally:
        db.close()


def save_emotion(result: dict) -> None:
    """把情绪指标落库（幂等，按日期 upsert）。

    注意：不做"当日数据未就绪"判断——该保护**唯一真源**是 `save_emotion_if_ready`
    （API 路由与定时任务共用）；显式传日期（历史补算/测试）走本函数直接落库。
    """
    if "error" in result or not result.get("trade_date"):
        return
    # 白名单：仅保存 EmotionDaily 已有字段，忽略官方池新增键（否则 **result 报未知键）
    fields = {
        k: v for k, v in result.items()
        if hasattr(EmotionDaily, k) and k != "trade_date"
    }
    db = SessionLocal()
    try:
        existing = db.execute(
            select(EmotionDaily).where(EmotionDaily.trade_date == result["trade_date"])
        ).scalar_one_or_none()
        if existing:
            for k, v in fields.items():
                setattr(existing, k, v)
        else:
            db.add(EmotionDaily(trade_date=result["trade_date"], **fields))
        db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("情绪落库失败: %s", exc)
    finally:
        db.close()


def save_emotion_if_ready(result: dict, reason_out: dict | None = None) -> bool:
    """当日数据就绪才落库（**单一真源**，供 API 路由与定时任务共用）。

    就绪判据：`result['trade_date'] >= date.today().isoformat()`。
    早于今日 ⇒ 说明**当日 K 线尚未入库**，此时落库 = 用"取数当刻的实时快照"覆写
    历史/当日真值（2026-09-22 真值 67.0·回暖 被覆写成 57.0、2026-09-28 真值 9.0·冰点
    被覆写成 40.0），故**不落库、返回 False**（宁缺毋滥）。

    返回：True = 已落库；False = 未就绪（跳过）。`save_emotion` 仍是唯一写库实现，
    历史补算（显式传历史日期的脚本）沿用 `save_emotion` 不变。

    【r512 堵源 · DSH 裁定 `20261004-0255` §一.1】上面那条 `trade_date < today` 守卫**不覆盖
    错位形状**：盘中标出的"当日"行标着今日、而乐咕给的是**另一个交易日**的快照
    （08-14/08-17/08-18/08-24/09-01 错位行的成因）—— 它能堂而皇之通过 `td >= today`。
    故此处按 `calc_emotion` 透传的 `legu_snapshot_date`（乐咕快照自带「统计日期」）加**强校验**：
    **取数交易日 ≠ 行标签日 ⇒ 不落库、返回 False**（宁缺毋滥）。
    该键取不到（库内固化输入 / 显式历史日 / 乐咕不可得）⇒ **空操作**，不影响旧路径。

    `reason_out`（2026-10-04 r513 · 派单 `20261004-0850` §一.1）：**可选出参** —— 传 dict 时，
    被拒的每一支都会把原因写进去（`{"reason": <码>, "legu_snapshot_date": <乐咕快照日>}`），
    供**缺行可观测**留痕（`jobs._run_emotion_daily` → 心跳面 `emotion_gap`）。
    **不传即空操作**；判据与返回语义**一字未动**（拒仍是拒，不为「有行」而放行错位快照）。
    """
    def _reject(code: str) -> bool:
        """拒绝时回填原因（仅当调用方要了 `reason_out`）。"""
        if reason_out is not None:
            reason_out["reason"] = code
            reason_out["legu_snapshot_date"] = (result or {}).get("legu_snapshot_date")
        return False

    td = (result or {}).get("trade_date")
    if not td:
        return _reject("no_trade_date")
    if str(td)[:10] < dt.date.today().isoformat():
        return _reject("stale_kline")
    _snap = (result or {}).get("legu_snapshot_date")
    if _snap and str(_snap)[:10] != str(td)[:10]:
        logger.warning(
            "拒绝落库：乐咕快照日(%s) != 行标签日(%s)（r512 堵源）", _snap, td,
        )
        return _reject("legu_snapshot_mismatch")
    save_emotion(result)
    return True


# ===================== 情绪强度计（任务17，2026-09-03 老大拍板） =====================
# 背景：9-03 退潮日（emotion_score=32）早盘宝拦截 0 只、尾盘宝照常出 10 只，闸门不对称。
# 根因：尾盘宝 14:30 只能用昨日收盘情绪（calc_emotion 基于 K 线、当日未落库），
#       缺「当日盘中退潮强度」判断源。强度计补这个缺口：盘中可算、专门服务退潮收紧。
# 与 emotion_score 并存：后者继续服务情绪面板五阶段展示，本值专门服务收紧决策。

# 三档收紧阈值（DSH 定 40/25/15，回放校准后 ±5 微调；断点写常量便于一键改）
INTENSITY_SOFT = 40.0   # <40 软收紧（早盘宝在此拦截，对齐现有退潮/冰点语义）
INTENSITY_MID = 25.0    # <25 中收紧（退潮确认：砍半 + 仅高评分）
INTENSITY_HARD = 15.0   # <15 硬收紧（恐慌冰点：同早盘宝 emotion_blocked）

# 四信号权重（多信号加权合成 0-100，信号缺失时按可得信号重加权）
_INTENSITY_WEIGHTS = {
    "emotion": 0.40,     # A 五阶段情绪分（昨日收盘基准，稳定）
    "promo_1to2": 0.20,  # B 1进2 晋级率（退潮最敏感档，盘中可算）
    "breadth": 0.15,     # C 涨跌家数比
    "big_face": 0.25,    # D 跌停家数/大面（亏钱效应主角）
}
# ponytail: 信号 C 用「涨跌家数比」替代 DSH 原文「NH-NL 净新高占比」——后者需全市场
# 60 日新高/新低统计（stock-tool 无现成数据），DSH 已批选项 A；NH-NL 独立立项后替换
# 本信号并保持权重 0.15，届时再加第五信号（权重整体重标定）。


def _map_promo_1to2(rate: float | None) -> float | None:
    """1进2 晋级率(%) → 0-100 强度分（分段映射，对齐现有晋级率分数段）。"""
    if rate is None:
        return None
    if rate >= 40:
        return 100.0
    if rate >= 30:
        return 80.0
    if rate >= 20:
        return 60.0
    if rate >= 15:
        return 40.0
    if rate >= 10:
        return 25.0
    return 10.0


def _map_breadth(up: int | None, down: int | None) -> float | None:
    """涨跌家数比 → 0-100 强度分（信号 C，NH-NL 替代）。up+down<=0 视为数据缺失。"""
    if up is None or down is None or (up + down) <= 0:
        return None
    ratio = up / (up + down)
    if ratio >= 0.7:
        return 100.0
    if ratio >= 0.6:
        return 80.0
    if ratio >= 0.5:
        return 60.0
    if ratio >= 0.4:
        return 40.0
    if ratio >= 0.3:
        return 20.0
    return 0.0


def _map_big_face(limit_down: int | None) -> float | None:
    """跌停家数 → 0-100 强度分（越少越高分，对齐现有跌停惩罚段）。"""
    if limit_down is None:
        return None
    if limit_down <= 5:
        return 100.0
    if limit_down <= 10:
        return 80.0
    if limit_down <= 20:
        return 60.0
    if limit_down <= 50:
        return 30.0
    if limit_down <= 100:
        return 10.0
    return 0.0


def _compose_intensity(signals: dict) -> dict | None:
    """按权重合成 0-100；信号缺失时按可得信号重加权并标 degraded。全缺返回 None。"""
    total_w = 0.0
    weighted = 0.0
    available = []
    for key, w in _INTENSITY_WEIGHTS.items():
        v = signals.get(key)
        if v is not None:
            weighted += v * w
            total_w += w
            available.append(key)
    if total_w <= 0:
        return None
    return {
        "intensity": round(max(0.0, min(100.0, weighted / total_w)), 1),
        "available_signals": available,
        "degraded": len(available) < len(_INTENSITY_WEIGHTS),
    }


def _live_promotion_1to2() -> float | None:
    """盘中实时 1进2 晋级率(%)：拉当日东财涨停池 ∩ 昨日已落库 1 板 / 昨日 1 板。

    失败/空池返回 None（不伪装成 0）——强度计降级重加权兜底。
    """
    try:
        from app.collectors.zt_adapter import ZtAdapter

        today_compact = dt.date.today().strftime("%Y%m%d")
        zt_rows = ZtAdapter().get_zt_pool(today_compact)
    except Exception as exc:  # noqa: BLE001
        logger.warning("盘中拉东财涨停池失败（信号B不可用）: %s", exc)
        return None
    today_codes = {str(r.get("symbol") or "") for r in zt_rows if r.get("symbol")}
    if not today_codes:
        return None  # 当日池为空（未开盘/数据未出），不伪装成 0

    from app.models.zt_pool import ZtPool

    db = SessionLocal()
    try:
        prev_date = db.execute(
            select(ZtPool.trade_date)
            .where(ZtPool.trade_date < dt.date.today().isoformat())
            .order_by(ZtPool.trade_date.desc())
            .limit(1)
        ).scalar_one_or_none()
        if not prev_date:
            return None
        yday_1board = {
            r.symbol for r in db.execute(
                select(ZtPool).where(ZtPool.trade_date == prev_date, ZtPool.limit_days == 1)
            ).scalars().all()
        }
    finally:
        db.close()

    if not yday_1board:
        return None
    promoted = len(today_codes & yday_1board)
    return round(promoted / len(yday_1board) * 100, 1)


def calc_emotion_intensity(trade_date: str | None = None, live: bool = False) -> dict | None:
    """情绪强度计（0-100）：四信号加权合成，服务退潮收紧决策。

    信号 A 五阶段情绪分（calc_emotion 的昨日收盘基准）
    信号 B 1进2 晋级率（live=True 盘中拉东财池；否则用已落库 ZtPool 分层晋级率）
    信号 C 涨跌家数比（乐咕实时；NH-NL 替代，见 _INTENSITY_WEIGHTS 注释）
    信号 D 跌停家数（乐咕实时）

    失败语义（对齐 vibe「取数失败绝不伪装 0」）：信号缺失 → 按可得信号重加权并标
    degraded；全部不可得（情绪引擎挂）→ 返回 None，调用方放行（情绪故障不阻断选股）。

    返回 dict（含透传字段供闸门/前端用）或 None。
    """
    emo = calc_emotion(trade_date)
    if "error" in emo:
        logger.warning("强度计：情绪引擎不可用，放行")
        return None

    # 信号 A：五阶段情绪分（昨日收盘基准）
    a = emo.get("emotion_score")

    # 信号 C/D：涨跌家数比 / 跌停家数（乐咕实时；up+down<=0 视为乐咕失败，两信号一并不可用）
    up = emo.get("up_count")
    down = emo.get("down_count")
    breadth_ok = (up or 0) + (down or 0) > 0
    c = _map_breadth(up, down)
    d = _map_big_face(emo.get("limit_down_count")) if breadth_ok else None

    # 信号 B：1进2 晋级率
    if live:
        rate_1to2 = _live_promotion_1to2()
    else:
        tier = emo.get("official_tier_promotion") or {}
        rate_1to2 = tier.get(2, {}).get("rate") if isinstance(tier, dict) else None
    b = _map_promo_1to2(rate_1to2)

    composed = _compose_intensity({"emotion": a, "promo_1to2": b, "breadth": c, "big_face": d})
    if composed is None:
        return None

    return {
        **composed,
        "trade_date": emo.get("trade_date"),
        "live": live,
        # 透传字段（闸门/前端展示用，与 calc_emotion 同源）
        "emotion_score": a,
        "emotion_phase": emo.get("emotion_phase"),
        "limit_up_count": emo.get("limit_up_count"),
        "limit_down_count": emo.get("limit_down_count"),
        "prev_limit_up_avg_pct": emo.get("prev_limit_up_avg_pct"),
        # 信号原始值（调试/回放校准用）
        "promo_1to2": rate_1to2,
        "up_count": up,
        "down_count": down,
    }
