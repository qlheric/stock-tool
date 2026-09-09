"""get_kline_daily 多源容错「主源滞后补尾日」测试（纯 mock，不连库不联网）。

覆盖 P2 修复：主源新浪非空但最新交易日 < 期望截止日（收盘后当日数据未到）时，
expect_today=True 应切腾讯补当日尾行；默认 False 保持原行为（盘中半根 K 不入库）。
"""
from app.collectors.akshare_adapter import AkshareAdapter


def _mk(trade_date, close, prev_close=None):
    """构造单行 K 线 record（pre_close/change/pct_chg 按序列推算）。"""
    return {
        "trade_date": trade_date,
        "open": close,
        "high": close,
        "low": close,
        "close": close,
        "vol": 100.0,
        "amount": None,
        "pre_close": prev_close,
        "change": round(close - prev_close, 4) if prev_close is not None else None,
        "pct_chg": round((close / prev_close - 1) * 100, 4) if prev_close else None,
    }


def _adapter(monkeypatch, sina, tx, calls):
    """实例化适配器并 mock 双源；calls 记录腾讯源被调次数。"""
    a = AkshareAdapter()
    monkeypatch.setattr(a, "_get_kline_daily_sina", lambda *ar, **kw: sina)
    monkeypatch.setattr(
        a, "_get_kline_daily_tx", lambda *ar, **kw: calls.__setitem__("tx", calls["tx"] + 1) or tx
    )
    return a


class TestStaleTailFallback:
    def test_expect_today_fills_stale_tail(self, monkeypatch):
        """主源到 T-1、腾讯含 T → expect_today=True 补当日尾行，pre_close 从主源末行续链。"""
        sina = [_mk("2026-09-07", 10.0, None), _mk("2026-09-08", 10.5, 10.0)]
        tx = [_mk("2026-09-07", 10.0, None), _mk("2026-09-08", 10.5, 10.0), _mk("2026-09-09", 11.0, 10.5)]
        calls = {"tx": 0}
        a = _adapter(monkeypatch, sina, tx, calls)
        out = a.get_kline_daily("600519", "2026-09-07", "2026-09-09", expect_today=True)
        assert calls["tx"] == 1
        assert len(out) == 3
        assert out[-1]["trade_date"] == "2026-09-09"
        assert out[-1]["pre_close"] == 10.5
        assert out[-1]["change"] == 0.5
        assert out[-1]["pct_chg"] == round((11.0 / 10.5 - 1) * 100, 4)

    def test_no_fill_when_sina_has_today(self, monkeypatch):
        """主源已含当日 → 不触发腾讯补尾。"""
        sina = [_mk("2026-09-07", 10.0, None), _mk("2026-09-08", 10.5, 10.0), _mk("2026-09-09", 11.0, 10.5)]
        calls = {"tx": 0}
        a = _adapter(monkeypatch, sina, [], calls)
        out = a.get_kline_daily("600519", "2026-09-07", "2026-09-09", expect_today=True)
        assert calls["tx"] == 0
        assert len(out) == 3

    def test_default_false_keeps_stale(self, monkeypatch):
        """默认 expect_today=False：主源滞后也不切腾讯（盘中保护）。"""
        sina = [_mk("2026-09-07", 10.0, None), _mk("2026-09-08", 10.5, 10.0)]
        calls = {"tx": 0}
        a = _adapter(monkeypatch, sina, [], calls)
        out = a.get_kline_daily("600519", "2026-09-07", "2026-09-09")
        assert calls["tx"] == 0
        assert len(out) == 2

    def test_tx_empty_no_fill(self, monkeypatch):
        """主源滞后但腾讯也无更晚行（当日未出/停牌）→ 原样返回主源结果。"""
        sina = [_mk("2026-09-07", 10.0, None), _mk("2026-09-08", 10.5, 10.0)]
        calls = {"tx": 0}
        a = _adapter(monkeypatch, sina, [], calls)
        out = a.get_kline_daily("600519", "2026-09-07", "2026-09-09", expect_today=True)
        assert calls["tx"] == 1
        assert out == sina
