"""执行（量化引擎地基⑤）。

抄 ai-hedge-fund `pipeline/execution.py:16-53`：
- target 是完整期望账本（缺席 = 目标 0）；
- target_shares = int(weight × equity / price) floor 向零、取整手；
- 先卖后买（卖释放现金供买）；
- sub-share 灰尘留现金下轮再评。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.quant.ledger import Ledger


@dataclass
class Order:
    """一笔调仓指令（broker-agnostic，抄 ai-hedge-fund `brokers/models.py:22-30`）。"""

    ts_code: str
    side: str        # buy / sell
    qty: int         # 正数，方向由 side 表达
    price: float     # 参考价


def build_orders(
    target_weights: dict[str, float],
    ledger: Ledger,
    prices: dict[str, float],
    equity: float,
) -> list[Order]:
    """由目标权重 + 当前持仓 + 现价，生成调仓指令。

    目标股数 = int(weight × equity / price)，floor 向零、取整手。
    先卖（减仓/清仓，释放现金）后买（加仓/建仓）。
    """
    target_shares: dict[str, int] = {}
    for code, w in target_weights.items():
        price = prices.get(code)
        if price is None or price <= 0:
            continue  # 缺价 ⇒ 跳过该股（下轮再评）
        raw = int((w * equity) / price)
        target_shares[code] = (raw // 100) * 100

    orders: list[Order] = []

    # 先卖：当前持仓 > 目标 的减仓；目标为 0 的清仓
    for code, pos in list(ledger.positions.items()):
        target = target_shares.get(code, 0)
        delta = pos.qty - target
        if delta > 0:
            price = prices.get(code)
            if price is None:
                continue  # 缺价不清仓（宁缺毋滥，下轮再评）
            orders.append(Order(ts_code=code, side="sell", qty=delta, price=float(price)))

    # 后买：目标 > 当前持仓 的加仓/建仓
    for code, target in target_shares.items():
        current = ledger.qty(code)
        delta = target - current
        if delta > 0:
            price = prices.get(code)
            if price is None:
                continue
            orders.append(Order(ts_code=code, side="buy", qty=delta, price=float(price)))

    return orders
