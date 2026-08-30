"""B3 涨停情绪纯函数测试（不连库）。

覆盖：同花顺揭秘合并到涨停池 / 打板情绪速算（炸板率/连板高度/梯队/晋级率）/ 空输入不崩。
"""
from app.services.zt_service import calc_sentiment, merge_zt_detail


# ---------------- merge_zt_detail ----------------

class TestMergeZtDetail:
    def test_merge_matching_symbol(self):
        """zt 2 行 + ths 1 行 → 仅对应 symbol 的行带 reason/board_type，其余不带。"""
        zt = [
            {"symbol": "600001", "name": "甲", "limit_days": 2},
            {"symbol": "000002", "name": "乙", "limit_days": 1},
        ]
        ths = [
            {"symbol": "600001", "name": "甲", "reason": "人工智能",
             "board_type": "换手板", "seal_rate": 0.9, "high_days": "2天2板"},
        ]
        out = merge_zt_detail(zt, ths)
        assert len(out) == 2
        assert out[0]["reason"] == "人工智能"
        assert out[0]["board_type"] == "换手板"
        assert out[0]["seal_rate"] == 0.9
        assert out[0]["high_days"] == "2天2板"
        # 无对应 ths 的行不带这些键
        assert "reason" not in out[1]
        assert "board_type" not in out[1]


# ---------------- calc_sentiment ----------------

class TestCalcSentiment:
    def test_basic(self):
        """zt 3（1/2/3 板）、zb 1、dt 2、yzt 4（2 只 pct>=9.8）。"""
        zt = [{"limit_days": 1}, {"limit_days": 2}, {"limit_days": 3}]
        zb = [{"symbol": "x"}]
        dt = [{"symbol": "a"}, {"symbol": "b"}]
        yzt = [{"pct": 10.0}, {"pct": 9.9}, {"pct": 5.0}, {"pct": -1.0}]
        s = calc_sentiment(zt, zb, dt, yzt)
        assert s["zt_count"] == 3
        assert s["break_rate"] == 25.0
        assert s["max_height"] == 3
        assert s["ladder"] == {1: 1, 2: 1, 3: 1}
        assert s["promote_rate"] == 50.0

    def test_empty(self):
        """空输入不崩：全 0 / None。"""
        s = calc_sentiment([], [], [], [])
        assert s["zt_count"] == 0
        assert s["zb_count"] == 0
        assert s["dt_count"] == 0
        assert s["break_rate"] == 0.0
        assert s["max_height"] == 0
        assert s["ladder"] == {}
        assert s["promote_rate"] is None
