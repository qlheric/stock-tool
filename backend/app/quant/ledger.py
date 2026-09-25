"""不可变账本（量化引擎地基③）。

复式追加不删：现金与持仓的任何变动都成对追加一条记录，绝不 UPDATE/DELETE 原记录。
抄 AI-Trader `rewards.py:117-172`（冲正=标 reversed 不删）+ daily_stock_analysis
`decision_signal_service.py:953-1030`（反向信号冲正=追加 invalidated 元数据）。

账本三件套：
- cash: 可用现金（Decimal）
- positions: {ts_code: Position}  带符号数量（+多 / −空，A 股当前只多）
- entries: list[LedgerEntry]  追加式流水，可回放、可审计、可回答"为什么"

成交遵循 ai-hedge-fund `brokers/protocol.py:15-34`：要么全量成交返回 Fill，要么 RAISE，
无部分成交、无静默丢弃。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP

from app.quant import market_rules as rules


class LedgerError(Exception):
    """账本约束违反（现金不足/持仓不足/T+1/整手等）。"""


@dataclass
class Position:
    """带符号持仓。qty > 0 = 多头；qty < 0 = 空头（A 股当前不用空头）。"""

    ts_code: str
    qty: int = 0                # 带符号股数
    avg_cost: Decimal = Decimal("0")  # 加权平均成本（多头为正）
    buy_date: str = ""          # 最早未平仓日（展示用；**T+1 判定以 lots 为准**）
    lots: list = field(default_factory=list)  # [[买入日, 股数], ...] 按笔，T+1 用（2026-09-23 P2-6）

    @property
    def is_long(self) -> bool:
        return self.qty > 0

    def market_value(self, price: Decimal) -> Decimal:
        return Decimal(self.qty) * price


@dataclass
class LedgerEntry:
    """一笔不可变流水。所有资金/持仓变动都以追加 entry 落账。"""

    seq: int
    date: str
    kind: str              # buy / sell / reverse / cash_in / cash_out
    ts_code: str = ""
    qty: int = 0           # 带符号（买入正、卖出负）
    price: Decimal = Decimal("0")
    amount: Decimal = Decimal("0")   # 资金变动（买入为负、卖出为正，含费用后净值）
    fee: Decimal = Decimal("0")
    cash_after: Decimal = Decimal("0")
    meta: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "seq": self.seq,
            "date": self.date,
            "kind": self.kind,
            "ts_code": self.ts_code,
            "qty": self.qty,
            "price": float(self.price),
            "amount": float(self.amount),
            "fee": float(self.fee),
            "cash_after": float(self.cash_after),
            "meta": self.meta,
        }


class Ledger:
    """纯函数不可变账本（不连库）。初始化现金，逐笔 buy/sell，全部追加流水。"""

    def __init__(self, initial_cash: float | Decimal = 1_000_000.0):
        self.cash = Decimal(str(initial_cash))
        self.positions: dict[str, Position] = {}
        self.entries: list[LedgerEntry] = []
        self._seq = 0

    # ---------- 查询 ----------

    def equity(self, prices: dict[str, float | Decimal]) -> Decimal:
        """总权益 = 现金 + Σ 持仓市值。prices 给出现价。"""
        total = self.cash
        for code, pos in self.positions.items():
            p = prices.get(code)
            if p is None:
                raise LedgerError(f"缺 {code} 现价，无法估值（账本无法诚实估值=基建错误）")
            total += pos.market_value(Decimal(str(p)))
        return total

    def qty(self, ts_code: str) -> int:
        pos = self.positions.get(ts_code)
        return pos.qty if pos else 0

    # ---------- 交易 ----------

    def buy(self, ts_code: str, qty: int, price: float | Decimal, date: str,
            is_st: bool = False, pre_close: float | Decimal | None = None,
            apply_cost: bool = True) -> LedgerEntry:
        """买入：整手、现金足、涨停不成交，全量成交否则 RAISE。

        pre_close 供涨跌停判定；不传则不判封板。
        """
        if qty <= 0:
            raise LedgerError(f"买入数量必须为正：{qty}")
        # 申报数量**按板**校验（2026-09-24 派单 `20260924-0008` §一.3）：
        # 改前是硬编码 `qty % 100 != 0` ⇒ 科创板 200 股 / 北交所 150 股这类**合法申报会被误拒**。
        # 判据与 `market_rules.round_lot` **共用 `is_valid_lot`**（单一事实单点实现，v1.8.71①）。
        if not rules.is_valid_lot(qty, ts_code):
            raise LedgerError(
                f"买入必须整手/符合申报规则（按板）：{ts_code} {qty} 股 —— "
                f"沪深主板/创业板须 100 股整数倍、科创板 ≥200 股且 1 股递增、北交所 ≥100 股且 1 股递增"
            )
        p = Decimal(str(price))
        if pre_close is not None and not rules.can_buy_at(p, pre_close, ts_code, is_st):
            raise LedgerError(f"{ts_code} {date} 涨停封板，买入不可成交")

        amount = Decimal(qty) * p
        fee = rules.trade_fee(amount, "buy") if apply_cost else Decimal("0")
        total = amount + fee
        if total > self.cash:
            raise LedgerError(
                f"现金不足：需 {total}，可用 {self.cash}（{ts_code} {date}）"
            )

        self.cash -= total
        self._seq += 1
        pos = self.positions.get(ts_code)
        if pos is None:
            pos = Position(ts_code=ts_code)
            self.positions[ts_code] = pos
        # 事前快照 —— 供 reverse() 精确回滚（2026-09-23 P0-2）
        snap = {
            "qty_before": pos.qty,
            "avg_cost_before": float(pos.avg_cost),
            "buy_date_before": pos.buy_date,
            "lots_before": [list(x) for x in pos.lots],
        }
        # 加权平均成本（含费用摊入成本，口径：总投入/总股数）
        new_qty = pos.qty + qty
        pos.avg_cost = (pos.avg_cost * pos.qty + total) / new_qty
        pos.qty = new_qty
        # 按笔记账（2026-09-23 P2-6）：**不覆写老仓日期**（加仓不得让老仓当日变禁卖）；同日多笔合并
        if pos.lots and pos.lots[-1][0] == date:
            pos.lots[-1][1] += qty
        else:
            pos.lots.append([date, qty])
        pos.buy_date = pos.lots[0][0]

        entry = LedgerEntry(
            seq=self._seq, date=date, kind="buy", ts_code=ts_code, qty=qty,
            price=p, amount=-total, fee=fee, cash_after=self.cash,
            meta={"avg_cost_after": float(pos.avg_cost), **snap},
        )
        self.entries.append(entry)
        return entry

    def sell(self, ts_code: str, qty: int, price: float | Decimal, date: str,
             is_st: bool = False, pre_close: float | Decimal | None = None,
             apply_cost: bool = True) -> LedgerEntry:
        """卖出：持仓足、T+1、跌停不成交。qty 须 <= 持仓。"""
        if qty <= 0:
            raise LedgerError(f"卖出数量必须为正：{qty}")
        pos = self.positions.get(ts_code)
        if pos is None or pos.qty < qty:
            have = pos.qty if pos else 0
            raise LedgerError(f"持仓不足：卖 {qty}，持 {have}（{ts_code} {date}）")
        # T+1：当日买入不可卖 —— **按笔**计算（老仓当日可卖）。2026-09-23 P2-6 修：
        # 修前只用单个 `pos.buy_date`，而 `buy()` 每次都覆写它 ⇒ **加仓当日连老仓也被禁卖**
        # （回测少卖、与真实 A 股 T+1「按笔」不符）。现改为按 lots 逐笔判定。
        if pos.lots:
            sellable = sum(q for d, q in pos.lots if d != date)
            if qty > sellable:
                raise LedgerError(
                    f"{ts_code} {date} T+1 禁当日卖（可卖 {sellable} 股，本次 {qty} 股）"
                )
        elif pos.buy_date == date:
            raise LedgerError(f"{ts_code} {date} T+1 禁当日卖（买入日 {pos.buy_date}）")
        p = Decimal(str(price))
        if pre_close is not None and not rules.can_sell_at(p, pre_close, ts_code, is_st):
            raise LedgerError(f"{ts_code} {date} 跌停封板，卖出不可成交")

        amount = Decimal(qty) * p
        fee = rules.trade_fee(amount, "sell") if apply_cost else Decimal("0")
        net = amount - fee

        self.cash += net
        self._seq += 1
        # 事前快照 —— 供 reverse() 精确回滚（2026-09-23 P0-2）
        snap = {
            "qty_before": pos.qty,
            "avg_cost_before": float(pos.avg_cost),
            "buy_date_before": pos.buy_date,
            "lots_before": [list(x) for x in pos.lots],
        }
        pos.qty -= qty
        # 按笔消耗（FIFO：先卖最早买入的），2026-09-23 P2-6
        remain = qty
        keep: list = []
        for d, q in pos.lots:
            if remain <= 0:
                keep.append([d, q])
                continue
            take = min(q, remain)
            remain -= take
            if q - take > 0:
                keep.append([d, q - take])
        pos.lots = keep
        pos.buy_date = pos.lots[0][0] if pos.lots else ""
        if pos.qty == 0:
            # 清仓后删除 key，不留 qty=0 空仓残留（否则 equity 会对其要求现价、持仓数虚高）
            del self.positions[ts_code]

        entry = LedgerEntry(
            seq=self._seq, date=date, kind="sell", ts_code=ts_code, qty=-qty,
            price=p, amount=net, fee=fee, cash_after=self.cash, meta=snap,
        )
        self.entries.append(entry)
        return entry

    # ---------- 冲正（真回滚 + 追加不删） ----------

    def reverse(self, seq: int, date: str, reason: str = "") -> LedgerEntry:
        """冲正一笔流水 —— **真冲正**：回补现金、回滚持仓；原记录不删（不可变账本）。

        2026-09-23 DSH 修（P0-2 · Claude R365 复核）：修前只追加一条流水，
        **不动 `cash`/`positions`**，且该流水 `cash_after` 与其自身 `amount` 互相矛盾
        ⇒ 模块自述的「可回放、可审计、可回答为什么」不成立。

        DSH 语义裁决：**①真冲正**（回补现金 + 回滚持仓 + `cash_after` 取冲正后值），
        同时**保留原记录**并在新记录 `meta.reversed_seq` 留链 ⇒ 兼得「可回放」与「不可变」。

        - 现金：`cash -= orig.amount`（原样回补该笔的资金影响，含费用 ⇒ 等价「这笔从未发生」）；
        - 持仓：按原记录写入时的**事前快照**（`qty_before`/`avg_cost_before`/`buy_date_before`）
          精确还原；无快照的历史记录退化为「只回滚股数」，并在 `meta.replay_exact=False` 如实标注；
        - 冲正记录的 `fee` 为 **0**（冲正本身不产生费用；原费用已随现金一并回补），
          原费用记入 `meta.reversed_fee` 供审计；
        - 同一 seq **不可重复冲正**（拒绝，防现金被回补两次）。
        """
        orig = next((e for e in self.entries if e.seq == seq), None)
        if orig is None:
            raise LedgerError(f"冲正目标不存在：seq={seq}")
        if orig.kind not in ("buy", "sell"):
            raise LedgerError(f"seq={seq} 类型 {orig.kind} 不支持冲正（仅 buy/sell）")
        if any(e.kind == "reverse" and (e.meta or {}).get("reversed_seq") == seq for e in self.entries):
            raise LedgerError(f"seq={seq} 已被冲正过，不可重复冲正")

        # ① 现金：原样回补该笔的资金影响
        self.cash -= orig.amount

        # ② 持仓：按事前快照精确还原
        m = orig.meta or {}
        if "qty_before" in m:
            qb = int(m["qty_before"])
            if qb == 0:
                self.positions.pop(orig.ts_code, None)
            else:
                pos = self.positions.get(orig.ts_code)
                if pos is None:
                    pos = Position(ts_code=orig.ts_code)
                    self.positions[orig.ts_code] = pos
                pos.qty = qb
                pos.avg_cost = Decimal(str(m.get("avg_cost_before", 0)))
                pos.buy_date = str(m.get("buy_date_before", ""))
                lb = m.get("lots_before")
                pos.lots = [list(x) for x in lb] if lb is not None else []
            replay_exact = True
        else:
            # 兼容：无快照的历史记录 —— 只能回滚股数，成本无法精确还原（如实标注）
            pos = self.positions.get(orig.ts_code)
            if pos is not None:
                pos.qty -= orig.qty
                if pos.qty == 0:
                    del self.positions[orig.ts_code]
            replay_exact = False

        self._seq += 1
        entry = LedgerEntry(
            seq=self._seq, date=date, kind="reverse", ts_code=orig.ts_code,
            qty=-orig.qty, price=orig.price, amount=-orig.amount,
            fee=Decimal("0"), cash_after=self.cash,
            meta={
                "reversed_seq": seq, "reason": reason,
                "reversed_kind": orig.kind,
                "reversed_fee": float(orig.fee or 0),
                "replay_exact": replay_exact,
            },
        )
        self.entries.append(entry)
        return entry

    # ---------- 快照 ----------

    def snapshot(self) -> dict:
        return {
            "cash": float(self.cash),
            "positions": {
                code: {"qty": p.qty, "avg_cost": float(p.avg_cost), "buy_date": p.buy_date}
                for code, p in self.positions.items() if p.qty != 0
            },
            "entries": [e.as_dict() for e in self.entries],
        }
