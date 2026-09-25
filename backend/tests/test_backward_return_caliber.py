"""回溯收益复权口径回归测试（派单 `20260911-2150` 裁定 B=选(A)）。

与 `test_forward_return_caliber.py` 是**镜像**：那条钉「选股日**之后** N 日」，
这条钉「选股日**之前** N 日」（盘尾宝 `pct_5d`/`pct_20d` 因子，`tail_service.py:1086-1089`）。

真实数据（生产库 `kline_daily`，`301237.SZ`，DSH 2026-09-11 20:10 亲查）：

| trade_date | close | pct_chg  | pre_close |
|---|---|---|---|
| 2026-08-31 | 54.66 | +0.6074% | 54.33 |
| 2026-09-01 | 38.80 | **-1.2723%** | 39.30 |

旧口径 `r.close / closes[-n] - 1` 跨除权日给 **-29.02%（假暴跌）**；
新口径 `Π(1+pct_chg/100)` 给 **-0.67%（真值）**。

⚠️ 本测试**只钉纯函数**。生产调用点（`tail_service.py:1086-1089`）按 DSH 灰度纪律
**尚未切换** —— 切换时须另附「改前后选股输出对照」，故此处不做端到端断言。
"""
import pytest

from app.services.forward_return import backward_return_pct, forward_return_pct


class _K:
    """最小 K 线替身（只要数值属性，避免为一个口径测试拉起整条 ORM 链）。"""

    def __init__(self, close, pct_chg=None, pre_close=None):
        self.close = close
        self.pct_chg = pct_chg
        self.pre_close = pre_close


def test_backward_new_caliber_no_fake_crash_on_ex_rights():
    """回溯 2 日跨除权点：新口径 ≈ -0.67%，不是 -29%。"""
    rows = [
        _K(close=54.66, pct_chg=0.6074, pre_close=54.33),   # 08-31
        _K(close=38.80, pct_chg=-1.2723, pre_close=39.30),  # 09-01（除权点）
    ]
    assert backward_return_pct(rows, 2) == pytest.approx(-0.67, abs=0.01)


def test_backward_old_caliber_would_produce_fake_crash():
    """对照断言：证明上一条不是恒真 —— 旧 close 端点比值给 -29.02%。"""
    assert round((38.80 / 54.66 - 1) * 100, 2) == -29.02


def test_backward_single_day_matches_pct_chg():
    """回溯 1 日 = 当日 pct_chg 本身。"""
    rows = [_K(close=38.80, pct_chg=-1.2723, pre_close=39.30)]
    assert backward_return_pct(rows, 1) == pytest.approx(-1.27, abs=0.01)


def test_backward_compounds_daily_not_endpoint():
    """必须逐日累乘，而非取端点 close 比值。"""
    rows = [_K(10, pct_chg=10.0), _K(0, pct_chg=-10.0), _K(0, pct_chg=5.0)]
    expected = round((1.1 * 0.9 * 1.05 - 1) * 100, 2)
    assert backward_return_pct(rows, 3) == pytest.approx(expected, abs=0.01)
    # 端点法给 +5%，与累乘值明显不同 —— 证明两者不是同一件事
    assert backward_return_pct(rows, 3) != pytest.approx(5.0, abs=0.01)


def test_backward_takes_tail_forward_takes_head():
    """镜像语义：backward 取 `rows[-n:]`，forward 取 `rows[:n]`（长序列下必须分叉）。"""
    rows = [_K(0, pct_chg=p) for p in (10.0, -10.0, 5.0, -20.0)]
    assert backward_return_pct(rows, 2) == pytest.approx(round((0.8 * 1.05 - 1) * 100, 2), abs=0.01)
    assert forward_return_pct(rows, 2) == pytest.approx(round((1.1 * 0.9 - 1) * 100, 2), abs=0.01)
    assert backward_return_pct(rows, 2) != forward_return_pct(rows, 2)


def test_backward_insufficient_rows_returns_none():
    """窗口未满返回 None（调用方据此不写库，保持原语义）。"""
    assert backward_return_pct([_K(1, pct_chg=1.0)], 3) is None
    assert backward_return_pct([], 1) is None
    assert backward_return_pct([_K(1, pct_chg=1.0)], 0) is None


def test_backward_fallback_to_close_over_pre_close():
    """pct_chg 缺失时退化用同日 close/pre_close - 1（同日比值不跨除权日，安全）。"""
    rows = [_K(close=39.30, pct_chg=None, pre_close=38.80)]
    assert backward_return_pct(rows, 1) == pytest.approx(round((39.30 / 38.80 - 1) * 100, 2), abs=0.01)


def test_backward_equivalence_with_legacy_on_normal_days():
    """非除权日上，新口径必须与旧 `r.close/closes[-n]-1` 数值等价（否则是换了个因子）。"""
    # 连续复权序列：close 与 pct_chg 自洽，无除权跳变
    closes = [10.0, 10.5, 10.29, 10.80, 11.34]
    rows = [_K(c, pct_chg=(None if i == 0 else round((c / closes[i - 1] - 1) * 100, 4)))
            for i, c in enumerate(closes)]
    # rows[-4:] 首条(c1)自带「相对 c0」的 pct_chg ⇒ 覆盖 c0→c4 共 4 天的涨幅
    legacy = round((closes[-1] / closes[0] - 1) * 100, 2)
    assert backward_return_pct(rows, 4) == pytest.approx(legacy, abs=0.01)
