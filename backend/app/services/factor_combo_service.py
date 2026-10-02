"""动态因子组合服务（AlphaForge 简化版）—— 2026-09-22 立。

依据（我亲跑实测，`scripts/dsh_quant_direction_scan.py`）：
  动态 top3（每期按滚动 IC 取 |IC| 最大 3 因子 + 定向合成 + 环境闸门）
  = 累计 +50.2% / 回撤 **15.2%** / 夏普 **1.33**
  优于单反转（+54.5% / 24.7% / 1.00）——收益相当、**回撤砍 38%、夏普提 33%**。
  4 因子滚动 IC 全为负（~~ret20 −0.062 / turn_proxy −0.055 / vol20 −0.061 / amt_rel −0.036~~）
  ⇒ 全部取低值端（「避强 + 低波 + 缩量 + 反转」同向）。

【IC 复算 · 2026-09-25 派单 20260925-0046】上述旧值**已废**（复现不出，见下），实测两组：
  · 模块运行口径 `compute_ic_map`（日频截面、window=12、as_of 2026-09-22）：
      ret20 −0.1465（口径修正前 −0.1460，**不变号**，仅差 −0.0005）
      turn_proxy −0.1263 / vol20 **+0.0522** / amt_rel −0.1207（三者逐位不变）
  · 研究脚本口径 `scripts/dsh_quant_direction_scan.py`（周频 rebal、window=12 期、末期 2026-09-11）：
      ret20 −0.1641 / turn_proxy −0.1020 / vol20 −0.1408 / amt_rel −0.0726
  ⚠ 两条实测结论（影响因子定向，**本单不动 IC 窗/阈值**，留待裁定）：
    ① 旧值非「错误口径」产物 —— 脚本里 ret20 本来就是 `cp`（Π(1+pct_chg/100)）累乘，属复权口径；
       且两口径对 IC 的影响仅 0.0002（横截面秩相关对少数除权样本不敏感）。
    ② 模块运行口径下 **vol20 的 IC 为正**，docstring 的「全为负」不成立 ⇒ `apply_factor_combo`
       当前会给 vol20 取**高值端**，与「低波」叙述相反。

方法：每期算各因子的滚动 IC（横截面 Spearman 秩相关），按 |IC| 取 top-N 因子，
按 IC 符号定向合成（正 IC 取高值端、负 IC 取低值端）→ 组合分数。

纪律：纯函数优先；IC 计算重（需全市场历史），进程内缓存（TTL 按日）。
"""

from __future__ import annotations

import datetime as dt

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.services.direction_filter import compute_ret20
from app.services.forward_return import cum_return_pct

logger = get_logger("factor_combo", "calc")

FACTORS = ["ret20", "turn_proxy", "vol20", "amt_rel"]
DEFAULT_TOP_N = 3
DEFAULT_WINDOW = 12

# 进程内 IC 缓存：{as_of_date: {factor: rolling_ic}}
_IC_CACHE: dict[str, dict[str, float]] = {}


def _z_map(vals: dict[str, float]) -> dict[str, float]:
    """横截面 z 分数。"""
    xs = [v for v in vals.values() if v is not None]
    if len(xs) < 2:
        return {k: 0.0 for k in vals}
    mean = sum(xs) / len(xs)
    var = sum((v - mean) ** 2 for v in xs) / len(xs)
    sd = var ** 0.5
    if sd == 0:
        return {k: 0.0 for k in vals}
    return {k: ((v - mean) / sd if v is not None else 0.0) for k, v in vals.items()}


def _pct_ratio(pct) -> float | None:
    """`pct_chg`（百分数）→ 日收益小数。**缺失保留 `None`，绝不填 0**（派单 `20260925-1716` §二）。"""
    return (pct / 100.0) if pct is not None else None


def _ret20(rs20) -> float | None:
    """20 日累计收益（复权口径）。**含 `None` ⇒ 整条 `None`**。

    ⚠ 守卫必须落在**调用点**，不能指望 `compute_ret20` 自带的那句：
      `direction_filter.py:59` 先 `hist = [float(v) for v in …]`、L60-61 才 `any(v is None …)`
      ⇒ 传入 `None` 在 `float()` 就 `TypeError`，**那句守卫不可达**。
    派单 `20260925-1716` §二「`compute_ret20` 已有 `None` 守卫，直接让它生效」的前提**经实测不成立**
    （本探针首跑即被它打崩，见回执）。`compute_ret20` 本体按该单 §五 **不动**，故守卫落在这里。
    """
    if any(r is None for r in rs20):
        return None
    return compute_ret20(rs20, 20)


def _vol20(rs20) -> float | None:
    """20 日日收益的总体标准差（小数）。**含 `None` 即整条 `None`**（与 `ret20` 同口径，选项 a）。

    旧写 `sum(rs20)/len(rs20)` 在 `None` 上会 `TypeError` ⇒ 这也是「NULL 当 0%」必须一并收口的原因。
    """
    if any(r is None for r in rs20):
        return None
    mean_r = sum(rs20) / len(rs20)
    return (sum((v - mean_r) ** 2 for v in rs20) / len(rs20)) ** 0.5


def compute_ic_map(as_of: str | None = None, window: int = DEFAULT_WINDOW,
                   lookback: int = 90) -> dict[str, float]:
    """算各因子的滚动 IC（用 as_of 之前的历史，周频，window 期均值）。

    每期（5 交易日）算横截面 Spearman(因子值, 未来 5 日收益)，再滚动 window 期求均值。
    重计算（全市场历史），进程内缓存按 as_of 日。

    `as_of`（Q1b 修复 2026-10-02）：**真日期过滤**（`trade_date <= as_of`）＋进缓存键；
    未传时取全表最新（原行为）。原先只作缓存键、不进 SQL ⇒ 回放历史日会吃到未来 kline。
    """
    from sqlalchemy import select

    from app.models.kline import KlineDaily

    key = as_of or "latest"
    if key in _IC_CACHE:
        return _IC_CACHE[key]

    db = SessionLocal()
    try:
        # 取最近 lookback 个交易日的全市场数据（剔 ST/北交所由 ts_code 判断粗略处理）
        # Q1b 修复（2026-10-02 P0 单）：as_of **必须做真日期过滤**（`trade_date <= as_of`）。
        #   原先 as_of 只作缓存键、不进 SQL ⇒ 回放到历史日 D 时会吃到 D 之后的 kline，
        #   算出的 IC 含未来信息（实测：as_of=09-01 与 09-30 返回**逐位相同**的 IC）。
        stmt = select(KlineDaily.trade_date).distinct()
        if as_of:
            stmt = stmt.where(KlineDaily.trade_date <= as_of)
        dates = [
            r[0] for r in db.execute(
                stmt.order_by(KlineDaily.trade_date.desc()).limit(lookback)
            ).fetchall()
        ]
        if not dates:
            return {}
        dates = sorted(dates)
        start = dates[0]

        rows_stmt = (
            select(KlineDaily.ts_code, KlineDaily.trade_date,
                   KlineDaily.close, KlineDaily.pct_chg, KlineDaily.vol, KlineDaily.amount)
            .where(KlineDaily.trade_date >= start)
            .order_by(KlineDaily.ts_code, KlineDaily.trade_date)
        )
        if as_of:
            rows_stmt = rows_stmt.where(KlineDaily.trade_date <= as_of)
        rows = db.execute(rows_stmt).all()
    finally:
        db.close()

    # 按 ts_code 组织
    from collections import defaultdict

    by_code: dict[str, list] = defaultdict(list)
    for ts, td, close, pct, vol, amt in rows:
        by_code[ts].append((td, close, _pct_ratio(pct), vol, amt))

    # 逐只算因子 + fwd5
    snap_by_date: dict[str, dict[str, dict]] = defaultdict(dict)
    for ts, seq in by_code.items():
        seq = sorted(seq, key=lambda x: x[0])
        n = len(seq)
        for i in range(n):
            td, close, r, vol, amt = seq[i]
            if i < 60 or i + 5 >= n:
                continue
            rs20 = [x[2] for x in seq[i - 19:i + 1]]  # 最近 20 个日收益（含当日）
            # ret20 口径（2026-09-25 派单 20260925-0046 裁定）：**Π(1+pct_chg/100) 累乘**，
            # 复用 direction_filter.compute_ret20（禁第二份复写）。禁用 close[i]/close[i-20]-1：
            # 复合序列跨除权日会造假暴跌（300803.SZ @2026-09-22 实测 -27.55% vs 真值 +5.06%）。
            # 窗口与原式端点对齐：原式 = Π(1+r[k]) , k∈[i-19, i] 共 20 个日收益。
            ret20 = _ret20(rs20)
            vols60 = [x[3] for x in seq[i - 59:i + 1] if x[3]]
            turn = (vol / (sum(vols60) / len(vols60))) if vols60 and vol else None
            vol20 = _vol20(rs20)
            amts20 = [x[4] for x in seq[i - 19:i + 1] if x[4]]
            amt_rel = (amt / (sum(amts20) / len(amts20))) if amts20 and amt else None
            # fwd5 口径（2026-09-25 派单 20260925-1716 §一）：原 `c5/close - 1` 同为裸 close 端点比值
            # ⇒ 除权日会把假暴跌写进 IC 目标。现改复权口径（逐日累乘 pct_chg），窗口与原式对齐（i+1..i+5）。
            fwd5 = cum_return_pct([x[2] for x in seq[i + 1:i + 6]])
            if None in (ret20, turn, vol20, amt_rel, fwd5):
                continue
            snap_by_date[td][ts] = {
                "ret20": ret20, "turn_proxy": turn, "vol20": vol20, "amt_rel": amt_rel, "fwd5": fwd5,
            }

    # 每期 IC（Spearman 秩相关）
    ic_by_date: dict[str, dict[str, float]] = {}
    for td in sorted(snap_by_date.keys()):
        snap = snap_by_date[td]
        if len(snap) < 100:
            continue
        codes = list(snap.keys())

        def _rank(vals):
            order = sorted(range(len(vals)), key=lambda i: vals[i])
            ranks = [0.0] * len(vals)
            for pos, i in enumerate(order):
                ranks[i] = float(pos)
            return ranks

        fwd = [snap[c]["fwd5"] for c in codes]
        fwd_rank = _rank(fwd)
        ics = {}
        for f in FACTORS:
            fv = [snap[c][f] for c in codes]
            fv_rank = _rank(fv)
            n = len(codes)
            mf = sum(fv_rank) / n
            my = sum(fwd_rank) / n
            cov = sum((fv_rank[i] - mf) * (fwd_rank[i] - my) for i in range(n))
            sf = sum((fv_rank[i] - mf) ** 2 for i in range(n)) ** 0.5
            sy = sum((fwd_rank[i] - my) ** 2 for i in range(n)) ** 0.5
            ics[f] = (cov / (sf * sy)) if sf and sy else 0.0
        ic_by_date[td] = ics

    # 滚动 window 期均值
    ds = sorted(ic_by_date.keys())
    out: dict[str, float] = {}
    for f in FACTORS:
        vals = [ic_by_date[d][f] for d in ds[-window:]] if ds else []
        out[f] = (sum(vals) / len(vals)) if vals else 0.0
    _IC_CACHE[key] = out
    return out


def build_factor_values(db, ts_codes: list[str], as_of: str | None = None,
                        limit: int = 90) -> dict[str, dict[str, float]]:
    """对候选股票算 4 个因子值：{factor: {ts_code: value}}。

    反前视：只取 as_of（含）之前的 K 线；历史不足的因子值缺失（不参与合成）。
    """
    from sqlalchemy import select

    from app.models.kline import KlineDaily

    q = (
        select(KlineDaily.ts_code, KlineDaily.trade_date, KlineDaily.close,
               KlineDaily.pct_chg, KlineDaily.vol, KlineDaily.amount)
        .where(KlineDaily.ts_code.in_(ts_codes))
    )
    if as_of:
        q = q.where(KlineDaily.trade_date <= as_of)
    rows = db.execute(q.order_by(KlineDaily.ts_code, KlineDaily.trade_date)).all()

    from collections import defaultdict

    by_code: dict[str, list] = defaultdict(list)
    for ts, td, close, pct, vol, amt in rows:
        by_code[ts].append((td, close, _pct_ratio(pct), vol, amt))

    out: dict[str, dict[str, float]] = {f: {} for f in FACTORS}
    for ts, seq in by_code.items():
        seq = sorted(seq, key=lambda x: x[0])[-limit:]
        i = len(seq) - 1
        if i < 60:
            continue
        vol, amt = seq[i][3], seq[i][4]
        rs20 = [x[2] for x in seq[i - 19:i + 1]]  # 最近 20 个日收益（含当日）
        # 同上：ret20 用 pct_chg 累乘（复权口径），窗口端点与旧式 i-20→i 对齐
        ret20 = _ret20(rs20)
        if ret20 is not None:
            out["ret20"][ts] = ret20
        vols60 = [x[3] for x in seq[i - 59:i + 1] if x[3]]
        if vols60 and vol:
            out["turn_proxy"][ts] = vol / (sum(vols60) / len(vols60))
        v20 = _vol20(rs20)
        if v20 is not None:
            out["vol20"][ts] = v20
        amts20 = [x[4] for x in seq[i - 19:i + 1] if x[4]]
        if amts20 and amt:
            out["amt_rel"][ts] = amt / (sum(amts20) / len(amts20))
    return out


def apply_factor_combo(items: list[dict], date: str | None = None, db=None,
                       top_n: int = DEFAULT_TOP_N, score_key: str = "score",
                       factor_maps: dict | None = None) -> list[dict]:
    """动态因子组合：对候选按 IC 选 top-N 因子 + 横截面 z + 定向合成 → 写 score_adj。

    factor_maps: {factor: {ts_code: value}}（外部已算好时传入；否则内部从 kline 算）。
    内部异常一律吞掉记日志、返回原 items（旁路不得打挂主链）。
    """
    if not items:
        return []
    own_db = db is None
    try:
        ic_map = compute_ic_map(date)
        if not ic_map:
            return items
        chosen = sorted(ic_map.items(), key=lambda kv: -abs(kv[1]))[:top_n]

        codes = [str(it.get("ts_code") or "") for it in items if it.get("ts_code")]
        if factor_maps is None:
            if own_db:
                db = SessionLocal()
            factor_maps = build_factor_values(db, codes, as_of=date) if codes else {}

        # 各因子的横截面 z（用全候选统计）
        z_maps = {f: _z_map(factor_maps.get(f, {})) for f, _ in chosen}

        out = []
        for it in items:
            row = dict(it)
            code = str(row.get("ts_code") or "")
            score = row.get(score_key)
            base = float(score) if isinstance(score, (int, float)) else 0.0
            z_sum, n_f = 0.0, 0
            for f, ic in chosen:
                z = z_maps.get(f, {}).get(code)
                if z is None:
                    continue
                z_sum += (1 if ic >= 0 else -1) * z
                n_f += 1
            combo_z = (z_sum / n_f) if n_f else None
            row["combo_ic"] = {f: round(ic, 4) for f, ic in chosen}
            row["combo_z"] = round(combo_z, 4) if combo_z is not None else None
            # 切换后的分数 = 纯因子组合分（回测口径：score = Σ sign(IC)·z，取 topN）；
            # 无因子值（数据不足）则保留原分，不因数据缺口误杀。
            row["score_adj"] = combo_z if combo_z is not None else base
            out.append(row)
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("动态因子组合失败（返回原候选）: %s", exc)
        return items
    finally:
        if own_db and db is not None:
            db.close()
