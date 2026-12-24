# -*- coding: utf-8 -*-
"""数据合格证书（A8 · P0-DQ）单测 —— 2026-12-16。

能红判据（照 2026-10-10 决策件）：
  · A 整列空缺 / C 重复行 / E 缺日 / B 同码后缀「是否缺陷=True」⇒ passed=False
  · B 同码后缀仅提示（是否缺陷 非真）⇒ 不计缺陷
  · 量具坏（rc 非 0/1 或 JSON 为 None）⇒ passed=False
  · 干净库 ⇒ passed=True
"""
from __future__ import annotations

import json

from app.services import dq_certificate_service as svc


def test_summarize_clean_passes():
    f = {"A_整列空缺": [], "B_同码两种后缀": [], "C_重复行": [], "E_缺日": [],
         "E_整表无数据(提示)": [], "D_非空率": []}
    s = svc.summarize(f)
    assert s["passed"] is True and s["defects"] == 0


def test_A_null_column_red():
    s = svc.summarize({"A_整列空缺": [{"table": "kline_daily", "col": "pct_chg"}]})
    assert s["defects"] == 1 and s["passed"] is False


def test_B_hint_not_counted_but_defect_counted():
    hint = {"table": "kline_daily", "code": "000016", "是否缺陷": False}
    defect = {"table": "kline_daily", "code": "000016", "是否缺陷": True}
    s1 = svc.summarize({"B_同码两种后缀": [hint]})
    assert s1["defects"] == 0 and s1["passed"] is True
    s2 = svc.summarize({"B_同码两种后缀": [defect]})
    assert s2["defects"] == 1 and s2["passed"] is False


def test_C_dup_and_E_missing_red():
    assert svc.summarize({"C_重复行": [{"x": 1}]})["passed"] is False
    assert svc.summarize({"E_缺日": [{"x": 1}]})["passed"] is False


def test_run_certificate_tool_broken_is_red(tmp_path, monkeypatch):
    monkeypatch.setattr(svc, "LOG_DIR", tmp_path)
    monkeypatch.setattr(svc, "run_health_check", lambda timeout=300: (2, None, "boom"))
    cert = svc.run_dq_certificate("2026-12-16")
    assert cert["passed"] is False and cert["tool_ok"] is False
    f = tmp_path / "dq_certificates" / "dq_cert_2026-12-16.json"
    assert f.exists() and json.loads(f.read_text(encoding="utf-8"))["passed"] is False


def test_run_certificate_clean_passes(tmp_path, monkeypatch):
    monkeypatch.setattr(svc, "LOG_DIR", tmp_path)
    monkeypatch.setattr(svc, "run_health_check",
                        lambda timeout=300: (0, {"findings": {"A_整列空缺": []}}, ""))
    cert = svc.run_dq_certificate("2026-12-16")
    assert cert["passed"] is True and cert["tool_ok"] is True

class _R:
    returncode = 0
    stdout = '{"findings": {}}'
    stderr = ""


def test_health_check_default_timeout_is_generous(monkeypatch):
    """2026-12-16：21:00 实跑健康尺 >300s 被掐断 ⇒ 默认超时必须足够大（≥600）。"""
    seen = {}

    def fake_run(cmd, **kw):
        seen["timeout"] = kw.get("timeout")
        return _R()

    monkeypatch.setattr(svc.subprocess, "run", fake_run)
    rc, data, err = svc.run_health_check()
    assert rc == 0 and data is not None
    assert seen["timeout"] is not None and seen["timeout"] >= 600


def test_health_check_timeout_is_tool_failure(monkeypatch):
    """健康尺超时 ⇒ (2, None, err)，证书 passed=False（不要当缺陷=0 的真绿）。"""
    def boom(*a, **k):
        raise svc.subprocess.TimeoutExpired(cmd="x", timeout=900)

    monkeypatch.setattr(svc.subprocess, "run", boom)
    rc, data, err = svc.run_health_check()
    assert rc == 2 and data is None and "TimeoutExpired" in err

def test_low_value_concept_tables_downgraded():
    """2026-12-22 老大拍板：concept_board / concept_member 的 E_缺日不计真缺陷，只记已知低价值残留。"""
    f = {"E_缺日": [{"表": "concept_board", "缺日": "2026-12-18"},
                    {"表": "concept_member", "缺日": "2026-12-16"}]}
    s = svc.summarize(f)
    assert s["defects"] == 0 and s["passed"] is True
    assert s["counts"]["E_缺日_低价值忽略"] == 2 and s["counts"]["E_缺日"] == 0
    assert len(s["residuals"]["E_缺日_低价值忽略"]) == 2
    # 其他表的缺日仍计缺陷（不能把整类 E 都放过）
    s2 = svc.summarize({"E_缺日": [{"表": "futures_daily"}, {"表": "lhb_stock"}]})
    assert s2["defects"] == 2 and s2["passed"] is False

def test_design_lag_replay_downgraded():
    """2026-12-25：strategy_evolution_replay 的缺日是 fwd5 标签到期滞后的设计行为，不计真缺陷。"""
    f = {"E_缺日": [{"表": "strategy_evolution_replay", "缺日": "2026-12-24"}]}
    s = svc.summarize(f)
    assert s["defects"] == 0 and s["passed"] is True
    assert s["counts"]["E_缺日_设计滞后"] == 1 and s["counts"]["E_缺日"] == 0
    # 其他表缺日仍计缺陷（2026-12-25 起 pledge_profile 已降为外部源停更，不再适合当反例）
    s2 = svc.summarize({"E_缺日": [{"表": "futures_daily"}]})
    assert s2["defects"] == 1 and s2["passed"] is False


def test_stale_source_pledge_downgraded():
    """2026-12-25 老大拍板：pledge_profile 上游停在 2024-09-06（外部源停更）→ 其缺日不计缺陷。"""
    s = svc.summarize({"E_缺日": [{"表": "pledge_profile", "缺日": "2026-12-24"}]})
    assert s["defects"] == 0 and s["passed"] is True
    assert s["counts"]["E_缺日_外部源停更"] == 1 and s["counts"]["E_缺日"] == 0
    assert len(s["residuals"]["E_缺日_外部源停更"]) == 1
