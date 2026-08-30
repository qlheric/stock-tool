"""指标计算单元测试。

对照策略：用已知输入手工推算通达信口径结果（小样本），
验证 SMA/EMA/MA/MACD/KDJ/RSI/BOLL/ATR/量比 的数值正确性。
"""
import numpy as np
import pandas as pd
import pytest

from app.indicators.momentum import add_kdj, add_macd, add_rsi
from app.indicators.overlap import add_boll, add_ma
from app.indicators.smooth import ema, ma, sma_tdx
from app.indicators.volatility import add_atr
from app.indicators.volume import add_volume_ratio


def make_df(close, high=None, low=None, vol=None) -> pd.DataFrame:
    n = len(close)
    return pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=n, freq="D").astype(str),
            "open": close,
            "high": high if high is not None else close,
            "low": low if low is not None else close,
            "close": close,
            "vol": vol if vol is not None else [100] * n,
            "amount": [10000] * n,
        }
    )


class TestSmooth:
    def test_ma_basic(self):
        arr = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
        out = ma(arr, 3)
        assert np.isnan(out[0]) and np.isnan(out[1])
        assert out[2] == pytest.approx(2.0)
        assert out[4] == pytest.approx(4.0)

    def test_ema_basic(self):
        arr = np.array([1.0, 2.0, 3.0])
        out = ema(arr, 2)  # alpha = 2/3
        assert out[0] == pytest.approx(1.0)
        assert out[1] == pytest.approx(1.0 * 1 / 3 + 2.0 * 2 / 3)
        assert out[2] == pytest.approx(out[1] * 1 / 3 + 3.0 * 2 / 3)

    def test_sma_tdx_recursive(self):
        """通达信 SMA(X,3,1)：Y = (X + 2*Y') / 3"""
        arr = np.array([10.0, 20.0, 30.0])
        out = sma_tdx(arr, 3)
        assert out[0] == pytest.approx(10.0)
        assert out[1] == pytest.approx((20 + 2 * 10) / 3)
        assert out[2] == pytest.approx((30 + 2 * (20 + 2 * 10) / 3) / 3)


class TestOverlap:
    def test_boll(self):
        """BOLL(20,2)：中轨=MA20，上轨=中轨+2σ（ddof=1）"""
        df = make_df(list(range(1, 26)))
        add_boll(df)
        assert df["boll_mid"].iloc[-1] == pytest.approx(15.5)  # MA20 of 6..25
        window = np.arange(6, 26)
        sigma = np.std(window, ddof=1)
        assert df["boll_upper"].iloc[-1] == pytest.approx(15.5 + 2 * sigma)
        assert df["boll_lower"].iloc[-1] == pytest.approx(15.5 - 2 * sigma)


class TestMomentum:
    def test_macd(self):
        """MACD：DIF = EMA12 - EMA26"""
        df = make_df(list(range(1, 60)))
        add_macd(df)
        dif = df["macd_dif"].iloc[-1]
        expected = ema(np.arange(1, 60, dtype=float), 12)[-1] - ema(np.arange(1, 60, dtype=float), 26)[-1]
        assert dif == pytest.approx(expected, abs=1e-9)

    def test_kdj_range(self):
        """KDJ 应在 0~100 区间内（K/D），J 可越界。"""
        rng = np.random.default_rng(42)
        close = np.round(rng.uniform(5, 30, 80), 2)
        high = close + 0.5
        low = close - 0.5
        df = make_df(close, high=high, low=low)
        add_kdj(df)
        valid_k = df["kdj_k"].dropna()
        valid_d = df["kdj_d"].dropna()
        assert valid_k.between(0, 100).all()
        assert valid_d.between(0, 100).all()

    def test_kdj_known_value(self):
        """手工验证 KDJ 平滑逻辑：K = SMA(RSV,3,1)，首个有效 K=RSV。"""
        close = np.array([10.0, 11.0, 12.0, 11.0, 13.0])
        high = close + 0.2
        low = close - 0.2
        df = make_df(close, high=high, low=low)
        add_kdj(df, n=3, m1=3, m2=3)
        # index=2 窗口 [1,2,3]：high max=12.2, low min=9.8, close=12
        rsv2 = (12.0 - 9.8) / (12.2 - 9.8) * 100  # = 91.67
        assert df["kdj_k"].iloc[2] == pytest.approx(rsv2)  # 首个有效 K = RSV
        # index=3 窗口 [2,3,4]：high max=12.2, low min=10.8, close=11
        rsv3 = (11.0 - 10.8) / (12.2 - 10.8) * 100  # = 14.29
        # K[3] = SMA(RSV3,3,1) = (RSV3 + 2*K[2])/3
        expected_k3 = (rsv3 + 2 * rsv2) / 3
        assert df["kdj_k"].iloc[3] == pytest.approx(expected_k3, abs=1e-6)

    def test_rsi_known(self):
        """RSI(6) 首值验证：RSI = SMA(UP,6,1)/SMA(ABS(DIFF),6,1)*100"""
        close = np.array([10.0, 11.0, 10.5, 12.0, 11.5, 13.0, 12.5])
        df = make_df(close)
        add_rsi(df, periods=[6])
        diff = np.diff(close)
        ups = np.maximum(diff, 0)
        absd = np.abs(diff)
        # 通达信 SMA 从第一个 diff 开始
        up_sma = ups[0]
        abs_sma = absd[0]
        for i in range(1, 6):
            up_sma = (ups[i] + 5 * up_sma) / 6
            abs_sma = (absd[i] + 5 * abs_sma) / 6
        expected = up_sma / abs_sma * 100
        assert df["rsi6"].iloc[-1] == pytest.approx(expected, abs=1e-6)


class TestVolatility:
    def test_atr(self):
        """ATR(14)：TR 序列 SMA 平滑。"""
        n = 30
        close = np.round(np.linspace(10, 20, n), 2)
        high = close + 0.5
        low = close - 0.5
        df = make_df(close, high=high, low=low)
        add_atr(df, n=14)
        # 最后一根 TR = max(H-L, |H-C'|, |L-C'|) = 1.0（H-L 恒为 1）
        # SMA(TR,14,1) 手算验证
        trs = []
        for i in range(n):
            if i == 0:
                trs.append(high[i] - low[i])
            else:
                trs.append(max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1])))
        prev = trs[0]
        for t in trs[1:]:
            prev = (t + 13 * prev) / 14
        assert df["atr"].iloc[-1] == pytest.approx(prev, abs=1e-6)


class TestVolume:
    def test_vol_ratio(self):
        """量比：当日量 / 前5日均量。"""
        close = [10.0] * 10
        vol = [100.0, 100, 100, 100, 100, 200, 100, 100, 100, 100]
        df = make_df(close, vol=vol)
        add_volume_ratio(df, n=5)
        # index=5: vol=200, 前5日均量=100
        assert df["vol_ratio"].iloc[5] == pytest.approx(2.0)
        assert np.isnan(df["vol_ratio"].iloc[4])
