# -*- coding: utf-8 -*-
"""零缺口量价因子测试（首批 4：上下影线/动量/振幅/球队硬币；续单 4：MACD/买卖压力/特质波动率/凸显性 STR）。

纯函数测试不打网络不连库（防烧 tushare 配额），风格对齐 test_financial_factor；
compute_factor_ic 用内存 SQLite（镜像 test_financial_factor_ic / test_prev_limit_down_performance），
**不碰生产库**（conftest 保险丝 + 本文件自建 :memory:）。
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.kline import KlineDaily
from app.services.volume_price_factor import (
    amplitude,
    buy_sell_pressure,
    compute_factor_ic,
    idiosyncratic_vol,
    macd_factor,
    momentum,
    salience_str,
    team_coin,
    upper_lower_shadow,
)


# ---------------- 上下影线因子 ----------------

def test_upper_lower_shadow_bullish_lower_shadow():
    # 阳线：open=10 close=11 high=12 low=9.5 pre_close=10 → 上影1 下影0.5 → (1-0.5)/10=0.05
    assert upper_lower_shadow(12, 9.5, 10, 11, 10) == pytest.approx(0.05)


def test_upper_lower_shadow_bearish_upper_shadow():
    # 阴线：open=11 close=10 high=11.5 low=9 pre_close=10 → 上影0.5 下影1 → (0.5-1)/10=-0.05
    assert upper_lower_shadow(11.5, 9, 11, 10, 10) == pytest.approx(-0.05)


def test_upper_lower_shadow_guards_bad_input():
    assert upper_lower_shadow(None, 9, 10, 11, 10) is None          # 缺 high
    assert upper_lower_shadow(12, 9, 10, 11, 0.0) is None           # pre_close=0
    assert upper_lower_shadow(12, 9, 10, float("nan"), 10) is None  # close NaN


# ---------------- 动量因子 ----------------

def test_momentum_skip_one_day():
    # 日收益序列（对应无除权收盘价 10→10.5→11→11.5→12）；n=2, skip=1：
    # end=4 → 窗口 [i_base+1, i_end] = [2, 3] → (11/10.5)·(11.5/11) - 1 = 11.5/10.5 - 1
    rets = [0.0, 0.05, 11 / 10.5 - 1, 11.5 / 11 - 1, 12 / 11.5 - 1]
    assert momentum(rets, n=2, skip=1) == pytest.approx(11.5 / 10.5 - 1)


def test_momentum_insufficient_and_zero_base():
    assert momentum([0.01, 0.01], n=5) is None                 # 长度不足 n+skip+1
    assert momentum([0.0, 0.0, -1.0, 0.0, 0.0], n=2) is None   # 窗口内净值归零（-100%）→ None


# ---------------- 振幅因子 ----------------

def test_amplitude_basic():
    assert amplitude(12, 9.5, 10) == pytest.approx(0.25)   # (12-9.5)/10
    assert amplitude(None, 9.5, 10) is None                 # 缺 high
    assert amplitude(12, 9.5, 0.0) is None                  # pre_close=0


# ---------------- 球队硬币因子 ----------------

def test_team_coin_up_streak():
    # 日收益对应无除权收盘价 10→10.5→11→11.5（连续 3 日上涨）
    rets = [0.0, 10.5 / 10 - 1, 11 / 10.5 - 1, 11.5 / 11 - 1]
    assert team_coin(rets) == 3   # 连续 3 涨


def test_team_coin_down_streak():
    # 日收益对应无除权收盘价 12→11.5→11→10.5
    rets = [0.0, 11.5 / 12 - 1, 11 / 11.5 - 1, 10.5 / 11 - 1]
    assert team_coin(rets) == -3  # 连续 3 跌


def test_team_coin_mixed_resets_to_one():
    # 日收益对应无除权收盘价 10→10.5→10.2→10.8
    rets = [0.0, 10.5 / 10 - 1, 10.2 / 10.5 - 1, 10.8 / 10.2 - 1]
    assert team_coin(rets) == 1   # 涨/跌/涨 → 末段仅 1 涨


def test_team_coin_flat_and_short():
    assert team_coin([0.0, 0.0]) == 0   # 平盘断档
    assert team_coin([0.0]) is None     # 不足 2 个收益（与旧口径"不足 2 根"逐位等价）


# ---------------- 除权免疫（2026-09-25 口径变更：closes → rets，新增守门测试） ----------------

def test_momentum_and_team_coin_immune_to_ex_dividend():
    """除权免疫回归 —— 本次口径变更的核心守门人（**实测数据，非构造**）。

    样本 `300803.SZ@2026-09-22`（除权日）：
      · 除权自证：09-21 `close=82.45`，09-22 `pre_close=56.86` ≠ 82.45；
      · 真实 `pct_chg=+1.7587%`（**涨**），而 close 比值 `57.86/82.45-1 = -29.82%`（假暴跌）。
    旧口径（收 closes）把该日读成「跌」→ 连涨链被切断、方向整段翻错；
    新口径（收 rets）按真实日收益判向 → 方向正确。
    """
    prev_close, ex_close, ex_pre_close = 82.45, 57.86, 56.86
    assert ex_pre_close != prev_close                    # 除权自证：pre_close 已被调整
    fake_r = ex_close / prev_close - 1.0                 # close 口径造出的假日收益
    assert fake_r == pytest.approx(-0.2982, abs=1e-3)    # ≈ -29.82%，读作「跌」
    r_ex = 1.7587 / 100.0                                # 真实日收益 = pct_chg/100

    # 动量：窗口仅覆盖除权日 → 新口径取真实收益（+1.7587%），绝非假暴跌
    assert momentum([0.0, r_ex], n=1, skip=0) == pytest.approx(r_ex)
    # 球队硬币：前两日 +2% 连涨，除权日真实仍为「涨」→ streak 续到 2
    assert team_coin([0.02, 0.02, r_ex]) == 2
    # 反证：若退回 close 比值当收益（旧口径），除权日被判「跌」→ streak 断成 -1
    assert team_coin([0.02, 0.02, fake_r]) == -1


def test_momentum_missing_return_is_not_zero():
    """缺失守卫（新增）：窗口内任一日收益为 None → 返回 None，**不得把 None 当 0%**。

    None 当 0% 会凭空低估动量（少算一天涨跌幅），属静默错值，比返回 None 危险。
    """
    assert momentum([0.0, 0.0, None, 0.0, 0.0], n=2) is None
    assert team_coin([0.0, 0.0, None]) == 0   # 缺失视为断档（与平盘同处置，非"0 涨幅"）


# ---------------- compute_factor_ic 回归（内存库，验证接线） ----------------

def test_compute_factor_ic_amplitude_monotonic():
    """振幅因子与未来收益单调 → 每个有效截面日 Spearman IC=1。

    3 只股票 4 个交易日，振幅 0.1/0.12/0.14（靠 high 拉开，close 不参与振幅），
    未来收益 1%/2%/3%（靠 close 逐日递增）→ 同向单调 IC=1；末日无次日自动跳过。
    """
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    days = ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08"]
    # (ts_code, high, 涨幅步长)：振幅=(high-low)/pre_close，low=10, pre_close=10 固定
    cfg = (("000001.SZ", 11.0, 0.01), ("000002.SZ", 11.2, 0.02), ("000003.SZ", 11.4, 0.03))
    try:
        for ts, high, step in cfg:
            for i, d in enumerate(days):
                db.add(KlineDaily(
                    ts_code=ts, trade_date=d,
                    open=10.0, high=high, low=10.0, close=10.0 * (1 + step) ** (i + 1),
                    pre_close=10.0, amount=(1000.0 - float(ts[:6])) if i == 3 else None,
                ))
        db.commit()

        result = compute_factor_ic("amplitude", horizons=(1,), min_stocks=3, db=db)
        assert "error" not in result
        assert result["sample_pool"] == 3
        assert result["horizons"][1]["n"] == 3          # d0/d1/d2 三个有效截面，d3 无次日
        assert result["horizons"][1]["mean"] == pytest.approx(1.0)  # 单调同向 → IC=1
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


# ===========================================================================
# 续单 4 因子（20260911-2010 A 部分）：MACD / 买卖压力 / 特质波动率 / 凸显性 STR
# ===========================================================================

# ---------------- MACD 因子 ----------------

def test_macd_positive_on_uptrend_negative_on_downtrend():
    """60 日平台预热 + 60 日单边趋势，取趋势启动后第 5 日（end=65）。

    注意取样点：几何趋势后期 |DIF| 见顶回落会使 HIST 反号（MACD 真实特性，
    非实现缺陷），故取趋势「新发生」处判号，对应金叉/死叉的经济含义。
    """
    flat = [10.0] * 60
    up = flat + [10.0 * 1.02 ** (i + 1) for i in range(60)]
    down = flat + [10.0 * 0.98 ** (i + 1) for i in range(60)]
    assert macd_factor(up, end=65) > 0      # 快线上穿慢线 → DIF>0 且领先 DEA → HIST>0
    assert macd_factor(down, end=65) < 0


def test_macd_scale_invariant_by_close_norm():
    """归一化铁律：价格整体乘 10，因子值不变（绝对价格不可作因子）。"""
    base = [10.0 * 1.02 ** i for i in range(60)]
    scaled = [c * 10.0 for c in base]
    assert macd_factor(scaled) == pytest.approx(macd_factor(base))


def test_macd_insufficient_and_guards():
    assert macd_factor([10.0 + i for i in range(20)]) is None   # 20 < slow+signal=35（未预热）
    assert macd_factor([]) is None
    assert macd_factor([0.0] * 40) is None                      # close=0 → 归一化分母守卫


def test_macd_flat_series_is_zero():
    # 常数序列：EMA_fast == EMA_slow == 常数 → DIF=0 → DEA=0 → HIST=0（有效值 0，非 None）
    assert macd_factor([10.0] * 40) == 0.0


# ---------------- 买卖压力因子 ----------------

def test_bsp_close_at_high_is_plus_one():
    assert buy_sell_pressure([11, 11], [9, 9], [11, 11], [100, 100]) == pytest.approx(1.0)


def test_bsp_close_at_low_is_minus_one():
    assert buy_sell_pressure([11, 11], [9, 9], [9, 9], [100, 100]) == pytest.approx(-1.0)


def test_bsp_mid_close_is_zero():
    assert buy_sell_pressure([11, 11], [9, 9], [10, 10], [100, 100]) == pytest.approx(0.0)


def test_bsp_volume_weighted():
    """放量的买压日权重更高：+1 日量 100、-1 日量 1 → 结果远大于 0。"""
    assert buy_sell_pressure([11, 11], [9, 9], [11, 9], [100, 1]) == pytest.approx(99 / 101)


def test_bsp_one_price_board_uses_return_sign():
    """一字板（high==low）：分母为 0 → 用当日收益符号代替（涨 +1）。"""
    assert buy_sell_pressure([10, 10], [10, 10], [10, 10], [100, 100], rets=[0.1, 0.1]) == pytest.approx(1.0)


def test_bsp_guards():
    assert buy_sell_pressure([11], [9], [11], [0]) is None          # 量 0 全无效
    assert buy_sell_pressure([11], [9], [11], [None]) is None       # 量缺失
    assert buy_sell_pressure([], [], [], []) is None                # 空序列


# ---------------- 特质波动率因子（IVOL） ----------------

def test_ivol_zero_when_perfectly_explained_by_market():
    mkt = [0.01, -0.02, 0.03, -0.01, 0.02, 0.0]
    rets = [2.0 * m for m in mkt]                 # r = 2·r_m，残差恒 0
    assert idiosyncratic_vol(rets, mkt, end=5, n=5) == pytest.approx(0.0, abs=1e-9)


def test_ivol_positive_with_idiosyncratic_noise():
    mkt = [0.01, -0.02, 0.03, -0.01, 0.02, 0.0]
    rets = [2.0 * m + 0.01 for m in mkt]          # 加与市场无关的噪声
    iv = idiosyncratic_vol(rets, mkt, end=5, n=5)
    assert iv is not None and iv > 0


def test_ivol_guards_flat_market_and_short_window():
    flat = [0.0] * 6
    assert idiosyncratic_vol([0.01, 0.02, 0.03, 0.04, 0.05, 0.06], flat, end=5, n=5) is None  # 市场无方差
    assert idiosyncratic_vol([0.01, 0.02], [0.01, 0.02], end=1, n=5) is None                 # 有效配对不足
    assert idiosyncratic_vol([], [], end=0, n=5) is None


# ---------------- 凸显性 STR 因子 ----------------

def test_str_equals_return_when_all_returns_equal_market():
    rets = [0.01] * 6
    assert salience_str(rets, [0.01] * 6, end=5, n=5) == pytest.approx(0.01)


def test_str_overweights_salient_extreme_day():
    """凸显性加权：唯一极端日（+10%）权重最高 → STR 显著高于简单均值。"""
    rets = [0.10, 0.0, 0.0, 0.0, 0.0, 0.0]
    mkt = [0.0] * 6
    s = salience_str(rets, mkt, end=5, n=6)   # 窗口须覆盖 index 0（n=6）
    assert s is not None
    assert s > sum(rets) / len(rets)          # 高于简单均值 = 凸显性加权生效
    assert s < 0.10                           # 但被非凸显日稀释


def test_str_sign_follows_dominant_extreme():
    up = salience_str([0.10, 0.0, 0.0, 0.0, 0.0, 0.0], [0.0] * 6, end=5, n=6)
    dn = salience_str([-0.10, 0.0, 0.0, 0.0, 0.0, 0.0], [0.0] * 6, end=5, n=6)
    assert up > 0 > dn


def test_str_guards():
    assert salience_str([0.01, 0.02], [0.01, 0.02], end=1, n=5) is None   # 有效日不足
    assert salience_str([], [], end=0, n=5) is None


# ===========================================================================
# 收益口径回归（铁律：Π(1+pct_chg/100) 累计净值比值，禁 close 比值）
# ===========================================================================

def test_ic_uses_pct_chg_caliber_not_close_ratio():
    """口径判决测试：构造「除权跳空 + pct_chg 反向」的截面，两种口径排序相反。

    3 只股票，d0 因子值（振幅）A<B<C；d1 的 pct_chg 分别为 A=+5%、B=+1%、C=+2%。
    ① pct_chg 口径（正确）：收益序 B<C<A，与因子序 A<B<C 反向 → Spearman = -0.5；
    ② close 比值口径（已禁）：d1 收盘 A=5.0（除权腰斩）/B=10.2/C=10.3 → 收益序 A<B<C 与因子序同向
       → Spearman = +1.0。
    断言 -0.5 而非 +1.0，即口径未被回退。
    """
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    cfg = (  # (ts_code, d0 high → 振幅=0.10/0.12/0.14, d1 close, d1 pct_chg)
        ("000001.SZ", 11.0, 5.0, 5.0),
        ("000002.SZ", 11.2, 10.2, 1.0),
        ("000003.SZ", 11.4, 10.3, 2.0),
    )
    try:
        for ts, high, c1, p1 in cfg:
            db.add(KlineDaily(ts_code=ts, trade_date="2026-01-05", open=10.0, high=high,
                              low=10.0, close=10.0, pre_close=10.0, pct_chg=0.0,
                              vol=1000.0, amount=1000.0))
            db.add(KlineDaily(ts_code=ts, trade_date="2026-01-06", open=c1, high=c1, low=c1,
                              close=c1, pre_close=10.0, pct_chg=p1, vol=1000.0, amount=1000.0))
        db.commit()

        r = compute_factor_ic("amplitude", horizons=(1,), min_stocks=3, db=db)
        assert "error" not in r
        assert r["caliber"] == "cum_net_value(pct_chg)"
        assert r["horizons"][1]["mean"] == pytest.approx(-0.5)   # pct_chg 口径
        assert r["horizons"][1]["mean"] != pytest.approx(1.0)    # 绝非 close 比值口径
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


def test_quintile_groups_and_spread():
    """五分组：5 只股票因子值与未来收益完全单调 → Q1..Q5 = 1%..5%，多空价差 4%。"""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    try:
        for i in range(5):
            ts = f"00000{i + 1}.SZ"
            high = 10.0 * (1.0 + 0.10 + 0.02 * i)   # 振幅 = 0.10, 0.12, 0.14, 0.16, 0.18
            db.add(KlineDaily(ts_code=ts, trade_date="2026-01-05", open=10.0, high=high,
                              low=10.0, close=10.0, pre_close=10.0, pct_chg=0.0,
                              vol=1000.0, amount=1000.0))
            db.add(KlineDaily(ts_code=ts, trade_date="2026-01-06", open=10.0, high=10.0, low=10.0,
                              close=10.0, pre_close=10.0, pct_chg=float(i + 1),
                              vol=1000.0, amount=1000.0))
        db.commit()

        r = compute_factor_ic("amplitude", horizons=(1,), min_stocks=5, db=db)
        q = r["quintiles"][1]
        assert r["horizons"][1]["mean"] == pytest.approx(1.0)     # 单调 → IC=1
        assert q["mean"][0] == pytest.approx(0.01)                # Q1 = 最低因子值组
        assert q["mean"][4] == pytest.approx(0.05)                # Q5 = 最高因子值组
        assert q["spread"] == pytest.approx(0.04)
        assert q["spread_median"] == pytest.approx(0.04)          # 单调无偏态 → 均值=中位
        assert q["n"] == 1                                        # 1 个有效截面
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


# ===========================================================================
# 续单 4 因子：compute_factor_ic 接线回归（内存库，隔离，不碰生产库）
# ===========================================================================

def _synth_market_db(n_days: int = 60, n_stocks: int = 6):
    """构造合成日线库：市场共同因子 + 个股特质扰动，pct_chg 与 close 自洽（口径无关）。

    日期用连续日历日（代码只按字符串排序，无需真交易日历）。
    """
    from datetime import date, timedelta

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    days = [(date(2026, 1, 5) + timedelta(days=i)).isoformat() for i in range(n_days)]
    for j in range(n_stocks):
        ts = f"00000{j + 1}.SZ"
        close = 10.0 + j
        for i, d in enumerate(days):
            mkt = ((i % 7) - 3) * 0.6                      # -1.8% ~ +1.8%
            idio = (j - n_stocks / 2) * 0.3 * ((i % 5) - 2)
            pct = mkt + idio
            close = close * (1.0 + pct / 100.0)
            # high/low 非对称：下影深度随股票与日期变化 → CLV 有横截面与时序变化
            # （若 close 恒为 high/low 中点，买卖压力恒为 0 → 秩无变化 → IC 无定义）
            lo_depth = 0.01 * (1 + j + (i % 3))
            db.add(KlineDaily(
                ts_code=ts, trade_date=d, open=close * 0.995,
                high=close * 1.005, low=close * (1.0 - lo_depth), close=close,
                pre_close=close / (1.0 + pct / 100.0), pct_chg=pct,
                vol=1000.0 + 10 * (i % 9), amount=1e6 + 1000 * i,
            ))
    db.commit()
    return db, engine


@pytest.mark.parametrize("factor", ["macd", "buy_sell_pressure", "idiosyncratic_vol", "salience_str"])
def test_new_factors_ic_wiring_on_isolated_db(factor):
    """4 个新因子在隔离内存库上跑通 IC + 五分组 + 准入，且口径标记正确。"""
    db, engine = _synth_market_db()
    try:
        r = compute_factor_ic(factor, horizons=(1, 3), min_stocks=6, db=db)
        assert "error" not in r, r.get("error")
        assert r["caliber"] == "cum_net_value(pct_chg)"
        assert r["horizons"][1]["n"] > 0, f"{factor} 无有效截面"
        assert set(r["quintiles"][1]) == {
            "groups", "mean", "median", "spread", "spread_median", "n",
        }
        assert r["admission"]["verdict"] in ("PASS", "FAIL")
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


def test_new_factors_have_admission_gate_and_docstring_formula():
    """门槛复用：4 个新因子都必须经 factor_admission.admission_check 出准入表。"""
    import inspect

    from app.services import volume_price_factor as vpf

    db, engine = _synth_market_db()
    try:
        for factor in ("macd", "buy_sell_pressure", "idiosyncratic_vol", "salience_str"):
            r = compute_factor_ic(factor, horizons=(1,), min_stocks=6, db=db)
            assert "admission" in r and "horizons" in r["admission"]
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)

    # 每个新因子函数 docstring 必须写清公式来源与口径（派单硬要求）
    for fn in (vpf.macd_factor, vpf.buy_sell_pressure, vpf.idiosyncratic_vol, vpf.salience_str):
        doc = inspect.getdoc(fn) or ""
        assert len(doc) > 80 and ("口径" in doc)

