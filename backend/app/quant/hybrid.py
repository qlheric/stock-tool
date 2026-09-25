"""混合动态策略引擎（终极策略核心，量化引擎 P1）。

把五层串成整体策略，逐日回放/运行：
  ① 环境闸门（strict：退潮+冰点空仓）
  ② 方向过滤（信号由调用方传入，本模块不管选股——方向待进化）
  ③ 组合构建（conviction 加权 + 单票风险硬钳）
  ④ 退出规则（持有期固定止损，min(open, stop) 保守成交）
  ⑤ 涨停封板（真实可成交，一字板买不进）

纯函数：不连库，数据（K线快照/环境/信号）由调用方传入——回测喂历史、模拟盘喂实时、
未来实盘喂真实成交，同一条代码路径（抄 ai-hedge-fund run_cycle 思想）。

数据接口约定（全部 {ts_code: {trade_date: 值}} 或 {trade_date: [...]}）：
  - close_map / preclose_map / open_map / low_map：K 线快照，值 None 表示停牌/无数据
  - env_map：{trade_date: 环境}（冰点/退潮/复苏/高潮/未知）
  - signals_by_date：{trade_date: [Signal]}（rebal 日的选股信号，方向由外部进化决定）
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Sequence

from app.quant.engine import CycleRecord, run_cycle
from app.quant.ledger import Ledger
from app.quant.signal import Signal


@dataclass
class HybridConfig:
    stop_pct: float = -0.05          # 持有期固定止损（波段档 −5%）
    gate: str = "strict"             # strict=退潮+冰点空仓 / ice_only=只剔冰点 / off
    gate_envs: tuple = ("退潮", "冰点")  # strict 时空仓的环境
    max_position_pct: float = 0.10   # 单票上限（风险硬钳）
    max_gross_exposure: float = 1.0  # 总敞口上限
    gross_target: float = 1.0        # 目标总仓位
    initial_cash: float = 1_000_000.0

    def __post_init__(self) -> None:
        """止损档契约校验（DSH `20260923-1610` §一.2）：**越界即 RAISE**。

        两个真实陷阱值都**不抛异常、只表现为「行为异常」** ⇒ 必须靠契约拦，不许靠测试运气：
          · 正号（如 `0.08`）⇒ 止损线 = 成本×1.08 ⇒ **永不触发**（静默失效）
          · `0.0`           ⇒ 止损线 = 成本价      ⇒ **每日无理由清仓**
        """
        p = self.stop_pct
        # bool 是 int 子类 ⇒ 单独排除，否则 True 会被当成 1.0 混过去
        if isinstance(p, bool) or not isinstance(p, (int, float)):
            raise TypeError(
                f"stop_pct 必须是数字（收到 {type(p).__name__}: {p!r}）"
            )
        if not (-1.0 <= float(p) < 0.0):
            raise ValueError(
                f"stop_pct 越界: {p!r} —— 必须满足 -1 <= stop_pct < 0"
                "（正号 ⇒ 止损永不触发；0.0 ⇒ 每日清仓）"
            )


@dataclass
class HybridResult:
    equity_curve: list = field(default_factory=list)   # 逐日净值
    cycles: list = field(default_factory=list)         # 每个 rebal 日的 CycleRecord（四层数据）
    n_rebal: int = 0
    n_gate_skip: int = 0
    n_stop: int = 0
    n_stop_blocked: int = 0                            # 止损被拒次数（跌停封板/T+1/异常）—— 留痕
    stop_errors: list = field(default_factory=list)    # 止损失败原因（不再静默吞异常）


def _isnan(v):
    return v is None or (isinstance(v, float) and v != v)  # v != v 捕获 NaN


def run_hybrid(
    dates: Sequence[str],
    signals_by_date: dict[str, list[Signal]],
    close_map: dict[str, dict[str, float]],
    preclose_map: dict[str, dict[str, float]],
    open_map: dict[str, dict[str, float]],
    low_map: dict[str, dict[str, float]],
    env_map: dict[str, str],
    rebal_dates: Sequence[str],
    cfg: HybridConfig | None = None,
    is_st_map: dict[str, bool] | None = None,
) -> HybridResult:
    """逐日运行混合动态策略，返回净值曲线 + 每期决策记录。

    is_st_map: {ts_code: 是否 ST}。**2026-09-23 Claude R366 接手补齐** ——
    修前本模块**全程不透传 is_st**（模块内 `is_st` 出现 0 次），而 `engine.run_cycle`
    与 `Ledger.buy/sell` 都已支持该参数 ⇒ ST 股（±5% 涨跌停）被**按 ±10% 判封板**
    ⇒ 涨停/跌停封板判定错误（ST 版一字板照样「买得进」）。
    """
    cfg = cfg or HybridConfig()
    is_st_map = is_st_map or {}
    rebal_set = set(rebal_dates)
    ledger = Ledger(cfg.initial_cash)
    equity_curve: list[float] = []
    cycles: list[CycleRecord] = []
    last_close: dict[str, float] = {}
    n_rebal = n_gate_skip = n_stop = n_stop_blocked = 0
    stop_errors: list[str] = []

    def _build_prices(need, date):
        prices, pre_closes = {}, {}
        for code in need:
            c = close_map.get(code, {}).get(date)
            if _isnan(c):
                if code in ledger.positions and code in last_close:
                    prices[code] = last_close[code]  # 停牌持仓 ffill 估值
                continue
            prices[code] = float(c)
            pc = preclose_map.get(code, {}).get(date)
            if not _isnan(pc):
                pre_closes[code] = float(pc)
        return prices, pre_closes

    for date in dates:
        env = env_map.get(date, "未知")
        codes = signals_by_date.get(date, []) if date in rebal_set else []
        need = set(ledger.positions.keys()) | {s.ts_code for s in codes}
        for code in need:
            c = close_map.get(code, {}).get(date)
            if not _isnan(c):
                last_close[code] = float(c)

        prices, pre_closes = _build_prices(need, date)

        # ---- ④ 持有期止损（非 rebal 日）----
        if date not in rebal_set:
            for code in list(ledger.positions.keys()):
                pos = ledger.positions[code]
                stop = pos.avg_cost * Decimal(str(1 + cfg.stop_pct))
                lo = low_map.get(code, {}).get(date)
                if _isnan(lo):
                    continue
                if float(lo) <= float(stop):
                    op = open_map.get(code, {}).get(date)
                    base = float(op) if not _isnan(op) else float(stop)
                    # 跳空低开：按开盘价成交（比止损价更差）；若已封死跌停 ⇒ can_sell_at 会拒绝
                    sell_price = min(base, float(stop))
                    try:
                        # 2026-09-23 DSH 修（P1-3 · Claude R365）：**必须传 pre_close** ——
                        # 修前不传 ⇒ `can_sell_at` 不参与判定 = 买入侧判封板、卖出侧不判（单侧漏判）
                        # ⇒ 跌停卖不出的票在回测里照卖，**止损收益虚高**。
                        ledger.sell(code, pos.qty, sell_price, date,
                                    is_st=is_st_map.get(code, False),
                                    pre_close=pre_closes.get(code), apply_cost=True)
                        n_stop += 1
                    except Exception as e:
                        # 2026-09-23 DSH 修（P1-3）：不再 `except Exception: pass` 静默吞异常
                        # （v1.8.61② 同族：被 try/catch 包住的回调是静默失败温床）—— 改为留痕。
                        n_stop_blocked += 1
                        if len(stop_errors) < 20:
                            stop_errors.append(f"{date} {code}: {type(e).__name__}: {e}")
            if prices:
                equity_curve.append(float(ledger.equity(prices)))
            else:
                equity_curve.append(equity_curve[-1] if equity_curve else cfg.initial_cash)
            continue

        # ---- rebal 日 ----
        n_rebal += 1
        if cfg.gate == "strict" and env in cfg.gate_envs:
            # ① 环境闸门：空仓
            n_gate_skip += 1
            run_cycle(date, [], prices, pre_closes, ledger,
                      is_st_map=is_st_map,
                      max_position_pct=cfg.max_position_pct,
                      max_gross_exposure=cfg.max_gross_exposure,
                      gross_target=cfg.gross_target, apply_cost=True)
        elif cfg.gate == "ice_only" and env == "冰点":
            n_gate_skip += 1
            run_cycle(date, [], prices, pre_closes, ledger,
                      is_st_map=is_st_map,
                      max_position_pct=cfg.max_position_pct,
                      max_gross_exposure=cfg.max_gross_exposure,
                      gross_target=cfg.gross_target, apply_cost=True)
        else:
            # ②③⑤ 选股 + 组合 + 封板
            rec = run_cycle(date, codes, prices, pre_closes, ledger,
                            is_st_map=is_st_map,
                            max_position_pct=cfg.max_position_pct,
                            max_gross_exposure=cfg.max_gross_exposure,
                            gross_target=cfg.gross_target, apply_cost=True)
            cycles.append(rec)
        equity_curve.append(float(ledger.equity(prices)) if prices else
                            (equity_curve[-1] if equity_curve else cfg.initial_cash))

    return HybridResult(
        equity_curve=equity_curve, cycles=cycles,
        n_rebal=n_rebal, n_gate_skip=n_gate_skip, n_stop=n_stop,
        n_stop_blocked=n_stop_blocked, stop_errors=stop_errors,
    )
