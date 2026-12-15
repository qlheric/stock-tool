# -*- coding: utf-8 -*-
r"""告警连续降级单测（2026-12-10 b25）。

背景：融资融券/质押/概念三条告警连续推了一个多月没人处理，其中两条盯的是**已废弃的数据源**
（质押上游停更 824 天、融资融券表无任何业务消费方）。根子是「告警没有失效即静默机制」
⇒ 数据源死了会永久每天骚扰一句。本机制：同一告警连续 ≥7 个自然日 ⇒ 只在周一推。

判据（能红）：
  · 连续第 7 天且今天非周一 ⇒ 不推（`downgraded`）
  · 第 6 天 ⇒ 仍推
  · 业务推送（`kind="notice"`，如早盘宝/盘尾宝/战报）**永不受影响**
  · 同一天重复调用不重复累计（防一次任务重试把计数刷满）
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from app.services import push_service


@pytest.fixture()
def streak_file(tmp_path, monkeypatch):
    """把告警连续状态隔离到 tmp，避免污染生产 data/alert_streak.json。"""
    f = tmp_path / "alert_streak.json"
    monkeypatch.setenv("ALERT_STREAK_FILE", str(f))
    return f


# 注意：monkeypatch 会把 push_service._dt.date 换掉，而 `dt` 与它是同一个模块对象
# ⇒ 之后任何 dt.date(...) 都会变成假类。所以本测试的日期一律用**字符串**硬编码。
_REAL_DATE = dt.date   # 在 monkeypatch 之前抓住真类


def _seed(path, title: str, count: int, last_iso: str) -> None:
    path.write_text(json.dumps({title: {"count": count, "last": last_iso, "downgraded": False}}),
                    encoding="utf-8")


def test_six_days_still_pushes(streak_file):
    """连续第 6 天 ⇒ 不降级（仍推）。"""
    _seed(streak_file, "某告警", count=5, last_iso="2026-12-09")
    assert push_service._should_downgrade("某告警") is False


def test_seventh_day_downgrades_when_not_monday(streak_file, monkeypatch):
    """连续第 7 天且今天非周一 ⇒ 降级（不推）。"""
    class _Thu:
        @staticmethod
        def today():
            return _REAL_DATE(2026, 12, 10)     # 周四，非周一
    _seed(streak_file, "某告警", count=6, last_iso="2026-12-09")
    monkeypatch.setattr(push_service._dt, "date", _Thu)
    assert push_service._should_downgrade("某告警") is True


def test_seventh_day_monday_still_pushes(streak_file, monkeypatch):
    """连续第 7 天但今天是周一 ⇒ 周报日照推。"""
    class _Mon:
        @staticmethod
        def today():
            return _REAL_DATE(2026, 12, 7)      # 周一
    _seed(streak_file, "某告警", count=6, last_iso="2026-12-06")
    monkeypatch.setattr(push_service._dt, "date", _Mon)
    assert push_service._should_downgrade("某告警") is False


def test_same_day_calls_do_not_double_count(streak_file):
    """同一天重复调用 ⇒ 计数只在首次 +1（防任务重试刷满）。"""
    for _ in range(5):
        push_service._should_downgrade("某告警")
    data = json.loads(streak_file.read_text(encoding="utf-8"))
    assert data["某告警"]["count"] == 1


def test_notice_kind_never_downgraded(streak_file, monkeypatch):
    """业务推送（kind="notice"）即使连续 30 天也必须照推 —— 早盘宝/盘尾宝/战报不能被降级。"""
    class _Thu2:
        @staticmethod
        def today():
            return _REAL_DATE(2026, 12, 10)
    _seed(streak_file, "盘尾宝", count=30, last_iso="2026-12-09")
    monkeypatch.setattr(push_service._dt, "date", _Thu2)
    monkeypatch.setattr(push_service, "_wecom", lambda *a, **k: True)
    monkeypatch.setattr(push_service, "_pushplus", lambda *a, **k: True)
    monkeypatch.setattr(push_service, "_serverchan", lambda *a, **k: True)
    monkeypatch.setattr(push_service, "_wxpusher", lambda *a, **k: True)
    monkeypatch.setenv("PUSH_DEDUP_FILE", str(streak_file.parent / "dedup.json"))
    push_service._push_cache = {}
    res = push_service.push_message("盘尾宝", "内容", kind="notice")
    assert "downgraded" not in res and any(res.values())

def test_suffix_isolates_streaks(streak_file, monkeypatch):
    """2026-12-16 交叉验证修：dedup_suffix 进入 streak 键 —— 不同任务不连坐静默。"""
    class _Thu3:
        @staticmethod
        def today():
            return _REAL_DATE(2026, 12, 10)
    _seed(streak_file, "⚠ 定时任务异常|A", count=6, last_iso="2026-12-09")
    monkeypatch.setattr(push_service._dt, "date", _Thu3)
    assert push_service._should_downgrade("⚠ 定时任务异常", "A") is True
    assert push_service._should_downgrade("⚠ 定时任务异常", "B") is False
