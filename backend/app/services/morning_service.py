"""早盘宝：集合竞价选股引擎。

时间线：9:15 采集竞价快照 → 9:25 开盘价确定 → 9:26 生成并推送。

竞价评分体系（多因子，满分 100）：
1. 竞价量比（lb > 1.5）           +25  资金抢筹
2. 竞价高开（zdf 1%~5%）          +20  高开有量=强势；高开无量=诱多
3. 主力资金（zljlr 净流入）       +15  大资金进场
4. 5日主力趋势（zllr_d5 持续）    +10  资金持续关注
5. 技术面共振（多头/突破在即）     +15  趋势延续（结合指标缓存）
6. 多周期强势（d5/d20 正向）      +10  中期趋势向上
7. 估值安全（pe_ttm 合理或负值过滤） +5 质地把关

输出：Top N 股票 + 逐因子理由 + 操作建议（重点布局/关注/观察）
"""
import datetime as dt
import functools
import threading
from dataclasses import dataclass

from app.core.logging import get_logger
from app.collectors.base import retry
from app.services.forward_return import forward_return_pct

logger = get_logger("morning", "calc")

# 竞价评分阈值
TOP_N = 10
MIN_SCORE = 50  # 低于此分不入选
BID_AMOUNT_MIN = 3e4  # 竞价成交额下限 3 亿元（腾讯快照 amount 单位为万元，3亿 = 3e4 万元）

# 早盘宝生成互斥（2026-09-11 事故 · P1）：
# run_morning_screen 是「读锁定 → 选股 → 写库 → 锁定」的长流程（实测约 25s）。
# 原实现只在流程**开头**查"已完成锁定"，而锁定写在**流程末尾** ⇒ 两次调用若错开在
# 流程中间（今日 09:32:49 与 09:33:14），第二次查不到锁定 → **重新选股又写一批**
# （竞价快照已变 → 选出不同的票）→ 当天 morning_pick 6 行、页面只显示锁定批 3 行。
# 缺的是「生成中」互斥，不是「已完成」检查 ⇒ 非阻塞锁：抢不到就不重复选股。
_generate_lock = threading.Lock()


def _exclusive_generate(fn):
    """生成互斥装饰器：同一时刻只允许一个早盘宝生成流程在跑。

    抢不到锁的调用**立即返回** `{"status": "generating"}`（不阻塞、不重复选股），
    调用方（APScheduler / 前端轮询）稍后重试即可拿到流程末尾落盘的锁定结果。

    语义说明：锁包在 `run_morning_screen` 最外层，连"非交易日/竞价窗口/missed"等
    快速只读分支也一并纳入 —— 它们无副作用且耗时在毫秒级，不影响正确性，
    换来的是**无需改动函数内部缩进**（否则要 try/finally 包住 100+ 行）。
    """

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if not _generate_lock.acquire(blocking=False):
            today = dt.date.today().isoformat()
            logger.info("早盘宝：%s 已有生成任务在运行，本次跳过（不重复选股）", today)
            return {
                "date": today,
                "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "is_trade_day": True,
                "status": "generating",
                "horizon": {
                    "key": "short",
                    "label": "短线",
                    "advice": "竞价选股为当日短线博弈（1-5日）：开盘结合竞价强度与盘面快进快出，严格止损，不过度持股。",
                },
                "scanned": 0,
                "qualified": 0,
                "preliminary_count": 0,
                "results": [],
                "suggestion_dist": {},
            }
        try:
            return fn(*args, **kwargs)
        finally:
            _generate_lock.release()

    return wrapper


@retry(max_tries=3)
def _fetch_spot() -> list[dict]:
    """全市场实时快照（腾讯主源，新浪兜底；竞价阶段资金字段必需）。"""
    from app.collectors.spot_adapter import fetch_spot

    return fetch_spot(require_fund=True)


@dataclass
class BidScore:
    symbol: str
    name: str
    price: float
    pct_chg: float
    score: float
    reasons: list[str]
    suggestion: str
    detail: dict


def _morning_cache_path(today: str):
    """早盘宝当日结果文件（锁定盘前选股，当天不随数据更新）。"""
    from app.core.config import DATA_DIR

    d = DATA_DIR / "morning"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"morning_{today}.json"


def _load_locked_result(today: str):
    """读当日已锁定的早盘宝结果；无则 None。"""
    import json

    p = _morning_cache_path(today)
    try:
        if p.exists():
            with p.open("r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as exc:  # noqa: BLE001
        logger.warning("早盘宝锁定结果读取失败: %s", exc)
    return None


def _save_locked_result(today: str, result: dict) -> bool:
    """落盘当日早盘宝结果（锁定：盘前选出的股票当天不变）。返回是否落盘成功。

    返回 bool 供调用方做「锁定成功才允许写 morning_pick」的判据（2026-09-11 P1）：
    否则写库成功、锁定失败时，第二天重跑会重新选股，而库里仍留着上一轮的票 → 库/锁定不一致。
    """
    import json

    try:
        p = _morning_cache_path(today)
        p.write_text(json.dumps(result, ensure_ascii=False, default=str), encoding="utf-8")
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("早盘宝锁定结果落盘失败: %s", exc)
        return False


def _emotion_gate(today: str) -> dict | None:
    """情绪闸门（D8① + 任务17 统一强度计）：强度 < 40（退潮/冰点）→ 拦截，正常 → None。

    依据：游资共识"退潮期任何模式胜率<30%，唯一正确操作是空仓"（investment-theory-study 主题四，
    claude 交叉验证：冰点=亏钱效应极致出清、退潮=赚转亏向冰点回归）。对齐"少亏>选股"：
    情绪差的日子不出手就是最大的止损。

    任务17（2026-09-03）起判定改读统一情绪强度计（calc_emotion_intensity），替代原
    phase ∈ (冰点,退潮) 单点判定；保持"退潮/冰点不选股"语义，早盘宝用昨日收盘数据
    （9:26 时当日盘中池未形成，live=False）。异常时放行（记日志）。
    """
    try:
        from app.services.emotion_service import INTENSITY_SOFT, calc_emotion_intensity

        intensity = calc_emotion_intensity(live=False)
        from app.quant.position_scale import position_scale

        # 2026-12-16 B1 S1：走统一仓位入口（强度 < INTENSITY_SOFT ⇒ 拦截；与旧判据逐值一致）
        if intensity is not None and position_scale(
                emotion_intensity=intensity.get("intensity", 100.0),
                intensity_threshold=INTENSITY_SOFT) <= 0.0:
            phase = intensity.get("emotion_phase") or ""
            score = intensity.get("emotion_score")
            return {
                "date": today,
                "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "is_trade_day": True,
                "status": "emotion_blocked",
                "emotion_phase": phase,
                "emotion_score": score,
                "emotion_intensity": intensity,
                # 情绪明细透传（豆包建议 4，2026-08-31）：让"为什么不选"可自证，
                # 前端拦截面板展示关键数字，与主页 EmotionPanel 同源同口径
                "limit_up_count": intensity.get("limit_up_count"),
                "limit_down_count": intensity.get("limit_down_count"),
                "prev_limit_up_avg_pct": intensity.get("prev_limit_up_avg_pct"),
                "reason": f"市场情绪{phase}（强度{intensity.get('intensity')}分），空仓即最大止损。退潮/冰点期任何模式胜率<30%，今日不选股。",
                "horizon": {"key": "short", "label": "短线", "advice": "情绪退潮/冰点期暂停竞价选股：空仓等待情绪修复（涨停家数回升、炸板率下降、昨日涨停溢价转正）。"},
                "scanned": 0,
                "qualified": 0,
                "preliminary_count": 0,
                "results": [],
                "suggestion_dist": {},
            }
    except Exception as exc:  # noqa: BLE001
        logger.warning("早盘宝情绪闸门读取失败（放行继续选股）: %s", exc)
    return None


@_exclusive_generate
def run_morning_screen(limit: int = TOP_N) -> dict:
    """运行早盘宝（盘前宝）：竞价初选 → 六维信号深度精选（≤10）。

    核心语义（盘前锁定）：当天第一次生成后结果**落盘锁定**，之后任何调用（含盘中刷新）
    都返回锁定结果，不随当天数据更新选股 —— 保证"盘前选股"确定性，胜率判定
    基于固定的盘前结果，不会变成盘前+盘中混合选股。

    保护（防误导数据）：
    1. 非交易日：返回空（不采集不入库）
    2. 交易日但 9:25 开盘价确定前：集合竞价未开始，返回 pending（9:26 调度自动生成后刷新）
    """
    import json

    from app.utils.trade_calendar import is_trade_day

    today = dt.date.today().isoformat()
    now = dt.datetime.now().time()
    if not is_trade_day(today):
        logger.info("早盘宝：%s 非交易日，跳过选股", today)
        return {
            "date": today,
            "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "is_trade_day": False,
            "horizon": {"key": "short", "label": "短线", "advice": "竞价选股为当日短线博弈（1-5日）：开盘结合竞价强度与盘面快进快出，严格止损，不过度持股。"},
            "scanned": 0,
            "qualified": 0,
            "preliminary_count": 0,
            "results": [],
            "suggestion_dist": {},
        }
    if now < dt.time(9, 25):
        logger.info("早盘宝：%s 集合竞价未开始（%s），不生成数据", today, now.strftime("%H:%M"))
        return {
            "date": today,
            "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "is_trade_day": True,
            "status": "pending",
            "available_time": "09:25",
            "horizon": {"key": "short", "label": "短线", "advice": "竞价选股为当日短线博弈（1-5日）：开盘结合竞价强度与盘面快进快出，严格止损，不过度持股。"},
            "scanned": 0,
            "qualified": 0,
            "preliminary_count": 0,
            "results": [],
            "suggestion_dist": {},
        }

    # 盘前锁定：当日结果已生成 → 直接返回锁定结果（不重新选股）
    locked = _load_locked_result(today)
    if locked is not None:
        logger.info("早盘宝：%s 已锁定盘前结果（%d 只），直接返回", today, len(locked.get("results") or []))
        return locked

    # 竞价窗口限制（宁缺毋滥）：9:25~9:45 为生成窗口（9:26 调度正常生成）。
    # 窗口外且无锁定 = 当日错过生成（如早晨未开机、下午才开机）——竞价数据不可回放，
    # 用当时实时快照现场选股会得到"盘中快照版"伪竞价结果并锁定，污染胜率统计，故不补生成。
    if now >= dt.time(9, 45):
        logger.info("早盘宝：%s 已过竞价窗口 %s，当日未生成则不再补生成（宁缺毋滥）", today, now.strftime("%H:%M"))
        return {
            "date": today,
            "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "is_trade_day": True,
            "status": "missed",
            "available_time": "09:25-09:45",
            "horizon": {"key": "short", "label": "短线", "advice": "竞价选股为当日短线博弈（1-5日）：开盘结合竞价强度与盘面快进快出，严格止损，不过度持股。"},
            "scanned": 0,
            "qualified": 0,
            "preliminary_count": 0,
            "results": [],
            "suggestion_dist": {},
        }

    # 情绪闸门（D8①，2026-08-30 投资理论落地）：冰点/退潮 → 当日不选股（见 _emotion_gate）。
    gate = _emotion_gate(today)
    if gate is not None:
        logger.info(
            "早盘宝：情绪闸门拦截——%s（%s 分），今日不选股（宁缺毋滥）",
            gate.get("emotion_phase"), gate.get("emotion_score"),
        )
        return gate

    spot = _fetch_spot()
    logger.info("早盘宝：采集 %d 只竞价快照", len(spot))

    # 次新股过滤（上市初期波动异常，竞价指标不可靠）
    from app.utils.listing import new_stock_symbols

    new_stocks = new_stock_symbols(60)
    spot = [s for s in spot if s["symbol"] not in new_stocks]

    scored: list[BidScore] = []
    for s in spot:
        r = _score_one(s)
        if r and r.score >= MIN_SCORE:
            scored.append(r)

    scored.sort(key=lambda x: x.score, reverse=True)
    # 竞价初选取前 30，交给深度精选层
    preliminary = scored[: max(limit * 2, 30)]

    # 资金+趋势硬过滤（升级：对齐"主力持续流入+趋势启动"逻辑）：
    # 5日主力净流入为正 且 5日涨幅为正 —— 中期资金推动确认
    preliminary = [r for r in preliminary if _fund_trend_ok(r)]

    refined = _deep_refine(preliminary, top_n=min(limit, 10))

    # 三件套接入②：方向过滤影子（先影子后切换，默认不改对外输出；保留下方 bid/进化权重逻辑不变）。
    try:
        from app.services.shadow_service import apply_direction_shadow, switch_output
        from app.services.three_piece_config import DIR_FILTER_ACTIVE

        kept = apply_direction_shadow("morning", refined, "refine_score")
        if DIR_FILTER_ACTIVE:
            refined = switch_output(kept, "refine_score")
    except Exception as exc:  # noqa: BLE001
        logger.warning("早盘宝方向过滤影子失败（放行）: %s", exc)

    # 3b. 进化权重（中枢闭环统一入口：强化>1 加分 / 观察0.8 减分 / 淘汰<0.5 剔除整组）
    try:
        # 早盘宝"竞价能力维度独立进化"：每只候选按它命中的竞价能力维度（量比/高开/主力/趋势等）
        # 的进化权重取平均加权——高胜率维度强化、低胜率维度收敛，早盘宝内部功能属性自进化。
        # 早盘宝是独立功能，整体不受 master"淘汰(<0.5)剔除整组"误伤（allow_elimination=False 兜底）。
        from app.services.master_strategy_service import get_strategy_weight

        before = len(refined)
        refined = _apply_morning_dim_weights(refined, env="")
        for r in refined:
            r["suggestion"] = _suggestion_from(r)  # 加权后重算建议档位
        if not refined and before:
            logger.info("早盘宝：morning 竞价维度权重过低，今日无结果（宁缺毋滥）")
        elif refined:
            logger.info("早盘宝：应用 morning 竞价能力维度进化权重（%d 只）", len(refined))
    except Exception as exc:  # noqa: BLE001
        logger.warning("早盘宝进化权重失败: %s", exc)

    # 胜率追踪：回填历史 + 统计能力胜率。
    # 当日选股记录 `_record_morning_picks` **不在**此处——已移到流程末尾「锁定成功之后」，
    # 保证只有锁定成功的那一轮才写库（2026-09-11 P1）。`compute_stats` 过滤 pct_1d 非空，
    # 当日新行 pct_1d 为 None 本就不计入，故本次调序对 stats 结果无影响。
    bid_map = {r.symbol: r for r in preliminary}
    _backfill_morning()
    stats = compute_stats()

    # 止损纪律：自动创建跌破止损预警规则
    try:
        from app.services.stop_loss_service import auto_create_stop_rules

        auto_create_stop_rules(refined, source="morning")
    except Exception as exc:  # noqa: BLE001
        logger.warning("止损规则创建失败: %s", exc)

    # 建议分布统计（基于精选结果）
    sugg_counts = {}
    for r in refined:
        sugg_counts[r["suggestion"]] = sugg_counts.get(r["suggestion"], 0) + 1

    # 市场情绪周期（择时闸门：退潮期提示风险）+ 赚钱效应闸门（仅当日数据判断）
    emotion = None
    gate = None
    try:
        from app.services.emotion_service import calc_emotion
        from app.services.money_effect_gate import get_market_gate

        emotion = calc_emotion()
        gate = get_market_gate()  # 当日数据未产生时返回 pending，不用旧数据判断
    except Exception as exc:  # noqa: BLE001
        logger.warning("情绪计算失败: %s", exc)

    result = {
        "date": dt.date.today().isoformat(),
        "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "horizon": {"key": "short", "label": "短线", "advice": "竞价选股为当日短线博弈（1-5日）：开盘结合竞价强度与盘面快进快出，严格止损，不过度持股。"},
        "scanned": len(spot),
        "qualified": len(scored),
        "preliminary_count": len(preliminary),
        "results": refined,
        "suggestion_dist": sugg_counts,
        "stats": stats,
        "emotion": emotion,
        "gate": gate,
        # 市场级集合竞价信号 + 当天趋势研判（服务于总策略判断竞价动向和当天趋势）
        "auction_signal": _auction_signal(spot),
        "auction_trend": _auction_trend(_auction_signal(spot)),
    }
    # 盘前锁定：首次生成即落盘，当天后续调用返回同一结果（不随盘中数据更新）。
    # **先锁定、后落库**（2026-09-11 P1）：只有锁定成功的那一轮才允许写 morning_pick，
    # 否则崩溃/异常时会留下「库里有行、锁定无文件」的脏数据（次日重跑又会重新选股）。
    if not _save_locked_result(result["date"], result):
        logger.error("早盘宝：%s 锁定落盘失败 → 放弃当日落库（避免库/锁定不一致）", result["date"])
        return result
    _record_morning_picks(refined, bid_map)
    logger.info("早盘宝：%s 生成 %d 只并锁定盘前结果", result["date"], len(refined))
    return result


def _fund_trend_ok(r: BidScore) -> bool:
    """资金+趋势确认（对齐外部标杆名单的 100% 共性：5日主力全部净流入）。

    两条腿：
    - 资金启动型：5日主力净流入 + 5日上涨（趋势已启动）
    - 资金吸筹型：5日主力大幅净流入(≥5000万) + 5日回调（回踩洗盘，蓄势）
    硬门槛：5日主力净流出 → 淘汰。
    """
    m5 = r.detail.get("main_net_5d")
    p5 = r.detail.get("pct_5d")
    if m5 is not None and m5 <= 0:
        return False  # 5日主力净流出 → 淘汰
    if p5 is not None and p5 > 0:
        return True  # 资金启动型
    if m5 is not None and m5 >= 1e4:
        return True  # 资金吸筹型：主力大幅流入(≥1亿)+回调
    if p5 is not None and p5 <= 0:
        return False  # 5日下跌且主力流入不足 → 淘汰
    return True


def _deep_refine(preliminary: list[BidScore], top_n: int) -> list[dict]:
    """深度精选：对竞价初选结果用六维信号+趋势共振二次筛选。"""
    from app.services.refine_service import refine_stocks

    candidates = [
        {
            "symbol": r.symbol,
            "name": r.name,
            "reasons": r.reasons,
            "score": r.score,
        }
        for r in preliminary
    ]
    refined = refine_stocks(candidates, top_n=top_n, source="morning")   # ⑪ 埋点：早盘宝入口
    # 合并竞价信息（价格/竞价涨幅/初选分/建议）
    bid_map = {r.symbol: r for r in preliminary}
    merged = []
    for r in refined:
        bid = bid_map.get(r["symbol"])
        merged.append(
            {
                **r,
                "bid_score": bid.score if bid else None,
                "price": bid.price if bid else r.get("price"),
                "pct_chg": bid.pct_chg if bid else None,
                "suggestion": _suggestion_from(r),
                # 竞价因子明细（供"竞价能力维度独立进化"按功能属性加权）
                "bid_detail": bid.detail if bid else {},
                "bid_symbol": bid.symbol if bid else None,
            }
        )
    return merged


def _suggestion_from(r: dict) -> str:
    """精选后建议：买入信号+强置信=重点布局；否则按精选分。"""
    if r.get("direction") == "buy" and r.get("confidence") in ("强", "中"):
        return "重点布局"
    if r.get("refine_score", 0) >= 75:
        return "重点布局"
    if r.get("refine_score", 0) >= 60:
        return "关注"
    return "观察"


def _auction_signal(spot: list[dict]) -> dict:
    """市场级集合竞价信号（服务于总策略判断竞价动向和当天趋势）。

    基于全市场竞价快照统计：
    - 高开家数 / 低开家数 / 平开家数
    - 高开(≥5%) / 低开(≤-5%) 家数
    - 竞价涨停 / 跌停 家数（≈ 涨停/跌停价）
    - 竞价量能强弱（平均量比）
    - 竞价主力资金净流入合计（万元）
    返回静态信号字典，供合成当天趋势研判。
    """
    ups = downs = flats = 0
    big_up = big_down = 0
    limit_up = limit_down = 0
    vol_ratios = []
    main_inflows = []
    for s in spot:
        pct = s.get("pct_chg")
        lr = s.get("volume_ratio")
        mi = s.get("main_net_inflow")
        if pct is not None:
            try:
                pct = float(pct)
            except (TypeError, ValueError):
                pct = None
            if pct is not None:
                if pct > 0.5:
                    ups += 1
                elif pct < -0.5:
                    downs += 1
                else:
                    flats += 1
                if pct >= 5:
                    big_up += 1
                if pct <= -5:
                    big_down += 1
                if pct >= 9.8:
                    limit_up += 1
                if pct <= -9.8:
                    limit_down += 1
        if lr is not None:
            try:
                vol_ratios.append(float(lr))
            except (TypeError, ValueError):
                pass
        if mi is not None:
            try:
                main_inflows.append(float(mi))
            except (TypeError, ValueError):
                pass
    return {
        "total": len(spot),
        "ups": ups, "downs": downs, "flats": flats,
        "big_up": big_up, "big_down": big_down,
        "limit_up": limit_up, "limit_down": limit_down,
        "avg_volume_ratio": round(sum(vol_ratios) / len(vol_ratios), 2) if vol_ratios else None,
        "main_net_inflow_total": round(sum(main_inflows), 2) if main_inflows else None,  # 万元
    }


def _auction_trend(sig: dict) -> dict:
    """由竞价信号合成"当天趋势研判"（多/空/震荡 + 一句话 + 置信），供总策略用。"""
    if not sig or not sig.get("total"):
        return {"key": "unknown", "label": "未知", "advice": "竞价数据不足", "confidence": "低"}
    total = sig["total"]
    up_ratio = sig["ups"] / total if total else 0.5
    limit_up = sig["limit_up"] or 0
    main_in = sig["main_net_inflow_total"] or 0
    avg_lr = sig["avg_volume_ratio"] or 0
    # 评分（多空动量）
    score = (up_ratio - 0.5) * 40 + min(limit_up, 30) / 30 * 15
    score += (1 if main_in > 0 else -1) * min(abs(main_in) / 1e6, 10) / 10 * 5  # 主力净流入(1e6万元=亿)微调
    if score >= 8:
        key, label = "bull", "竞价偏多（高开多、涨停多、主力流入）"
    elif score <= -8:
        key, label = "bear", "竞价偏空（低开多、跌停多、主力流出）"
    else:
        key, label = "flat", "竞价震荡（多空均衡）"
    conf = "高" if (abs(score) >= 15) else "中" if (abs(score) >= 5) else "低"
    return {
        "key": key, "label": label,
        "advice": f"竞价高开{sig['big_up']}家/低开{sig['big_down']}家/涨停{sig['limit_up']}家/跌停{sig['limit_down']}家，"
                  f"平均量比{avg_lr}，主力净流入{main_in/1e4 if main_in else 0:+.2f}亿 → {label}",
        "confidence": conf,
    }


def _apply_morning_dim_weights(refined: list[dict], env: str = "") -> list[dict]:
    """早盘宝按"竞价能力维度独立进化"加权：每只候选按命中竞价能力的进化权重取平均。

    数据链：进化中枢按 环境×竞价能力维度×morning 分组，把各能力维度权重下发到
    strategy_skill_weight（strategy_type=morning_dim:<能力名>）。此处读取该股命中的
    每个能力维度权重，取平均作为该股加权因子——高胜率维度(强化>1)加分、低胜率维度(观察<1)收敛。

    早盘宝是独立功能，不因整体 morning 权重<0.5 剔除整组；个股全维度过低时仅降分不删除
    （宁缺毋滥体现在选股门槛与建议分级，不全盘清空）。
    """
    import json

    from app.services.master_strategy_service import get_strategy_weight
    from app.services.market_environment_service import get_market_environment

    if not refined:
        return refined
    try:
        if not env:
            env = get_market_environment().get("env", "全部")
    except Exception:  # noqa: BLE001
        env = "全部"

    for it in refined:
        detail = it.get("bid_detail") or {}
        # 判定该股命中的竞价能力维度
        hit_dims = []
        for fname, fkey, pred in FACTOR_GROUPS:
            try:
                if pred(detail.get(fkey)):
                    hit_dims.append(fname)
            except Exception:  # noqa: BLE001
                continue
        if not hit_dims:
            # 无命中维度：用 morning 整体权重兜底（允许淘汰兜底为 1.0，独立功能不整组清空）
            w = get_strategy_weight(environment=env, strategy_type="morning")
            it["weight"] = max(w, 1.0)
        else:
            dim_ws = []
            for dim in hit_dims:
                dw = get_strategy_weight(environment=env, strategy_type=f"morning_dim:{dim}")
                dim_ws.append(dw)
            # 平均维度权重；退化：所有维度均<1 且均值<0.5 时收敛，但仍保留（独立功能不整组清空）
            w = round(sum(dim_ws) / len(dim_ws), 2)
            it["weight"] = w
            it["morning_dims"] = hit_dims
        # 加权
        if it.get("refine_score") is not None:
            it["refine_score"] = round(float(it["refine_score"]) * it["weight"], 1)
    refined.sort(key=lambda x: -(x.get("refine_score") or 0))
    return refined


def _score_one(s: dict) -> BidScore | None:
    """单只股票竞价评分。"""
    reasons = []
    score = 0.0
    detail = {}

    price = s.get("price")
    pct = s.get("pct_chg")
    lb = s.get("volume_ratio")
    amount = s.get("amount")
    main_in = s.get("main_net_inflow")

    # 基础过滤：停牌/无价/跌停
    if not price or price <= 0:
        return None
    if pct is not None and pct <= -9.9:
        return None

    # 1. 竞价量比（资金抢筹）
    if lb is not None:
        if lb >= 3:
            score += 25
            reasons.append(f"竞价量比{lb:.1f}，资金大幅抢筹")
        elif lb >= 1.5:
            score += 15
            reasons.append(f"竞价量比{lb:.1f}，资金活跃")
        detail["volume_ratio"] = lb

    # 2. 竞价高开（1%~5% 高开有量=强势）
    if pct is not None:
        if 1 <= pct <= 5:
            score += 20
            reasons.append(f"竞价高开{pct:+.1f}%")
        elif 5 < pct <= 9.5:
            score += 12
            reasons.append(f"竞价大幅高开{pct:+.1f}%，追高风险")
        elif -3 <= pct < 1:
            score += 5
            reasons.append(f"竞价平开{pct:+.1f}%")
        detail["pct_chg"] = pct

    # 3. 主力资金净流入（腾讯字段单位：万元）
    if main_in is not None:
        if main_in > 0:
            score += 15
            reasons.append(f"主力净流入 {main_in/1e4:.1f} 亿")
        elif main_in < -2000:
            score -= 8
            reasons.append(f"主力净流出 {abs(main_in)/1e4:.1f} 亿")
        detail["main_net_inflow"] = main_in

    # 4. 5日主力持续流入（单位：万元）
    m5 = s.get("main_net_5d")
    if m5 is not None:
        detail["main_net_5d"] = m5  # 无论正负都写入，供资金+趋势硬过滤判断
        if m5 > 0:
            score += 10
            reasons.append("主力5日持续流入")
            # 5日主力流入越大越强（升级：硬门槛 + 力度；2亿 = 2e4 万元，5千万 = 5e3 万元）
            if m5 > 2e4:
                score += 8
                reasons.append(f"5日主力净流入 {m5/1e4:.1f} 亿，资金持续加仓")
            elif m5 > 5e3:
                score += 4
                reasons.append(f"5日主力净流入 {m5/1e4:.1f} 亿")

    # 5. 多周期强势（d5/d20 正向）
    p5, p20 = s.get("pct_5d"), s.get("pct_20d")
    if p5 is not None and p5 > 0:
        score += 5
        reasons.append(f"5日涨幅{p5:+.1f}%")
    if p20 is not None and p20 > 0:
        score += 5
        reasons.append(f"20日涨幅{p20:+.1f}%")
    detail["pct_5d"], detail["pct_20d"] = p5, p20

    # 5b. 近期启动放量（近5日强势上涨 + 5日主力流入，确认资金启动）
    if p5 is not None and p5 >= 8 and m5 is not None and m5 > 0:
        score += 10
        reasons.append(f"5日启动+{p5:.1f}%，资金推动上涨")
    elif p5 is not None and p5 >= 4 and m5 is not None and m5 > 0:
        score += 6
        reasons.append(f"5日走强+{p5:.1f}%")

    # 5c2. 资金吸筹型（主力大幅流入 + 短期回调，洗盘蓄势）
    if p5 is not None and p5 <= 0 and m5 is not None and m5 >= 1e4:
        score += 8
        reasons.append(f"主力5日净流入{m5/1e4:.1f}亿，回调吸筹蓄势")
    elif p5 is not None and p5 <= -5 and m5 is not None and m5 >= 5e4:
        score += 12
        reasons.append(f"主力大幅吸筹{m5/1e4:.1f}亿，深回调洗盘")

    # 5c. 中小市值弹性（30~150亿区间，拉升空间大，隐形龙头特征）
    mv = s.get("total_mv")
    if mv is not None:
        if 30 <= mv <= 150:
            score += 8
            reasons.append(f"市值{mv:.0f}亿，中小盘弹性")
        elif 150 < mv <= 300:
            score += 3
            reasons.append(f"市值{mv:.0f}亿，中盘")
        detail["total_mv"] = mv

    # 6. 成交额过滤（流动性；amount 为万元）
    if amount is not None and amount < BID_AMOUNT_MIN:
        score -= 10
        reasons.append(f"成交额{amount/1e4:.1f}亿偏低")

    # 7. 估值安全垫（PE 过高扣分）
    pe = s.get("pe_ttm")
    if pe is not None and pe > 0:
        if pe > 100:
            score -= 5
            reasons.append(f"PE {pe:.0f} 偏高")
        elif pe < 20:
            score += 5
            reasons.append(f"PE {pe:.1f} 估值合理")
        detail["pe_ttm"] = pe

    # 8. 赚钱效应（轻量版：基于快照多周期涨幅，重计算版在个股页）
    # 赚钱效应 = 近期持有能否赚钱。5日+20日都涨 = 赚钱效应强。
    profit_effect = None
    if p5 is not None and p20 is not None:
        if p5 >= 3 and p20 >= 10:
            profit_effect = 1  # 强
            score += 10
            reasons.append(f"赚钱效应强（5日{p5:+.1f}% + 20日{p20:+.1f}%）")
        elif p5 > 0 and p20 > 0:
            profit_effect = 0.5  # 中等
            score += 5
            reasons.append(f"赚钱效应中等（5日{p5:+.1f}% + 20日{p20:+.1f}%）")
        elif p20 < -5:
            profit_effect = -1  # 亏钱效应
            score -= 5
            reasons.append(f"亏钱效应（20日{p20:+.1f}%）")
        else:
            profit_effect = 0
    detail["profit_effect"] = profit_effect

    # 建议分级
    if score >= 75:
        suggestion = "重点布局"
    elif score >= 60:
        suggestion = "关注"
    else:
        suggestion = "观察"

    return BidScore(
        symbol=s["symbol"],
        name=s["name"],
        price=price,
        pct_chg=pct,
        score=round(score, 1),
        reasons=reasons,
        suggestion=suggestion,
        detail=detail,
    )


# ===================== 胜率追踪（能力验证） =====================
# 目标：记录每日早盘宝选股 + 因子明细 → 回填实际涨跌幅 →
#       按评分因子维度统计胜率，支撑"保留高胜率能力、清理低胜率能力"。

# 因子维度定义（用于按能力分组统计胜率）
FACTOR_GROUPS: list[tuple[str, str, callable]] = [
    ("量比抢筹", "volume_ratio", lambda v: v is not None and v >= 3),
    ("量比活跃", "volume_ratio", lambda v: v is not None and 1.5 <= v < 3),
    ("高开1-5%", "pct_chg", lambda v: v is not None and 1 <= v <= 5),
    ("主力流入", "main_net_inflow", lambda v: v is not None and v > 0),
    ("5日主力流入", "main_net_5d", lambda v: v is not None and v > 0),
    ("5日主力大额", "main_net_5d", lambda v: v is not None and v > 1e4),
    ("5日启动放量", "pct_5d", lambda v: v is not None and v >= 8),
    ("资金吸筹型", "main_net_5d", lambda v: v is not None and v >= 1e4),
    ("中小市值", "total_mv", lambda v: v is not None and 30 <= v <= 150),
    ("20日趋势向上", "pct_20d", lambda v: v is not None and v > 0),
    ("赚钱效应强", "profit_effect", lambda v: v is not None and v >= 1),
]


def _record_morning_picks(refined: list[dict], bid_map: dict) -> None:
    """把本次早盘宝精选结果写入 morning_pick（**按天幂等：当天只保留最后一次的锁定批**）。

    2026-09-11 修正：原实现按 (pick_date, ts_code) **逐行**去重 → 同一天跑两批时，
    两批的**不同股票**各留一行（实况 09:32 预跑 3 只 + 09:33 锁定 3 只 = 库 6 行，而页面
    只显示锁定批 3 只，`picked` 计数与明细不一致）。改为**写前先清当天全部行、整批覆盖**，
    重跑只覆盖不膨胀（DSH 判定当天语义应为幂等）。
    """
    import json

    from sqlalchemy import delete

    from app.core.database import SessionLocal
    from app.models.morning_pick import MorningPick

    if not refined:
        return
    today = dt.date.today().isoformat()
    db = SessionLocal()
    try:
        # 按天幂等：先清掉当天旧批（含当日预跑批），再整批写入本次锁定结果
        db.execute(delete(MorningPick).where(MorningPick.pick_date == today))
        for r in refined:
            bid = bid_map.get(r["symbol"])
            factors = json.dumps(bid.detail if bid else {}, ensure_ascii=False)
            # 三件套止损字段（2026-09-11）：entry=竞价价，SL 按分线（morning=short）。
            # stop_price = entry×(1+SL)；risk_pct=|SL|（供回填 R 倍数/影子报告用）。
            from app.services.three_piece_config import stop_for_strategy

            entry = bid.price if bid else r.get("price")
            sl = stop_for_strategy("morning")
            stop_price = round(entry * (1 + sl), 2) if entry else None
            risk_pct = round(abs(sl) * 100, 2)
            db.add(
                MorningPick(
                    pick_date=today,
                    ts_code=r["ts_code"],
                    symbol=r["symbol"],
                    name=r["name"],
                    close=entry,
                    score=bid.score if bid else None,
                    refine_score=r.get("refine_score"),
                    suggestion=r.get("suggestion", "观察"),
                    direction=r.get("direction", "hold"),
                    factors=factors,
                    entry_price=entry,
                    stop_price=stop_price,
                    risk_pct=risk_pct,
                )
            )
        db.commit()
        logger.info("早盘宝落库 %d 只（%s）", len(refined), today)
    except Exception as exc:  # noqa: BLE001
        logger.warning("早盘宝落库失败: %s", exc)
    finally:
        db.close()


def _backfill_morning() -> None:
    """回填历史早盘宝选股的 1/3/5 日涨跌幅（用 K 线对比收盘价）。"""
    from sqlalchemy import or_, select

    from app.core.database import SessionLocal
    from app.models.kline import KlineDaily
    from app.models.morning_pick import MorningPick

    db = SessionLocal()
    try:
        rows = db.execute(
            select(MorningPick).where(or_(MorningPick.pct_1d.is_(None), MorningPick.pct_3d.is_(None), MorningPick.pct_5d.is_(None))).order_by(MorningPick.pick_date.asc())
        ).scalars().all()
        if not rows:
            return
        today = dt.date.today().isoformat()
        updated = 0
        for p in rows:
            if p.pick_date >= today:
                continue
            krows = (
                db.execute(
                    select(KlineDaily)
                    .where(KlineDaily.ts_code == p.ts_code, KlineDaily.trade_date > p.pick_date)
                    .order_by(KlineDaily.trade_date.asc())
                    .limit(10)
                )
                .scalars()
                .all()
            )
            if not krows:
                continue
            # 基准：优先用当日收盘价（15:00 已统计），否则退回竞价价
            base = p.day_close or p.close or krows[0].pre_close or 0
            if base <= 0:
                continue
            # 复权红线：前向收益一律 Π(1+pct_chg/100) 逐日累乘，禁 close 比值
            # （close 是「前复权快照 + 裸价追加」混合序列，跨除权日造假收益）
            # 附带口径修正：旧版以 `day_close`（当日收盘/竞价基准）为分母，与其余四处
            # 「选股日后第 N 日累计收益」口径不一致；新口径统一以选股日收盘为起点。
            # 🔴 判据守卫（2026-09-14 DSH 立，与 tail/watch 对齐）：**取不到值就不写**。
            # 原为无条件赋值 ⇒ 断网导致 kline 不全时会**把已回填的好数据覆盖成 None**
            # （2026-09-13 实测：evolution_service 因此写坏 09-07 的 104 行）。绝不重演。
            for _n, _attr in ((1, "pct_1d"), (3, "pct_3d"), (5, "pct_5d")):
                _v = forward_return_pct(krows, _n)
                if _v is not None:
                    setattr(p, _attr, _v)
            # max_5d：满 5 个交易日才统计（窗口未满不写，避免系统性低估后不重算）
            if len(krows) >= 5:
                highs = [k.high for k in krows[:5] if k.high]
                if highs:
                    p.max_5d = round((max(highs) / base - 1) * 100, 2)
            updated += 1
        db.commit()
        if updated:
            logger.info("早盘宝历史回填 %d 条", updated)
    except Exception as exc:  # noqa: BLE001
        logger.warning("早盘宝回填失败: %s", exc)
    finally:
        db.close()


def compute_stats(days: int = 60) -> dict:
    """统计近 N 天早盘宝选股胜率 + 按因子维度分组胜率。

    返回：
    - overall: 总胜率/平均收益/样本数
    - by_factor: [{name, samples, win_1d, win_3d, win_5d, avg_1d, avg_3d}] 按能力分组
    - by_suggestion: 按建议分级（重点布局/关注/观察）的胜率
    """
    import json

    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models.morning_pick import MorningPick

    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    db = SessionLocal()
    try:
        rows = db.execute(
            select(MorningPick).where(MorningPick.pick_date >= cutoff, MorningPick.pct_1d.isnot(None))
        ).scalars().all()
    except Exception:  # noqa: BLE001
        rows = []
    finally:
        db.close()

    if not rows:
        return {"samples": 0, "overall": None, "by_factor": [], "by_suggestion": []}

    def _win(vals: list[float | None]) -> float | None:
        vs = [v for v in vals if v is not None]
        if not vs:
            return None
        return round(sum(1 for v in vs if v > 0) / len(vs) * 100, 1)

    def _avg(vals: list[float | None]) -> float | None:
        vs = [v for v in vals if v is not None]
        if not vs:
            return None
        return round(sum(vs) / len(vs), 2)

    p1 = [r.pct_1d for r in rows]
    p3 = [r.pct_3d for r in rows]
    p5 = [r.pct_5d for r in rows]

    overall = {
        "samples": len(rows),
        "win_1d": _win(p1),
        "win_3d": _win(p3),
        "win_5d": _win(p5),
        "avg_1d": _avg(p1),
        "avg_3d": _avg(p3),
        "avg_5d": _avg(p5),
    }

    # 按因子分组（能力维度），并计算"独有贡献"（exclusive）
    # 独有贡献：只命中该因子（不命中其他因子）的样本胜率 —— 判断该能力是否"真补强"
    # 若独有区胜率 ≥ 整体胜率，说明该因子独立有效；否则是搭便车（向下兼容/冗余）
    by_factor = []
    overall_win_3d = overall["win_3d"] or 0

    for fname, fkey, pred in FACTOR_GROUPS:
        sub = []  # 命中该因子
        exclusive = []  # 只命中该因子（独有贡献）
        for r in rows:
            try:
                factors = json.loads(r.factors or "{}")
            except Exception:  # noqa: BLE001
                continue
            # 该因子是否命中
            v = factors.get(fkey)
            hit = pred(v)
            if not hit:
                continue
            sub.append(r)
            # 是否独有（其他因子都不命中）
            is_exclusive = True
            for other_name, other_key, other_pred in FACTOR_GROUPS:
                if other_key == fkey and other_name == fname:
                    continue
                ov = factors.get(other_key)
                if other_pred(ov):
                    is_exclusive = False
                    break
            if is_exclusive:
                exclusive.append(r)

        if len(sub) < 3:
            continue  # 样本太少无统计意义
        by_factor.append(
            {
                "name": fname,
                "key": fkey,
                "samples": len(sub),
                "win_1d": _win([r.pct_1d for r in sub]),
                "win_3d": _win([r.pct_3d for r in sub]),
                "win_5d": _win([r.pct_5d for r in sub]),
                "avg_3d": _avg([r.pct_3d for r in sub]),
                # 独有贡献
                "exclusive_samples": len(exclusive),
                "exclusive_win_3d": _win([r.pct_3d for r in exclusive]),
                "exclusive_win_5d": _win([r.pct_5d for r in exclusive]),
                # 判定：独有区胜率是否 ≥ 整体（真补强 vs 冗余）
                "verdict": _ability_verdict(
                    len(exclusive),
                    _win([r.pct_3d for r in exclusive]),
                    overall_win_3d,
                ),
            }
        )
    by_factor.sort(key=lambda x: -(x["win_3d"] or 0))

    # 按建议分级
    by_suggestion = []
    for sugg in ("重点布局", "关注", "观察"):
        sub = [r for r in rows if r.suggestion == sugg]
        if len(sub) < 2:
            continue
        by_suggestion.append(
            {
                "suggestion": sugg,
                "samples": len(sub),
                "win_1d": _win([r.pct_1d for r in sub]),
                "win_3d": _win([r.pct_3d for r in sub]),
                "win_5d": _win([r.pct_5d for r in sub]),
            }
        )

    # 策略失效监控（滚动窗口胜率）
    monitor = None
    try:
        from app.services.strategy_monitor_service import monitor_strategy

        sorted_rows = sorted(rows, key=lambda r: r.pick_date)
        monitor = monitor_strategy(sorted_rows)
    except Exception as exc:  # noqa: BLE001
        logger.warning("策略失效监控失败: %s", exc)

    return {"samples": len(rows), "overall": overall, "by_factor": by_factor, "by_suggestion": by_suggestion, "monitor": monitor}


def _ability_verdict(exclusive_n: int, exclusive_win: float | None, overall_win: float) -> str:
    """能力判定：独有区胜率 vs 整体胜率。

    - 样本 < 5：数据不足
    - 独有胜率 ≥ 整体 + 5pt：真补强（独立有效）
    - 独有胜率 ≈ 整体（±5pt）：冗余（搭便车）
    - 独有胜率 < 整体 - 5pt：向下兼容（拖累整体）
    """
    if exclusive_n < 5 or exclusive_win is None:
        return "数据不足"
    diff = exclusive_win - overall_win
    if diff >= 5:
        return "真补强"
    if diff <= -5:
        return "向下兼容"
    return "冗余"


def update_day_performance() -> dict:
    """收盘后（15:00）统计当日早盘宝选股表现：当日收盘 vs 竞价参考价。

    写入 morning_pick.day_close / day_pct，返回当日汇总。
    """
    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models.kline import KlineDaily
    from app.models.morning_pick import MorningPick

    today = dt.date.today().isoformat()
    db = SessionLocal()
    try:
        rows = (
            db.execute(select(MorningPick).where(MorningPick.pick_date == today))
            .scalars()
            .all()
        )
        if not rows:
            return _day_summary([])
        updated = 0
        for p in rows:
            if p.day_pct is not None:
                continue  # 已统计
            k = db.execute(
                select(KlineDaily).where(
                    KlineDaily.ts_code == p.ts_code, KlineDaily.trade_date == today
                )
            ).scalar_one_or_none()
            if k is None or not k.close:
                continue
            base = p.close or k.pre_close or 0
            if base <= 0:
                continue
            p.day_close = k.close
            p.day_pct = round((k.close / base - 1) * 100, 2)
            updated += 1
        db.commit()
        if updated:
            logger.info("早盘宝当日表现统计完成：%d 只（%s）", updated, today)
        # 重新读取最新值返回
        rows = db.execute(select(MorningPick).where(MorningPick.pick_date == today)).scalars().all()
        return _day_summary(rows)
    except Exception as exc:  # noqa: BLE001
        logger.warning("早盘宝当日统计失败: %s", exc)
        return _day_summary([])
    finally:
        db.close()


def _day_summary(rows: list) -> dict:
    """当日选股涨幅汇总。"""
    items = []
    for p in rows:
        items.append(
            {
                "symbol": p.symbol,
                "name": p.name,
                "close": p.close,
                "day_close": p.day_close,
                "day_pct": p.day_pct,
                "suggestion": p.suggestion,
            }
        )
    items.sort(key=lambda x: -(x["day_pct"] if x["day_pct"] is not None else -999))
    pcts = [p.day_pct for p in rows if p.day_pct is not None]
    summary = {
        "date": dt.date.today().isoformat(),
        "picked": len(rows),
        "closed": len(pcts),
        "avg_pct": round(sum(pcts) / len(pcts), 2) if pcts else None,
        "win_count": sum(1 for v in pcts if v > 0) if pcts else 0,
        "win_rate": round(sum(1 for v in pcts if v > 0) / len(pcts) * 100, 1) if pcts else None,
        "best": max(pcts) if pcts else None,
        "worst": min(pcts) if pcts else None,
        "items": items,
    }
    return summary
