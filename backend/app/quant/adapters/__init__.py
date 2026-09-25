"""量化引擎 → 生产链路的适配层（阶 1）。

落点理由（r380 设计件 §3）：**不改引擎现有文件**，「DB/生产记录 ↔ 引擎纯函数」的转换
全部收在这一层，因此回测 / 模拟盘 / 实盘三条链路能共用同一条 `run_cycle` 代码路径。

四个模块：
  - `contracts`     —— 纯数据类型（**无 DB 依赖**）
  - `market_source` —— DB → 引擎输入（K 线捆包 + ST 档）
  - `signal_source` —— 生产选股记录 → `list[Signal]`
  - `result_sink`   —— `HybridResult` → DB/API 载荷（含账本恒等式核对）

**本包当前只被影子脚本调用**，未接任何生产 service（接入另派施工单，见设计件分阶表 阶 3/4）。
"""

from app.quant.adapters.contracts import KlineBundle, PipelineInput

__all__ = ["KlineBundle", "PipelineInput"]
