"""D8④ 止损 ATR 分档 + 吊灯移动止损测试（2026-08-30）。"""
from types import SimpleNamespace

from app.services.stop_loss_service import chandelier_stop


def mk(i, c, h=None, l=None):
    return SimpleNamespace(close=c, high=h if h is not None else c, low=l if l is not None else c)


def test_chandelier_insufficient_data():
    assert chandelier_stop([mk(i, 10) for i in range(20)]) is None


def test_chandelier_flat():
    k = [mk(i, 10.0) for i in range(25)]
    # 无波动：HH=10，ATR=0 → 止损=10
    r = chandelier_stop(k)
    assert r is not None and abs(r - 10.0) < 0.01


def test_chandelier_rising():
    """上涨后回调：HH=12，ATR>0 → 止损在 HH 下方 3×ATR。"""
    k = [mk(i, 10.0 + 0.1 * i) for i in range(22)]  # 10.0 → 12.1
    k += [mk(22, 11.8), mk(23, 11.5)]  # 回调两天
    r = chandelier_stop(k)
    assert r is not None
    assert r < 12.1  # 低于期间最高
    assert r > 10.0  # 高于起点（吊灯随上涨上移）


def test_chandelier_only_moves_up():
    """只上移：前期低点形成的止损不会被下移（吊灯特性由 update_trailing_stops 保证，
    纯函数只负责算当前 HH−3ATR）。"""
    k_up = [mk(i, 10.0 + 0.2 * i) for i in range(24)]
    k_down = [mk(i, 12.0 - 0.2 * i) for i in range(24)]
    assert chandelier_stop(k_up) > chandelier_stop(k_down)
