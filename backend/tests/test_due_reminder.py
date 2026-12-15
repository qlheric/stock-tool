"""due_reminder 到期提醒测试（含 8-31 新增逾期兜底分支）。

2026-12-16（全量审查清理）：b29 把「逾期」改成**只在周一汇总推**（非周一仅日志），
原 test_overdue_branch 未固定星期 ⇒ 周一跑绿、周三跑红（时间炸弹）。
这里固定日期：周一(2026-12-14) 推逾期 / 周三(2026-12-16) 不推逾期。
同时隔离 `check_due_items_sync`（测试用的假 _DUE_ITEMS 会造成「台账脱节」触发推送）。
"""
import datetime as _dt

import app.collectors.jobs as jobs


class _FakeDate(_dt.date):
    _today = _dt.date(2026, 12, 14)

    @classmethod
    def today(cls):
        return cls(_FakeDate._today.year, _FakeDate._today.month, _FakeDate._today.day)


def _pin_today(monkeypatch, year, month, day):
    _FakeDate._today = _dt.date(year, month, day)
    monkeypatch.setattr(jobs.dt, "date", _FakeDate)


def _overdue_item():
    return {
        "id": "DX", "title": "测试逾期项", "detail": "详情",
        "due_date": "2020-01-01", "remind_time": "09:15", "status": "pending",
    }


def test_overdue_branch(monkeypatch):
    """周一：逾期项（due_date < 今天且 pending）必须被提醒覆盖（WorkBuddy 发现的盲区修复）。"""
    _pin_today(monkeypatch, 2026, 12, 14)  # 周一
    monkeypatch.setattr(jobs, "_DUE_ITEMS", [_overdue_item()])
    monkeypatch.setattr(jobs, "check_due_items_sync", lambda: [])
    pushed = {}

    def _fake_notify(title, content):
        pushed["title"] = title
        pushed["content"] = content

    monkeypatch.setattr(jobs, "_notify_agent", _fake_notify)
    jobs.job_due_reminder()
    assert pushed.get("title") == "到期提醒"
    assert "逾期未完成" in pushed["content"]
    assert "DX" in pushed["content"]
    assert "测试逾期项" in pushed["content"]


def test_overdue_suppressed_non_monday(monkeypatch):
    """非周一：只有逾期项时**不推**（b29：逾期只在周一汇总；只记日志）。"""
    _pin_today(monkeypatch, 2026, 12, 16)  # 周三
    monkeypatch.setattr(jobs, "_DUE_ITEMS", [_overdue_item()])
    monkeypatch.setattr(jobs, "check_due_items_sync", lambda: [])
    pushed = {}

    monkeypatch.setattr(jobs, "_notify_agent", lambda title, content: pushed.update(title=title, content=content))
    jobs.job_due_reminder()
    assert not pushed


def test_done_items_not_reminded(tmp_path, monkeypatch):
    """已 done 的项即使 due_date 过期也不提醒（同时隔离台账同步校验）。"""
    p = tmp_path / "schedule.md"
    p.write_text(
        "## 一、延时工作（有截止日，到期提醒）\n\n"
        "| 项 | 内容 | 状态 | 到期日(due_date) | 提醒时间 | 备注 |\n"
        "|---|---|---|---|---|---|\n"
        "| D2  | 已完成项 | done | 2020-01-01 | 09:15 | n |\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(jobs, "_SCHEDULE_MD_PATH", p)
    monkeypatch.setattr(
        jobs, "_DUE_ITEMS",
        [
            {
                "id": "D2", "title": "已完成项", "detail": "d",
                "due_date": "2020-01-01", "remind_time": "09:15", "status": "done",
            }
        ],
    )
    pushed = {}

    def _fake_notify(title, content):
        pushed["title"] = title
        pushed["content"] = content

    monkeypatch.setattr(jobs, "_notify_agent", _fake_notify)
    jobs.job_due_reminder()
    assert not pushed  # done 项不推
