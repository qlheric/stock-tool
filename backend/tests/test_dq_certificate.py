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
