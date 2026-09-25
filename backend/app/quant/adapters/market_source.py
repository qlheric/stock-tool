"""DB → 引擎输入（阶 1）· 只被影子脚本调用，不改现有链路。

设计依据：r380 设计件 §3.1 四条契约硬条款（条款 1/2/4 在 `contracts.py` 构造期强制）。

**环境源刻意不在这里选边**：`env_map` 由调用方显式传入。理由 —— 环境四态全仓有两套算法
（生产 `regime_service.get_market_state()` 用滚动分位 vs 离线脚本 `dsh_quant_direction_scan.load_env()`
从 K 线重算），`HybridConfig.gate="strict"` 直接吃这个标签 ⇒ **谁权威未裁定前擅自选一套 =
闸门开合不可复现**（设计件 §2(a) / §7 风险 3）。**权威源归属已列为待 DSH 裁项**（§8 请示 1）。
"""

from __future__ import annotations

from sqlalchemy import select

from app.models.kline import KlineDaily
from app.models.stock import StockBasic
from app.quant.adapters.contracts import KlineBundle
from app.services.emotion_service import is_st_by_name


def load_bundle(
    db,
    start: str,
    end: str,
    *,
    as_of: str,
    env_map: dict[str, str],
    ts_codes: list[str] | None = None,
) -> KlineBundle:
    """读 `[start, end]`（闭区间）K 线快照 → `KlineBundle`。

    参数
    ----
    db       : SQLAlchemy Session。
    start/end: **必填**、闭区间、`YYYY-MM-DD`。**没有「最新」默认值** —— 当日 K 线 20:00
               才落库，盘中取「最新」永远取到 T−1（`v1.8.72①`：任务时点必须晚于数据源就绪刻）。
    as_of    : 本捆包生成刻（如 `2026-09-23 20:15`），随结果一路带到 API 出口。
    env_map  : 环境四态 `{trade_date: 冰点/退潮/复苏/高潮}`，**由调用方给**，见模块 docstring。
    ts_codes : 可选取子集（影子脚本做同构子集抽取时用，省内存）。

    异常
    ----
    区间内无数据 ⇒ RAISE（空捆包会让下游「全绿但什么都没跑」）；
    有票不在 `stock_basic` ⇒ RAISE（ST 档取不到，不许默认 False）。
    """
    if not start or not end:
        raise ValueError("start/end 必填：本适配层不提供「最新」语义（v1.8.72①）")

    q = (
        select(
            KlineDaily.ts_code, KlineDaily.trade_date,
            KlineDaily.open, KlineDaily.close, KlineDaily.low, KlineDaily.pre_close,
        )
        .where(KlineDaily.trade_date >= start, KlineDaily.trade_date <= end)
        .order_by(KlineDaily.ts_code, KlineDaily.trade_date)
    )
    if ts_codes:
        q = q.where(KlineDaily.ts_code.in_(list(ts_codes)))
    rows = db.execute(q).all()
    if not rows:
        raise ValueError(
            f"区间 [{start}, {end}] 内无 K 线数据 —— 拒绝产出空捆包（空捆包 = 静默假绿）"
        )

    close_map: dict[str, dict[str, float | None]] = {}
    preclose_map: dict[str, dict[str, float | None]] = {}
    open_map: dict[str, dict[str, float | None]] = {}
    low_map: dict[str, dict[str, float | None]] = {}
    dates: set[str] = set()
    for ts_code, trade_date, o, c, lo, pc in rows:
        dates.add(trade_date)
        close_map.setdefault(ts_code, {})[trade_date] = c
        preclose_map.setdefault(ts_code, {})[trade_date] = pc
        open_map.setdefault(ts_code, {})[trade_date] = o
        low_map.setdefault(ts_code, {})[trade_date] = lo

    name_by_code = dict(db.execute(select(StockBasic.ts_code, StockBasic.name)).all())
    missing = sorted(c for c in close_map if c not in name_by_code)
    if missing:
        # 注意：本条消息含 `%` 字面量（±10%），一律用 f-string，**禁用 `%` 格式化**
        # （否则 `10% 判` 会被当成格式符 ⇒ 抛 TypeError 掩盖真因）。
        raise ValueError(
            f"is_st_map 取不到来源：{len(missing)} 只票不在 stock_basic"
            f"（{', '.join(missing[:5])}…）⇒ 拒绝默认 False"
            "（ST 身份全判成非 ST = 静默错判）"
        )
    # ST 身份口径单点实现 —— `emotion_service.is_st_by_name`（DSH 2026-09-23 裁定：
    # 权威源 = emotion 语义，且**必须前后缀锚定**以杜绝 `"TEST"` 这类子串误命中）。
    # 2026-09-24 同步改名（原 `is_st_5pct`，派单 `20260924-0024`）：ST 5% 档已废除 ⇒
    # **该值不再影响涨跌停档位**（`market_rules.limit_pct` 的 `is_st` 已是显式 no-op）。
    # `is_st_map` 作为「ST 身份」面保留；`contracts.py` 的契约措辞（原写「±5% 档」）
    # 已于 2026-09-24 在 `r380 阶 1` 单（`20260924-0008`）同步改正 —— 契约保留、理由重写，
    # 两处文案与「ST 无独立档位」的事实对齐（行为仍逐位不变）。
    is_st_map = {c: is_st_by_name(name_by_code[c]) for c in close_map}

    return KlineBundle(
        dates=sorted(dates),
        close_map=close_map,
        preclose_map=preclose_map,
        open_map=open_map,
        low_map=low_map,
        is_st_map=is_st_map,
        env_map=dict(env_map or {}),
        as_of=as_of,
    )
