# -*- coding: utf-8 -*-
"""P0-1 亏钱效应三档（昨日跌超5%/7%/跌停今日表现）测试（任务18）。

_detect_limit_down 纯判定（fake K 对象，不连库）；
_calc_prev_limit_down_performance 用内存 SQLite（不碰网络与生产库，镜像 test_emotion_enhance）。
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.kline import KlineDaily
from app.models.stock import StockBasic
from app.services import emotion_service as es


class _K:
    """_detect_limit_down 只读 close/pre_close/ts_code，用最小 fake 对象即可。"""

    def __init__(self, ts_code, close, pre_close):
        self.ts_code = ts_code
        self.close = close
        self.pre_close = pre_close


# ---------------- _detect_limit_down 纯判定 ----------------

def test_detect_limit_down_main_board():
    assert es._detect_limit_down(_K("600001.SH", 9.0, 10.0), "中国联通") is True   # -10% 主板跌停


def test_detect_limit_down_not_triggered():
    assert es._detect_limit_down(_K("600001.SH", 9.5, 10.0), "中国联通") is False  # -5% 未跌停


def test_detect_limit_down_st_no_own_tier():
    """**ST 无专属档位**（2026-09-24 废除 · 派单 `20260924-0024` §四.3 同族漏网点）。

    旧断言 `... "ST某某") is True  # ST 阈值 5%` **把错值锁进了测试** ——
    沪深主板 ST 自 2026-07-06 起 5% → 10%，分层后与主板普通股同档。
    ⇒ 主板 ST 的 **-5%（9.50）不是跌停**，**-10%（9.00）才是**
    （与 `test_detect_limit_down_main_board` 同值 ⇒ 「同档」这一事实由两条测试共同钉住）。
    """
    assert es._detect_limit_down(_K("600001.SH", 9.5, 10.0), "ST某某") is False   # -5% 不是跌停
    assert es._detect_limit_down(_K("600001.SH", 9.0, 10.0), "ST某某") is True    # -10% 才是


def test_detect_limit_down_20cm():
    assert es._detect_limit_down(_K("300001.SZ", 8.0, 10.0), "特锐德") is True     # 创业板 20% 跌停


def test_detect_limit_down_bad_data():
    assert es._detect_limit_down(_K("600001.SH", None, 10.0), "中国联通") is False  # 无收盘


# ---- r363 派单：精确价口径（弃 0.2% 容差）与停牌复牌回退 ----

def test_detect_limit_down_bj_30cm():
    # 北交所 30%：8.49×0.7=5.943 → ROUND_DOWN 5.94（与涨停侧同取整方向）
    assert es._detect_limit_down(_K("920427.BJ", 5.94, 8.49), "某某") is True


def test_detect_limit_down_no_false_positive_on_near_miss():
    """阴性对照：旧 0.2% 容差会误报的"差一分钱"必须判否（口径收紧的核心收益）。"""
    # pre_close 10.0 / 主板：跌停价 9.00；9.01 不是跌停（旧口径 -9.9% <= -9.8% 会误报）
    assert es._detect_limit_down(_K("600001.SH", 9.01, 10.0), "中国联通") is False
    # 创业板：跌停价 8.00；8.02（-19.8%，旧口径阈值 -19.8% 恰好命中）必须判否
    assert es._detect_limit_down(_K("300001.SZ", 8.02, 10.0), "特锐德") is False


def test_detect_limit_down_resume_from_suspension_falls_back(db_session):
    """停牌复牌：K 线源把 pre_close 留空 → 回退最近可得收盘价（不回退会整只漏掉）。"""
    db_session.add(
        KlineDaily(ts_code="301390.SZ", trade_date="2026-09-16", close=41.0, pre_close=41.0)
    )
    db_session.add(
        KlineDaily(ts_code="301390.SZ", trade_date="2026-09-17", close=45.0, pre_close=None)
    )
    db_session.commit()
    k = (
        db_session.query(KlineDaily)
        .filter_by(ts_code="301390.SZ", trade_date="2026-09-17")
        .one()
    )
    # 回退基准 = 41.0 → 精确跌停价 = 41.0×1.2（创业板）= 49.2 ⇒ 45.0 不是跌停，但基准已生效
    assert es._base_price(db_session, k, "301390") == 41.0
    assert es._detect_limit_down(k, "经纬股份", db_session) is False
    # 反向：若当日恰好等于回退基准算出的精确跌停价则判是
    # 注：必须写字面量 32.8 —— 41.0*0.8 在 float 下是 32.800000000000004，
    # str() 后与 Decimal("32.8") 不等（精确价口径对浮点表示敏感，故判据统一走 Decimal(str(x))）
    k.close = 32.8
    assert es._detect_limit_down(k, "经纬股份", db_session) is True


def test_detect_limit_down_no_base_new_stock(db_session):
    """新股首日无更早收盘 → base 为 None，不套阈值（不静默按 10% 误判）。"""
    db_session.add(
        KlineDaily(ts_code="301999.SZ", trade_date="2026-09-17", close=18.0, pre_close=None)
    )
    db_session.commit()
    k = db_session.query(KlineDaily).filter_by(ts_code="301999.SZ").one()
    assert es._detect_limit_down(k, "新股某某") is False


def test_detect_limit_down_db_none_preserves_old_behavior():
    """db=None（emotion_factor_batch 纯函数路径）不回退，行为与改前一致。"""
    assert es._detect_limit_down(_K("600001.SH", 9.0, None), "中国联通") is False


# ---------------- _calc_prev_limit_down_performance（内存库） ----------------

@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    yield db
    db.close()
    Base.metadata.drop_all(bind=engine)


def _seed(db):
    """昨日(09-08)深跌样本 + 今日(09-09)表现。pre_close=10 使 close/pre_close 与 pct_chg 一致。"""
    for ts, name in (("000001.SZ", "平安银行"), ("300001.SZ", "特锐德"),
                     ("600001.SH", "中国联通"), ("000002.SZ", "万科A")):
        db.add(StockBasic(ts_code=ts, symbol=ts.split(".")[0], name=name))
    prev = [  # (ts_code, 昨日 pct_chg)
        ("000001.SZ", -5.5),   # 跌超5%
        ("300001.SZ", -8.0),   # 跌超5%+7%
        ("600001.SH", -10.0),  # 跌超5%+7%+跌停（主板）
        ("000002.SZ", -3.0),   # 未进任何档
    ]
    for ts, pct in prev:
        db.add(KlineDaily(ts_code=ts, trade_date="2026-09-08",
                          close=round(10 * (1 + pct / 100), 2), pre_close=10.0, pct_chg=pct))
    today = {"000001.SZ": 1.0, "300001.SZ": -2.0, "600001.SH": 3.0}
    for ts, pct in today.items():
        db.add(KlineDaily(ts_code=ts, trade_date="2026-09-09", pct_chg=pct))
    db.commit()


def test_prev_limit_down_three_tiers(db_session):
    _seed(db_session)
    r = es._calc_prev_limit_down_performance(db_session, "2026-09-09")
    assert r["prev_date"] == "2026-09-08"
    # 跌超5%：000001(-5.5)+300001(-8)+600001(-10) → 今日 [1,-2,3] avg=0.67 win=66.7
    assert r["deep_loss_5"]["count"] == 3
    assert r["deep_loss_5"]["avg_pct"] == pytest.approx(0.67, abs=0.005)
    assert r["deep_loss_5"]["win_rate"] == pytest.approx(66.7, abs=0.1)
    # 跌超7%：300001+600001 → 今日 [-2,3] avg=0.5 win=50.0
    assert r["deep_loss_7"]["count"] == 2
    assert r["deep_loss_7"]["avg_pct"] == pytest.approx(0.5, abs=1e-9)
    assert r["deep_loss_7"]["win_rate"] == pytest.approx(50.0, abs=1e-9)
    # 跌停：仅 600001 → 今日 [3] avg=3.0 win=100.0
    assert r["limit_down"]["count"] == 1
    assert r["limit_down"]["avg_pct"] == pytest.approx(3.0, abs=1e-9)
    assert r["limit_down"]["win_rate"] == pytest.approx(100.0, abs=1e-9)


def test_prev_limit_down_no_prev_date(db_session):
    # 无更早交易日 → _prev_trade_date 返回 None → 空结果，不抛异常
    r = es._calc_prev_limit_down_performance(db_session, "2026-01-01")
    assert r["prev_date"] is None
    for tier in ("deep_loss_5", "deep_loss_7", "limit_down"):
        assert r[tier] == {"count": 0, "avg_pct": None, "win_rate": None}
