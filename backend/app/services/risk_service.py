"""P0 风控服务：年度收益仪表盘 / 回撤预警 / 交易计划执行跟踪 / 持仓集中度监控。

设计原则（README 战略判断）：
    达成 80% 盈收靠"少亏"而非"选股"——赚钱重仓、亏钱轻仓空仓、犯错快速止损。
纯函数（compute_* / calc_* / plan_verdict）不依赖数据库，可直接单测；
DB 函数统一走 app.core.database.SessionLocal（测试时 monkeypatch 到内存库）。
"""
import datetime as dt
from collections import defaultdict

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.alert import AlertRecord
from app.models.board import StockBoard
from app.models.kline import KlineDaily
from app.models.risk import CapitalLedger, EquitySnapshot, TradePlan
from app.models.sim import SimPosition
from app.models.stock import StockBasic

logger = get_logger("risk_service", "data")

# 预警阈值（README P0 要求）
DAILY_LOSS_THRESHOLD = 2.0  # 单日亏损 > 2% → 报警强制降仓
DRAWDOWN_THRESHOLD = 8.0  # 累计回撤 > 8% → 报警强制降仓
INTRADAY_FREEZE_THRESHOLD = 2.0  # 日内亏损 ≥ 2% → 熔断：今日停止开新仓
STOCK_WEIGHT_THRESHOLD = 30.0  # 单票仓位 > 30% → 提醒
INDUSTRY_WEIGHT_THRESHOLD = 50.0  # 单行业仓位 > 50% → 提醒
GOAL_TARGETS = (80.0, 60.0, 50.0)  # 年度目标：80 达标 / 60 及格 / 不低于 50

RISK_TS_CODE = "PORTFOLIO"  # 组合级风控预警在 alert_record 中的 ts_code


# ---------------- 纯函数（可单测） ----------------

def compute_equity(base_capital: float, flows_ytd: float, realized_pnl: float, float_pnl: float) -> dict:
    """计算权益与年度收益率。

    equity = 年初资金 + 年内净出入金 + 当年已实现 + 浮动盈亏
    """
    capital = base_capital + flows_ytd
    equity = capital + realized_pnl + float_pnl
    ytd_pct = (realized_pnl + float_pnl) / capital * 100 if capital > 0 else 0.0
    return {
        "capital": round(capital, 2),
        "equity": round(equity, 2),
        "ytd_pct": round(ytd_pct, 2),
    }


def calc_drawdown(equities: list[float]) -> dict:
    """由权益序列计算最新回撤状态。

    返回 peak / drawdown_pct（负值）/ daily_pnl_pct / 两个预警标志。
    """
    if not equities:
        return {"peak": 0.0, "drawdown_pct": 0.0, "daily_pnl_pct": 0.0,
                "daily_warn": False, "drawdown_warn": False}
    latest = equities[-1]
    peak = max(equities)
    dd_pct = (latest - peak) / peak * 100 if peak > 0 else 0.0
    if len(equities) >= 2 and equities[-2] > 0:
        daily_pct = (latest - equities[-2]) / equities[-2] * 100
    else:
        daily_pct = 0.0
    return {
        "peak": round(peak, 2),
        "drawdown_pct": round(dd_pct, 2),
        "daily_pnl_pct": round(daily_pct, 2),
        "daily_warn": daily_pct < -DAILY_LOSS_THRESHOLD,
        "drawdown_warn": dd_pct < -DRAWDOWN_THRESHOLD,
    }


def calc_concentration(positions: list[dict], stock_threshold: float = STOCK_WEIGHT_THRESHOLD,
                       industry_threshold: float = INDUSTRY_WEIGHT_THRESHOLD) -> dict:
    """持仓集中度：单票 / 单行业权重超阈值提醒。

    positions: [{symbol, name, industry, mv}]（mv 为市值，单位一致即可）
    """
    total = sum(p.get("mv") or 0.0 for p in positions)
    if total <= 0:
        return {"total_mv": 0.0, "stock_warnings": [], "industry_warnings": [], "max_stock": None, "max_industry": None}

    stock_warnings = []
    max_stock = None
    for p in positions:
        weight = (p.get("mv") or 0.0) / total * 100
        item = {"symbol": p.get("symbol"), "name": p.get("name"), "weight": round(weight, 1)}
        if max_stock is None or weight > max_stock["weight"]:
            max_stock = item
        if weight > stock_threshold:
            stock_warnings.append(item)

    ind_mv: dict[str, float] = defaultdict(float)
    for p in positions:
        ind_mv[p.get("industry") or "未分类"] += (p.get("mv") or 0.0)
    industry_warnings = []
    max_industry = None
    for ind, mv in ind_mv.items():
        weight = mv / total * 100
        item = {"industry": ind, "weight": round(weight, 1)}
        if max_industry is None or weight > max_industry["weight"]:
            max_industry = item
        if weight > industry_threshold:
            industry_warnings.append(item)
    # 权重降序
    stock_warnings.sort(key=lambda x: -x["weight"])
    industry_warnings.sort(key=lambda x: -x["weight"])
    return {
        "total_mv": round(total, 2),
        "stock_warnings": stock_warnings,
        "industry_warnings": industry_warnings,
        "max_stock": max_stock,
        "max_industry": max_industry,
    }


def plan_verdict(entry_plan: float | None, entry_actual: float | None, stop_price: float | None,
                 target_price: float | None, exit_price: float | None, exit_reason: str = "") -> dict:
    """交易计划复盘判定：是否按计划买入 / 是否守止损 / 是否到达目标。"""
    exec_ok: bool | None = None
    if entry_plan and entry_actual:
        exec_ok = abs(entry_actual - entry_plan) / entry_plan * 100 <= 2.0
    pnl_pct = None
    if entry_actual and exit_price:
        pnl_pct = (exit_price - entry_actual) / entry_actual * 100
    stop_hit = bool(exit_price is not None and stop_price and exit_price <= stop_price)
    target_hit = bool(exit_price is not None and target_price and exit_price >= target_price)
    discipline = "守纪律" if (stop_hit or target_hit) else ("按计划执行" if exec_ok else "偏离计划")
    if pnl_pct is not None and pnl_pct < 0 and not stop_hit:
        discipline = "亏损未止损 ⚠"
    return {
        "exec_ok": exec_ok,
        "stop_hit": stop_hit,
        "target_hit": target_hit,
        "pnl_pct": round(pnl_pct, 2) if pnl_pct is not None else None,
        "discipline": discipline,
    }


def plan_odds(entry: float | None, stop: float | None, target: float | None, win_rate: float = 0.45) -> dict:
    """交易计划盈亏比/期望值测算（游资心法：下注前看赔率）。

    rr（盈亏比/风险回报比）= (target-entry) / (entry-stop)，单位为 R（每冒 1R 风险对应的盈利倍数）；
    expectancy（期望值）= win_rate*rr - (1-win_rate)，同样以 R 为单位，期望为负说明长期必亏。
    任一价格缺失或价差 <=0 时 rr=None；win_rate 越界钳制到 [0.01, 0.99]。
    """
    # 胜率假设越界钳制（合法范围 0.01-0.99）
    win_rate = min(max(win_rate, 0.01), 0.99)

    # 三者都未设置 → 无法测算，给出独立提示而非"赔率不足"
    if entry is None and stop is None and target is None:
        return {"risk_reward": None, "expectancy": None, "win_rate": win_rate,
                "verdict": "未设置止损/目标价"}

    rr = None
    if entry is not None and stop is not None and target is not None:
        risk = entry - stop      # 风险空间（1R）
        reward = target - entry  # 盈利空间
        if risk > 0 and reward > 0:  # 等价于 stop<entry 且 target>entry
            rr = reward / risk

    if rr is None:
        verdict = "赔率不足建议不做"
    elif rr >= 2.0:
        verdict = "赔率高可做"
    elif rr >= 1.5:
        verdict = "赔率一般"
    else:
        verdict = "赔率不足建议不做"

    expectancy = None if rr is None else (win_rate * rr - (1 - win_rate))

    return {"risk_reward": rr, "expectancy": expectancy, "win_rate": win_rate, "verdict": verdict}


# ---------------- 资金账本 ----------------

def add_capital(entry_date: str, entry_type: str, amount: float, note: str = "") -> dict:
    if entry_type not in ("init", "deposit", "withdraw"):
        return {"error": f"未知资金类型 {entry_type}"}
    if amount <= 0:
        return {"error": "金额必须为正数"}
    db = SessionLocal()
    try:
        row = CapitalLedger(entry_date=entry_date, entry_type=entry_type, amount=round(float(amount), 2), note=note)
        db.add(row)
        db.commit()
        db.refresh(row)
        return {"id": row.id}
    finally:
        db.close()


def list_capital() -> list[dict]:
    db = SessionLocal()
    try:
        rows = db.query(CapitalLedger).order_by(CapitalLedger.entry_date.asc(), CapitalLedger.id.asc()).all()
        return [
            {"id": r.id, "entry_date": r.entry_date, "entry_type": r.entry_type,
             "amount": r.amount, "note": r.note}
            for r in rows
        ]
    finally:
        db.close()


def _capital(db, year: int) -> tuple[float, float]:
    """(年初资金基准, 年内净出入金)。年初基准 = 年初前全部流水净值。"""
    rows = db.query(CapitalLedger).order_by(CapitalLedger.entry_date.asc()).all()
    start = f"{year}-01-01"
    end = f"{year + 1}-01-01"
    base = 0.0
    flows = 0.0
    for r in rows:
        amt = r.amount if r.entry_type != "withdraw" else -r.amount
        if r.entry_date < start:
            base += amt
        elif r.entry_date < end:
            flows += amt
    return base, flows


# ---------------- 权益 / 持仓辅助 ----------------

def _open_positions(db) -> list[dict]:
    """当前持仓（含最新价、市值、浮盈、行业）。"""
    rows = db.query(SimPosition).filter(SimPosition.status == "open").all()
    result = []
    for pos in rows:
        k = (
            db.query(KlineDaily)
            .filter(KlineDaily.ts_code == pos.ts_code)
            .order_by(KlineDaily.trade_date.desc())
            .first()
        )
        cur = k.close if k else None
        board = db.query(StockBoard).filter(StockBoard.symbol == pos.symbol).first()
        mv = (cur or 0.0) * pos.qty
        cost = pos.buy_price * pos.qty
        result.append({
            "id": pos.id, "ts_code": pos.ts_code, "symbol": pos.symbol, "name": pos.name,
            "qty": pos.qty, "buy_price": pos.buy_price, "current": cur,
            "mv": round(mv, 2),
            # 无行情时浮盈按 0 计（避免误显示为全额亏损）
            "float_pnl": round(mv - cost, 2) if cur else 0.0,
            "float_pnl_pct": round((cur - pos.buy_price) / pos.buy_price * 100, 2) if cur and pos.buy_price else 0.0,
            "industry": board.board if board else "",
        })
    return result


def _realized_ytd(db, year: int) -> float:
    rows = (
        db.query(SimPosition)
        .filter(SimPosition.status == "closed", SimPosition.sell_date >= f"{year}-01-01",
                SimPosition.sell_date < f"{year + 1}-01-01", SimPosition.sell_price.isnot(None))
        .all()
    )
    return sum((r.sell_price - r.buy_price) * r.qty for r in rows)


def _realized_by_period(db, year: int) -> tuple[list[dict], list[dict]]:
    """年内已实现盈亏按 月 / ISO周 分组。"""
    rows = (
        db.query(SimPosition)
        .filter(SimPosition.status == "closed", SimPosition.sell_date >= f"{year}-01-01",
                SimPosition.sell_date < f"{year + 1}-01-01", SimPosition.sell_price.isnot(None))
        .all()
    )
    monthly: dict[str, float] = defaultdict(float)
    weekly: dict[str, float] = defaultdict(float)
    for r in rows:
        pnl = (r.sell_price - r.buy_price) * r.qty
        monthly[r.sell_date[:7]] += pnl
        try:
            iso = dt.date.fromisoformat(r.sell_date).isocalendar()
            weekly[f"{iso[0]}-W{iso[1]:02d}"] += pnl
        except ValueError:
            continue
    m = [{"period": k, "pnl": round(v, 2)} for k, v in sorted(monthly.items())]
    w = [{"period": k, "pnl": round(v, 2)} for k, v in sorted(weekly.items())]
    return m, w


def current_equity(year: int | None = None) -> dict:
    """实时权益：资金基准 + 当年已实现 + 浮动盈亏。"""
    year = year or dt.date.today().year
    db = SessionLocal()
    try:
        base, flows = _capital(db, year)
        realized = _realized_ytd(db, year)
        float_pnl = sum(p["float_pnl"] for p in _open_positions(db))
        calc = compute_equity(base, flows, realized, float_pnl)
        return {
            "base_capital": round(base, 2),
            "flows_ytd": round(flows, 2),
            "realized_ytd": round(realized, 2),
            "float_pnl": round(float_pnl, 2),
            **calc,
        }
    finally:
        db.close()


def current_equity_realtime() -> dict:
    """盘中实时权益：持仓浮盈用腾讯快照实时价（日级收盘快照的盘中版）。"""
    from app.collectors.spot_adapter import fetch_spot

    year = dt.date.today().year
    spot = fetch_spot(require_fund=False)  # 全市场实时快照（有 TTL 缓存）
    prices: dict[str, float] = {}
    for s in spot:
        if s.get("price") is not None and not s.get("is_stale"):
            prices[s["symbol"]] = s["price"]
    db = SessionLocal()
    try:
        base, flows = _capital(db, year)
        realized = _realized_ytd(db, year)
        float_pnl = 0.0
        for p in _open_positions(db):
            price = prices.get(p["symbol"])
            if price is None:
                continue  # 无实时价（停牌等）不计浮动
            float_pnl += (price - p["buy_price"]) * p["qty"]
        calc = compute_equity(base, flows, realized, float_pnl)
        return {
            "base_capital": round(base, 2),
            "flows_ytd": round(flows, 2),
            "realized_ytd": round(realized, 2),
            "float_pnl": round(float_pnl, 2),
            **calc,
        }
    finally:
        db.close()


# ---------------- 权益快照 + 回撤预警 ----------------

def _risk_alerted_today(prefix: str) -> bool:
    """当日是否已发过同类型组合风控预警（防重复刷屏）。"""
    db = SessionLocal()
    try:
        today = dt.date.today().isoformat()
        row = (
            db.query(AlertRecord)
            .filter(AlertRecord.ts_code == RISK_TS_CODE,
                    AlertRecord.triggered_at >= f"{today} 00:00:00",
                    AlertRecord.content.like(f"{prefix}%"))
            .first()
        )
        return row is not None
    finally:
        db.close()


def _push_risk_alert(prefix: str, content: str) -> None:
    db = SessionLocal()
    try:
        db.add(AlertRecord(
            rule_id=0, ts_code=RISK_TS_CODE, content=content,
            triggered_at=dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), status="created",
        ))
        db.commit()
        logger.info("风控预警: %s", content)
    finally:
        db.close()


def snapshot_equity(intraday: bool = False) -> dict:
    """写入当日权益快照，并执行回撤/单日亏损/日内熔断预警。

    intraday=False（日级，15:50）：收盘价计算，触发单日亏损/累计回撤预警。
    intraday=True（盘中）：腾讯实时价计算，当日跌幅 ≤-2% 触发「日内熔断」，
    标记 intraday_frozen（今日停止开新仓），不覆盖日级 peak/drawdown 语义。
    """
    today = dt.date.today().isoformat()
    year = dt.date.today().year
    db = SessionLocal()
    try:
        eq = current_equity_realtime() if intraday else current_equity(year)
        # 单日涨跌基准：前一个交易日快照（排除今天已有的行，避免同日重复快照时和自己比较）
        prev = (
            db.query(EquitySnapshot)
            .filter(EquitySnapshot.trade_date < today)
            .order_by(EquitySnapshot.trade_date.desc())
            .first()
        )
        prev_equity = prev.equity if prev else None
        if prev_equity and prev_equity > 0:
            daily_pct = (eq["equity"] - prev_equity) / prev_equity * 100
        else:
            daily_pct = 0.0
        peak = max((prev.peak_equity if prev else 0.0) or prev_equity or 0.0, eq["equity"])
        dd_pct = (eq["equity"] - peak) / peak * 100 if peak > 0 else 0.0

        row = db.query(EquitySnapshot).filter(EquitySnapshot.trade_date == today).first()
        if row is None:
            row = EquitySnapshot(trade_date=today)
            db.add(row)
        row.equity = eq["equity"]
        row.base_capital = eq["base_capital"]
        if not intraday:
            row.realized_pnl = eq["realized_ytd"]
            row.float_pnl = eq["float_pnl"]
            row.daily_pnl_pct = round(daily_pct, 2)
            row.peak_equity = round(peak, 2)
            row.drawdown_pct = round(dd_pct, 2)
        db.commit()
        frozen = bool(row.intraday_frozen)
    finally:
        db.close()

    # ---------- 盘中：日内熔断 ----------
    if intraday:
        if daily_pct <= -INTRADAY_FREEZE_THRESHOLD and not frozen:
            prefix = "【日内熔断】"
            if not _risk_alerted_today(prefix):
                content = (f"{prefix} 当日权益 {daily_pct:.2f}%（≤-{INTRADAY_FREEZE_THRESHOLD:.0f}%），"
                           f"今日停止开新仓，持仓按卖出信号处理。")
                _push_risk_alert(prefix, content)
            db2 = SessionLocal()
            try:
                r2 = db2.query(EquitySnapshot).filter(EquitySnapshot.trade_date == today).first()
                if r2:
                    r2.intraday_frozen = 1
                    db2.commit()
            finally:
                db2.close()
            frozen = True
            warnings = ["intraday_freeze"]
        else:
            warnings = []
        return {
            "trade_date": today, "intraday": True, "equity": eq["equity"],
            "daily_pnl_pct": round(daily_pct, 2), "drawdown_pct": round(dd_pct, 2),
            "frozen": frozen, "warnings": warnings,
        }

    # ---------- 日级：原有预警逻辑 ----------
    warnings = []
    if daily_pct < -DAILY_LOSS_THRESHOLD:
        prefix = "【回撤预警】单日亏损"
        if not _risk_alerted_today(prefix):
            content = (f"{prefix} {daily_pct:.2f}% 超过 {DAILY_LOSS_THRESHOLD}% 阈值，"
                       f"强制降仓：单票≤30%，总仓位≤半仓，禁止加仓。")
            _push_risk_alert(prefix, content)
        warnings.append("daily")
    if dd_pct < -DRAWDOWN_THRESHOLD:
        prefix = "【回撤预警】累计回撤"
        if not _risk_alerted_today(prefix):
            content = (f"{prefix} {dd_pct:.2f}% 超过 {DRAWDOWN_THRESHOLD}% 阈值，"
                       f"强制降仓至≤30% 或空仓观察，回撤修复前不接回。")
            _push_risk_alert(prefix, content)
        warnings.append("drawdown")
    return {"trade_date": today, "equity": eq["equity"], "daily_pnl_pct": round(daily_pct, 2),
            "drawdown_pct": round(dd_pct, 2), "warnings": warnings}


def get_intraday_status() -> dict:
    """日内熔断状态：当日权益 vs 前一交易日基准，是否已熔断。"""
    today = dt.date.today().isoformat()
    db = SessionLocal()
    try:
        prev = (
            db.query(EquitySnapshot)
            .filter(EquitySnapshot.trade_date < today)
            .order_by(EquitySnapshot.trade_date.desc())
            .first()
        )
        row = db.query(EquitySnapshot).filter(EquitySnapshot.trade_date == today).first()
        base = prev.equity if prev else None
        cur = row.equity if row else None
        day_pct = (cur - base) / base * 100 if base and cur else 0.0
        return {
            "trade_date": today,
            "base_equity": base,
            "current_equity": cur,
            "day_pct": round(day_pct, 2),
            "frozen": bool(row and row.intraday_frozen),
            "threshold": INTRADAY_FREEZE_THRESHOLD,
        }
    finally:
        db.close()


def get_drawdown(limit: int = 30) -> dict:
    """回撤预警面板数据：最新状态 + 快照序列 + 近期组合风控预警。"""
    db = SessionLocal()
    try:
        snaps = (
            db.query(EquitySnapshot)
            .order_by(EquitySnapshot.trade_date.desc())
            .limit(limit)
            .all()
        )
        series = [
            {"trade_date": s.trade_date, "equity": s.equity, "daily_pnl_pct": s.daily_pnl_pct,
             "peak_equity": s.peak_equity, "drawdown_pct": s.drawdown_pct}
            for s in reversed(snaps)
        ]
        latest = series[-1] if series else None
        status = {
            "daily_warn": bool(latest and latest["daily_pnl_pct"] < -DAILY_LOSS_THRESHOLD),
            "drawdown_warn": bool(latest and latest["drawdown_pct"] < -DRAWDOWN_THRESHOLD),
        }
        alerts = (
            db.query(AlertRecord)
            .filter(AlertRecord.ts_code == RISK_TS_CODE)
            .order_by(AlertRecord.triggered_at.desc())
            .limit(20)
            .all()
        )
        return {
            "latest": latest,
            "series": series,
            "status": status,
            "thresholds": {"daily_loss": DAILY_LOSS_THRESHOLD, "drawdown": DRAWDOWN_THRESHOLD},
            "alerts": [
                {"id": a.id, "content": a.content, "triggered_at": a.triggered_at}
                for a in alerts
            ],
        }
    finally:
        db.close()


# ---------------- 年度收益仪表盘 ----------------

def get_dashboard() -> dict:
    """年度收益仪表盘：实时年收益率 + 距 80/60/50 目标进度 + 单月/周盈亏。"""
    today = dt.date.today()
    year = today.year
    db = SessionLocal()
    try:
        eq = current_equity(year)
        monthly, weekly = _realized_by_period(db, year)
        open_count = db.query(SimPosition).filter(SimPosition.status == "open").count()
        goals = []
        for target in GOAL_TARGETS:
            progress = eq["ytd_pct"] / target * 100 if target > 0 else 0.0
            goals.append({
                "target": target,
                "progress": round(min(max(progress, 0.0), 200.0), 1),
                "gap": round(target - eq["ytd_pct"], 2),  # 还差多少个百分点（负=已超过）
                "reached": eq["ytd_pct"] >= target,
            })
        days_total = (dt.date(year, 12, 31) - dt.date(year, 1, 1)).days + 1
        days_elapsed = (today - dt.date(year, 1, 1)).days + 1
        days_remaining = max(days_total - days_elapsed, 0)
        months_remaining = max(days_remaining / 30.44, 0.1)
        # 达成路径：为达各目标，剩余时间需要的月均收益
        paths = []
        for g in goals:
            gap = max(g["target"] - eq["ytd_pct"], 0.0)
            paths.append({
                "target": g["target"],
                "required_monthly": round(gap / months_remaining, 2),
                "gap": round(gap, 2),
            })
        return {
            "year": year,
            **eq,
            "goals": goals,
            "path": {
                "days_elapsed": days_elapsed,
                "days_total": days_total,
                "days_remaining": days_remaining,
                "progress_time_pct": round(days_elapsed / days_total * 100, 1),
                "targets": paths,
            },
            "monthly": monthly,
            "weekly": weekly,
            "open_count": open_count,
            "days_elapsed": days_elapsed,
            "days_total": days_total,
        }
    finally:
        db.close()


# ---------------- 持仓集中度监控 ----------------

def get_concentration() -> dict:
    """持仓集中度：单票>30%、单行业>50% 提醒（基于模拟盘持仓）。"""
    db = SessionLocal()
    try:
        positions = _open_positions(db)
        result = calc_concentration(positions)
        result["positions"] = positions
        return result
    finally:
        db.close()


# ---------------- 交易计划执行跟踪 ----------------

def _plan_to_dict(p: TradePlan) -> dict:
    return {
        "id": p.id, "ts_code": p.ts_code, "symbol": p.symbol, "name": p.name,
        "plan_date": p.plan_date, "buy_logic": p.buy_logic,
        "entry_price": p.entry_price, "stop_price": p.stop_price, "target_price": p.target_price,
        "position_pct": p.position_pct, "status": p.status,
        "exec_date": p.exec_date, "exec_price": p.exec_price,
        "exit_date": p.exit_date, "exit_price": p.exit_price,
        "exit_reason": p.exit_reason, "result_pnl_pct": p.result_pnl_pct,
        "review": p.review, "created_at": p.created_at,
        "odds": plan_odds(p.entry_price, p.stop_price, p.target_price),
    }


def create_plan(ts_code: str, symbol: str, name: str, plan_date: str, buy_logic: str,
                entry_price: float | None, stop_price: float | None, target_price: float | None,
                position_pct: float | None) -> dict:
    db = SessionLocal()
    try:
        row = TradePlan(
            ts_code=ts_code, symbol=symbol, name=name, plan_date=plan_date,
            buy_logic=buy_logic or "", entry_price=entry_price, stop_price=stop_price,
            target_price=target_price, position_pct=position_pct,
            created_at=dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _plan_to_dict(row)
    finally:
        db.close()


def list_plans(status: str = "") -> list[dict]:
    db = SessionLocal()
    try:
        q = db.query(TradePlan)
        if status:
            q = q.filter(TradePlan.status == status)
        rows = q.order_by(TradePlan.id.desc()).all()
        return [_plan_to_dict(r) for r in rows]
    finally:
        db.close()


def update_plan(plan_id: int, **fields) -> dict | None:
    db = SessionLocal()
    try:
        row = db.get(TradePlan, plan_id)
        if row is None:
            return None
        for k, v in fields.items():
            if hasattr(row, k):
                setattr(row, k, v)
        db.commit()
        db.refresh(row)
        return _plan_to_dict(row)
    finally:
        db.close()


def delete_plan(plan_id: int) -> bool:
    db = SessionLocal()
    try:
        row = db.get(TradePlan, plan_id)
        if row is None:
            return False
        db.delete(row)
        db.commit()
        return True
    finally:
        db.close()


def mark_executed(plan_id: int, exec_date: str, exec_price: float) -> dict | None:
    return update_plan(plan_id, status="executed", exec_date=exec_date, exec_price=exec_price)


def mark_closed(plan_id: int, exit_date: str, exit_price: float, exit_reason: str = "") -> dict | None:
    db = SessionLocal()
    try:
        row = db.get(TradePlan, plan_id)
        if row is None:
            return None
        row.status = "closed"
        row.exit_date = exit_date
        row.exit_price = exit_price
        row.exit_reason = exit_reason
        if row.exec_price and exit_price:
            row.result_pnl_pct = round((exit_price - row.exec_price) / row.exec_price * 100, 2)
        db.commit()
        db.refresh(row)
        return _plan_to_dict(row)
    finally:
        db.close()


def mark_abandoned(plan_id: int, reason: str = "") -> dict | None:
    return update_plan(plan_id, status="abandoned", review=reason)


def get_plan_review(plan_id: int) -> dict | None:
    """交易计划复盘对照：计划 vs 实际执行。"""
    db = SessionLocal()
    try:
        row = db.get(TradePlan, plan_id)
        if row is None:
            return None
        data = _plan_to_dict(row)
        if row.status == "closed" and row.exec_price:
            verdict = plan_verdict(row.entry_price, row.exec_price, row.stop_price,
                                   row.target_price, row.exit_price, row.exit_reason)
            verdict["odds"] = plan_odds(row.entry_price, row.stop_price, row.target_price)
            data["verdict"] = verdict
        return data
    finally:
        db.close()


def resolve_stock(code: str) -> dict | None:
    """由 6 位代码解析 ts_code/名称。"""
    db = SessionLocal()
    try:
        stock = (
            db.query(StockBasic)
            .filter((StockBasic.symbol == code) | (StockBasic.ts_code == code))
            .first()
        )
        if stock is None:
            return None
        return {"ts_code": stock.ts_code, "symbol": stock.symbol, "name": stock.name}
    finally:
        db.close()
