# -*- coding: utf-8 -*-
"""财务因子服务（任务13 首批 5 因子：roe/grossprofit_margin/netprofit_margin/dt_netprofit_yoy/debt_to_assets）。

职责分两段（均按学习笔记 2026-09-06 权威口径）：
1. 拉取+清洗+落库：fina_indicator 主源（5 因子字段全有），income 补 comp_type（fina_indicator 无此字段），
   清洗 = 去重(同 end_date 取最新 ann_date) + 分母 0 守卫(坏值记 None) + 金融股过滤(comp_type!=1 仅对毛利率/负债率)。
2. IC/IR 校验：月度截面 Spearman rank IC(因子值 vs 未来 1/3/5 日收益)，T-1 可见纪律（只用 ann_date ≤ 截面日）。

纯函数（_norm_float/_norm_date/dedup_latest_ann/build_factor_rows/spearman_ic/ic_summary/
_month_end_days）不碰网络与数据库，便于单元测试（防烧配额）。
"""
import bisect
from dataclasses import dataclass

import numpy as np
from sqlalchemy import func

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.financial_factor import FinancialFactor
from app.models.kline import KlineDaily
from app.models.stock import StockBasic

logger = get_logger("financial_factor", "calc")

# 5 个因子字段（fina_indicator 表内字段名，实测确认存在，单位=%）
FACTOR_FIELDS = ("roe", "grossprofit_margin", "netprofit_margin", "dt_netprofit_yoy", "debt_to_assets", "or_yoy", "q_sales_yoy")
# 需要过滤金融股的因子：金融股毛利率无意义（实测 000001.SZ grossprofit_margin=None）、负债率天然高
FINANCE_SENSITIVE = ("grossprofit_margin", "debt_to_assets")


# ---------------------------------------------------------------------------
# 纯函数：清洗与转换
# ---------------------------------------------------------------------------

def _norm_float(v) -> float | None:
    """numpy/pandas 的 NaN/Inf → None（SQLite Float 只存 None 表示缺失）。"""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if np.isnan(f) or np.isinf(f):
        return None
    return f


def _norm_date(v) -> str:
    """YYYYMMDD / YYYY-MM-DD → YYYY-MM-DD（容忍空值）。"""
    s = str(v or "").strip().replace("-", "")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) >= 8 else ""


def dedup_latest_ann(records: list[dict]) -> list[dict]:
    """同一 end_date 多次披露去重（预告→快报→正式报→更正），取最新 ann_date。

    实测确认 fina_indicator 同一 end_date 有多条记录（000001.SZ 41 条中 15 个 end_date 重复），
    且 fina_indicator 无 f_ann_date（仅 ann_date），故按 ann_date 去重（学习笔记口径退化版）。
    """
    latest: dict[str, dict] = {}
    for r in records:
        ed = (r.get("end_date") or "").strip()
        if not ed:
            continue
        cur = latest.get(ed)
        ann = (r.get("ann_date") or "").strip()
        if cur is None or ann > (cur.get("ann_date") or "").strip():
            latest[ed] = r
    return list(latest.values())


def build_factor_rows(fina_records: list[dict], comp_type: int = 1) -> list[dict]:
    """fina_indicator 原始记录 → 去重后的落库行（dict）。纯函数，不落库。"""
    rows = []
    for r in dedup_latest_ann(fina_records):
        ed = _norm_date(r.get("end_date"))
        ts_code = (r.get("ts_code") or "").strip()
        if not ed or not ts_code:
            continue
        row = {
            "ts_code": ts_code,
            "end_date": ed,
            "ann_date": _norm_date(r.get("ann_date")),
            "comp_type": comp_type,
        }
        for f in FACTOR_FIELDS:
            row[f] = _norm_float(r.get(f))
        rows.append(row)
    return rows


def latest_comp_type(income_records: list[dict]) -> int:
    """从 income 记录取最新 ann_date 那条的 comp_type（公司类型，默认 1 一般工商业）。

    income 接口不支持 period 全市场拉取（本账号 tier 实测 ts_code 必填），只能逐股 income(ts_code=...)
    补齐 comp_type。comp_type 稳定（公司类型不变），但多条报告期记录仍需显式取最大 ann_date 那条，
    不依赖「返回按 ann_date 降序」的源端顺序。坏值/缺失回退 1（一般工商业）。
    """
    latest = 1
    latest_ann = ""
    for r in income_records or []:
        ann = str(r.get("ann_date") or "").strip()
        ct = r.get("comp_type")
        if not ann or ct is None:
            continue
        try:
            ct = int(ct)
        except (TypeError, ValueError):
            continue
        if ann > latest_ann:
            latest_ann = ann
            latest = ct
    return latest


# ---------------------------------------------------------------------------
# 纯函数：IC/IR 统计
# ---------------------------------------------------------------------------

def _rank(x: np.ndarray) -> np.ndarray:
    """平均秩（并列值取平均秩），Spearman 的秩变换。"""
    from scipy.stats import rankdata

    return rankdata(x, method="average")


def spearman_ic(x, y) -> float | None:
    """横截面 Spearman rank IC（因子值 vs 未来收益）。

    样本 <3 或任一序列秩无变化（全同值）时返回 None（IC 无定义，不参与汇总）。
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    mask = ~(np.isnan(x) | np.isnan(y))
    x, y = x[mask], y[mask]
    if len(x) < 3:
        return None
    rx, ry = _rank(x), _rank(y)
    if np.std(rx) < 1e-12 or np.std(ry) < 1e-12:
        return None
    return float(np.corrcoef(rx, ry)[0, 1])


def ic_summary(ics: list[float | None]) -> dict:
    """IC 序列 → 汇总统计（均值/标准差/IR/t 值/p 值/样本数）。

    IR = mean/std（信息比率，单因子用 IC 序列的均值除以标准差）；t = mean/(std/√n)，
    p 用 t 分布双侧（df=n-1）。n=0 或 std=0 时相应字段为 None。
    """
    vals = [v for v in ics if v is not None and not np.isnan(v)]
    n = len(vals)
    if n == 0:
        return {"n": 0, "mean": None, "std": None, "ir": None, "t": None, "p": None}
    arr = np.asarray(vals, dtype=float)
    mean = float(arr.mean())
    std = float(arr.std(ddof=1)) if n > 1 else 0.0
    ir = (mean / std) if std > 1e-12 else None
    if n > 1 and std > 1e-12:
        t = float(mean / (std / np.sqrt(n)))
        from scipy.stats import t as tdist

        p = float(2 * tdist.sf(abs(t), df=n - 1))
    else:
        t = None
        p = None
    return {"n": n, "mean": mean, "std": std, "ir": ir, "t": t, "p": p}


def _month_end_days(days: list[str]) -> list[str]:
    """交易日列表里每月最后一个交易日（月度截面日集合）。"""
    out: list[str] = []
    for d in days:
        if not out or d[:7] != out[-1][:7]:
            out.append(d)
        else:
            out[-1] = d
    return out


@dataclass
class _Series:
    """单只股票：有序交易日 + 收盘价 + 报告期因子（ann_date/value 升序）。"""

    days: list[str]
    closes: list[float]
    ann_dates: list[str]
    values: list[float]


# ---------------------------------------------------------------------------
# 拉取 + 落库
# ---------------------------------------------------------------------------

def _sample_pool(db, limit: int | None) -> list[str]:
    """样本池：limit=None 取全 A 活跃非 ST 非北交所（扩池用）；否则最近交易日成交额前 N（排除 .BJ）。

    北交所 .BJ 日 K 永久缺口（memory 高频 #9）；ST 股财务失真——两者一并剔除。
    """
    if limit is None:
        rows = (
            db.query(StockBasic.ts_code)
            .filter(
                StockBasic.is_active == 1,
                ~StockBasic.name.like("%ST%"),
                ~StockBasic.ts_code.like("%.BJ"),
            )
            .all()
        )
        return [r[0] for r in rows]
    latest = db.query(func.max(KlineDaily.trade_date)).scalar()
    rows = (
        db.query(KlineDaily.ts_code)
        .filter(KlineDaily.trade_date == latest, ~KlineDaily.ts_code.like("%.BJ"))
        .order_by(KlineDaily.amount.desc())
        .limit(limit)
        .all()
    )
    return [r[0] for r in rows]


def upsert_financial_factor(db, rows: list[dict]) -> int:
    """幂等落库：按 (ts_code, end_date) 查重，存在则更新（重新拉取可能拿到更正），不存在则插入。"""
    n = 0
    for r in rows:
        existing = (
            db.query(FinancialFactor)
            .filter(FinancialFactor.ts_code == r["ts_code"], FinancialFactor.end_date == r["end_date"])
            .first()
        )
        if existing is None:
            db.add(FinancialFactor(**r))
        else:
            for k, v in r.items():
                if k not in ("ts_code", "end_date"):
                    setattr(existing, k, v)
        n += 1
    db.commit()
    return n


def fetch_financial_factors(limit: int | None = 300, start: str = "20230101", end: str = "") -> dict:
    """拉取样本池财务因子并落库（fina_indicator 主源 + income 逐股补 comp_type）。

    fina_indicator / income 均逐只股票拉取（两接口都不支持按报告期拉全市场，实测 period 参数报错
    需 ts_code——income 的「period 全市场批量」在本账号 tier 不成立，正确性优先于省配额）。
    0.5s/次节流由 adapter._throttle 控制。未配置 token 返回 skipped。
    """
    from app.collectors.tushare_adapter import get_adapter

    adapter = get_adapter()
    if adapter is None:
        logger.warning("Tushare 未配置 token，跳过财务因子拉取")
        return {"skipped": True, "reason": "no_token"}

    db = SessionLocal()
    ok = fail = rows = 0
    try:
        pool = _sample_pool(db, limit)
        mode = "全 A 扩池" if limit is None else "成交额前 %d" % limit
        logger.info("财务因子拉取：样本池 %d 只（%s）", len(pool), mode)
        for i, ts_code in enumerate(pool):
            try:
                fina = adapter.fina_indicator(ts_code, start, end)
                # comp_type 从 income 逐股补齐（fina_indicator 无 comp_type；income 不支持 period
                # 全市场，实测 ts_code 必填——逐股是 tier 现实下的唯一可行路径，正确性优先省配额）
                income = adapter.income(ts_code, start, end)
                factor_rows = build_factor_rows(fina, latest_comp_type(income))
                if factor_rows:
                    rows += upsert_financial_factor(db, factor_rows)
                ok += 1
            except Exception as exc:  # noqa: BLE001
                fail += 1
                logger.error("财务因子拉取失败 %s: %s", ts_code, exc)
            # 扩池长任务进度：每 500 只落一行进度，后台跑时可观测（防"静默长任务"）
            if (i + 1) % 500 == 0:
                logger.info("财务因子拉取进度：%d/%d，成功 %d，失败 %d，落库 %d 行", i + 1, len(pool), ok, fail, rows)
        logger.info("财务因子拉取完成：成功 %d，失败 %d，落库 %d 行", ok, fail, rows)
    finally:
        db.close()
    return {"ok": ok, "fail": fail, "rows": rows}


# ---------------------------------------------------------------------------
# IC/IR 校验
# ---------------------------------------------------------------------------

def compute_factor_ic(
    factor_name: str,
    horizons: tuple[int, ...] = (1, 3, 5),
    min_stocks: int = 20,
    db=None,
) -> dict:
    """对已落库的财务因子做 IC/IR 校验（月度截面）。

    截面日 = 样本池每月最后一个交易日；
    因子值 = 该股 ann_date ≤ 截面日 的最新报告值（T-1 可见纪律）；
    未来收益 = (截面日后第 N 个交易日收盘 - 截面日收盘) / 截面日收盘。
    毛利率/负债率因子自动过滤金融股（comp_type != 1）。
    返回 {"factor", "cross_sections", "horizons": {h: ic_summary(...)}}。
    """
    if factor_name not in FACTOR_FIELDS:
        return {"factor": factor_name, "error": f"未知因子，应为 {FACTOR_FIELDS}"}
    own_db = db is None
    if db is None:
        db = SessionLocal()
    try:
        fin_rows = db.query(FinancialFactor).all()
        if not fin_rows:
            return {"factor": factor_name, "error": "无财务因子数据，先跑 fetch_financial_factors"}
        # 过滤金融股（毛利率/负债率对金融股无意义）
        if factor_name in FINANCE_SENSITIVE:
            fin_rows = [r for r in fin_rows if (r.comp_type or 1) == 1]
        ts_codes = sorted({r.ts_code for r in fin_rows if getattr(r, factor_name) is not None})
        if not ts_codes:
            return {"factor": factor_name, "error": "过滤后无有效因子值"}

        # 财务因子：每只股票按 ann_date 升序的 (ann_date, value)
        factor_by_ts: dict[str, list[tuple[str, float]]] = {ts: [] for ts in ts_codes}
        for r in fin_rows:
            v = getattr(r, factor_name)
            ann = (r.ann_date or "").strip()
            # P1 空值兜底：空 ann_date 不参与截面。空串在排序里最前 → bisect_right
            # 命中 k=0，会把该行判成「任何截面日都可见」的未来函数；故此处直接排除。
            if v is None or not ann:
                continue
            factor_by_ts[r.ts_code].append((ann, float(v)))
        for ts in ts_codes:
            factor_by_ts[ts].sort(key=lambda p: p[0])

        # K 线：每只股票有序 (trade_date, close)
        krows = (
            db.query(KlineDaily.ts_code, KlineDaily.trade_date, KlineDaily.close)
            .filter(KlineDaily.ts_code.in_(ts_codes))
            .all()
        )
        series: dict[str, _Series] = {}
        for ts, td, close in krows:
            if close is None:
                continue
            s = series.setdefault(ts, _Series([], [], [], []))
            s.days.append(td)
            s.closes.append(float(close))
        for s in series.values():
            order = sorted(range(len(s.days)), key=lambda i: s.days[i])
            s.days = [s.days[i] for i in order]
            s.closes = [s.closes[i] for i in order]
        # 仅保留同时有因子与 K 线的股票
        for ts in list(series):
            if ts not in factor_by_ts or len(series[ts].days) < max(horizons) + 1:
                del series[ts]

        all_days = sorted({d for s in series.values() for d in s.days})
        cross_days = _month_end_days(all_days)

        ic_by_h: dict[int, list[float | None]] = {h: [] for h in horizons}
        for d in cross_days:
            for h in horizons:
                xs: list[float] = []
                ys: list[float] = []
                for ts, s in series.items():
                    # 截面日当天收盘（该股停牌无当日 K 线则跳过）
                    idx = bisect.bisect_left(s.days, d)
                    if idx >= len(s.days) or s.days[idx] != d:
                        continue
                    j = idx + h
                    if j >= len(s.closes):
                        continue
                    base = s.closes[idx]
                    if not base:
                        continue
                    # T-1 可见：ann_date ≤ 截面日 的最新报告
                    anns = factor_by_ts[ts]
                    k = bisect.bisect_right([a[0] for a in anns], d) - 1
                    if k < 0:
                        continue
                    xs.append(anns[k][1])
                    ys.append((s.closes[j] - base) / base)
                if len(xs) >= min_stocks:
                    ic_by_h[h].append(spearman_ic(xs, ys))

        return {
            "factor": factor_name,
            "cross_sections": len(cross_days),
            "min_stocks": min_stocks,
            "horizons": {h: ic_summary(ic_by_h[h]) for h in horizons},
        }
    finally:
        if own_db:
            db.close()
