"""决策日志（`decision_log`）验收 —— 逐条对 派单 `20260928-1450` §四 的五条判据。

| 判据 | 测试 |
|:--|:--|
| ① **只追加**（代码里不存在决策字段的 UPDATE） | `TestAppendOnly` |
| ② **可复算**（给 pending ＋ 其后 K 线 ⇒ raw/alpha 能复算） | `TestRecomputable` |
| ③ **防泄漏（能红）** | `TestNoLeakage` —— 含**漏版 reader 阴性对照** ＋ 截断不变性 |
| ④ **注入可证**（第 2 条决策上下文里 grep 得到第 1 条 reflection） | `TestReflectionInjection` |
| ⑤ **生产零变化** | `TestProdUntouched` |

数据全部用**合成 ts_code `T00001.SZ` ＋ 2001 年合成日**，不碰任何真实交易日行情；
清理走 `test_db_guard`（非测试库直接 fail）。

✅ **本文件的自检（跑法，复制即用）**：
    cd G:\\workagent1\\stock-tool\\backend
    python -X utf8 -m pytest tests/test_decision_log.py -q
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

CODE = "T00001.SZ"
CODE2 = "T00002.SZ"  # 注入测试里"另一个标的"（不该被注入）
D = "2001-01-01"
DECIDED_AT = f"{D}T15:00:00+08:00"
BARS = [
    # (交易日, 昨收, 收盘) —— 涨幅 2%/2%/2%，均远低于涨停 ⇒ 全部可成交
    ("2001-01-02", 10.00, 10.20),
    ("2001-01-03", 10.20, 10.40),
    ("2001-01-04", 10.40, 10.60),
    ("2001-01-05", 10.60, 10.80),
]
BENCH = {"2001-01-02": 100.0, "2001-01-04": 102.0}
HORIZON = 2


# ---------- 夹具 ----------


@pytest.fixture(scope="module", autouse=True)
def _ensure_table():
    """新表不在 `ensure_schema_columns.py` 的补列清单里 ⇒ 测试库自建（同 test_journal 等先例）。"""
    from app.core.database import Base, engine

    import app.models  # noqa: F401 —— 触发模型注册

    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture()
def clean(test_db_guard):
    """用后即清：按合成 code 前缀删 `decision_log` ＋ `kline_daily`（先删，再 yield，再删）。"""
    from app.core.database import SessionLocal
    from app.models.decision_log import DecisionLog
    from app.models.kline import KlineDaily

    def _purge():
        db = SessionLocal()
        try:
            test_db_guard(db)
            db.query(DecisionLog).filter(DecisionLog.code.like("T0000%")).delete(
                synchronize_session=False
            )
            db.query(KlineDaily).filter(KlineDaily.ts_code.like("T0000%")).delete(
                synchronize_session=False
            )
            db.commit()
        finally:
            db.close()

    _purge()
    yield
    _purge()


def _seed_klines(test_db_guard, code=CODE, bars=BARS):
    """把合成 K 线写进 `kline_daily`（走真表 ⇒ 真 SQL 过滤也被验到）。"""
    from app.core.database import SessionLocal
    from app.models.kline import KlineDaily

    db = SessionLocal()
    try:
        test_db_guard(db)
        for d, pre, close in bars:
            db.add(
                KlineDaily(
                    ts_code=code, trade_date=d, open=pre, high=max(pre, close),
                    low=min(pre, close), close=close, pre_close=pre,
                    pct_chg=round((close / pre - 1) * 100, 4), vol=1000.0, amount=1e6,
                )
            )
        db.commit()
    finally:
        db.close()


def _mk(code=CODE, horizon=HORIZON, decided_at=DECIDED_AT, direction="BUY", reason="测试用理由"):
    from app.core.database import SessionLocal
    from app.services.decision_log_service import append_decision

    db = SessionLocal()
    try:
        row = append_decision(
            db, code=code, direction=direction, decided_at=decided_at,
            horizon_days=horizon, name="合成标的", rating="A",
            strategy_id="strat_x", strategy_version="v1",
            signals={"ma_bullish": True, "vol_ratio": 1.8},
            entry_plan={"batches": [10.2], "pos_pct": 5, "stop": 9.5},
            source="agent", reason=reason, confidence=70, refs=["dummy/ref.md"],
        )
        return row.id
    finally:
        db.close()


def _bench_reader(rows):
    return lambda a, b: [r for r in rows if a <= r["trade_date"] <= b]


def _bench_rows(mapping=None):
    return [{"trade_date": d, "close": c} for d, c in (mapping or BENCH).items()]


def _load(row_id):
    from app.core.database import SessionLocal
    from app.models.decision_log import DecisionLog

    db = SessionLocal()
    try:
        return db.query(DecisionLog).filter(DecisionLog.id == row_id).one()
    finally:
        db.close()


def _snapshot(row) -> dict:
    """决策时字段的快照（判"没被回改"用）。"""
    from app.services.decision_log_service import DECISION_FIELDS

    return {f: getattr(row, f) for f in sorted(DECISION_FIELDS)}


# ---------- ① 只追加 ----------


class TestAppendOnly:
    def test_backfill_rejects_decision_fields(self, clean):
        """回填字典里一旦出现决策字段 ⇒ 当场抛，且该行一字未动。"""
        from app.core.database import SessionLocal
        from app.services.decision_log_service import apply_backfill

        rid = _mk()
        before = _snapshot(_load(rid))
        db = SessionLocal()
        try:
            row = db.query(type(_load(rid))).filter_by(id=rid).one()
            for bad in ({"code": "HACKED.SZ"}, {"reason": "事后编的理由"}, {"decided_at": "2030-01-01"}):
                with pytest.raises(ValueError, match="append-only"):
                    apply_backfill(db, row, bad)
        finally:
            db.close()
        assert _snapshot(_load(rid)) == before, "决策字段被回改了"

    def test_valid_backfill_leaves_decision_fields_intact(self, clean):
        """合法回填只动回填列 —— 决策字段逐个比对不变。"""
        from app.core.database import SessionLocal
        from app.services.decision_log_service import apply_backfill

        rid = _mk()
        before = _snapshot(_load(rid))
        db = SessionLocal()
        try:
            row = db.query(type(_load(rid))).filter_by(id=rid).one()
            assert apply_backfill(db, row, {"status": "realized", "alpha": 0.01}) is True
        finally:
            db.close()
        after = _load(rid)
        assert _snapshot(after) == before
        assert after.status == "realized" and after.alpha == 0.01

    def test_second_backfill_is_noop(self, clean):
        """非 pending 行再回填 ⇒ 幂等跳过、不覆盖既有结论。"""
        from app.core.database import SessionLocal
        from app.services.decision_log_service import apply_backfill

        rid = _mk()
        db = SessionLocal()
        try:
            row = db.query(type(_load(rid))).filter_by(id=rid).one()
            assert apply_backfill(db, row, {"status": "realized", "alpha": 0.01}) is True
            assert apply_backfill(db, row, {"status": "void", "alpha": -9.99}) is False
        finally:
            db.close()
        assert _load(rid).alpha == 0.01

    def test_no_bulk_update_statement_in_source(self):
        """**机械判据 ① 的源码版**：服务里不存在 `query(...).update(` 这类批量 UPDATE。

        回填的唯一写路径 = `apply_backfill()` 的 `setattr`（受 `BACKFILL_FIELDS` 白名单约束）。
        """
        src = Path(__file__).resolve().parents[1] / "app" / "services" / "decision_log_service.py"
        text = src.read_text(encoding="utf-8")
        assert ".update(" not in text, "出现了批量 UPDATE 语句（append-only 破了）"
        assert re.search(r"unknown = set\(updates\) - BACKFILL_FIELDS", text), "白名单闸门不见了"


# ---------- ② 可复算 ----------


class TestRecomputable:
    def test_raw_and_alpha_recomputable(self, clean, test_db_guard):
        """判据 ②：一条 pending ＋ 其后 K 线 ⇒ raw/alpha 可复算（算式逐位对上）。"""
        _seed_klines(test_db_guard)
        rid = _mk()
        from app.services.decision_log_service import _read_klines_after, compute_backfill

        bars = _read_klines_after(None, CODE, D)
        got = compute_backfill(
            _load(rid), kline_reader=lambda c, a: bars,
            bench_reader=_bench_reader(_bench_rows()), bench_code="000985.SH",
        )
        entry_c, exit_c = 10.20, 10.60
        raw = exit_c / entry_c - 1.0                     # = 0.039215686…
        bench = 102.0 / 100.0 - 1.0                      # = 0.02
        assert got["status"] == "realized"
        assert got["fill_price"] == entry_c and got["exit_at"] == "2001-01-04"
        assert got["realized_ret_raw"] == pytest.approx(raw, abs=1e-12)
        assert got["bench_ret"] == pytest.approx(bench, abs=1e-12)
        assert got["alpha"] == pytest.approx(raw - bench, abs=1e-12)  # alpha = raw − bench
        # 算式自证：手算串一遍，防"代码与注释各说各话"
        assert round(raw * 100, 4) == pytest.approx(3.9216, abs=1e-4)
        assert round((raw - bench) * 100, 4) == pytest.approx(1.9216, abs=1e-4)

    def test_run_backfill_end_to_end(self, clean, test_db_guard):
        """job 主体跑通：pending → realized 落库，读数分类计数正确。"""
        _seed_klines(test_db_guard)
        rid = _mk()
        from app.services.decision_log_service import run_backfill

        r = run_backfill(today="2026-09-28", fetcher=lambda s, a, b: _bench_rows())
        assert r["realized"] >= 1, r
        row = _load(rid)
        assert row.status == "realized" and row.backfilled_at and row.bench_code == "000985.SH"
        assert row.data_src == "kline_daily"

    def test_no_tradable_entry_marks_void(self, clean, test_db_guard):
        """判据：整段不可成交（连续一字板）⇒ void ＋ 记原因，且不算入评分。"""
        from app.quant.market_rules import limit_prices

        # 造"每日开盘即涨停封死"：close == 涨停价
        bars = []
        for d, pre in (("2001-01-02", 10.00), ("2001-01-03", 11.00), ("2001-01-04", 12.10)):
            up, _ = limit_prices(pre, CODE)
            bars.append((d, pre, float(up)))
        _seed_klines(test_db_guard, bars=bars)
        rid = _mk()
        from app.services.decision_log_service import run_backfill

        run_backfill(today="2026-09-28", fetcher=lambda s, a, b: [])
        row = _load(rid)
        assert row.status == "void" and row.void_reason == "no_tradable_entry"
        assert row.realized_ret_raw is None and row.alpha is None

    def test_window_not_full_stays_pending(self, clean, test_db_guard):
        """窗口未满 = **正常态**（保持 pending），不是漏填 —— 静默契约。"""
        _seed_klines(test_db_guard, bars=BARS[:2])  # 只到 01-03，出场日 01-04 还没到
        rid = _mk()
        from app.services.decision_log_service import run_backfill

        run_backfill(today="2026-09-28", fetcher=lambda s, a, b: _bench_rows())
        assert _load(rid).status == "pending"

    def test_bench_missing_leaves_alpha_null(self, clean, test_db_guard):
        """基准取不到 ⇒ alpha 留 NULL 并留痕，**不编数**。"""
        _seed_klines(test_db_guard)
        rid = _mk()
        from app.services.decision_log_service import run_backfill

        run_backfill(today="2026-09-28", fetcher=lambda s, a, b: [])
        row = _load(rid)
        assert row.status == "realized" and row.alpha is None and row.bench_ret is None
        assert "bench_missing" in row.data_src


# ---------- ③ 防泄漏（能红） ----------


class TestNoLeakage:
    def test_reader_excludes_decided_day(self, clean, test_db_guard):
        """K 线入口在 SQL 层就排掉**决策日及更早** —— 调用方拿不到可泄漏的数据。"""
        from app.core.database import SessionLocal
        from app.models.kline import KlineDaily
        from app.services.decision_log_service import _read_klines_after

        _seed_klines(test_db_guard)
        db = SessionLocal()
        try:
            test_db_guard(db)
            db.add(KlineDaily(ts_code=CODE, trade_date=D, open=9, high=9, low=9,
                              close=9.0, pre_close=9.0, pct_chg=0.0, vol=1.0, amount=1.0))
            db.commit()
        finally:
            db.close()

        bars = _read_klines_after(None, CODE, D)
        assert bars, "合成 K 线没取到"
        assert min(b["trade_date"] for b in bars) > D, "决策日（含更早）的数据漏进来了"

    def test_leaky_reader_changes_result(self, clean, test_db_guard):
        """**阴性对照（能红的关键）**：把 reader 换成"含决策日"的漏版本 ⇒ 结果必须变。

        若这条恒同，说明「防泄漏」在代码里没承重 —— 那 ① 的守卫就是装饰。
        """
        _seed_klines(test_db_guard)
        rid = _mk()
        row = _load(rid)
        from app.services.decision_log_service import compute_backfill

        guarded = compute_backfill(
            row, kline_reader=lambda c, a: [
                {"trade_date": d, "close": c2, "pre_close": p} for d, p, c2 in BARS if d > a
            ], bench_reader=_bench_reader(_bench_rows()),
        )
        leaky = compute_backfill(
            row, kline_reader=lambda c, a: [{"trade_date": D, "close": 1.00, "pre_close": 1.00}]
            + [{"trade_date": d, "close": c2, "pre_close": p} for d, p, c2 in BARS],  # 决策日混进来（升序位首）
            bench_reader=_bench_reader(_bench_rows()),
        )
        # 漏版本把"决策日那根"当入场（close=1.00）⇒ fill_price/raw 必然不同
        assert leaky["fill_price"] != guarded["fill_price"]
        assert leaky["realized_ret_raw"] != guarded["realized_ret_raw"]

    def test_truncation_invariance(self, clean, test_db_guard):
        """出场日之后的数据**截断与否，结果逐位不变**（证明不依赖未来数据）。"""
        _seed_klines(test_db_guard)
        row = _load(_mk())
        from app.services.decision_log_service import compute_backfill

        full = [{"trade_date": d, "close": c, "pre_close": p} for d, p, c in BARS]
        truncated = [b for b in full if b["trade_date"] <= "2001-01-04"]  # 砍掉出场日之后
        kw = dict(bench_reader=_bench_reader(_bench_rows()))
        a = compute_backfill(row, kline_reader=lambda c, x: full, **kw)
        b = compute_backfill(row, kline_reader=lambda c, x: truncated, **kw)
        assert a == b


# ---------- ④ 反思注入 ----------


class TestReflectionInjection:
    def test_second_decision_context_contains_first_reflection(self, clean, test_db_guard):
        """判据 ④：同标的第 2 条决策的上下文里 **grep 得到第 1 条的 reflection**。"""
        _seed_klines(test_db_guard)
        first = _mk(reason="第一条：突破回踩买入")
        from app.core.database import SessionLocal
        from app.services.decision_log_service import build_decision_context, reflection_of, run_backfill

        run_backfill(today="2026-09-28", fetcher=lambda s, a, b: _bench_rows())
        row1 = _load(first)
        assert row1.status == "realized"

        db = SessionLocal()
        try:
            ctx = build_decision_context(db, CODE)
        finally:
            db.close()
        expect = reflection_of(row1)
        assert expect in ctx, f"第 1 条的 reflection 没被注入：\n{ctx}\n---\n{expect}"
        assert "第一条：突破回踩买入" in ctx  # 决策理由（摘要）也在

    def test_injection_off_for_backtest(self, clean, test_db_guard):
        """spec §二③：**回测时关闭注入**（否则构成前视）。"""
        _seed_klines(test_db_guard)
        rid = _mk()
        from app.core.database import SessionLocal
        from app.services.decision_log_service import build_decision_context, run_backfill

        run_backfill(today="2026-09-28", fetcher=lambda s, a, b: _bench_rows())
        db = SessionLocal()
        try:
            assert build_decision_context(db, CODE, inject=False) == ""
            assert build_decision_context(db, CODE, inject=True) != ""
        finally:
            db.close()

    def test_other_code_not_injected(self, clean, test_db_guard):
        """只注入**同标的**（跨标的教训库属二期）。"""
        _seed_klines(test_db_guard)
        _mk()
        from app.core.database import SessionLocal
        from app.services.decision_log_service import build_decision_context, run_backfill

        run_backfill(today="2026-09-28", fetcher=lambda s, a, b: _bench_rows())
        db = SessionLocal()
        try:
            assert build_decision_context(db, CODE2) == ""
        finally:
            db.close()

    def test_injection_never_writes_back(self, clean, test_db_guard):
        """**绝不回写日志**（对原作者的 `never written to`）：注入前后全表快照逐字不变。"""
        _seed_klines(test_db_guard)
        rid = _mk()
        from app.core.database import SessionLocal
        from app.services.decision_log_service import build_decision_context, run_backfill

        run_backfill(today="2026-09-28", fetcher=lambda s, a, b: _bench_rows())
        before = _snapshot(_load(rid))
        db = SessionLocal()
        try:
            build_decision_context(db, CODE)
        finally:
            db.close()
        assert _snapshot(_load(rid)) == before


# ---------- ⑤ 生产零变化 ----------


class TestProdUntouched:
    def test_job_registered_and_existing_jobs_intact(self):
        """新 job 挂上 20:40，**既有 job 一个不少**（"不影响现有链"的机械版）。"""
        from app.collectors.scheduler import build_scheduler

        # 只 build 不 start —— `shutdown()` 对未启动的调度器会抛 SchedulerNotRunningError，
        # 而没 start 的 BackgroundScheduler 不占线程，无需收尾。
        s = build_scheduler()
        jobs = {j.id: j for j in s.get_jobs()}
        assert "decision_backfill" in jobs, "新 job 没注册上"
        trig = str(jobs["decision_backfill"].trigger)
        assert "hour='20'" in trig and "minute='40'" in trig, trig
        for jid in ("replay_label_backfill", "strategy_evolution", "emotion_daily", "daily_review"):
            assert jid in jobs, f"既有 job {jid} 被挤掉了"

    def test_job_skips_non_trade_day(self, monkeypatch):
        """非交易日**不跑回填**（省一次全表扫），且不抛。

        spy 反证：把内层 `decision_log_service.run_backfill` 换成会抛 AssertionError 的哨兵，
        并把 `is_trade_day` 钉成 False。job 的非交易日守卫 ⇒ 内层绝不被调用（`calls["n"]==0`）；
        删掉该守卫 ⇒ 哨兵被调用（异常被 job 的 `except` 吞掉）⇒ 末行断言红。
        """
        import app.collectors.jobs as jobs_mod
        from app.services import decision_log_service

        calls = {"n": 0}

        def _spy(*a, **k):
            calls["n"] += 1
            raise AssertionError("非交易日不得调用 run_backfill")

        monkeypatch.setattr(decision_log_service, "run_backfill", _spy)
        monkeypatch.setattr(jobs_mod, "is_trade_day", lambda *a, **k: False)
        jobs_mod.job_decision_backfill()  # 哨兵若被调用会抛（被 job 内 except 吞掉）
        assert calls["n"] == 0, "非交易日仍调用了 run_backfill（守卫失效）"

    def test_service_import_has_no_side_effect_on_db(self, clean):
        """import 服务模块不得产生任何库写入（`app/__init__.py` 链上的模块级副作用是已知坑）。"""
        import importlib

        from app.core.database import SessionLocal
        from app.models.decision_log import DecisionLog

        db = SessionLocal()
        try:
            n0 = db.query(DecisionLog).count()
        finally:
            db.close()
        importlib.reload(importlib.import_module("app.services.decision_log_service"))
        db = SessionLocal()
        try:
            assert db.query(DecisionLog).count() == n0
        finally:
            db.close()
