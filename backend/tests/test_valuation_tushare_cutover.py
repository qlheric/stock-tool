"""估值采集换形态回归（派单 `20260916-1155`）。

覆盖四件事：
1. 宽表 → 长表转换（`to_valuation_long`）：三指标展开 / 空值不写 / NaN 不写 / 日期取入参；
2. 口径断点（`caliber_of` / L2 硬闸 `_assert_caliber`）：2026-08-15 两侧互斥；
3. 入库三态（`upsert_valuation`）：新增 / 旧行覆盖归一 / 异口径冲突；
4. 回填戒律（AGENTS v1.8.4①）：`value` 取不到时**不得**用 None 覆盖已有值。

用内存 SQLite，不碰生产库与测试库文件。
"""
import math

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.collectors.tushare_adapter import to_valuation_long
from app.core.database import Base
from app.models.enhance import ValuationDaily  # noqa: F401 —— 注册表结构
from app.services.ingest_enhance import (
    VALUATION_CUTOVER_DATE,
    _assert_caliber,
    caliber_of,
    upsert_valuation,
)


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")  # 内存库，连接内共享
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    try:
        yield s
    finally:
        s.close()
        engine.dispose()


# ---------------- 1. 宽表 → 长表 ----------------


class TestToValuationLong:
    ROW = {"ts_code": "600000.SH", "trade_date": "20260916",
           "pe_ttm": 5.5, "pb": 0.7, "ps_ttm": 2.1}

    def test_三指标各一行(self):
        out = to_valuation_long([self.ROW], "2026-09-16")
        assert len(out) == 3
        assert {r["indicator"] for r in out} == {"pe_ttm", "pb", "ps_ttm"}
        assert all(r["ts_code"] == "600000.SH" for r in out)
        assert {r["value"] for r in out} == {5.5, 0.7, 2.1}

    def test_日期取入参而非行内(self):
        """行内是 YYYYMMDD（Tushare 原样），库内统一 YYYY-MM-DD。"""
        out = to_valuation_long([self.ROW], "2026-09-16")
        assert {r["trade_date"] for r in out} == {"2026-09-16"}

    def test_空值跳过不写None(self):
        out = to_valuation_long([{"ts_code": "600000.SH", "pe_ttm": None, "pb": 1.0}], "2026-09-16")
        assert [r["indicator"] for r in out] == ["pb"]

    def test_NaN跳过(self):
        out = to_valuation_long([{"ts_code": "600000.SH", "pe_ttm": math.nan, "pb": 1.0}], "2026-09-16")
        assert [r["indicator"] for r in out] == ["pb"]

    def test_非数跳过(self):
        out = to_valuation_long([{"ts_code": "600000.SH", "pe_ttm": "--", "pb": "1.5"}], "2026-09-16")
        assert [(r["indicator"], r["value"]) for r in out] == [("pb", 1.5)]

    def test_无代码跳过(self):
        assert to_valuation_long([{"pe_ttm": 5.5}], "2026-09-16") == []

    def test_空入参(self):
        assert to_valuation_long([], "2026-09-16") == []
        assert to_valuation_long(None, "2026-09-16") == []


# ---------------- 2. 口径断点与 L2 硬闸 ----------------


class TestCaliber:
    def test_断点前为百度(self):
        assert caliber_of("2026-08-14") == "baidu"
        assert caliber_of("1991-03-25") == "baidu"

    def test_断点起为tushare(self):
        assert caliber_of(VALUATION_CUTOVER_DATE) == "tushare"
        assert caliber_of("2026-09-16") == "tushare"

    def test_越界被拒(self):
        with pytest.raises(ValueError, match="口径越界"):
            _assert_caliber("tushare", "2026-08-14")
        with pytest.raises(ValueError, match="口径越界"):
            _assert_caliber("baidu", "2026-08-15")

    def test_未声明不抛由断点补全(self):
        """未声明（None）不得抛，且断点两侧方向由 `caliber_of` 判定。

        判据：`_assert_caliber(None, d) is None`（未声明放行）；断点
        `VALUATION_CUTOVER_DATE=2026-08-15`：`2026-08-14`→baidu、`2026-08-15`→tushare。
        把断点常量改坏 ⇒ 断言红。
        """
        d_before, d_after = "2026-08-14", "2026-08-15"
        assert _assert_caliber(None, d_before) is None
        assert _assert_caliber(None, d_after) is None
        assert caliber_of(d_before) == "baidu"
        assert caliber_of(d_after) == "tushare"


# ---------------- 3./4. 入库三态 + 回填戒律 ----------------


def _rec(ts_code="600000.SH", indicator="pe_ttm", trade_date="2026-09-16", value=5.5):
    return {"ts_code": ts_code, "indicator": indicator, "trade_date": trade_date, "value": value}


class TestUpsertValuation:
    def test_新增写入source(self, db):
        r = upsert_valuation(db, [_rec()], source="tushare")
        assert r == {"inserted": 1, "updated": 0, "skipped": 0}
        row = db.query(ValuationDaily).one()
        assert (row.value, row.source) == (5.5, "tushare")

    def test_未声明source按断点补全(self, db):
        upsert_valuation(db, [_rec(trade_date="2026-09-16")])
        assert db.query(ValuationDaily).one().source == "tushare"

    def test_旧行覆盖归一(self, db):
        """断点确立前旧链路（source=NULL）写下的断点后行 → 被新口径就地覆盖，不留两口径。"""
        db.add(ValuationDaily(ts_code="600000.SH", indicator="pe_ttm",
                              trade_date="2026-09-16", value=9.9, source=None))
        db.commit()
        r = upsert_valuation(db, [_rec(value=5.5)], source="tushare")
        assert r == {"inserted": 0, "updated": 1, "skipped": 0}
        row = db.query(ValuationDaily).one()
        assert (row.value, row.source) == (5.5, "tushare")

    def test_异口径冲突抛错(self, db):
        """L1 写入口互斥：同 key 已有异口径 ⇒ 拒绝（严禁同日两口径并存）。"""
        db.add(ValuationDaily(ts_code="600000.SH", indicator="pe_ttm",
                              trade_date="2026-09-16", value=9.9, source="baidu"))
        db.commit()
        with pytest.raises(ValueError, match="口径冲突"):
            upsert_valuation(db, [_rec(value=5.5)], source="tushare")

    def test_整批越界拒绝且不半写(self, db):
        """L2：批次里混入越界日期 ⇒ 整批拒绝，合法行也不落库。"""
        with pytest.raises(ValueError, match="口径越界"):
            upsert_valuation(db, [_rec(trade_date="2026-09-16"), _rec(trade_date="2026-08-14")],
                             source="tushare")
        assert db.query(ValuationDaily).count() == 0

    def test_回填戒律_取不到值保持原值(self, db):
        """AGENTS v1.8.4①：value=None 的记录跳过，已有值不被 None 覆盖。"""
        db.add(ValuationDaily(ts_code="600000.SH", indicator="pe_ttm",
                              trade_date="2026-09-16", value=7.7, source="tushare"))
        db.commit()
        r = upsert_valuation(db, [_rec(value=None)], source="tushare")
        assert r == {"inserted": 0, "updated": 0, "skipped": 0}
        assert db.query(ValuationDaily).one().value == 7.7

    def test_空records(self, db):
        assert upsert_valuation(db, [], source="tushare") == {"inserted": 0, "updated": 0, "skipped": 0}
