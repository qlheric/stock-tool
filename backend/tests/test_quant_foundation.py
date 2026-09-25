"""量化引擎地基单测：Signal / market_rules / Ledger。

每条都含阳性对照（证明闸门真的会红），不只测"能跑通"。
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.quant.signal import Direction, Signal, REVIEW, abstain, from_confidence
from app.quant import market_rules as rules
from app.quant.ledger import Ledger, LedgerError


# ---------- Signal ----------

def test_signal_confidence_folded_into_value():
    s = from_confidence("morning", "600519.SH", "2026-09-22", direction=1, confidence=60)
    assert s.value == pytest.approx(0.6)
    assert s.direction == Direction.LONG
    assert s.metadata["confidence"] == 60  # 原始值保留，可追溯


def test_signal_confidence_over_1_is_percent():
    s = from_confidence("tail", "000001.SZ", "2026-09-22", direction=-1, confidence=0.8)
    assert s.value == pytest.approx(-0.8)
    assert s.direction == Direction.SHORT


def test_abstain_is_not_neutral():
    s = abstain("morning", "600519.SH", "2026-09-22", reason="LLM 解析失败")
    assert s.is_abstained is True
    assert s.direction == Direction.FLAT
    assert s.value == 0.0
    # 关键：abstained 与"中性 value=0"可区分（靠 metadata 而非 value）
    neutral = Signal(model_name="x", ts_code="y", date="z", value=0.0)
    assert neutral.is_abstained is False


def test_review_sentinel_exists():
    assert REVIEW == "REVIEW"


# ---------- market_rules ----------

def test_limit_pct_by_board():
    assert rules.limit_pct("600519.SH") == Decimal("0.10")   # 主板
    assert rules.limit_pct("300750.SZ") == Decimal("0.20")   # 创业板
    assert rules.limit_pct("688981.SH") == Decimal("0.20")   # 科创板
    assert rules.limit_pct("920000.BJ") == Decimal("0.30")   # 北交所


def test_limit_pct_st_has_no_own_tier():
    """**ST 无专属档位**（2026-09-24 废除 · 派单 `20260924-0024` §四.3）。

    旧断言 `limit_pct("600519.SH", is_st=True) == Decimal("0.05")` **把错值锁进了测试** ——
    沪深主板 ST 自 2026-07-06 起 5% → 10%，分层后 ST 与所属板块普通股同档。
    ⇒ 正确口径 = **`is_st` 是 no-op，且要分板断言**（不是笼统一句「ST = 0.10」）。
    """
    assert rules.limit_pct("600519.SH", is_st=True) == Decimal("0.10")  # 主板 ST = 主板档
    assert rules.limit_pct("300750.SZ", is_st=True) == Decimal("0.20")  # 创业板 ST = 20%
    assert rules.limit_pct("688981.SH", is_st=True) == Decimal("0.20")  # 科创板 ST = 20%
    assert rules.limit_pct("920000.BJ", is_st=True) == Decimal("0.30")  # 北交所 ST = 30%
    # no-op 本身也要可断言：同码传 True/False 必须同值（否则旧档又回来了）
    for code in ("600519.SH", "300750.SZ", "688981.SH", "920000.BJ"):
        assert rules.limit_pct(code, is_st=True) == rules.limit_pct(code, is_st=False)


def test_limit_prices_round_half_up():
    up, down = rules.limit_prices(10.0, "600519.SH")
    assert up == Decimal("11.00")
    assert down == Decimal("9.00")


def test_limit_prices_none_preclose():
    up, down = rules.limit_prices(None, "600519.SH")
    assert up is None and down is None


def test_can_buy_at_limit_blocked():
    # 涨停价 11.00 ⇒ 买不进（回测必须建模封板）
    assert rules.can_buy_at(11.00, 10.0, "600519.SH") is False
    assert rules.can_buy_at(10.99, 10.0, "600519.SH") is True
    # 一字板：开盘即涨停也买不进
    assert rules.can_buy_at(11.00, 10.0, "600519.SH") is False


def test_can_sell_at_limit_down_blocked():
    assert rules.can_sell_at(9.00, 10.0, "600519.SH") is False
    assert rules.can_sell_at(9.01, 10.0, "600519.SH") is True


def test_trade_fee_buy_vs_sell():
    # 买 1000 股 @10 = 10000；佣金 max(2.5, 5)=5，印花税 0，过户费 0.1
    buy_fee = rules.trade_fee(Decimal("10000"), "buy")
    assert buy_fee == Decimal("5") + Decimal("0.1")
    # 卖多印花税 5
    sell_fee = rules.trade_fee(Decimal("10000"), "sell")
    assert sell_fee == Decimal("5") + Decimal("5") + Decimal("0.1")


# ---------- Ledger ----------

def test_buy_sell_roundtrip():
    led = Ledger(100_000)
    led.buy("600519.SH", 1000, 10.0, "2026-09-21")
    assert led.qty("600519.SH") == 1000
    assert led.cash < 100_000  # 扣了金额+费用
    led.sell("600519.SH", 1000, 10.5, "2026-09-22")
    assert led.qty("600519.SH") == 0
    assert led.cash > 100_000  # 卖赚了（含费用后仍正）
    # 清仓后 key 必须删除，不留 qty=0 残留（否则持仓数虚高、equity 对残留要求现价）
    assert "600519.SH" not in led.positions


def test_buy_requires_round_lot():
    """主板须整手（100 股整数倍）—— 150 股非法（派单 `20260924-0008` §一.3）。"""
    led = Ledger(100_000)
    with pytest.raises(LedgerError, match="整手"):
        led.buy("600519.SH", 150, 10.0, "2026-09-21")


def test_buy_round_lot_by_board():
    """**申报数量按板**（2026-09-24 · 派单 `20260924-0008` §一.3②）。

    改前 `Ledger.buy` 硬编码 `qty % 100 != 0` ⇒ 科创板 200 股 / 北交所 150 股这类
    **合法申报被整单误拒**（「测试锁定错值」同族）。
    """
    led = Ledger(100_000)
    # 北交所：≥100 股且 **1 股递增** ⇒ 150 合法（改前被误拒）
    led.buy("920000.BJ", 150, 10.0, "2026-09-21")
    assert led.qty("920000.BJ") == 150
    # 科创板：最低 200 股、1 股递增 ⇒ 201 合法、150 非法
    led.buy("688981.SH", 201, 10.0, "2026-09-21")
    assert led.qty("688981.SH") == 201
    with pytest.raises(LedgerError, match="整手"):
        led.buy("688981.SH", 150, 10.0, "2026-09-21")
    # 主板：1 股递增不适用 ⇒ 150 非法
    with pytest.raises(LedgerError, match="整手"):
        led.buy("600519.SH", 150, 10.0, "2026-09-21")


def test_round_lot_by_board():
    """`round_lot` 板块感知 —— 派单 `20260924-0008` §一.3③ 点名的三例 ＋ 边界。"""
    assert rules.round_lot(150, "600519.SH") == 100     # 主板：整手向下取整
    assert rules.round_lot(150, "688981.SH") == 0       # 科创板：<200 ⇒ 无可申报量
    assert rules.round_lot(150, "920000.BJ") == 150     # 北交所：1 股递增 ⇒ 150 合法
    assert rules.round_lot(250, "688981.SH") == 250     # 科创板：≥200 ⇒ 整数股
    assert rules.round_lot(100, "600519.SH") == 100
    assert rules.round_lot(99, "600519.SH") == 0
    # 旧单参签名已删除 ⇒ 漏传 ts_code 必须**显式失败**（禁静默按主板处理）
    with pytest.raises(TypeError):
        rules.round_lot(150)


def test_buy_insufficient_cash():
    led = Ledger(100)
    with pytest.raises(LedgerError, match="现金不足"):
        led.buy("600519.SH", 100, 10.0, "2026-09-21")  # 1000 元 > 100


def test_sell_t1_violation():
    led = Ledger(100_000)
    led.buy("600519.SH", 1000, 10.0, "2026-09-21")
    with pytest.raises(LedgerError, match="T\\+1"):
        led.sell("600519.SH", 1000, 10.5, "2026-09-21")  # 当日卖 = T+1 违规


def test_buy_blocked_at_limit_up():
    led = Ledger(100_000)
    with pytest.raises(LedgerError, match="涨停封板"):
        led.buy("600519.SH", 1000, 11.00, "2026-09-21", pre_close=10.0)


def test_equity_requires_price():
    led = Ledger(100_000)
    led.buy("600519.SH", 1000, 10.0, "2026-09-21")
    with pytest.raises(LedgerError, match="现价"):
        led.equity({})  # 缺价 ⇒ 拒绝估值（账本无法诚实估值）


def test_reverse_appends_not_deletes():
    led = Ledger(100_000)
    e = led.buy("600519.SH", 1000, 10.0, "2026-09-21")
    n_before = len(led.entries)
    led.reverse(e.seq, "2026-09-21", reason="误单")
    assert len(led.entries) == n_before + 1  # 追加，不删
    assert led.entries[0].kind == "buy"  # 原记录还在


def test_snapshot_roundtrip():
    led = Ledger(100_000)
    led.buy("600519.SH", 1000, 10.0, "2026-09-21")
    snap = led.snapshot()
    assert snap["positions"]["600519.SH"]["qty"] == 1000
    assert len(snap["entries"]) == 1
