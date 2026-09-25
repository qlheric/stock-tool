"""R365 独立复核回归闸门（补 `backend/app/quant/` 的覆盖缺口）。

来源：派单 `20260923-0140-dsh-claude-quant-engine-review`（DSH 写码、Claude 独立复核）。
纪律：**只加测试，不改 DSH 生产代码**；问题由 DSH 裁决后另派修订单。

写法约定 —— **缺陷钉死（xfail strict）**：
  这些用例断言的是「应当正确」的行为，当前实现不满足 ⇒ 标 `xfail(strict=True)`。
  · 现状：套件保持全绿（不污染 DSH 的验收读数）；
  · `strict=True`：一旦 DSH 修好生产代码，这些用例转为 XPASS ⇒ **套件立刻变红**，
    强制同步删掉标记（防「悄悄修好、标记长期挂着」）。
  · 想直接看闸门会红：`pytest tests/test_quant_review_r365.py --runxfail -q`。

每条都带**阳性对照**：同一条判据在一个「已知正确」的样本上必须通过 ⇒
若读数为 FAIL，可排除「探针/断言本身写错」。
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.quant import market_rules as rules
from app.quant import metrics as M
from app.quant.hybrid import HybridConfig, run_hybrid
from app.quant.ledger import Ledger
from app.quant.signal import Signal
from app.services.emotion_service import _limit_price as em_limit_price, _limit_pct_for as em_pct
from app.services.exit_rules import summarize_exits


def _em_limit_prices(pre_close: float, ts_code: str, name: str) -> tuple[Decimal, Decimal]:
    """emotion_service（全仓唯一涨停判据）口径的 (涨停价, 跌停价)。"""
    symbol = ts_code.split(".")[0]
    pct = em_pct(name, symbol)
    return em_limit_price(pre_close, pct, symbol), em_limit_price(pre_close, -pct, symbol)


# ---------- 缺口①：北交所取整口径（cross-module） ----------

# ✅ 2026-09-23 已修（DSH）：`market_rules._rounding_for` 改为按板分档，北交所 ROUND_DOWN。
#    xfail 标记按机制删除 ⇒ 本闸门转**常驻回归**（若再退回 HALF_UP 立刻变红）。
def test_bj_limit_price_matches_emotion_caliber():
    """北交所涨跌停价必须与 `emotion_service._limit_price` 同口径。"""
    pc, code, name = 8.49, "920427.BJ", "百迈科"
    up, down = rules.limit_prices(pc, code)
    em_up, em_down = _em_limit_prices(pc, code, name)
    assert (up, down) == (em_up, em_down)


def test_bj_limit_price_caliber_positive_control():
    """阳性对照：主板/创业板两个模块必须一致（证明分歧是板块性的，不是断言写错）。"""
    for pc, code, name in ((10.00, "600519.SH", "贵州茅台"), (20.00, "300750.SZ", "宁德时代")):
        assert rules.limit_prices(pc, code) == _em_limit_prices(pc, code, name)


# ✅ 2026-09-23 已修（DSH）：取整按板分档后，北交所一字板不再被误判「可买」。
def test_bj_one_word_board_not_buyable():
    """按官方涨停价封死的一字板，`can_buy_at` 必须为 False。"""
    pc, code, name = 8.49, "920427.BJ", "百迈科"
    true_up, _ = _em_limit_prices(pc, code, name)      # 官方口径 = 11.03
    assert rules.can_buy_at(true_up, pc, code) is False


def test_one_word_board_positive_control():
    """阳性对照：主板一字板必须判对（证明 `can_buy_at` 本身可用）。"""
    assert rules.can_buy_at(Decimal("11.00"), 10.0, "600519.SH") is False
    assert rules.can_buy_at(Decimal("10.99"), 10.0, "600519.SH") is True


# ---------- 缺口②：冲正（reverse）是否真的回滚资金/持仓 ----------

# ✅ 2026-09-23 已修（DSH）：reverse() 改为真冲正（回补现金 + 按事前快照回滚持仓）。
def test_reverse_rolls_back_cash_and_position():
    """冲正一笔买入后：现金应回补、持仓应归零（否则流水与账本状态互相矛盾）。"""
    led = Ledger(100_000)
    e = led.buy("600519.SH", 1000, 10.0, "2026-09-21")
    led.reverse(e.seq, "2026-09-21", reason="误单")
    assert led.cash == Decimal("100000")
    assert led.qty("600519.SH") == 0


# ✅ 2026-09-23 已修（DSH）：cash_after 取冲正后值，与 amount 自洽。
def test_reverse_entry_cash_after_is_self_consistent():
    """冲正流水的 `cash_after` 必须等于「冲正前现金 + 该笔 amount」。"""
    led = Ledger(100_000)
    e = led.buy("600519.SH", 1000, 10.0, "2026-09-21")
    cash_before = led.cash
    rev = led.reverse(e.seq, "2026-09-21", reason="误单")
    assert rev.cash_after == cash_before + rev.amount


def test_reverse_positive_control():
    """阳性对照：`sell` 确实同时改 cash 与 qty（证明「改状态」这件事引擎做得到）。"""
    led = Ledger(100_000)
    led.buy("600519.SH", 1000, 10.0, "2026-09-21")
    cash_before = led.cash
    led.sell("600519.SH", 1000, 10.5, "2026-09-22")
    assert led.cash != cash_before and led.qty("600519.SH") == 0


# ---------- 缺口③：跌停封板（止损通道） ----------

# ✅ 2026-09-23 已修（DSH）：止损通道传 pre_close 判跌停封板（与买入侧对称），异常改为留痕。
def test_stop_loss_blocked_on_limit_down():
    """跌停封死日（全天 8.55 = 跌停价）止损不得成交。"""
    dates = ["d1", "d2"]
    env = {"d1": "复苏", "d2": "复苏"}
    signals = {"d1": [Signal(model_name="t", ts_code="A", date="d1", value=0.5)]}
    close = {"A": {"d1": 10.0, "d2": 8.55}}
    pre = {"A": {"d1": 9.5, "d2": 9.5}}          # d2 跌停价 = 9.5×0.9 = 8.55
    openm = {"A": {"d1": 10.0, "d2": 8.55}}
    low = {"A": {"d1": 9.9, "d2": 8.55}}
    r = run_hybrid(dates, signals, close, pre, openm, low, env, ["d1"],
                   cfg=HybridConfig(stop_pct=-0.05))
    assert r.n_stop == 0


def test_limit_up_blocked_positive_control():
    """阳性对照：买入通道的封板拦截是生效的（证明是止损通道漏判、非整条引擎失效）。"""
    r = run_hybrid(["d1"], {"d1": [Signal(model_name="t", ts_code="A", date="d1", value=1.0)]},
                   {"A": {"d1": 11.0}}, {"A": {"d1": 10.0}},
                   {"A": {"d1": 11.0}}, {"A": {"d1": 11.0}}, {"d1": "复苏"}, ["d1"])
    assert any("涨停" in s["reason"] for c in r.cycles for s in c.skips)


# ---------- 缺口④：metrics 的 None 防御一致性 ----------

# ✅ 2026-09-23 已修（DSH）：`_returns_from_equity` 同时跳 None 与非正值，与 max_drawdown 一致。
def test_returns_from_equity_tolerates_none():
    """净值序列含 None 时不应崩溃（与 max_drawdown / sharpe 的防御保持一致）。"""
    assert M._returns_from_equity([100.0, None, 110.0]) is not None


def test_returns_from_equity_none_defense_positive_control():
    """阳性对照：同文件的 `max_drawdown` 确实跳 None（证明防御是选择性的、非全局缺）。"""
    assert M.max_drawdown([100.0, None, 110.0]) == 0.0


# ---------- 缺口⑤：盈亏比口径与 exit_rules 冲突 ----------

# ✅ 2026-09-23 已修（DSH）：DSH 裁决以 `exit_rules.summarize_exits` 为权威口径，
#    metrics 平局改计入亏损组 ⇒ 两处同值（`[1,0,-1]` = 2.0）。
def test_payoff_caliber_matches_exit_rules_including_flat():
    """`metrics.profit_loss_ratio` 与 `exit_rules.summarize_exits.payoff` 对同一样本必须同值。"""
    pnls = [1.0, 0.0, -1.0]
    assert M.profit_loss_ratio(pnls) == summarize_exits(pnls)["payoff"]


def test_payoff_caliber_positive_control():
    """阳性对照：无平局样本时两处一致（证明分歧只来自平局归类）。"""
    assert M.profit_loss_ratio([1.0, -1.0]) == summarize_exits([1.0, -1.0])["payoff"]


# ---------- 缺口⑥：加仓覆写 buy_date（T+1 口径） ----------

# ✅ 2026-09-23 已修（DSH）：`Position.lots` 按笔记账，T+1 逐笔判定 ⇒ 加仓当日老仓仍可卖。
def test_add_position_keeps_old_lot_sellable():
    """加仓当日，昨日买入的老仓必须可卖（T+1 按笔）。"""
    led = Ledger(1_000_000)
    led.buy("600519.SH", 1000, 10.0, "2026-09-21")
    led.buy("600519.SH", 1000, 10.0, "2026-09-22")   # 加仓
    led.sell("600519.SH", 1000, 10.5, "2026-09-22")  # 卖老仓，不应报 T+1
    assert led.qty("600519.SH") == 1000


def test_t1_same_day_positive_control():
    """阳性对照：真正的当日买入当日卖，必须被 T+1 拦住。"""
    led = Ledger(1_000_000)
    led.buy("600519.SH", 1000, 10.0, "2026-09-22")
    with pytest.raises(Exception, match="T\\+1"):
        led.sell("600519.SH", 1000, 10.5, "2026-09-22")
