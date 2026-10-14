"""盘尾宝：收盘前综合选股引擎（不分策略，多维融合）。

设计思路（与早盘宝互补，聚焦"确定性"）：
- 14:30 前后采集全市场盘中快照（腾讯实时：资金/量比/涨幅/换手）
- 快照初选过滤（流动性/涨跌幅/资金面等硬条件）→ 候选池
- 对候选逐一跑六维信号融合（技术/资金/新闻/期货/市场/基本面）+ 趋势共振
- 综合分 = 快照因子分 + 六维信号分 + 趋势共振加成，**严格门槛，宁缺毋滥**
- 通过门槛的股票列出（可能多只，也可能为空）；每日结果落库
- 后续每日自动回填 1/3/5 日涨跌幅，统计实际胜率验证选股能力

评分门槛设计：门槛太高常为空（可用性差），太低无区分度。
默认门槛 70（满分 100），可通过 tail_screen?threshold= 调整。
"""
import datetime as dt
import json
from dataclasses import dataclass

from sqlalchemy import or_, select

from app.collectors.base import retry
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.kline import KlineDaily
from app.models.tail_pick import TailPick
from app.services.forward_return import backward_return_pct, forward_return_pct

logger = get_logger("tail", "calc")

DEFAULT_THRESHOLD = 70.0
MAX_RESULTS = 10

# 数据源健康预检（9-01 尾盘宝空手事故）：全市场快照正常约 5000+ 只，
# 探活返回低于此阈值视为腾讯+新浪双源故障，延迟重试后再进初选。
SPOT_MIN_COUNT = 1000       # 探活健康阈值（只）
SPOT_PROBE_RETRY = 3        # 探活失败重试次数
SPOT_PROBE_INTERVAL = 60    # 每次重试间隔（秒）

# 快照硬过滤：成交额下限（元）、涨停/跌停剔除
# 注意：腾讯快照 turnover/zljlr 单位为「万元」，统一转元比较
AMOUNT_UNIT = 1e4  # 万元 -> 元
MIN_AMOUNT = 5e7  # 5000 万元（大盘蓝筹低换手也纳入，流动性由市值兜底）
MAX_PCT = 8.5  # 快照涨幅上限（避免追高已大涨）
MIN_PCT = -4.0  # 快照跌幅下限（避免接飞刀）

# 尾盘宝"能力维度"（D6①，2026-08-29，仿早盘宝 FACTOR_GROUPS）：
# 每条 (维度名, 因子键, 命中谓词)。选股时对每只候选判定命中维度集合，
# 落库 tail_pick.factors（含 tail_dims），进化中枢按 环境×tail_dim×tail 分组
# 独立进化各维度权重，选股侧按命中维度权重平均加权（+ 板块级 tail 权重）。
# 维度取自尾盘宝自身评分 DNA：主力潜伏/估值/趋势/赚钱效应/换手/六维信号。
TAIL_FACTOR_GROUPS: list[tuple[str, str, object]] = [
    ("主力5日流入", "main_net_5d", lambda v: v is not None and v > 0),
    ("主力5日大额", "main_net_5d", lambda v: v is not None and v >= 1e4),
    ("价值潜伏", "value_latent", lambda v: bool(v)),
    ("低估值", "pe_ttm", lambda v: v is not None and 0 < v < 20),
    ("估值合理", "pe_ttm", lambda v: v is not None and 20 <= v < 40),
    ("当日强势", "pct_chg", lambda v: v is not None and v >= 1),
    ("缩量回调潜伏", "pullback_latent", lambda v: bool(v)),
    ("20日趋势向上", "pct_20d", lambda v: v is not None and v > 0),
    ("赚钱效应强", "profit_effect", lambda v: v is not None and v >= 1),
    ("换手适中", "turnover_rate", lambda v: v is not None and 2 <= v <= 20),
    ("六维买入信号", "direction", lambda v: v == "buy"),
]


@dataclass
class TailCandidate:
    symbol: str
    name: str
    price: float
    pct_chg: float
    snap_score: float
    snap_reasons: list[str]
    detail: dict


def _f(v) -> float | None:
    try:
        if v is None or str(v).strip() in ("", "-", "--"):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


@retry(max_tries=3)
def _fetch_spot() -> list[dict]:
    """全市场实时快照（腾讯主源，新浪兜底；资金字段必需）。"""
    from app.collectors.spot_adapter import fetch_spot

    return fetch_spot(require_fund=True)


def _probe_spot() -> list[dict]:
    """数据源健康预检：探活实时快照源，失败延迟重试（60s×3）。

    全市场快照正常约 5000+ 只；返回空或异常少（< SPOT_MIN_COUNT）说明腾讯+新浪
    双源故障（网络抖动），延迟 SPOT_PROBE_INTERVAL 秒重试 SPOT_PROBE_RETRY 次。
    仍失败返回空列表，调用方据此判定"数据源故障"而非"市场无票"。
    """
    import time

    spot = _fetch_spot()
    if len(spot) >= SPOT_MIN_COUNT:
        return spot
    for attempt in range(1, SPOT_PROBE_RETRY + 1):
        logger.warning(
            "尾盘宝：快照源探活异常（仅 %d 只，基准 %d），第 %d/%d 次 %ds 后重试",
            len(spot), SPOT_MIN_COUNT, attempt, SPOT_PROBE_RETRY, SPOT_PROBE_INTERVAL,
        )
        time.sleep(SPOT_PROBE_INTERVAL)
        spot = _fetch_spot()
        if len(spot) >= SPOT_MIN_COUNT:
            break
    return spot


# 尾盘宝数据源故障告警去重标记（ponytail: 用进程内变量不用文件——告警目的只是
# "当天让人知道"，进程重启后重推一次无害且更简单；若未来要多进程/跨重启去重，
# 再换 DATA_DIR 下的标记文件或 DB 字段）
_tail_source_alerted_date: str | None = None


def _notify_tail_source_down() -> None:
    """尾盘宝数据源故障告警（复用 jobs._notify_agent 多渠道推送）。

    幂等：同一天只告警一次——数据源故障期间 run_tail_screen 会被前端刷新/接口
    重试反复调用，若不拦截会刷屏（PushPlus 有 6h 去重但 Bot 通道无）。
    """
    global _tail_source_alerted_date
    today = dt.date.today().isoformat()
    if _tail_source_alerted_date == today:
        return
    _tail_source_alerted_date = today

    from app.collectors.jobs import _notify_agent

    _notify_agent(
        "⚠ 尾盘宝数据源故障",
        f"今天({today}) 尾盘宝实时快照源探活失败（腾讯+新浪双源），"
        "已延迟重试仍无法获取全市场快照。本次不锁定结果（避免把数据源故障当成市场结论），"
        "网络恢复后可重新生成。请留意数据源状态。",
    )


def _snapshot_score(s: dict) -> TailCandidate | None:
    """快照初选评分（实时因子，满分约 60，用于缩小候选池）。"""
    price = s.get("price")
    pct = s.get("pct_chg")
    amount = s.get("amount")
    if not price or price <= 0:
        return None
    if pct is not None and (pct <= -9.8 or pct >= 9.8):
        return None  # 涨停/跌停剔除
    if pct is not None and pct > MAX_PCT:
        return None  # 涨幅过大，不追高
    if pct is not None and pct < MIN_PCT:
        return None  # 跌幅过深，不接飞刀
    if amount is not None and amount * AMOUNT_UNIT < MIN_AMOUNT:
        return None  # 流动性不足（万元→元）

    score = 0.0
    reasons: list[str] = []

    # 涨幅形态（-4% ~ +8.5%）
    if pct is not None:
        if 0.5 <= pct <= 5:
            score += 12
            reasons.append(f"盘中强势{pct:+.1f}%")
        elif 0 <= pct < 0.5:
            score += 6
            reasons.append(f"平走{pct:+.1f}%")
        elif 5 < pct <= 8.5:
            score += 8
            reasons.append(f"强势{pct:+.1f}%（追高风险）")
        else:
            score -= 4
            reasons.append(f"回调{pct:+.1f}%")

    # 量比（资金活跃度）——缩量不再简单扣分，低吸型为健康信号
    lb = s.get("volume_ratio")
    if lb is not None:
        if 1 <= lb <= 3:
            score += 10
            reasons.append(f"量比{lb:.1f}温和放量")
        elif 3 < lb <= 6:
            score += 8
            reasons.append(f"量比{lb:.1f}放量")
        elif lb > 6:
            score += 4
            reasons.append(f"量比{lb:.1f}过热")
        # lb < 1 缩量：不再扣分（低吸/价值潜伏特征），后续按主力+估值判断

    # 主力资金当日（单位：万元）
    main_in = s.get("main_net_inflow")
    if main_in is not None:
        if main_in >= 30000:  # ≥3亿
            score += 14
            reasons.append(f"主力净流入{main_in/1e4:.2f}亿")
        elif main_in >= 5000:  # ≥5000万
            score += 10
            reasons.append(f"主力净流入{main_in/1e4:.1f}亿")
        elif main_in > 0:
            score += 6
            reasons.append(f"主力净流入{main_in:.0f}万")
        else:
            score -= 6
            reasons.append(f"主力净流出{abs(main_in):.0f}万")

    # 5 日主力（单位：万元）——价值潜伏核心信号：主力持续流入 + 股价回调
    m5 = s.get("main_net_5d")
    if m5 is not None and m5 > 0:
        score += 6
        reasons.append("主力5日持续流入")
        # 主力流入但股价回调 = 低吸/潜伏（洗盘蓄势）
        if pct is not None and pct <= 0 and m5 >= 5000:
            score += 10
            reasons.append(f"主力5日净流入{m5/1e4:.1f}亿，回调潜伏")
        elif m5 >= 1e4:  # ≥1亿
            score += 4
            reasons.append(f"主力5日净流入{m5/1e4:.1f}亿")

    # 中期趋势（20日）——深度回调不扣分，浅回调才加分
    p20 = s.get("pct_20d")
    if p20 is not None and p20 > 0:
        score += 6
        reasons.append(f"20日涨幅{p20:+.1f}%")

    # 换手适中
    hs = s.get("turnover_rate")
    if hs is not None and 2 <= hs <= 20:
        score += 4
        reasons.append(f"换手{hs:.1f}%适中")

    # 估值兜底（低估值白马加分）
    pe = s.get("pe_ttm")
    if pe is not None and pe > 0:
        if pe < 20:
            score += 10
            reasons.append(f"低估值 PE {pe:.1f}")
        elif pe < 40:
            score += 5
            reasons.append(f"估值合理 PE {pe:.1f}")
        elif pe > 100:
            score -= 5
            reasons.append(f"PE {pe:.0f} 偏高")

    # 赚钱效应（轻量版：多周期涨幅）
    p5 = s.get("pct_5d")
    profit_effect = None
    if p5 is not None and p20 is not None:
        if p5 >= 3 and p20 >= 10:
            profit_effect = 1
            score += 8
            reasons.append(f"赚钱效应强（5日{p5:+.1f}% + 20日{p20:+.1f}%）")
        elif p5 > 0 and p20 > 0:
            profit_effect = 0.5
            score += 4
            reasons.append(f"赚钱效应中等")
        elif p20 < -5:
            profit_effect = -1
            score -= 4
            reasons.append(f"亏钱效应（20日{p20:+.1f}%）")
        else:
            profit_effect = 0

    return TailCandidate(
        symbol=s["symbol"],
        name=s["name"],
        price=price,
        pct_chg=pct,
        snap_score=round(score, 1),
        snap_reasons=reasons,
        detail={
            "pe_ttm": s.get("pe_ttm"),
            "main_net_5d": s.get("main_net_5d"),
            "volume_ratio": s.get("volume_ratio"),
            "total_mv": s.get("total_mv"),
            "profit_effect": profit_effect,
            "pct_5d": s.get("pct_5d"),
            "pct_20d": s.get("pct_20d"),
            "turnover_rate": s.get("turnover_rate"),
        },
    )


def _build_upside(c: TailCandidate, is_value_latent: bool, signal: dict, trend_label: str) -> list[str]:
    """生成上涨布局逻辑（为什么明天/未来可能上涨）。

    分两类：
    - 价值潜伏型：主力资金已潜伏 + 低估值 + 回调充分，博价值回归/资金拉升
    - 趋势强势型：资金推动 + 趋势向上，博惯性延续
    """
    upsides: list[str] = []
    m5 = c.detail.get("main_net_5d") if c.detail else None
    pe = c.detail.get("pe_ttm") if c.detail else None

    if is_value_latent:
        upsides.append(f"主力5日净流入 {m5/1e4:.1f} 亿，资金已潜伏，等待启动")
        if pe is not None:
            upsides.append(f"估值仅 PE {pe:.1f} 倍，安全边际充足，下跌空间有限")
        upsides.append("缩量回调说明抛压衰竭，卖盘枯竭后易反弹")
        upsides.append("属于低估值白马，机构配置型资金回流概率大")
    else:
        if m5 is not None and m5 > 0:
            upsides.append(f"主力5日净流入 {m5/1e4:.1f} 亿，资金推动持续")
        if c.pct_chg is not None and c.pct_chg > 0:
            upsides.append(f"当日走强 {c.pct_chg:+.1f}%，动能延续概率大")
        if trend_label and ("主升" in trend_label or "多头" in trend_label or "共振" in trend_label):
            upsides.append(f"趋势 {trend_label}，方向确认")

    if signal.get("direction") == "buy":
        upsides.append("六维信号买入，多维度共振向上")
    if signal.get("confidence") in ("强", "中"):
        upsides.append(f"信号置信度{signal['confidence']}，可靠性较高")

    return upsides[:5]


def _fuse_score(c: TailCandidate, card: dict | None) -> dict | None:
    """综合评分：快照分 + 六维信号 + 趋势共振。

    满分 100 = 快照 60 分内 + 六维信号 30 分内 + 趋势共振 10 分。
    返回 None 表示方向偏空，直接淘汰。
    """
    if card is None:
        return None
    signal = card.get("signal", {})
    if signal.get("direction") == "sell":
        return None
    s_score = signal.get("score", 0)  # -100 ~ 100

    # 六维信号映射：-100~100 → 0~30
    mapped = max(0, (s_score + 100) / 200 * 30)

    # 趋势共振
    resonance = card.get("trend", {}).get("resonance", {})
    level = resonance.get("level", 3) if isinstance(resonance, dict) else 3
    trend_label = resonance.get("label", "") if isinstance(resonance, dict) else ""
    trend_pts = max(0, (level - 2) * 3.5)  # 等级3→3.5, 4→7, 5→10.5，封顶 10
    trend_pts = min(trend_pts, 10)

    # 置信度加成
    conf = {"强": 2.0, "中": 1.0}.get(signal.get("confidence", ""), 0)

    total = c.snap_score + mapped + trend_pts + conf

    # 价值潜伏型加成：低估值 + 主力持续流入 + 缩量回调（对标蓝筹低吸逻辑）
    # 通过六维信号的 fundamental 维度识别基本面质量（ROE/毛利率），
    # 对"超跌 + 主力潜伏 + 低估值"股票补强，避免被技术面 RSI 超跌拖累。
    value_bonus = 0.0
    value_reasons: list[str] = []
    dims = signal.get("dims", [])
    fundamental = None
    for d in dims if isinstance(dims, list) else []:
        if isinstance(d, dict) and d.get("dim") == "fundamental":
            fundamental = d
            break
    if fundamental is not None and isinstance(fundamental, dict):
        fscore = fundamental.get("score", 0)
        if fscore > 0:
            value_bonus += 5
            value_reasons.append(f"基本面稳健（+{fscore}分）")

    # 价值潜伏型独立识别：主力5日流入≥1亿 + 低估值 + 缩量回调
    # 这类股票不依赖当日涨跌，走"资金潜伏 + 价值回归"逻辑，额外大幅加分
    is_value_latent = False
    pe = c.detail.get("pe_ttm") if c.detail else None
    m5_val = c.detail.get("main_net_5d") if c.detail else None
    lb_val = c.detail.get("volume_ratio") if c.detail else None
    if (
        m5_val is not None
        and m5_val >= 1e4
        and pe is not None
        and 0 < pe < 20
        and c.pct_chg is not None
        and c.pct_chg <= 0
    ):
        is_value_latent = True
        value_bonus += 40
        value_reasons.append("价值潜伏：主力5日净流入超1亿 + 低估值PE + 缩量回调")

    total += value_bonus

    # 综合理由
    reasons = list(c.snap_reasons)
    dir_label = {"buy": "六维买入信号", "hold": "六维观望"}.get(signal.get("direction"), "")
    if dir_label:
        reasons.append(f"{dir_label}（{s_score:+.1f}分）")
    if trend_label:
        reasons.append(f"趋势共振：{trend_label}")
    if signal.get("confidence") in ("强", "中"):
        reasons.append(f"置信度：{signal['confidence']}")
    for vr in value_reasons:
        reasons.append(vr)

    # 上涨逻辑分析（为什么明天/未来可能上涨布局）
    upside_reasons = _build_upside(c, is_value_latent, signal, trend_label)

    # 能力维度因子快照（D6①）：供 tail_dim 独立进化判定维度 + 落库重建
    factors = {
        "pe_ttm": c.detail.get("pe_ttm") if c.detail else None,
        "main_net_5d": c.detail.get("main_net_5d") if c.detail else None,
        "volume_ratio": c.detail.get("volume_ratio") if c.detail else None,
        "pct_5d": c.detail.get("pct_5d") if c.detail else None,
        "pct_20d": c.detail.get("pct_20d") if c.detail else None,
        "turnover_rate": c.detail.get("turnover_rate") if c.detail else None,
        "profit_effect": c.detail.get("profit_effect") if c.detail else None,
        "pct_chg": c.pct_chg,
        "value_latent": is_value_latent,
        "pullback_latent": bool(m5_val is not None and m5_val > 0 and (c.pct_chg or 0) <= 0),
        "direction": signal.get("direction", "hold"),
    }

    return {
        "symbol": c.symbol,
        "ts_code": card.get("ts_code", ""),
        "name": c.name,
        "price": c.price,
        "pct_chg": c.pct_chg,
        "snap_score": c.snap_score,
        "signal_score": round(s_score, 1),
        "composite_score": round(min(total, 100), 1),
        "direction": signal.get("direction", "hold"),
        "confidence": signal.get("confidence", ""),
        "trend_label": trend_label,
        "reasons": reasons[:8],
        "entry": card.get("levels", {}).get("entry", []),
        "stop": card.get("levels", {}).get("stop"),
        "is_value_latent": is_value_latent,
        "upside_reasons": upside_reasons,
        "factors": factors,
    }


def _apply_tail_dim_weights(items: list[dict], env: str = "") -> list[dict]:
    """尾盘宝按"能力维度×板块"独立进化加权（D6①，2026-08-29，仿早盘宝 morning_dim）。

    每只候选：命中能力维度（item["tail_dims"]）的各 tail_dim:<维度> 权重取平均，再乘
    板块级 tail 权重（L1 板块级，回退链到 L2 总兜底）——高胜率维度(强化>1)/板块加分、
    低胜率维度(观察<1)/板块收敛。无命中维度用 tail 整体权重兜底（独立功能不整组清空，
    兜底不低于 1.0）。
    """
    from app.services.master_strategy_service import get_strategy_weight
    from app.services.market_environment_service import get_market_environment

    if not items:
        return items
    try:
        if not env:
            env = get_market_environment().get("env", "全部")
    except Exception:  # noqa: BLE001
        env = "全部"

    for it in items:
        bd = str(it.get("board") or "全部")
        w_board = get_strategy_weight(environment=env, strategy_type="tail", board=bd)
        dims = list((it.get("tail_dims") or {}).keys())
        if not dims:
            w = max(w_board, 1.0)  # 独立功能：整体淘汰判罚不整组清空
            it["weight"] = w
        else:
            dim_ws = [
                get_strategy_weight(environment=env, strategy_type=f"tail_dim:{d}")
                for d in dims
            ]
            w_dim = round(sum(dim_ws) / len(dim_ws), 2)
            w = round(w_board * w_dim, 2)
            it["weight"] = w
            it["tail_dims"] = dims
        if it.get("composite_score") is not None:
            it["composite_score"] = round(float(it["composite_score"]) * it["weight"], 1)
    items.sort(key=lambda x: -(x.get("composite_score") or 0))
    return items


def _tail_cache_path(today: str):
    """盘尾宝当日结果文件（锁定：14:30 选出的结果当天不变）。"""
    from app.core.config import DATA_DIR

    d = DATA_DIR / "tail"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"tail_{today}.json"


def _load_locked_result(today: str):
    """读当日已锁定的盘尾宝结果；无则 None。"""
    import json

    p = _tail_cache_path(today)
    try:
        if p.exists():
            with p.open("r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as exc:  # noqa: BLE001
        logger.warning("盘尾宝锁定结果读取失败: %s", exc)
    return None


def _save_locked_result(today: str, result: dict) -> None:
    """落盘当日盘尾宝结果（锁定：尾盘选出的股票当天不变）。

    空结果不落锁（数据源正常但筛选后 0 只）：宁缺毋滥下"今天没票"是合理结论，
    若落锁则 _load_locked_result 命中空手、当天后续无法重新生成（9-04 空手锁死事故）。
    数据源故障态（data_source_error）在调用前已 return，不经过此函数。
    """
    import json

    if not result.get("results"):
        logger.info("盘尾宝：%s 空结果设计行为，不落锁（当天可重新生成）", today)
        return
    try:
        p = _tail_cache_path(today)
        p.write_text(json.dumps(result, ensure_ascii=False, default=str), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        logger.warning("盘尾宝锁定结果落盘失败: %s", exc)


def _apply_tail_tighten(fused_list: list[dict], limit: int, intensity_info: dict | None) -> tuple[list[dict], dict | None]:
    """尾盘宝情绪强度三档收紧（任务17，2026-09-03 老大拍板）。

    强度不可得（None）→ 放行（情绪故障不阻断选股）。返回 (results, tighten 或 None)。
    ≥40 正常照常；<40 软收紧限 ≤5；<25 中收紧砍半(≤3)+门槛提 75；<15 硬收紧不选股。
    """
    from app.services.emotion_service import INTENSITY_HARD, INTENSITY_MID, INTENSITY_SOFT

    if not intensity_info:
        return fused_list[: min(limit, MAX_RESULTS)], None
    iv = intensity_info["intensity"]
    if iv >= INTENSITY_SOFT:
        return fused_list[: min(limit, MAX_RESULTS)], None
    if iv >= INTENSITY_MID:
        res = fused_list[: min(5, limit, MAX_RESULTS)]
        return res, {"level": "soft", "intensity": iv, "reason": f"情绪强度偏弱（{iv}分），限数量 ≤5"}
    if iv >= INTENSITY_HARD:
        # 中收紧：砍半（≤3）+ 仅高评分（门槛 70→75，基于加权后 composite_score）
        res = [r for r in fused_list if (r.get("composite_score") or 0) >= 75][: min(3, limit, MAX_RESULTS)]
        return res, {"level": "mid", "intensity": iv, "reason": f"情绪退潮确认（{iv}分），砍半+仅高评分"}
    return [], {"level": "hard", "intensity": iv, "reason": f"情绪冰点（{iv}分），不选股（同早盘宝）"}


def run_tail_screen(limit: int = MAX_RESULTS, threshold: float = DEFAULT_THRESHOLD) -> dict:
    """运行盘尾宝综合选股：快照初选 → 六维融合 → 门槛过滤 → 落库。

    有合格股票就列出（≤ limit 只），没有则 results 为空数组。
    核心语义（当天锁定）：14:30 第一次生成后结果落盘锁定，之后任何调用（含盘中/盘后刷新）
    都返回锁定结果，不随数据变化重新选股 —— 保证尾盘选股确定性，胜率判定基于固定结果。

    保护（防误导数据）：
    1. 非交易日：返回空（不采集不入库）
    2. 交易日但 14:30 生成时间前：盘中早段数据不代表尾盘，返回 pending
    """
    from app.utils.trade_calendar import is_trade_day

    today = dt.date.today().isoformat()
    now = dt.datetime.now().time()
    if not is_trade_day(today):
        logger.info("盘尾宝：%s 非交易日，跳过选股", today)
        return {
            "date": today,
            "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "is_trade_day": False,
            "horizon": {"key": "short_mid", "label": "短线/波段", "advice": "尾盘综合选股适配短线/波段（3-15日）：次日有资金确认可短线，趋势保持可升级波段持有，破止损离场。"},
            "scanned": 0,
            "candidates": 0,
            "threshold": threshold,
            "results": [],
            "stats": None,
            "emotion": None,
        }
    if now < dt.time(14, 30):
        logger.info("盘尾宝：%s 未到生成时间（%s < 14:30），不生成数据", today, now.strftime("%H:%M"))
        return {
            "date": today,
            "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "is_trade_day": True,
            "status": "pending",
            "available_time": "14:30",
            "horizon": {"key": "short_mid", "label": "短线/波段", "advice": "尾盘综合选股适配短线/波段（3-15日）：次日有资金确认可短线，趋势保持可升级波段持有，破止损离场。"},
            "scanned": 0,
            "candidates": 0,
            "threshold": threshold,
            "results": [],
            "stats": None,
            "emotion": None,
        }

    # 当天锁定：当日结果已生成 → 直接返回锁定结果（不重新选股）
    locked = _load_locked_result(today)
    if locked is not None:
        logger.info("盘尾宝：%s 已锁定尾盘结果（%d 只），直接返回", today, len(locked.get("results") or []))
        return locked

    from app.services.refine_service import resolve_ts_code
    from app.services.signal_service import get_signal

    spot = _probe_spot()
    logger.info("盘尾宝综合选股：采集 %d 只快照", len(spot))

    if not spot:
        # 重试后仍空 = 数据源故障（非"市场无票"）：推告警且不落盘锁定，
        # 让网络恢复后当天仍可重新生成（区别于宁缺毋滥的"市场空手"结论）。
        _notify_tail_source_down()
        return {
            "date": today,
            "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "is_trade_day": True,
            "status": "data_source_error",
            "horizon": {"key": "short_mid", "label": "短线/波段", "advice": "尾盘综合选股适配短线/波段（3-15日）：次日有资金确认可短线，趋势保持可升级波段持有，破止损离场。"},
            "scanned": 0,
            "candidates": 0,
            "threshold": threshold,
            "results": [],
            "stats": None,
            "emotion": None,
        }

    # 0. 次新股过滤（上市初期无涨跌停限制，波动异常不可靠）
    from app.utils.listing import new_stock_symbols

    new_stocks = new_stock_symbols(60)
    spot = [s for s in spot if s["symbol"] not in new_stocks]
    logger.info("盘尾宝：剔除次新股 %d 只", len(new_stocks))

    # 1. 快照初选（硬过滤 + 评分）
    candidates: list[TailCandidate] = []
    for s in spot:
        c = _snapshot_score(s)
        if c:
            candidates.append(c)

    # 2. 快照分排序取前 80（防性能），逐一六维融合
    candidates.sort(key=lambda x: x.snap_score, reverse=True)
    top_cands = candidates[:80]
    logger.info("盘尾宝：快照初选 %d 只，进入六维融合", len(top_cands))

    fused_list = []
    for c in top_cands:
        try:
            ts_code = resolve_ts_code(c.symbol)
            if ts_code is None:
                continue
            card = get_signal(ts_code, horizon="short_mid")  # 尾盘宝=短线/波段 → 2×ATR 分档止损（D8④）
        except Exception as exc:  # noqa: BLE001
            logger.warning("盘尾宝融合 %s 失败: %s", c.symbol, exc)
            continue
        r = _fuse_score(c, card)
        if r:
            fused_list.append(r)

    # 3. 门槛过滤 + 排序（宁缺毋滥：70 硬门槛先行，保证质量）
    fused_list = [r for r in fused_list if r["composite_score"] >= threshold]
    fused_list.sort(key=lambda x: x["composite_score"], reverse=True)

    # 三件套接入③：方向过滤影子（融合后、tail_dim 加权/收紧之前；默认不改对外输出）。
    try:
        from app.services.shadow_service import apply_direction_shadow, switch_output
        from app.services.three_piece_config import DIR_FILTER_ACTIVE

        kept = apply_direction_shadow("tail", fused_list, "composite_score")
        if DIR_FILTER_ACTIVE:
            fused_list = switch_output(kept, "composite_score")
    except Exception as exc:  # noqa: BLE001
        logger.warning("盘尾宝方向过滤影子失败（放行）: %s", exc)

    # 3b. 能力维度独立进化加权（D6①，2026-08-29，仿早盘宝 morning_dim）：
    #     每只按命中的 tail_dim 维度权重平均 × 板块级 tail 权重；无命中维度用整体权重兜底。
    #     尾盘宝是独立功能（保证买入后未来稳定上涨的短线/超短线策略），不因 master 对 tail 的
    #     整体淘汰判罚(<0.5)而整组消失——allow_elimination=False 兜底，与早盘宝一致。
    try:
        from app.models.board import StockBoard

        from app.core.database import SessionLocal as _SL

        _db = _SL()
        try:
            bmap = {r.symbol: r.board for r in _db.query(StockBoard).all()}
        finally:
            _db.close()
        for r in fused_list:
            r["board"] = bmap.get(str(r.get("symbol", ""))[:6], "全部")
            # 判定命中能力维度（落库 + 进化记录用）
            dims: dict[str, int] = {}
            fac = r.get("factors") or {}
            for fname, fkey, pred in TAIL_FACTOR_GROUPS:
                try:
                    if pred(fac.get(fkey)):
                        dims[fname] = 1
                except Exception:  # noqa: BLE001
                    continue
            r["tail_dims"] = dims
            if r.get("factors") is not None:
                r["factors"]["tail_dims"] = dims

        before = len(fused_list)
        fused_list = _apply_tail_dim_weights(fused_list, env="")
        if not fused_list and before:
            logger.info("盘尾宝：tail 策略权重 <0.5 被中枢淘汰，今日无结果（宁缺毋滥）")
        elif fused_list:
            logger.info("盘尾宝：应用 tail 维度/板块进化权重（%d 只）", len(fused_list))
    except Exception as exc:  # noqa: BLE001
        logger.warning("盘尾宝进化权重失败: %s", exc)

    # 3c. 情绪强度计三档收紧（任务17，2026-09-03）：退潮日按盘中实时强度分档收紧
    intensity_info = None
    try:
        from app.services.emotion_service import calc_emotion_intensity

        intensity_info = calc_emotion_intensity(live=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning("情绪强度计计算失败（放行）: %s", exc)
    results, tighten = _apply_tail_tighten(fused_list, limit, intensity_info)
    if tighten and tighten["level"] == "hard":
        logger.info("盘尾宝：情绪强度 %s 冰点，硬收紧不选股（宁缺毋滥）", tighten["intensity"])

    # 4. 落库记录（供后续胜率统计）
    _record_picks(results)
    # 4b. 止损纪律：自动创建跌破止损预警规则
    try:
        from app.services.stop_loss_service import auto_create_stop_rules

        auto_create_stop_rules(results, source="tail", trail_type="chandelier")  # D8④ 吊灯移动止损
    except Exception as exc:  # noqa: BLE001
        logger.warning("止损规则创建失败: %s", exc)
    # 5. 回填历史结果（更新历史选股的 1/3/5 日涨跌幅）
    _backfill_results()

    # 6. 胜率统计
    stats = compute_stats()

    # 7. 市场情绪周期（择时闸门）+ 赚钱效应闸门（仅当日数据判断）
    emotion = None
    gate = None
    try:
        from app.services.emotion_service import calc_emotion
        from app.services.money_effect_gate import get_market_gate

        emotion = calc_emotion()
        gate = get_market_gate()  # 当日数据未产生时返回 pending，不用旧数据判断
    except Exception as exc:  # noqa: BLE001
        logger.warning("情绪计算失败: %s", exc)

    # 8. 仓位建议（凯利公式 + 情绪调节 + 波动率目标 D8③）
    position = None
    try:
        from app.services.position_service import suggest_position

        # 市场 20 日已实现波动率（D8③：波动大 → 仓位自动收敛，亏钱轻仓）
        market_vol = None
        try:
            from app.services.market_environment_service import get_market_environment

            market_vol = get_market_environment().get("realized_vol")
        except Exception as exc2:  # noqa: BLE001
            logger.warning("市场波动率获取失败（跳过波动率目标）: %s", exc2)

        win_3d = stats.get("win_3d")
        position = suggest_position(
            win_rate=(win_3d / 100) if win_3d is not None else None,
            avg_win=stats.get("avg_win_3d"),
            avg_loss=stats.get("avg_loss_3d"),
            samples=stats.get("samples", 0),
            emotion_score=emotion.get("emotion_score") if emotion else None,
            emotion_phase=emotion.get("emotion_phase") if emotion else None,
            market_vol=market_vol,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("仓位建议失败: %s", exc)

    result = {
        "date": dt.date.today().isoformat(),
        "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "horizon": {"key": "short_mid", "label": "短线/波段", "advice": "尾盘综合选股适配短线/波段（3-15日）：次日有资金确认可短线，趋势保持可升级波段持有，破止损离场。"},
        "scanned": len(spot),
        "candidates": len(top_cands),
        "threshold": threshold,
        "results": results,
        "stats": stats,
        "emotion": emotion,
        "gate": gate,
        "position": position,
        "emotion_intensity": intensity_info,
        "tighten": tighten,
    }
    # 硬收紧：标记为情绪拦截态（对齐早盘宝 emotion_blocked）
    if tighten and tighten["level"] == "hard":
        result["status"] = "emotion_blocked"
    # 当天锁定：首次生成即落盘，当天后续调用返回同一结果（不随数据更新重新选股）
    _save_locked_result(result["date"], result)
    if results:
        logger.info("盘尾宝：%s 生成 %d 只并锁定尾盘结果", result["date"], len(results))
    return result


def _record_picks(results: list[dict]) -> None:
    """把本次选股结果写入 tail_pick（幂等，同日期同代码只写一次）。"""
    if not results:
        return
    today = dt.date.today().isoformat()
    db = SessionLocal()
    try:
        for r in results:
            exists = db.execute(
                select(TailPick).where(TailPick.pick_date == today, TailPick.ts_code == r["ts_code"])
            ).scalar_one_or_none()
            if exists:
                continue
            # 三件套止损字段（2026-09-11）：entry=选股日快照价，SL 按分线（tail=short_mid→mid）。
            from app.services.three_piece_config import stop_for_strategy

            entry = r["price"]
            sl = stop_for_strategy("tail")
            stop_price = round(entry * (1 + sl), 2) if entry else None
            risk_pct = round(abs(sl) * 100, 2)
            db.add(
                TailPick(
                    pick_date=today,
                    ts_code=r["ts_code"],
                    symbol=r["symbol"],
                    name=r["name"],
                    close=entry,
                    score=r["composite_score"],
                    direction=r["direction"],
                    confidence=r["confidence"],
                    reasons=json.dumps(r["reasons"], ensure_ascii=False),
                    factors=json.dumps(r.get("factors") or {}, ensure_ascii=False),
                    entry_price=entry,
                    stop_price=stop_price,
                    risk_pct=risk_pct,
                )
            )
        db.commit()
        logger.info("盘尾宝落库 %d 只（%s）", len(results), today)
    except Exception as exc:  # noqa: BLE001
        logger.warning("盘尾宝落库失败: %s", exc)
    finally:
        db.close()


def _backfill_results() -> None:
    """回填历史选股的后续涨跌幅（用最新 K 线对比收盘价）。"""
    db = SessionLocal()
    try:
        rows = db.execute(
            select(TailPick).where(or_(TailPick.pct_1d.is_(None), TailPick.pct_3d.is_(None), TailPick.pct_5d.is_(None))).order_by(TailPick.pick_date.asc())
        ).scalars().all()
        if not rows:
            return
        today = dt.date.today().isoformat()
        updated = 0
        for p in rows:
            if p.pick_date >= today:
                continue  # 当日选股尚无后续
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
            # 基准：优先选股日收盘价（口径与其他板块一致），否则退回落库快照价
            base = p.close
            sel_row = (
                db.execute(
                    select(KlineDaily.close)
                    .where(KlineDaily.ts_code == p.ts_code, KlineDaily.trade_date == p.pick_date)
                ).scalar_one_or_none()
            )
            if sel_row:
                base = sel_row
            base = base or krows[0].pre_close or 0
            if base <= 0:
                continue
            # 复权红线（9-11 决定 · 派单 2150）：前向收益一律 Π(1+pct_chg/100) 逐日累乘，
            # 禁用跨除权日的 close 端点比值（krows 已从选股日次日起 ⇒ 基准 = 选股日收盘）
            for _n, _attr in ((1, "pct_1d"), (3, "pct_3d"), (5, "pct_5d")):
                _v = forward_return_pct(krows, _n)
                if _v is not None:  # None = 窗口未满/数据缺失 ⇒ 与原语义一致，不写库
                    setattr(p, _attr, _v)
            # 5 日内最大涨幅（止盈潜力）：满 5 个交易日才统计
            if len(krows) >= 5:
                highs = [k.high for k in krows[:5] if k.high]
                if highs:
                    p.max_5d = round((max(highs) / base - 1) * 100, 2)
            updated += 1
        db.commit()
        if updated:
            logger.info("盘尾宝历史回填 %d 条", updated)
    except Exception as exc:  # noqa: BLE001
        logger.warning("盘尾宝回填失败: %s", exc)
    finally:
        db.close()


def compute_stats(days: int = 30) -> dict:
    """统计近 N 天盘尾宝选股的实际胜率（验证选股能力）。

    - count: 已回填的样本数
    - win_1d/3d/5d: 次日/3日/5日上涨比例（收盘价 > 选股日收盘价）
    - avg_1d/3d/5d: 平均涨跌幅
    - max_5d_avg: 5日内最大涨幅均值（止盈潜力）
    - by_score: 按综合分档的胜率（高分档是否更准）
    """
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    db = SessionLocal()
    try:
        rows = (
            db.execute(
                select(TailPick).where(TailPick.pick_date >= cutoff, TailPick.pct_1d.isnot(None))
            )
            .scalars()
            .all()
        )
    except Exception:  # noqa: BLE001
        rows = []
    finally:
        db.close()

    if not rows:
        return {
            "samples": 0,
            "win_1d": None,
            "win_3d": None,
            "win_5d": None,
            "avg_1d": None,
            "avg_3d": None,
            "avg_5d": None,
            "max_5d_avg": None,
            "by_score": [],
        }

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

    def _avg_win_loss(vals: list[float | None]) -> tuple[float | None, float | None]:
        """平均盈利 / 平均亏损（盈亏比计算用）。"""
        wins = [v for v in vals if v is not None and v > 0]
        losses = [v for v in vals if v is not None and v < 0]
        avg_win = round(sum(wins) / len(wins), 2) if wins else None
        avg_loss = round(abs(sum(losses) / len(losses)), 2) if losses else None
        return avg_win, avg_loss

    p1 = [r.pct_1d for r in rows]
    p3 = [r.pct_3d for r in rows]
    p5 = [r.pct_5d for r in rows]
    m5 = [r.max_5d for r in rows if r.max_5d is not None]

    # 3日口径的盈亏比（用于仓位建议）
    avg_win_3d, avg_loss_3d = _avg_win_loss(p3)

    # 按综合分档
    bands = [("≥80", lambda s: s >= 80), ("70-79", lambda s: 70 <= s < 80)]
    by_score = []
    for label, pred in bands:
        sub = [r for r in rows if pred(r.score or 0)]
        if not sub:
            continue
        by_score.append(
            {
                "band": label,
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

    return {
        "samples": len(rows),
        "win_1d": _win(p1),
        "win_3d": _win(p3),
        "win_5d": _win(p5),
        "avg_1d": _avg(p1),
        "avg_3d": _avg(p3),
        "avg_5d": _avg(p5),
        "max_5d_avg": round(sum(m5) / len(m5), 2) if m5 else None,
        "avg_win_3d": avg_win_3d,
        "avg_loss_3d": avg_loss_3d,
        "by_score": by_score,
        "monitor": monitor,
    }


# ==================== 历史收盘补生成（服务掉线兜底） ====================


def run_tail_screen_history(date: str, limit: int = MAX_RESULTS, threshold: float = DEFAULT_THRESHOLD) -> dict:
    """按历史日期收盘 K 线补生成盘尾宝（服务掉线错过 14:30 时的兜底）。

    背景与语义（A股 T+1，胜率从次日开始验证）：
    - 盘尾宝 14:30 实时选股依赖当日盘中快照；若当天服务未运行，快照丢失。
    - 但收盘 K 线事后可得 —— 用当日收盘价/涨幅/量比/多周期涨幅重建快照字段，
      跑同一套初选+六维融合+门槛管线，结果落盘为 tail_{date}.json 锁定文件。
    - 因胜率验证从选股日之后（T+1）开始，用收盘数据补生成不影响胜率统计口径，
      且让"错过当天推送也能回看当日候选"成为可能。

    门槛纪律（宁缺毋滥）：与实时版本同样执行 70 分硬门槛 —— 收盘补生成缺
    主力资金/换手等实时字段导致快照分偏低，若过不了 70 门槛则 results 为空，
    前端显示"无符合标准的个股"（不降低门槛迁就）。
    返回结构带 is_backfill=True 标注（前端显示"盘后补生成"）。
    """
    from app.utils.trade_calendar import is_trade_day

    if not is_trade_day(date):
        logger.info("盘尾宝补生成：%s 非交易日，跳过", date)
        return {
            "date": date, "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "is_trade_day": False, "is_backfill": True,
            "horizon": {"key": "short_mid", "label": "短线/波段", "advice": "尾盘综合选股适配短线/波段（3-15日）：次日有资金确认可短线，趋势保持可升级波段持有，破止损离场。"},
            "scanned": 0, "candidates": 0, "threshold": threshold,
            "results": [], "stats": None, "emotion": None, "gate": None, "position": None,
        }

    # 已锁定则直接返回（幂等）
    locked = _load_locked_result(date)
    if locked is not None:
        return locked

    from app.services.refine_service import resolve_ts_code
    from app.services.signal_service import get_signal

    # 1. 用当日收盘 K 线重建快照（全市场当日有 K 线的股票）
    db = SessionLocal()
    try:
        rows = db.execute(
            select(KlineDaily)
            .where(KlineDaily.trade_date == date)
            .order_by(KlineDaily.amount.desc())
        ).scalars().all()
        # 前 120 日 K 线（算 5/20 日涨幅与量比）
        start = (dt.date.fromisoformat(date) - dt.timedelta(days=240)).isoformat()
        hist = db.execute(
            select(KlineDaily)
            .where(KlineDaily.trade_date >= start, KlineDaily.trade_date < date)
        ).scalars().all()
    finally:
        db.close()

    hist_by_code: dict[str, list] = {}
    for r in hist:
        hist_by_code.setdefault(r.ts_code, []).append(r)
    for k in hist_by_code:
        hist_by_code[k].sort(key=lambda x: x.trade_date)

    spot: list[dict] = []
    for r in rows:
        h = hist_by_code.get(r.ts_code, [])
        pct_5d = pct_20d = None
        vol_ratio = None
        if h:
            closes = [x.close for x in h if x.close]
            if len(closes) >= 6:
                avg5 = sum(closes[-5:]) / 5
                if avg5 > 0:
                    vol_ratio = round((r.vol or 0) / avg5, 2)
            # 5/20 日涨幅：一律走「日收益累乘」（派单 20260925-1746 §二），照抄本文件
            # `L886-892` 的既有范式（`forward_return` 家族），禁跨除权日 close 端点比值。
            # 这里是**回溯**口径：`h` 只含 `date` **之前**的 K 线（L1054 `trade_date < date`），
            # 故须把当日 `r` 接在尾部 ⇒ `h + [r]` 以基准日为最后一条（`backward_return_pct` 契约），
            # 取末 5/20 条 = 原式 `closes[-5]`/`closes[-20]` → `r.close` 的**同一段数**。
            if len(closes) >= 6:
                pct_5d = backward_return_pct(h + [r], 5)
            if len(closes) >= 21:
                pct_20d = backward_return_pct(h + [r], 20)
        pe_ttm = None
        try:
            from app.models.enhance import ValuationDaily

            db2 = SessionLocal()
            try:
                v = db2.execute(
                    select(ValuationDaily).where(ValuationDaily.ts_code == r.ts_code).order_by(ValuationDaily.trade_date.desc()).limit(1)
                ).scalar_one_or_none()
                if v is not None and v.pe_ttm:
                    pe_ttm = float(v.pe_ttm)
            finally:
                db2.close()
        except Exception:  # noqa: BLE001
            pass
        spot.append(
            {
                "symbol": r.ts_code.split(".")[0],
                "ts_code": r.ts_code,
                "name": "",
                "price": r.close,
                "pct_chg": r.pct_chg,
                "amount": (r.amount or 0) / AMOUNT_UNIT,  # 元→万元（与快照口径一致）
                "volume_ratio": vol_ratio,
                "turnover_rate": None,
                "pe_ttm": pe_ttm,
                "pct_5d": pct_5d,
                "pct_20d": pct_20d,
                "main_net_inflow": None,
                "main_net_5d": None,
            }
        )
    logger.info("盘尾宝补生成：%s 收盘快照 %d 只", date, len(spot))

    # 2. 名称补齐
    try:
        from app.models.stock import StockBasic

        db3 = SessionLocal()
        try:
            for row in db3.execute(select(StockBasic.ts_code, StockBasic.name)).all():
                for s in spot:
                    if s["ts_code"] == row[0]:
                        s["name"] = row[1] or ""
                        break
        finally:
            db3.close()
    except Exception:  # noqa: BLE001
        pass

    # 3. 复用同一管线：快照初选 → 六维融合 → 门槛 → 落盘锁定
    candidates: list[TailCandidate] = []
    for s in spot:
        c = _snapshot_score(s)
        if c:
            candidates.append(c)
    candidates.sort(key=lambda x: x.snap_score, reverse=True)
    top_cands = candidates[:80]

    fused_list = []
    for c in top_cands:
        try:
            ts_code = resolve_ts_code(c.symbol)
            if ts_code is None:
                continue
            # 前视偏差修复：历史补生成禁用 get_signal（其读当前最新指标/新闻/财务 = 未来数据，
            # 会污染历史胜率统计）。用降级 card（六维信号置中性），只用当日收盘重建的因子。
            card = {
                "signal": {"direction": "hold", "score": 0, "confidence": ""},
                "trend": {"resonance": {"level": 3, "label": ""}},
            }
        except Exception as exc:  # noqa: BLE001
            logger.warning("盘尾宝补生成融合 %s 失败: %s", c.symbol, exc)
            continue
        r = _fuse_score(c, card)
        if r:
            fused_list.append(r)

    fused_list = [r for r in fused_list if r["composite_score"] >= threshold]
    fused_list.sort(key=lambda x: x["composite_score"], reverse=True)
    results = fused_list[: min(limit, MAX_RESULTS)]

    stats = compute_stats()

    result = {
        "date": date,
        "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "is_backfill": True,
        "horizon": {"key": "short_mid", "label": "短线/波段", "advice": "尾盘综合选股适配短线/波段（3-15日）：次日有资金确认可短线，趋势保持可升级波段持有，破止损离场。"},
        "scanned": len(spot),
        "candidates": len(top_cands),
        "threshold": threshold,
        "results": results,
        "stats": stats,
        "emotion": None,
        "gate": None,
        "position": None,
    }
    _save_locked_result(date, result)
    logger.info("盘尾宝补生成：%s 生成 %d 只（盘后收盘数据）", date, len(results))
    return result
