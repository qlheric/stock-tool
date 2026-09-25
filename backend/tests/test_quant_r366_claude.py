"""R366 独立复核增量回归（Claude 复核 DSH 的 P0 修复时新增）。

派单：`20260923-0800-dsh-claude-quant-p0-fix`（作者不能自证 ⇒ Claude 独立复核）。
授权范围：可改 `app/quant/` 与 `tests/`；**不 commit、不 reload**。

三类用例：
  A. **绿**：R366 我接手补的 `is_st` 透传（回归，必须过）；
  B. **绿**：R366 我查出的两条新缺陷的**阳性对照**（证明判据本身可用）；
  C. **xfail(strict)**：新缺陷钉死 —— 修好后转 XPASS ⇒ 套件变红，强制删标记
     （机制沿用 R365 由我设计、本轮 DSH 首次按机制消费）。

每条断言都带阳性对照 ⇒ 若红，可先排除「断言写错」再定生产代码的罪。
"""
from __future__ import annotations

import pytest

from app.quant.hybrid import HybridConfig, run_hybrid
from app.quant.ledger import Ledger
from app.quant.signal import Signal


def _buy_once(px, pre_close, is_st_map=None):
    """单票单日买入的最小回放。px/pre_close 为**标量**（该票 d1 的价/昨收）。"""
    close = {"A": {"d1": px}}
    pre = {"A": {"d1": pre_close}}
    return run_hybrid(
        ["d1"],
        {"d1": [Signal(model_name="t", ts_code="A", date="d1", value=1.0)]},
        close, pre, close, close,
        {"d1": "复苏"}, ["d1"],
        cfg=HybridConfig(stop_pct=-0.05, gate="strict"),
        is_st_map=is_st_map,
    )


def _skips(r):
    return [s for c in r.cycles for s in c.skips]


# ---------- A. is_st 透传（R366 Claude 接手补齐，回归） ----------

def test_st_stock_shares_board_tier():
    """**ST 与所属板块同档**（2026-09-24 废除 ST 专属档 · 派单 `20260924-0024` §四.3 同族漏网点）。

    本测试原名 `test_st_stock_limit_up_blocks_buy`，原断言「ST（±5%）涨停价 10.50 ⇒ 买不进」，
    用来证 `is_st` 透传（R366 修的真实缺陷：`hybrid` 全程不透传 is_st ⇒ ST 版一字板照买）。
    **该前提已被规则废除**（沪深主板 ST 2026-07-06 起 5% → 10%，分层后与板块普通股同档、
    `market_rules.limit_pct` 的 `is_st` 现为显式 no-op）⇒ 档位差异**不再可观测**。

    故断言方向反转：10.50 对主板 ST 也**买得进**（旧 5% 档下会被误拦 = 把真实成交判成非法），
    真正的一字板以**板块档 11.00** 判拦，且 **ST 与非 ST 必须同判**。
    """
    # ① 10.50 < 主板档涨停 11.00 ⇒ ST 也买得进（旧 5% 档会误判成涨停 → 本行即回归哨兵）
    r = _buy_once(10.50, 10.00, is_st_map={"A": True})
    assert not _skips(r), f"ST 按主板档应买得进，实际被拦：{_skips(r)}"
    # ② 到达板块档涨停 11.00 ⇒ 拦（封板建模仍生效）
    r2 = _buy_once(11.00, 10.00, is_st_map={"A": True})
    assert "涨停" in " ".join(s["reason"] for s in _skips(r2)), f"ST 涨停未被拦：{_skips(r2)}"
    # ③ **ST 与非 ST 同判**（旧 5% 档下这条必红 —— 证明档位不再按 is_st 分支）
    r3 = _buy_once(11.00, 10.00, is_st_map={"A": False})
    assert "涨停" in " ".join(s["reason"] for s in _skips(r3)), f"非 ST 涨停未被拦：{_skips(r3)}"


def test_st_transmission_positive_control():
    """阳性对照：**同一价格**对非 ST 股买得进 ⇒ 证明断言方向没写错。

    ⚠️ 2026-09-24 更新（派单 `20260924-0024`）：原 docstring 写「证明差异来自 is_st」——
    ST 档废除后 ST 与非 ST **必须同判**，本测试角色改为「**同判**的阳性面」。
    """
    r = _buy_once(10.50, 10.00, is_st_map={"A": False})
    assert not _skips(r), f"非 ST 不该被拦：{_skips(r)}"
    # 且默认（不传 is_st_map）应与显式 False 同判
    r2 = _buy_once(10.50, 10.00)
    assert not _skips(r2), f"默认口径应等同非 ST：{_skips(r2)}"
    # **ST 与非 ST 同判**（旧 5% 档下这条会红）
    r3 = _buy_once(10.50, 10.00, is_st_map={"A": True})
    assert not _skips(r3), f"ST 应与非 ST 同判（买得进），实际被拦：{_skips(r3)}"


# ---------- B/C. 新缺陷①：reverse() 非尾部冲正会抹掉后续同票持仓 ----------

def test_reverse_non_tail_positive_control():
    """阳性对照：冲正**尾部**流水时快照路径是对的（证明快照机制本身可用）。"""
    led = Ledger(1_000_000)
    led.buy("A", 1000, 10.0, "2026-09-01")
    e2 = led.buy("A", 1000, 12.0, "2026-09-03")
    led.reverse(e2.seq, "2026-09-04", reason="冲最近那笔")
    assert led.qty("A") == 1000, f"尾部冲正应回到 1000 股，实际 {led.qty('A')}"


@pytest.mark.xfail(
    strict=True,
    reason="R366 新缺陷：reverse() 用**该笔写入时的快照**整体覆盖持仓，非尾部冲正会把"
           "其后同票的加仓一并抹掉（实测 A: 2000 股 → 冲最早那笔 → 0 股，应剩 1000）",
)
def test_reverse_non_tail_must_not_wipe_later_lots():
    """冲正**中间**一笔买入，不得抹掉其后同票的加仓。

    `ledger.py:252-266` 的 `qb = m["qty_before"]` 是「该笔写入前」的股数；
    若其后还有同票交易，直接 `pos.qty = qb` 会把中间那些交易**一起回滚**
    ⇒ 账实不符（现金按单笔回补、持仓却回滚到更早的状态）。
    ⇒ 正确做法：按 `orig.qty` **增量**回滚，或拒绝非尾部冲正并显式报错。
    """
    led = Ledger(1_000_000)
    e1 = led.buy("A", 1000, 10.0, "2026-09-01")
    led.buy("B", 1000, 20.0, "2026-09-02")
    led.buy("A", 1000, 12.0, "2026-09-03")   # A 的第二笔，晚于 e1
    assert led.qty("A") == 2000
    led.reverse(e1.seq, "2026-09-04", reason="只冲最早那笔")
    assert led.qty("A") == 1000, f"应剩 09-03 买的 1000 股，实际 {led.qty('A')}"


# ---------- C. 新缺陷②：止损封板判定用的是「我方目标价」而非「市场价」 ----------

def test_stop_sell_price_below_limit_down_is_not_auto_blocked():
    """`sell_price < 跌停价` 不会误判封板 —— **我 R366 的假设被自己证否，留作常驻回归**。

    我原怀疑：「`hybrid` 把止损目标价 `min(open, stop)` 当市场价交给 `can_sell_at`
    ⇒ 止损价低于跌停价时会恒判封板」。**推理后证否** —— 止损触发要求 `low <= stop`，
    而 A 股 `low >= 跌停价` 恒成立 ⇒ `stop >= 跌停价` ⇒ `sell_price = min(open, stop)
    >= 跌停价` 恒成立 ⇒ **该情形不可能发生**（本用例即负向验证，永远应绿）。

    构造：前收 10.00 ⇒ 跌停价 9.00。持仓成本 20.00（深亏）⇒ 止损价 19.00。
    当日 open=9.20、low=9.10（**并未跌停**，跌停价 9.00 未触及）⇒ 止损单**应当成交**。
    """
    dates = ["d1", "d2"]
    env = {"d1": "复苏", "d2": "复苏"}
    signals = {"d1": [Signal(model_name="t", ts_code="A", date="d1", value=1.0)]}
    close = {"A": {"d1": 20.0, "d2": 9.30}}
    pre = {"A": {"d1": 20.0, "d2": 10.00}}   # d2 跌停价 = 9.00
    openm = {"A": {"d1": 20.0, "d2": 9.20}}
    low = {"A": {"d1": 19.9, "d2": 9.10}}    # 未触及跌停价 9.00
    r = run_hybrid(dates, signals, close, pre, openm, low, env, ["d1"],
                   cfg=HybridConfig(stop_pct=-0.05))
    reasons = " ".join(s.get("reason", "") for c in r.cycles for s in c.skips)
    assert r.n_stop == 1, (
        f"当日未跌停（low=9.10 > 跌停价 9.00）却止损失败：n_stop={r.n_stop} "
        f"n_stop_blocked={r.n_stop_blocked} stop_errors={r.stop_errors} skips={reasons}"
    )
