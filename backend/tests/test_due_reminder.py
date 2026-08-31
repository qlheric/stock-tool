"""due_reminder 到期提醒测试（含 8-31 新增逾期兜底分支）。"""
import app.collectors.jobs as jobs


def test_overdue_branch(monkeypatch):
    """逾期项（due_date < 今天且 pending）必须被每日提醒覆盖（WorkBuddy 发现的盲区修复）。"""
    monkeypatch.setattr(
        jobs, "_DUE_ITEMS",
        [
            {
                "id": "DX", "title": "测试逾期项", "detail": "详情",
                "due_date": "2020-01-01", "remind_time": "09:15", "status": "pending",
            }
        ],
    )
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


def test_done_items_not_reminded(monkeypatch):
    """已 done 的项即使 due_date 过期也不提醒。"""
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
