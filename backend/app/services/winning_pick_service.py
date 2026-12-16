# -*- coding: utf-8 -*-
"""必胜股票排序服务（新工程攻坚：必胜股票筛选引擎的产品化）。

每天盘后：取每只股票「ann_date ≤ 今天」的最新业绩验证因子
（毛利率环比 + 合同负债同比），全市场 z-score 等权组合分排序，选 top N
（必胜候选），落库 winning_pick 供决策台展示。

铁律：point-in-time（只用已披露因子）；组合分 = 截面 z-score 等权。
"""
from __future__ import annotations

from datetime import date

import numpy as np

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.fundamental_factor import FundamentalFactor
from app.models.stock import StockBasic
from app.models.winning_pick import WinningPick
from app.services.three_piece_config import stop_for_line

logger = get_logger("winning_pick", "calc")


def _latest_factors(db, pick_date: str) -> dict[str, tuple[str, float, float]]:
    """每只股票 ann_date ≤ pick_date 的最新因子，返回 {ts_code: (ann_date, gm_qoq, cl_yoy)}。"""
    rows = db.query(FundamentalFactor).filter(FundamentalFactor.ann_date <= pick_date).all()
    out: dict[str, tuple[str, float, float]] = {}
    for r in rows:
        if r.gross_margin_qoq is None or r.contract_liab_yoy is None:
            continue
        cur = out.get(r.ts_code)
        if cur is None or (r.ann_date or "") > cur[0]:
            out[r.ts_code] = (r.ann_date, float(r.gross_margin_qoq), float(r.contract_liab_yoy))
    return out


def compute_winning_picks(pick_date: str = "", top_n: int = 20, db=None) -> dict:
    """盘后算必胜候选：最新因子 z-score 组合分排序 top N，落库（幂等重跑覆盖）。"""
    pick_date = pick_date or date.today().isoformat()
    own_db = db is None
    if db is None:
        db = SessionLocal()
    try:
        factors = _latest_factors(db, pick_date)
        if not factors:
            return {"pick_date": pick_date, "rows": 0, "error": "无已披露因子"}

        # 环境闸门（DSH 自主逻辑①环境层）：ice_only 模式 = 只在冰点空仓、退潮持有。
        # 依据（2026-10-21 老大拍板①）：策略是「防守型 beta」（弱市抗跌），退潮期持有让优势发挥，
        # 只在冰点（最差）空仓。strict 模式（退潮也空仓）会错杀唯一的优势段。
        regime = ""
        try:
            from app.services.regime_service import get_market_state

            ms = get_market_state(pick_date, mode="ice_only")
            regime = ms.get("state", "")
        except Exception:  # noqa: BLE001  环境判断失败不阻断选股，只缺标注
            logger.warning("环境判断失败（不影响选股），regime 留空")

        # 全市场截面 z-score
        gm = np.asarray([v[1] for v in factors.values()], dtype=float)
        cl = np.asarray([v[2] for v in factors.values()], dtype=float)
        z_gm = (gm - gm.mean()) / (gm.std() + 1e-9)
        z_cl = (cl - cl.mean()) / (cl.std() + 1e-9)
        # 2026-12-16 A2 预埋：读版本化因子权重（无激活行 ⇒ 默认 {gm_qoq:1.0, cl_yoy:1.0} ⇒ 与旧等权逐值一致）
        from app.services.factor_weight_service import get_active_weights

        fw = get_active_weights(db, pick_date)
        combo = z_gm * fw.get("gm_qoq", 1.0) + z_cl * fw.get("cl_yoy", 1.0)

        names = {ts: name for ts, name in db.query(StockBasic.ts_code, StockBasic.name).all()}

        order = sorted(range(len(combo)), key=lambda i: combo[i], reverse=True)
        ts_list = list(factors.keys())
        top = order[:top_n]

        # B4 拥挤度开关（默认关）：开 ⇒ 拥挤板块（换手>市场均值2倍 且 60日新高）候选 position_cap 5.0→2.5
        crowding_on = False
        crowded_symbols: set[str] = set()
        try:
            from app.core.config import settings as _settings

            crowding_on = bool(getattr(_settings, "crowding_gate_enabled", False))
            if crowding_on:
                from app.services.crowding_service import get_crowding

                crowded_symbols = set(get_crowding(as_of=pick_date, db=db).get("crowded_symbols") or [])
        except Exception:  # noqa: BLE001  拥挤度读取失败不得阻断选股（回退关闭态）
            crowding_on = False

        # 幂等覆盖：先删当日旧记录
        db.query(WinningPick).filter(WinningPick.pick_date == pick_date).delete()
        for rank, i in enumerate(top, start=1):
            ts = ts_list[i]
            pos_cap = 5.0
            if crowding_on and ts.split(".")[0] in crowded_symbols:
                from app.quant.position_scale import position_scale

                pos_cap = round(5.0 * position_scale(crowding_scale=0.5), 2)
            db.add(WinningPick(
                pick_date=pick_date, ts_code=ts, name=names.get(ts, ""),
                rank=rank, combo_score=round(float(combo[i]), 4),
                gross_margin_qoq=round(float(gm[i]), 2),
                contract_liab_yoy=round(float(cl[i]), 2),
                regime=regime,
                # 执行层止损：**2026-11-06 老大拍板改**，原硬编码 -8%（无实测依据，v3 §18.4/§19
                # 判其外样本过拟合）。改取三件套锁档真源 three_piece_config.stop_for_line("long")
                # = −5%（长线档：hold 10 / stop −5%，valid 段 43.0%/2.01/+1.33% 三条件全过）。
                # 注意：60 日持有档本身没有实测止损值，−5% 是「锁档长线档」的最近借用，
                # 等影子样本出来后按真实胜率再定；改值只动 three_piece_config.STOP_PCT。
                stop_pct=round(stop_for_line("long") * 100.0, 2),
                position_cap=pos_cap,   # 执行层：单票仓位上限 5%（B4 开启且拥挤 ⇒ 2.5）
            ))
        db.commit()
        logger.info("必胜候选计算完成：%d 只（%s）", len(top), pick_date)
        return {"pick_date": pick_date, "rows": len(top), "pool": len(factors)}
    finally:
        if own_db:
            db.close()
