"""适配层纯数据类型（阶 1）· **无 DB 依赖**。

设计依据：`00-Inbox/Pending-Review/2026-09-23-r380-quant-pipeline-wiring-design-claude.md` §3.1。
四条契约硬条款在这里落地为**构造期断言**（而不是注释里的君子协定）：

  1. 不留「最新」语义 —— 装载函数必须显式收 `start/end`（见 `market_source.load_bundle`）。
  2. `as_of` 必填 —— 数据就绪刻必须透出，否则「面板级数据日期」判据失效（`v1.8.72⑤`）。
  3. 缺价语义 = `None`（停牌/无数据），**禁止**用 ffill 值成交（ffill 只留给持仓估值）。
  4. **`is_st_map` 不可省**：`None` 或缺票 ⇒ RAISE，**不许默认 `False`**。
     理由：缺省 `False` 会让下游拿到一份**看起来完整、实际全错**的 ST 身份表 ——
     与本项目最贵的教训同族：**返回空/默认值是最阴的失败形态**（`v1.8.79` 家族）。

     🔴 **2026-09-24 口径变更（派单 `20260924-0024` P0）· 本条的原始理由已作废**：
     ST 专属涨跌停档位（旧 ±5%）**已整体废除** —— 分层后 ST 与所属板块普通股**同档**
     （主板 10% / 创业板·科创板 20% / 北交所 30%），`market_rules.limit_pct` 的 `is_st`
     参数已是**显式 no-op**（见其 docstring 的三源依据 + 自有行情数据反证）。
     ⇒ **本条契约继续保留**，但理由换为：
     ① `is_st_map` 仍是 **ST 身份的唯一来源**（选股排除 / 展示；且若 ST 档位日后回归、
        或回测窗口前推到 2026-07-06 分层之前，本条**立即重新变成涨跌停硬约束**）；
     ② 缺省 `False` 依旧是「静默错」，只是**错的方向**从「涨跌停判错」变成「ST 身份全判成非 ST」。
     **禁止**因为「反正 no-op 了」就把本条删掉或降级为默认值 —— 那正是本单要防的静默降级。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # 只为类型标注，运行期不 import（避免与 hybrid 形成环）
    from app.quant.hybrid import HybridConfig
    from app.quant.signal import Signal


@dataclass(frozen=True)
class KlineBundle:
    """引擎四张 map 的一次性快照。**不可增量** —— 引擎需要全期一致性。

    值 `None` = 停牌/无数据（引擎侧 `hybrid._isnan` 判），**不是 0**。
    """

    dates: list[str]                                        # 全期交易日（升序）
    close_map: dict[str, dict[str, float | None]]           # {ts_code: {date: close}}
    preclose_map: dict[str, dict[str, float | None]]
    open_map: dict[str, dict[str, float | None]]
    low_map: dict[str, dict[str, float | None]]
    is_st_map: dict[str, bool]                              # {ts_code: 是否 ST}（**身份面**）
    env_map: dict[str, str]                                 # {date: 四态}
    as_of: str                                              # **数据就绪刻**（非数据日期）

    def __post_init__(self) -> None:
        # —— 契约条款 4：is_st_map 不可省 ——
        if self.is_st_map is None:
            raise ValueError(
                "is_st_map 不可省：None ⇒ ST 身份全判成非 ST（默认 False 是最阴的失败形态）"
            )
        missing = sorted(c for c in self.close_map if c not in self.is_st_map)
        if missing:
            raise ValueError(
                "is_st_map 覆盖不全：%d 只票缺 ST 身份（%s…）⇒ 拒绝默认 False"
                % (len(missing), ", ".join(missing[:5]))
            )

        # —— 契约条款 2：as_of 必填且透出 ——
        if not self.as_of:
            raise ValueError("as_of 必填：数据就绪刻不透出 ⇒ 屏上「这块是谁的数据」量不到")

        # —— 契约条款 1：日期必须升序且不重复（引擎按 dates 逐日推进，乱序 = 静默错账）——
        if self.dates != sorted(set(self.dates)):
            raise ValueError("dates 必须升序去重（乱序会静默错账）")


@dataclass(frozen=True)
class PipelineInput:
    """一条 pipeline 的完整输入（三链路共用同一形状，只有来源不同）。"""

    bundle: KlineBundle
    signals_by_date: dict[str, list["Signal"]]
    rebal_dates: list[str]
    cfg: "HybridConfig"
