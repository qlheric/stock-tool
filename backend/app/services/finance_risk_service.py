"""P2 排雷：财务暴雷预警服务。

按季度财务序列（report_date 升序）识别蒋静清单的 7 类信号，输出风险评分与证据。
纯函数 detect_finance_risk 不依赖数据库，可直接单测；
DB 函数 scan_finance_risk 统一走 app.core.database.SessionLocal（测试时可 monkeypatch）。
"""
from collections import defaultdict

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.enhance import FinancialMetric

logger = get_logger("finance_risk_service", "data")

# ---- 排雷规则常量 ----
SIGNAL_POINTS = 20            # 每条命中信号 +20 分
RISK_SCORE_CAP = 100          # 风险分封顶 100
SCAN_MIN_SCORE = 40           # 扫描时只保留 >=40 分的股票

# 现金流字段候选（经营现金流净额，判断"由正转负"；FinancialMetric 暂无，纯函数预留）
_OCF_FIELDS = ("ocf", "operating_cashflow", "cashflow", "net_ocf")
# 应收 / 存货增速字段候选（判断"最新增速显著高于营收增速"）
_RECEIVABLE_YOY_FIELDS = ("receivable_yoy", "accounts_receivable_yoy")
_INVENTORY_YOY_FIELDS = ("inventory_yoy")

# 信号 id -> 中文名（checked / signal_stats 统一使用）
SIGNAL_NAMES = {
    "revenue_decline": "营收恶化",
    "gross_margin_decline": "毛利率恶化",
    "profit_decline": "净利恶化",
    "roe_decline": "ROE 恶化",
    "high_debt": "高负债",
    "cashflow_turn_negative": "现金流由正转负",
    "receivable_inventory_abnormal": "应收/存货异常",
}


# ---------------- 纯函数（可单测） ----------------

def _to_quarter(report_date):
    """把 YYYY-MM-DD 报告期转成 YYYYQn 标签，用于 evidence。"""
    if not report_date:
        return "?"
    parts = str(report_date).split("-")
    if len(parts) < 2:
        return str(report_date)
    try:
        month = int(parts[1])
    except (TypeError, ValueError):
        return str(report_date)
    quarter = (month - 1) // 3 + 1
    return f"{parts[0]}Q{quarter}"


def _fmt(value):
    """数值格式化：保留 1 位小数并去掉多余的 .0（None / 非数值返回原文）。"""
    if value is None:
        return "?"
    try:
        fv = float(value)
    except (TypeError, ValueError):
        return str(value)
    return f"{fv:.1f}".rstrip("0").rstrip(".")


def _series(metrics, key):
    """提取某字段的有效序列 [(report_date, value)]，跳过 None / 非数值。"""
    out = []
    for m in metrics:
        if not isinstance(m, dict):
            continue
        v = m.get(key)
        if v is None:
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        out.append((m.get("report_date"), fv))
    return out


def _first_series(metrics, keys):
    """从候选字段中取第一个存在有效值的序列，返回 [(report_date, value)] 或 []。"""
    for key in keys:
        seq = _series(metrics, key)
        if seq:
            return seq
    return []


def _decline_evidence(seq):
    """连续 2 期下滑的 evidence：'期1→期2: 值1%→值2%'。"""
    return (f"{_to_quarter(seq[-2][0])}→{_to_quarter(seq[-1][0])}: "
            f"{_fmt(seq[-2][1])}%→{_fmt(seq[-1][1])}%")


def detect_finance_risk(metrics):
    """对单只股票的季度财务序列做排雷检测。

    metrics: 财务记录列表（已按 report_date 升序，dict 键与 FinancialMetric 列名一致，
             数值可能为 None）。None 视为无法判断、跳过该期；连续下滑至少需要 2 期有效数据。

    返回:
        {risk_score, risk_level, signals, checked, latest_report}
        - risk_score: 0-100，每条命中信号 +20，封顶 100
        - risk_level: "低风险"(<20) / "中风险"(20-59) / "高风险"(>=60)
        - signals: 命中信号列表 [{id, name, evidence}]
        - checked: 实际检查过的信号名（字段缺失 / 全 None 的信号不在此列）
        - latest_report: 最新报告期
    """
    metrics = metrics or []
    signals: list[dict] = []
    checked: list[str] = []

    # 最新报告期：从后往前找第一个非空 report_date
    latest_report = ""
    for m in reversed(metrics):
        if isinstance(m, dict) and m.get("report_date"):
            latest_report = str(m["report_date"])
            break

    # 1. 营收恶化：revenue_yoy 连续 2 期下滑且最新 < 0
    rev = _series(metrics, "revenue_yoy")
    if rev:
        checked.append(SIGNAL_NAMES["revenue_decline"])
        if len(rev) >= 2 and rev[-1][1] < rev[-2][1] and rev[-1][1] < 0:
            signals.append({"id": "revenue_decline", "name": SIGNAL_NAMES["revenue_decline"],
                            "evidence": _decline_evidence(rev)})

    # 2. 毛利率恶化：gross_margin 连续 2 期下滑（每期下滑 > 1pct）
    gm = _series(metrics, "gross_margin")
    if gm:
        checked.append(SIGNAL_NAMES["gross_margin_decline"])
        if len(gm) >= 2 and gm[-1][1] < gm[-2][1] - 1:
            signals.append({"id": "gross_margin_decline", "name": SIGNAL_NAMES["gross_margin_decline"],
                            "evidence": _decline_evidence(gm)})

    # 3. 净利恶化：profit_yoy 连续 2 期下滑且最新 < 0
    profit = _series(metrics, "profit_yoy")
    if profit:
        checked.append(SIGNAL_NAMES["profit_decline"])
        if len(profit) >= 2 and profit[-1][1] < profit[-2][1] and profit[-1][1] < 0:
            signals.append({"id": "profit_decline", "name": SIGNAL_NAMES["profit_decline"],
                            "evidence": _decline_evidence(profit)})

    # 4. ROE 恶化：roe 连续 2 期下滑且最新 < 5（%）
    roe = _series(metrics, "roe")
    if roe:
        checked.append(SIGNAL_NAMES["roe_decline"])
        if len(roe) >= 2 and roe[-1][1] < roe[-2][1] and roe[-1][1] < 5:
            signals.append({"id": "roe_decline", "name": SIGNAL_NAMES["roe_decline"],
                            "evidence": _decline_evidence(roe)})

    # 5. 高负债：最新 debt_ratio > 70（%）
    debt = _series(metrics, "debt_ratio")
    if debt:
        checked.append(SIGNAL_NAMES["high_debt"])
        if debt[-1][1] > 70:
            signals.append({"id": "high_debt", "name": SIGNAL_NAMES["high_debt"],
                            "evidence": f"{_to_quarter(debt[-1][0])}: {_fmt(debt[-1][1])}%"})

    # 6. 现金流由正转负：最新一期为负且上一期为正
    ocf = _first_series(metrics, _OCF_FIELDS)
    if ocf:
        checked.append(SIGNAL_NAMES["cashflow_turn_negative"])
        if len(ocf) >= 2 and ocf[-1][1] < 0 and ocf[-2][1] > 0:
            signals.append({"id": "cashflow_turn_negative", "name": SIGNAL_NAMES["cashflow_turn_negative"],
                            "evidence": (f"{_to_quarter(ocf[-2][0])}→{_to_quarter(ocf[-1][0])}: "
                                         f"{_fmt(ocf[-2][1])}→{_fmt(ocf[-1][1])}")})

    # 7. 应收/存货异常：最新一期增速显著高于营收增速（差 > 30pct）
    if rev:
        rec = _first_series(metrics, _RECEIVABLE_YOY_FIELDS)
        inv = _first_series(metrics, _INVENTORY_YOY_FIELDS)
        if rec or inv:
            checked.append(SIGNAL_NAMES["receivable_inventory_abnormal"])
            evidence = ""
            if rec and rec[-1][1] - rev[-1][1] > 30:
                evidence = (f"{_to_quarter(rec[-1][0])}: 应收增速 {_fmt(rec[-1][1])}% "
                            f"vs 营收增速 {_fmt(rev[-1][1])}%")
            elif inv and inv[-1][1] - rev[-1][1] > 30:
                evidence = (f"{_to_quarter(inv[-1][0])}: 存货增速 {_fmt(inv[-1][1])}% "
                            f"vs 营收增速 {_fmt(rev[-1][1])}%")
            if evidence:
                signals.append({"id": "receivable_inventory_abnormal",
                                "name": SIGNAL_NAMES["receivable_inventory_abnormal"],
                                "evidence": evidence})

    risk_score = min(len(signals) * SIGNAL_POINTS, RISK_SCORE_CAP)
    if risk_score < 20:
        risk_level = "低风险"
    elif risk_score >= 60:
        risk_level = "高风险"
    else:
        risk_level = "中风险"

    return {
        "risk_score": risk_score,
        "risk_level": risk_level,
        "signals": signals,
        "checked": checked,
        "latest_report": latest_report,
    }


# ---------------- DB 函数 ----------------

def scan_finance_risk(limit: int = 30) -> dict:
    """全市场财务排雷扫描。

    一次性取全表（约 7 万行）在 Python 内按 ts_code 聚合为 report_date 升序序列，
    逐股调用 detect_finance_risk，只保留 risk_score >= SCAN_MIN_SCORE 的股票，
    按分数降序返回前 limit 条。
    """
    with SessionLocal() as db:
        rows = (
            db.query(FinancialMetric)
            .order_by(FinancialMetric.ts_code, FinancialMetric.report_date)
            .all()
        )

    grouped: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        grouped[r.ts_code].append({
            "ts_code": r.ts_code,
            "report_date": r.report_date,
            "eps": r.eps,
            "bps": r.bps,
            "roe": r.roe,
            "revenue_yoy": r.revenue_yoy,
            "profit_yoy": r.profit_yoy,
            "gross_margin": r.gross_margin,
            "debt_ratio": r.debt_ratio,
        })

    risky: list[dict] = []
    signal_stats: dict[str, int] = defaultdict(int)
    for ts_code, seq in grouped.items():
        res = detect_finance_risk(seq)
        if res["risk_score"] < SCAN_MIN_SCORE:
            continue
        risky.append({
            "symbol": ts_code,
            "name": ts_code,  # financial_metric 无 name 列，用 symbol 兜底
            "risk_score": res["risk_score"],
            "risk_level": res["risk_level"],
            "signals": res["signals"],
            "latest_report": res["latest_report"],
        })
        for s in res["signals"]:
            signal_stats[s["id"]] += 1

    risky.sort(key=lambda x: -x["risk_score"])

    return {
        "total_scanned": len(grouped),
        # 截断前命中总数（2026-10-03 补 · DSH 派单 20261002-2210 · 排雷面板段）：
        # 原返回体只给切片后的 risky，前端 `TrapPage.tsx:56` 读 `risky.length`
        # ⇒ 用户会把"全市场只有 30 只（limit）有财务暴雷"当真。补 risky_total 与
        # limit 供前端判断是否被截断（前端接字段由豆包负责，本处不改前端）。
        "risky_total": len(risky),
        "limit": limit,
        "risky": risky[:limit],
        "signal_stats": {sid: signal_stats.get(sid, 0) for sid in SIGNAL_NAMES},
    }
