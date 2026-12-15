"""任务21 scheduler.py 加固 P1+P2 测试。

P1：build_scheduler() 全部 job 显式 coalesce=True + max_instances=1。
P2：_on_job_error 监听——异常时 logger 落盘 + _notify_agent 推送，一天一告警幂等；
    start_scheduler() 在 start 前注册 EVENT_JOB_ERROR 监听。
"""
from app.collectors import scheduler
from app.collectors import jobs


def test_all_jobs_coalesce_max_instances():
    """P1：**全部** job 均 coalesce=True 且 max_instances=1（无遗漏、无默认 False）。

    2026-09-23 DSH 修（P3-7 · Claude R365）：原断言写死 `len(all_jobs) == 25`，
    而新增 3 个 job 后实测 **28** ⇒ 该测试**长期红**、「全绿」基线不可用
    （与 `v1.8.72①`「任务排期变更后下游未同步」同族）。
    ⇒ 改为**动态口径**：不再写死总数；改为
      ①集合非空 ②每个 job 合规 ③**关键 job 必须在册**（防静默漏挂）。
    """
    sched = scheduler.build_scheduler()
    all_jobs = sched.get_jobs()
    assert all_jobs, "scheduler 未注册任何 job"
    ids = {j.id for j in all_jobs}
    # 关键 job 在册性检查（替代写死总数：新增 job 不再让测试变红，但漏挂会被抓住）
    for must in ("pretrade", "evolution_check", "posttrade", "strategy_evolution", "realtime_alert"):
        assert must in ids, f"关键 job 未注册：{must}（现有 {sorted(ids)}）"
    for j in all_jobs:
        assert j.coalesce is True, f"{j.id} coalesce 未显式 True"
        assert j.max_instances == 1, f"{j.id} max_instances 未显式 1"


def _mk_event(job_id):
    class Ev:
        pass

    ev = Ev()
    ev.job_id = job_id
    ev.exception = ValueError("boom")
    ev.scheduled_run_time = "2026-09-06 09:26:00"
    return ev


def test_on_job_error_notifies_once(monkeypatch):
    """P2：同一天同一 job 只告警一次，第二次调用被幂等拦截。"""
    calls = {"n": 0}
    monkeypatch.setattr(jobs, "_notify_agent", lambda title, content, **kw: calls.__setitem__("n", calls["n"] + 1))
    monkeypatch.setattr(scheduler, "_job_error_alerted", {})

    ev = _mk_event("morning_screen")
    scheduler._on_job_error(ev)
    scheduler._on_job_error(ev)
    assert calls["n"] == 1


def test_on_job_error_distinct_jobs_each_once(monkeypatch):
    """P2：不同 job 各自告警一次；同一 job 重复调用被去重。"""
    calls = {"n": 0}
    monkeypatch.setattr(jobs, "_notify_agent", lambda title, content, **kw: calls.__setitem__("n", calls["n"] + 1))
    monkeypatch.setattr(scheduler, "_job_error_alerted", {})

    scheduler._on_job_error(_mk_event("morning_screen"))
    scheduler._on_job_error(_mk_event("tail_screen"))
    scheduler._on_job_error(_mk_event("morning_screen"))  # 重复，应去重
    assert calls["n"] == 2


def test_start_scheduler_registers_listener(monkeypatch):
    """P2：start_scheduler() 在 start 前注册 EVENT_JOB_ERROR 监听（listener 非死代码）。"""
    class FakeSched:
        def __init__(self):
            self.running = False
            self.listener = None
            self.mask = None
            self.started = False

        def add_listener(self, fn, mask):
            self.listener = fn
            self.mask = mask

        def start(self):
            self.started = True

        def get_jobs(self):
            return []

    fake = FakeSched()
    monkeypatch.setattr(scheduler.settings, "scheduler_enabled", True)
    monkeypatch.setattr(scheduler, "build_scheduler", lambda: fake)
    monkeypatch.setattr(scheduler, "_scheduler", None)

    scheduler.start_scheduler()
    assert fake.listener is scheduler._on_job_error
    assert fake.mask == scheduler.EVENT_JOB_ERROR
    assert fake.started
