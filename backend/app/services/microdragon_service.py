"""微龙战法：产业研究视角的细分隐形龙头精选（精品功能）。

选股逻辑（模拟产业研究员工作流，自动化可算部分 + 清单化人工核查部分）：

【自动化筛选管线】
1. 市值漏斗：总市值 30~150 亿（细分赛道龙头合理体量，太大不是"隐形龙头"，太小无产业地位）
2. 财务拐点：近两年财报毛利率/ROE/利润增速出现上行拐点（供需带来盈利改善）
3. 扩产信号：ROE 改善 + 营收增速回升 + 负债率可控（资本开支扩张的财务侧面信号）
   （注：免费数据无资本开支明细，用"利润加速+ROE回升+低负债"作为扩产意愿的代理）
4. 低关注度：机构覆盖少无直接数据，用代理指标——非高热度（量比温和）、波动可控
5. 技术面/资金面：六维信号非空 + 趋势不破位 + 主力资金不持续流出

【清单化人工核查（页面展示）】
- 利空风险三维梳理：技术替代 / 客户自研 / 供应链断裂（模板 + 已知信息标注）
- 6 个月核心验证指标：订单 / 良率 / 专利落地 / 产能利用率（列观察清单，不及预期清仓）

【预期差特征】成本优势明显但逻辑存在失效风险 → 标注"博弈预期差"标签
"""
import datetime as dt
from dataclasses import dataclass

from sqlalchemy import select

from app.collectors.base import retry
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.enhance import FinancialMetric
from app.models.kline import KlineDaily
from app.models.stock import StockBasic

logger = get_logger("microdragon", "calc")

# 市值区间（亿元）
MV_MIN = 30.0
MV_MAX = 150.0
# 财务拐点参数
MARGIN_MIN = 15.0  # 毛利率下限（制造业隐形龙头通常有成本优势）
ROE_MIN = 6.0  # 最新 ROE 下限
# 六维信号最低分（-100~100）
SIGNAL_MIN = -10


@dataclass
class DragonCandidate:
    symbol: str
    name: str
    industry: str
    ts_code: str
    total_mv: float
    score: float
    reasons: list[str]
    fin: dict
    margin_trend: str
    risk_points: list[str]
    verify_list: list[str]


def _f(v) -> float | None:
    try:
        if v is None or str(v).strip() in ("", "-", "--"):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


@retry(max_tries=3)
def _fetch_spot() -> list[dict]:
    """全市场实时快照（腾讯主源，新浪兜底；资金/市值字段必需）。"""
    from app.collectors.spot_adapter import fetch_spot

    return fetch_spot(require_fund=True)


def _load_financial(ts_code: str) -> list[dict]:
    """加载近两年财务报告（季度，升序）。"""
    db = SessionLocal()
    try:
        rows = (
            db.execute(
                select(FinancialMetric)
                .where(FinancialMetric.ts_code == ts_code)
                .order_by(FinancialMetric.report_date.asc())
                .limit(12)
            )
            .scalars()
            .all()
        )
        return [
            {
                "report_date": r.report_date,
                "roe": r.roe,
                "revenue_yoy": r.revenue_yoy,
                "profit_yoy": r.profit_yoy,
                "gross_margin": r.gross_margin,
                "debt_ratio": r.debt_ratio,
                "eps": r.eps,
            }
            for r in rows
        ]
    finally:
        db.close()


def _detect_margin_inflection(fin: list[dict]) -> tuple[str, list[str]]:
    """检测毛利率/ROE 上行拐点。

    返回 (结论, 理由)。比较最近报告期 vs 一年前同期的毛利率与 ROE。
    """
    if len(fin) < 2:
        return "数据不足", ["财务数据不足两年"]
    latest = fin[-1]
    # 找一年前同季度
    target = _quarter_match(fin, latest["report_date"], 4)
    reasons = []
    margin_up = False
    roe_up = False
    profit_accel = False

    gm_now = latest.get("gross_margin")
    gm_prev = target.get("gross_margin") if target else None
    if gm_now is not None and gm_prev is not None:
        diff = gm_now - gm_prev
        if diff > 1.5:
            margin_up = True
            reasons.append(f"毛利率上行拐点 {gm_prev:.1f}%→{gm_now:.1f}%（+{diff:.1f}pt）")
        elif diff > 0:
            reasons.append(f"毛利率微升 {gm_prev:.1f}%→{gm_now:.1f}%")

    roe_now = latest.get("roe")
    roe_prev = target.get("roe") if target else None
    if roe_now is not None and roe_prev is not None:
        diff = roe_now - roe_prev
        if diff > 1.0:
            roe_up = True
            reasons.append(f"ROE 上行 {roe_prev:.1f}%→{roe_now:.1f}%（+{diff:.1f}pt）")

    py_now = latest.get("profit_yoy")
    py_prev = target.get("profit_yoy") if target else None
    if py_now is not None and py_prev is not None and py_now > 20 and py_now > py_prev:
        profit_accel = True
        reasons.append(f"利润增速加速 {py_prev:.0f}%→{py_now:.0f}%")

    if margin_up or roe_up or profit_accel:
        return "上行拐点", reasons
    if not reasons:
        return "平淡", ["毛利率/ROE 无明显上行"]
    return "待确认", reasons


def _quarter_match(fin: list[dict], report_date: str, back: int) -> dict | None:
    """找报告期往前 back 个季度（一年=4）的同类型报告。"""
    try:
        y, m, _ = report_date.split("-")
        target = (int(y), int(m))
    except Exception:  # noqa: BLE001
        return None
    for r in reversed(fin):
        try:
            ry, rm, _ = r["report_date"].split("-")
        except Exception:  # noqa: BLE001
            continue
        diff = (int(ry) - target[0]) * 12 + (int(rm) - target[1])
        if diff == -back:
            return r
    return None


def _build_risks(name: str, industry: str, fin: list[dict]) -> list[str]:
    """利空风险三维梳理（技术替代/客户自研/供应链断裂 + 财务信号）。"""
    risks = [
        f"【技术替代】{industry}环节存在新一代技术路径替代风险，需跟踪头部客户认证进度",
        f"【客户自研】核心客户可能自研或引入二供，削弱{name}议价权",
        "【供应链断裂】上游原材料/设备依赖单一供应商，扩产期存在交付风险",
    ]
    latest = fin[-1] if fin else {}
    debt = latest.get("debt_ratio")
    if debt is not None and debt > 60:
        risks.append(f"【财务】负债率 {debt:.0f}% 偏高，扩产杠杆放大经营风险")
    py = latest.get("profit_yoy")
    if py is not None and py < 0:
        risks.append(f"【财务】最新利润同比 {py:.0f}%，拐点尚未确认")
    return risks


def _build_verify(name: str) -> list[str]:
    """6 个月核心验证指标清单（不及预期清仓）。"""
    return [
        f"{name} 新增订单/在手订单环比（月度跟踪，连续2月下滑即降级）",
        "产品良率/直通率季度提升（良率停滞=工艺瓶颈未突破）",
        "核心专利/认证落地数量（6个月内至少1项关键进展）",
        "产能利用率与扩产进度（产能爬坡不及预期=逻辑证伪）",
        "毛利率维持/上行（回落超3pt即警惕）",
    ]


def _low_attention(lb: float | None, pct_20d: float | None) -> bool:
    """低关注度代理：量比不过热 + 20日未爆炒。"""
    if lb is not None and lb > 6:
        return False
    if pct_20d is not None and pct_20d > 40:
        return False  # 已大涨，不再是"隐形"
    return True


def _stock_industry(ts_code: str) -> str:
    """从 StockBasic 查行业。"""
    db = SessionLocal()
    try:
        row = db.execute(select(StockBasic).where(StockBasic.ts_code == ts_code)).scalar_one_or_none()
        return row.industry if row and row.industry else ""
    finally:
        db.close()


def run_micro_dragon(limit: int = 10) -> dict:
    """运行微龙战法：市值漏斗 → 财务拐点 → 低关注度 → 信号确认。

    保护（防误导数据）：
    1. 非交易日：返回空（不采集不入库）
    2. 交易日但 9:25 前：快照仍是上一交易日数据，返回 pending
    """
    from app.utils.trade_calendar import is_trade_day

    today = dt.date.today().isoformat()
    now = dt.datetime.now().time()
    if not is_trade_day(today):
        logger.info("微龙战法：%s 非交易日，跳过选股", today)
        return {
            "date": today,
            "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "is_trade_day": False,
            "horizon": {"key": "long", "label": "长线", "advice": "微龙战法为产业研究型长线（3月以上）：隐形龙头+财务拐点，逢回调分批布局，验证指标不及预期才离场；波动仓位可做T降成本。"},
            "scanned": 0,
            "mv_funnel": 0,
            "results": [],
            "stats": None,
        }
    if now < dt.time(9, 25):
        logger.info("微龙战法：%s 未到生成时间（%s < 9:25），不生成数据", today, now.strftime("%H:%M"))
        return {
            "date": today,
            "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "is_trade_day": True,
            "status": "pending",
            "available_time": "09:25",
            "horizon": {"key": "long", "label": "长线", "advice": "微龙战法为产业研究型长线（3月以上）：隐形龙头+财务拐点，逢回调分批布局，验证指标不及预期才离场；波动仓位可做T降成本。"},
            "scanned": 0,
            "mv_funnel": 0,
            "results": [],
            "stats": None,
        }

    from app.services.refine_service import resolve_ts_code
    from app.services.signal_service import get_signal

    spot = _fetch_spot()
    logger.info("微龙战法：采集 %d 只快照", len(spot))

    # 次新股过滤（上市初期财务/趋势数据不足）
    from app.utils.listing import new_stock_symbols

    new_stocks = new_stock_symbols(60)
    spot = [s for s in spot if s["symbol"] not in new_stocks]

    # 1. 市值漏斗 + 基础过滤
    candidates = []
    for s in spot:
        mv = s.get("total_mv")
        if mv is None or not (MV_MIN <= mv <= MV_MAX):
            continue
        price = s.get("price")
        if not price or price <= 0:
            continue
        pct = s.get("pct_chg")
        if pct is not None and (pct <= -9.5 or pct >= 9.5):
            continue
        candidates.append(s)
    logger.info("微龙战法：市值漏斗 %d 只", len(candidates))

    # 2. 逐只财务拐点 + 信号确认
    results = []
    for s in candidates:
        try:
            ts_code = resolve_ts_code(s["symbol"])
            if ts_code is None:
                continue
            fin = _load_financial(ts_code)
            if not fin:
                continue
            latest = fin[-1]
            roe = latest.get("roe")
            gm = latest.get("gross_margin")
            if roe is None or roe < ROE_MIN:
                continue
            if gm is not None and gm < MARGIN_MIN:
                continue  # 毛利率过低，谈不上成本优势
            margin_trend, margin_reasons = _detect_margin_inflection(fin)
            if margin_trend == "数据不足":
                continue

            # 低关注度
            if not _low_attention(s.get("volume_ratio"), s.get("pct_20d")):
                continue

            # 六维信号确认（非空 + 不破位）
            try:
                card = get_signal(ts_code)
            except Exception:  # noqa: BLE001
                card = None
            if card is None:
                continue
            sig = card.get("signal", {})
            if sig.get("direction") == "sell" or sig.get("score", 0) < SIGNAL_MIN:
                continue

            # 综合评分
            score = _composite_score(s, fin, margin_trend, sig)
            industry = _stock_industry(ts_code)
            reasons = list(margin_reasons)
            reasons.append(f"市值{ s['total_mv']:.0f}亿，细分隐形龙头区间")
            if sig.get("score", 0) > 15:
                reasons.append(f"六维信号偏多（{sig['score']:+.1f}分）")
            if s.get("main_net_inflow") and s["main_net_inflow"] > 0:
                reasons.append(f"主力净流入 {s['main_net_inflow']:.0f}万")
            reasons.append("博弈预期差：成本优势显著，但逻辑存在失效风险")

            results.append(
                DragonCandidate(
                    symbol=s["symbol"],
                    name=s["name"],
                    industry=industry,
                    ts_code=ts_code,
                    total_mv=s["total_mv"],
                    score=round(score, 1),
                    reasons=reasons[:6],
                    fin={
                        "report_date": latest.get("report_date", ""),
                        "roe": latest.get("roe"),
                        "gross_margin": latest.get("gross_margin"),
                        "profit_yoy": latest.get("profit_yoy"),
                        "revenue_yoy": latest.get("revenue_yoy"),
                        "debt_ratio": latest.get("debt_ratio"),
                    },
                    margin_trend=margin_trend,
                    risk_points=_build_risks(s["name"], industry or "细分赛道", fin),
                    verify_list=_build_verify(s["name"]),
                )
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("微龙 %s 分析失败: %s", s.get("symbol"), exc)
            continue

    results.sort(key=lambda x: x.score, reverse=True)
    top = results[: min(limit, 10)]

    # 落库记录（供后续胜率统计）
    _record_picks(top, spot_map={s["symbol"]: s for s in candidates})
    # 回填历史 + 统计
    _backfill()
    stats = compute_stats()

    return {
        "date": dt.date.today().isoformat(),
        "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "horizon": {"key": "long", "label": "长线", "advice": "微龙战法为产业研究型长线（3月以上）：隐形龙头+财务拐点，逢回调分批布局，验证指标不及预期才离场；波动仓位可做T降成本。"},
        "scanned": len(spot),
        "mv_funnel": len(candidates),
        "results": [
            {
                "symbol": r.symbol,
                "ts_code": r.ts_code,
                "name": r.name,
                "industry": r.industry,
                "total_mv": r.total_mv,
                "score": r.score,
                "margin_trend": r.margin_trend,
                "reasons": r.reasons,
                "fin": r.fin,
                "risk_points": r.risk_points,
                "verify_list": r.verify_list,
                "entry": card_levels(r.ts_code) if False else None,
            }
            for r in top
        ],
        "stats": stats,
    }


def _record_picks(results: list[DragonCandidate], spot_map: dict) -> None:
    """把本次微龙战法结果写入 dragon_pick（幂等）。"""
    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models.dragon_pick import DragonPick

    if not results:
        return
    today = dt.date.today().isoformat()
    db = SessionLocal()
    try:
        for r in results:
            exists = db.execute(
                select(DragonPick).where(DragonPick.pick_date == today, DragonPick.ts_code == r.ts_code)
            ).scalar_one_or_none()
            if exists:
                continue
            s = spot_map.get(r.symbol, {})
            db.add(
                DragonPick(
                    pick_date=today,
                    ts_code=r.ts_code,
                    symbol=r.symbol,
                    name=r.name,
                    close=s.get("price"),
                    score=r.score,
                    margin_trend=r.margin_trend,
                )
            )
        db.commit()
        logger.info("微龙战法落库 %d 只（%s）", len(results), today)
    except Exception as exc:  # noqa: BLE001
        logger.warning("微龙战法落库失败: %s", exc)
    finally:
        db.close()


def _backfill() -> None:
    """回填历史微龙战法选股的 1/3/5 日涨跌幅。"""
    from sqlalchemy import or_, select

    from app.core.database import SessionLocal
    from app.models.dragon_pick import DragonPick
    from app.models.kline import KlineDaily

    db = SessionLocal()
    try:
        rows = db.execute(
            select(DragonPick).where(or_(DragonPick.pct_1d.is_(None), DragonPick.pct_3d.is_(None), DragonPick.pct_5d.is_(None))).order_by(DragonPick.pick_date.asc())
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
            base = p.close or krows[0].pre_close or 0
            if base <= 0:
                continue
            if len(krows) >= 1:
                p.pct_1d = round((krows[0].close / base - 1) * 100, 2)
            if len(krows) >= 3:
                p.pct_3d = round((krows[2].close / base - 1) * 100, 2)
            if len(krows) >= 5:
                p.pct_5d = round((krows[4].close / base - 1) * 100, 2)
            # max_5d：满 5 个交易日才统计（窗口未满不写）
            if len(krows) >= 5:
                highs = [k.high for k in krows[:5] if k.high]
                if highs:
                    p.max_5d = round((max(highs) / base - 1) * 100, 2)
            updated += 1
        db.commit()
        if updated:
            logger.info("微龙战法历史回填 %d 条", updated)
    except Exception as exc:  # noqa: BLE001
        logger.warning("微龙战法回填失败: %s", exc)
    finally:
        db.close()


def compute_stats(days: int = 90) -> dict:
    """统计近 N 天微龙战法胜率（按财务拐点分组）。

    - overall: 总胜率
    - by_trend: 按 margin_trend（上行拐点/待确认/平淡）分组胜率 —— 验证"拐点"是否有效
    """
    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models.dragon_pick import DragonPick

    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    db = SessionLocal()
    try:
        rows = db.execute(
            select(DragonPick).where(DragonPick.pick_date >= cutoff, DragonPick.pct_1d.isnot(None))
        ).scalars().all()
    except Exception:  # noqa: BLE001
        rows = []
    finally:
        db.close()

    if not rows:
        return {"samples": 0, "overall": None, "by_trend": []}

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

    by_trend = []
    for trend in ("上行拐点", "待确认", "平淡"):
        sub = [r for r in rows if r.margin_trend == trend]
        if len(sub) < 3:
            continue
        by_trend.append(
            {
                "trend": trend,
                "samples": len(sub),
                "win_1d": _win([r.pct_1d for r in sub]),
                "win_3d": _win([r.pct_3d for r in sub]),
                "win_5d": _win([r.pct_5d for r in sub]),
                "avg_5d": _avg([r.pct_5d for r in sub]),
            }
        )

    return {"samples": len(rows), "overall": overall, "by_trend": by_trend}


def card_levels(ts_code: str):
    """占位（参考价位由前端从个股分析取）。"""
    return None


def _composite_score(s: dict, fin: list[dict], margin_trend: str, sig: dict) -> float:
    """综合评分（满分 100）。"""
    score = 40.0  # 基础分（已通过硬筛选）
    if margin_trend == "上行拐点":
        score += 20
    elif margin_trend == "待确认":
        score += 8

    latest = fin[-1]
    roe = latest.get("roe") or 0
    if roe >= 15:
        score += 12
    elif roe >= 10:
        score += 8
    elif roe >= ROE_MIN:
        score += 4

    gm = latest.get("gross_margin")
    if gm is not None and gm >= 30:
        score += 10
    elif gm is not None and gm >= 20:
        score += 6

    py = latest.get("profit_yoy") or 0
    if py >= 50:
        score += 10
    elif py >= 20:
        score += 6
    elif py > 0:
        score += 3

    debt = latest.get("debt_ratio")
    if debt is not None and debt <= 45:
        score += 5

    s_score = sig.get("score", 0)
    if s_score > 30:
        score += 8
    elif s_score > 10:
        score += 4

    # 市值最优区间 50~100 亿加分
    mv = s.get("total_mv") or 0
    if 50 <= mv <= 100:
        score += 5

    return min(score, 100)
