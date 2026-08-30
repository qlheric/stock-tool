"""ETF 筛选引擎：场内 ETF + 场外指数基金。

筛选标准（基于权威公开方法）：
- [FundXLS ETF 评分](https://marketxls.com/etfs/scoring-methodology)：动量为核心因子
- [广发基金选基指南](https://edu.gf.com.cn/article/detail?articleId=644b257ef68d550013b6cb14)：规模>2亿流动性安全线
- [证券日报 ETF 竞争分析](https://www.stcn.com/article/detail/3940452.html)：费率/跟踪误差是关键

【场内 ETF 评分】满分 100：
1. 动量（近1月+近3月+近6月收益，权威高胜率因子）  +40
2. 流动性（成交额/换手率）                            +20
3. 规模（总市值 >2亿 安全线）                         +15
4. 折溢价（溢价率 <1% 避免追高；负溢价加分）           +15
5. 当日强度（涨跌幅）                                 +10

【场外指数基金评分】满分 100：
1. 动量（近1月+近3月+近6月+近1年）                   +50
2. 费率（手续费 <0.5% 低费率）                        +20
3. 规模/净值有效性                                   +15
4. 当日/短期强度                                      +15
"""
import datetime as dt

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.etf import EtfSpot, FundIndex
from app.services.ingest_etf import upsert_etf_spot, upsert_fund_index
from app.collectors.etf_adapter import EtfAdapter
from app.services.etf_categories import classify
from app.services.etf_pump import detect_pump

logger = get_logger("etf_screen", "calc")

# 阈值
MIN_SCALE = 2e8  # 规模 2 亿（流动性安全线）
MIN_AMOUNT = 1e7  # 成交额 1000 万
MAX_PREMIUM = 1.0  # 溢价率 1%


def screen_etf(limit: int = 10, min_scale: float = MIN_SCALE, from_cache: bool = False,
               category: str = "") -> list[dict]:
    """场内 ETF 筛选。

    from_cache=True：使用当日已入库快照（主页用，快）；False：实时拉取刷新（独立页用）。
    category：板块 key（broad/industry/strategy/cross/commodity），空=全部。
    """
    today = dt.date.today().strftime("%Y-%m-%d")

    if from_cache:
        db = SessionLocal()
        try:
            cached = db.query(EtfSpot).filter(EtfSpot.snapshot_date == today).all()
        finally:
            db.close()
        if cached:
            records = [
                {
                    "symbol": c.symbol, "name": c.name, "snapshot_date": c.snapshot_date,
                    "price": c.price, "iopv": c.iopv, "premium_rate": c.premium_rate,
                    "pct_chg": c.pct_chg, "amount": c.amount, "volume": c.volume,
                    "turnover_rate": c.turnover_rate, "total_mv": c.total_mv,
                }
                for c in cached
            ]
        else:
            records = _fetch_etf_spot(today)
    else:
        records = _fetch_etf_spot(today)

    results = []
    for r in records:
        scored = _score_etf(r, min_scale)
        if scored:
            results.append(scored)
    # 板块过滤
    if category:
        from app.services.etf_categories import classify

        results = [x for x in results if classify(x["name"]) == category]
    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:limit]


def _fetch_etf_spot(today: str) -> list[dict]:
    """实时拉取并入库场内 ETF 快照。"""
    adapter = EtfAdapter()
    records = adapter.get_etf_spot()
    if records:
        db = SessionLocal()
        try:
            upsert_etf_spot(db, records)
        finally:
            db.close()
    return records


def _score_etf(r: dict, min_scale: float) -> dict | None:
    """单只场内 ETF 评分。

    "有真东西"硬性标准（不满足直接剔除，避免卖情绪）：
    1. 规模 >= min_scale（默认 2 亿，防清盘/流动性风险）
    2. 成交额 >= MIN_AMOUNT（默认 1000 万，真有人交易）
    3. 溢价率 <= 3%（高溢价是情绪炒作，不是价值）
    """
    mv = r.get("total_mv")
    if mv is None or mv < min_scale:
        return None  # 规模不足（数据缺失也算不足）

    amount = r.get("amount")
    if amount is None or amount < MIN_AMOUNT:
        return None  # 流动性不足

    premium = r.get("premium_rate")
    if premium is not None and premium > 3.0:
        return None  # 高溢价炒作剔除

    score = 0.0
    reasons = []

    # 1. 动量（用当日涨跌幅近似，历史动量需多日数据）
    pct = r.get("pct_chg")
    if pct is not None:
        if 1 <= pct <= 5:
            score += 15
            reasons.append(f"当日强度{pct:+.1f}%")
        elif 0 <= pct < 1:
            score += 8
            reasons.append(f"当日小幅上涨{pct:+.1f}%")
        elif pct > 5:
            score += 6
            reasons.append(f"当日大涨{pct:+.1f}%，注意追高")

    # 2. 流动性（成交额）
    if amount is not None:
        if amount >= 5e8:
            score += 25
            reasons.append(f"成交额{amount/1e8:.1f}亿，流动性极佳")
        elif amount >= 1e8:
            score += 18
            reasons.append(f"成交额{amount/1e8:.1f}亿，流动性好")
        else:
            score += 10
            reasons.append(f"成交额{amount/1e7:.0f}千万")

    # 3. 规模
    if mv is not None:
        if mv >= 50e8:
            score += 20
            reasons.append(f"规模{mv/1e8:.0f}亿，龙头")
        elif mv >= 10e8:
            score += 15
            reasons.append(f"规模{mv/1e8:.0f}亿")
        else:
            score += 8
            reasons.append(f"规模{mv/1e8:.1f}亿（>2亿安全线）")

    # 4. 折溢价（避免高溢价买入）
    if premium is not None:
        if -0.5 <= premium <= 0.5:
            score += 15
            reasons.append(f"折溢价{premium:+.2f}%合理")
        elif 0.5 < premium <= MAX_PREMIUM:
            score += 5
            reasons.append(f"小幅溢价{premium:+.2f}%")
        else:
            score += 8
            reasons.append(f"折价{premium:+.2f}%（折价买入）")

    # 5. 换手率（活跃度）
    tr = r.get("turnover_rate")
    if tr is not None:
        if 1 <= tr <= 10:
            score += 10
            reasons.append(f"换手{tr:.1f}%活跃")
        elif tr > 10:
            score += 5
            reasons.append(f"换手{tr:.1f}%过热")

    # 封顶
    score = max(0, min(100, score))
    pump = detect_pump(r)

    return {
        "symbol": r["symbol"],
        "name": r["name"],
        "price": r.get("price"),
        "pct_chg": r.get("pct_chg"),
        "amount": r.get("amount"),
        "total_mv": r.get("total_mv"),
        "premium_rate": r.get("premium_rate"),
        "turnover_rate": r.get("turnover_rate"),
        "ret_1m": r.get("ret_1m"),
        "score": round(score, 1),
        "reasons": reasons,
        "type": "场内",
        "category": classify(r["name"]),
        "pump": pump,
    }


def screen_fund(limit: int = 10, min_ret_1y: float = 5.0, from_cache: bool = False,
                category: str = "") -> list[dict]:
    """场外指数基金筛选。

    from_cache=True：使用库中数据（主页用，快）；False：实时拉取刷新（独立页用）。
    category：板块 key，空=全部。
    """
    if from_cache:
        db = SessionLocal()
        try:
            cached = db.query(FundIndex).all()
        finally:
            db.close()
        if cached:
            records = [
                {
                    "symbol": c.symbol, "name": c.name, "nav": c.nav, "nav_date": c.nav_date,
                    "pct_chg": c.pct_chg, "ret_1w": c.ret_1w, "ret_1m": c.ret_1m,
                    "ret_3m": c.ret_3m, "ret_6m": c.ret_6m, "ret_1y": c.ret_1y,
                    "ret_2y": c.ret_2y, "ret_3y": c.ret_3y, "fee_rate": c.fee_rate,
                    "min_purchase": c.min_purchase, "track_index": c.track_index,
                    "track_type": c.track_type,
                }
                for c in cached
            ]
        else:
            records = _fetch_fund_index()
    else:
        records = _fetch_fund_index()

    results = []
    for r in records:
        scored = _score_fund(r, min_ret_1y)
        if scored:
            results.append(scored)
    # 板块过滤
    if category:
        from app.services.etf_categories import classify

        results = [x for x in results if classify(x["name"]) == category]
    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:limit]


def _fetch_fund_index() -> list[dict]:
    """实时拉取并入库场外指数基金。"""
    adapter = EtfAdapter()
    records = adapter.get_fund_index()
    if records:
        db = SessionLocal()
        try:
            upsert_fund_index(db, records)
        finally:
            db.close()
    return records


def _score_fund(r: dict, min_ret_1y: float) -> dict | None:
    """单只场外指数基金评分（动量为主）。

    "有真东西"硬性标准：
    1. 近1年收益 >= min_ret_1y（默认 5%）
    2. 近3年为负排除（长期亏损不是价值）
    3. 必须有正向动量（近1月/3月/6月/1年至少一个为正）
    """
    ret_1y = r.get("ret_1y")
    # 基础过滤：近1年收益需为正且达标
    if ret_1y is not None and ret_1y < min_ret_1y:
        return None
    if r.get("ret_3y") is not None and r["ret_3y"] < 0:
        return None  # 长期负收益排除

    score = 0.0
    reasons = []

    # 1. 动量（权威高胜率因子）：近1月+近3月+近6月+近1年
    parts = []
    for key, label, w in [("ret_1m", "近1月", 12), ("ret_3m", "近3月", 14), ("ret_6m", "近6月", 12), ("ret_1y", "近1年", 12)]:
        v = r.get(key)
        if v is not None and v > 0:
            score += w
            parts.append(f"{label}+{v:.1f}%")
    if parts:
        reasons.append("动量：" + " ".join(parts))
    if not parts:
        return None  # 无正向动量直接排除

    # 2. 费率（低成本）
    fee = r.get("fee_rate")
    if fee is not None:
        if fee <= 0.15:
            score += 20
            reasons.append(f"费率{fee:.2f}%极低")
        elif fee <= 0.5:
            score += 14
            reasons.append(f"费率{fee:.2f}%")
        else:
            score += 5
            reasons.append(f"费率{fee:.2f}%偏高")

    # 3. 当日强度
    pct = r.get("pct_chg")
    if pct is not None and pct > 0:
        score += 8
        reasons.append(f"当日+{pct:.2f}%")

    # 4. 跟踪标的有效（有跟踪指数）
    if r.get("track_index") and r["track_index"] != "跟踪指数":
        score += 7
        reasons.append(f"跟踪[{r['track_index']}]")

    # 5. 近2年/3年持续（长期动量确认，证明有真业绩而非短期情绪）
    ret_2y = r.get("ret_2y")
    ret_3y = r.get("ret_3y")
    if ret_2y is not None and ret_2y > 20:
        score += 10
        reasons.append(f"近2年+{ret_2y:.0f}%（持续性强）")
    elif ret_3y is not None and ret_3y > 30:
        score += 10
        reasons.append(f"近3年+{ret_3y:.0f}%（持续性强）")

    score = max(0, min(100, score))
    pump = detect_pump(r)

    return {
        "symbol": r["symbol"],
        "name": r["name"],
        "nav": r.get("nav"),
        "pct_chg": r.get("pct_chg"),
        "ret_1m": r.get("ret_1m"),
        "ret_3m": r.get("ret_3m"),
        "ret_6m": r.get("ret_6m"),
        "ret_1y": r.get("ret_1y"),
        "fee_rate": r.get("fee_rate"),
        "track_index": r.get("track_index"),
        "score": round(score, 1),
        "reasons": reasons,
        "type": "场外",
        "category": classify(r["name"]),
        "pump": pump,
    }


# ============================================================
# ETF 搜索（胜率指标协助）
# ============================================================

def search_etf(q: str, limit: int = 20) -> dict:
    """按名称/代码搜索 ETF（场内+场外）。

    胜率指标：动量（近1月/3月/6月/1年，权威高胜率因子）+ 规模 + 流动性 + 溢价 + 费率。
    场内动量实时计算（新浪历史），场外直接读缓存。
    """
    q = q.strip()
    if not q:
        return {"on_market": [], "off_market": []}

    db = SessionLocal()
    try:
        # 场内：名称或代码匹配
        on_rows = (
            db.query(EtfSpot)
            .filter(
                (EtfSpot.name.like(f"%{q}%")) | (EtfSpot.symbol.like(f"{q}%"))
            )
            .limit(limit)
            .all()
        )
        on_market = []
        adapter = EtfAdapter()
        for row in on_rows:
            base = {
                "symbol": row.symbol,
                "name": row.name,
                "price": row.price,
                "pct_chg": row.pct_chg,
                "amount": row.amount,
                "total_mv": row.total_mv,
                "premium_rate": row.premium_rate,
                "turnover_rate": row.turnover_rate,
                "type": "场内",
                "category": classify(row.name),
            }
            # 实时动量（新浪历史）
            try:
                mom = adapter.get_etf_hist_momentum(row.symbol)
                base.update(mom)
            except Exception:  # noqa: BLE001
                pass
            # 炒作甄别（依赖动量/规模/溢价/换手）
            base["pump"] = detect_pump(base)
            on_market.append(base)

        # 场外：名称或代码匹配
        off_rows = (
            db.query(FundIndex)
            .filter(
                (FundIndex.name.like(f"%{q}%")) | (FundIndex.symbol.like(f"{q}%"))
            )
            .limit(limit)
            .all()
        )
        off_market = []
        for r in off_rows:
            item = {
                "symbol": r.symbol,
                "name": r.name,
                "nav": r.nav,
                "pct_chg": r.pct_chg,
                "ret_1m": r.ret_1m,
                "ret_3m": r.ret_3m,
                "ret_6m": r.ret_6m,
                "ret_1y": r.ret_1y,
                "fee_rate": r.fee_rate,
                "track_index": r.track_index,
                "type": "场外",
                "category": classify(r.name),
            }
            item["pump"] = detect_pump(item)
            off_market.append(item)

        return {"on_market": on_market, "off_market": off_market}
    finally:
        db.close()


def quality_etf_list(per_category: int = 3, from_cache: bool = True) -> dict:
    """优质 ETF 罗列：按板块聚合非炒作的优质标的（搜索协助板块用）。

    标准：满足严格筛选 + pump_level != 'pump'（排除炒作预警）。
    """
    from app.services.etf_categories import CATEGORY_ORDER

    # 场内优质（含动量需实时算，只对通过基础过滤的算）
    on_all = screen_etf(limit=60, from_cache=from_cache)
    off_all = screen_fund(limit=60, from_cache=from_cache)

    result: dict[str, dict] = {}
    for cat in CATEGORY_ORDER:
        on_cat = [x for x in on_all if x.get("category") == cat and x.get("pump", {}).get("pump_level") != "pump"]
        off_cat = [x for x in off_all if x.get("category") == cat and x.get("pump", {}).get("pump_level") != "pump"]
        result[cat] = {
            "on_market": on_cat[:per_category],
            "off_market": off_cat[:per_category],
        }
    return result
