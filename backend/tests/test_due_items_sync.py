# -*- coding: utf-8 -*-
"""台账同步校验测试（2026-09-09：E1 假逾期催生）。"""
import app.collectors.jobs as jobs

HEADER = "## 一、延时工作（有截止日，到期提醒）\n\n| 项 | 内容 | 状态 | 到期日(due_date) | 提醒时间 | 备注 |\n|---|---|---|---|---|---|\n"


def _write_schedule(tmp_path, rows: str):
    p = tmp_path / "schedule.md"
    p.write_text(HEADER + rows, encoding="utf-8")
    return p


def test_sync_clean(tmp_path, monkeypatch):
    """两处一致 → 无问题。"""
    p = _write_schedule(tmp_path, "| D1  | 架构 | **Phase 4 pending（数据门槛）** | 2026-09-22 | 09:15 | n |\n")
    monkeypatch.setattr(jobs, "_SCHEDULE_MD_PATH", p)
    monkeypatch.setattr(jobs, "_DUE_ITEMS", [
        {"id": "D1", "title": "t", "detail": "d", "due_date": "2026-09-22",
         "remind_time": "09:15", "status": "pending"},
    ])
    assert jobs.check_due_items_sync() == []


def test_status_desync(tmp_path, monkeypatch):
    """schedule.md 仍 pending、_DUE_ITEMS 已 done → 报状态脱节（E1 假逾期根因）。"""
    p = _write_schedule(tmp_path, "| E1  | 基建 | pending（9-07 批次部署后 done） | 2026-09-07 | 09:15 | n |\n")
    monkeypatch.setattr(jobs, "_SCHEDULE_MD_PATH", p)
    monkeypatch.setattr(jobs, "_DUE_ITEMS", [
        {"id": "E1", "title": "t", "detail": "d", "due_date": "2026-09-07",
         "remind_time": "09:15", "status": "done"},
    ])
    issues = jobs.check_due_items_sync()
    assert len(issues) == 1 and "状态脱节" in issues[0]


def test_due_date_desync(tmp_path, monkeypatch):
    """due_date 不一致 → 报不一致。"""
    p = _write_schedule(tmp_path, "| D1  | 架构 | pending | 2026-09-07 | 09:15 | n |\n")
    monkeypatch.setattr(jobs, "_SCHEDULE_MD_PATH", p)
    monkeypatch.setattr(jobs, "_DUE_ITEMS", [
        {"id": "D1", "title": "t", "detail": "d", "due_date": "2026-09-22",
         "remind_time": "09:15", "status": "pending"},
    ])
    issues = jobs.check_due_items_sync()
    assert len(issues) == 1 and "due_date 不一致" in issues[0]


def test_missing_row(tmp_path, monkeypatch):
    """schedule.md 缺该行 → 报缺失。"""
    p = _write_schedule(tmp_path, "| D2  | 其他 | done | 2026-08-28 | 09:15 | n |\n")
    monkeypatch.setattr(jobs, "_SCHEDULE_MD_PATH", p)
    monkeypatch.setattr(jobs, "_DUE_ITEMS", [
        {"id": "D1", "title": "t", "detail": "d", "due_date": "2026-09-22",
         "remind_time": "09:15", "status": "pending"},
    ])
    issues = jobs.check_due_items_sync()
    assert len(issues) == 1 and "缺失" in issues[0]


def test_unknown_status(tmp_path, monkeypatch):
    """状态写不清（既无 done 也无 pending）→ 交人工核对。"""
    p = _write_schedule(tmp_path, "| D1  | 架构 | 进行中 | 2026-09-22 | 09:15 | n |\n")
    monkeypatch.setattr(jobs, "_SCHEDULE_MD_PATH", p)
    monkeypatch.setattr(jobs, "_DUE_ITEMS", [
        {"id": "D1", "title": "t", "detail": "d", "due_date": "2026-09-22",
         "remind_time": "09:15", "status": "pending"},
    ])
    issues = jobs.check_due_items_sync()
    assert len(issues) == 1 and "无法判定" in issues[0]


def test_partial_pending_parsed_as_pending(tmp_path, monkeypatch):
    """「Phase 0-3 done；Phase 4 pending」→ pending（部分完成按未完成计）。"""
    p = _write_schedule(tmp_path, "| D1  | 架构 | **Phase 0-3 + Phase 5 done**；**Phase 4 pending** | 2026-09-22 | 09:15 | n |\n")
    monkeypatch.setattr(jobs, "_SCHEDULE_MD_PATH", p)
    parsed = jobs._parse_schedule_delayed()
    assert parsed["D1"]["status"] == "pending"


def test_reminder_pushes_sync_issue_even_without_due(tmp_path, monkeypatch):
    """仅台账脱节（无到期/逾期）也要推送告警。"""
    p = _write_schedule(tmp_path, "| E1  | 基建 | pending | 2026-09-07 | 09:15 | n |\n")
    monkeypatch.setattr(jobs, "_SCHEDULE_MD_PATH", p)
    monkeypatch.setattr(jobs, "_DUE_ITEMS", [
        {"id": "E1", "title": "t", "detail": "d", "due_date": "2026-09-07",
         "remind_time": "09:15", "status": "done"},
    ])
    pushed = {}
    monkeypatch.setattr(jobs, "_notify_agent", lambda t, c: pushed.update(title=t, content=c))
    jobs.job_due_reminder()
    assert pushed.get("title") == "到期提醒"
    assert "台账脱节" in pushed["content"]
