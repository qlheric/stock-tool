"""派单 `20260924-0950` 验收量具：死代理不再静默归零 + scanned==0 判失败。

四测（每测都可单独复跑）：
  测 1 阴性对照：注入死代理 + **还原改前行为**（禁用直连策略）⇒ fetch_spot 必须返回 0 条
                （证明"构造的输入必然发生"，不是空转）
  测 2 阳性    ：注入死代理 + 修复生效 ⇒ fetch_spot 必须返回五千量级（直连绕开死代理）
  测 3 分支    ：mock 早盘宝返回 scanned=0 ⇒ 必须 ERROR + 告警，且**不得**出现
                「今日无入选股票」
  测 4 分支    ：mock 返回 scanned=5531 / results=[] ⇒ 必须走正常信息态（真没选中要保留原语义）

用法（在 `backend` 目录下）：
    .venv/Scripts/python.exe scripts/claude_verify_0950_proxy.py
"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DEAD_PROXY = "http://127.0.0.1:9"  # 保留端口，必然无监听 ⇒ 立即 ConnectionRefused
_logs: list[tuple[str, str]] = []


def _capture_logs() -> None:
    """挂一个 handler，把 jobs/proxy_guard 的日志文本抓下来做断言。"""
    import logging

    class _H(logging.Handler):
        def emit(self, record):
            _logs.append((record.levelname, record.getMessage()))

    h = _H()
    h.setLevel(logging.INFO)
    # ⚠ 实际 logger 名带包前缀（`get_logger("jobs", "data")` -> `stocktool.data.jobs`），
    # 挂裸名 "jobs" 会一条都收不到（首版量具即栽于此，测 3/4 假红）。
    for name in ("stocktool", "stocktool.data.jobs", "stocktool.data.proxy_guard", "stocktool.data.spot_adapter"):
        lg = logging.getLogger(name)
        lg.addHandler(h)
        lg.setLevel(logging.INFO)
        lg.propagate = True


def _reset_proxy_cache():
    from app.collectors import _proxy_guard

    _proxy_guard.invalidate_cache()


def test_1_negative_control() -> int:
    """阴性对照：改前行为（不走直连策略）在死代理下必然产出 0 条。"""
    print("\n=== 测 1 阴性对照：注入死代理 + 还原改前行为 ⇒ 期望 0 条 ===")
    os.environ["HTTP_PROXY"] = DEAD_PROXY
    os.environ["HTTPS_PROXY"] = DEAD_PROXY
    _reset_proxy_cache()

    from app.collectors import _proxy_guard, spot_adapter

    orig = _proxy_guard.should_force_direct
    _proxy_guard.should_force_direct = lambda: False  # 还原改前：不干预，信任环境代理
    _proxy_guard.invalidate_cache()
    try:
        spot = None
        try:
            spot = spot_adapter.fetch_spot(require_fund=True)
        except Exception as exc:  # noqa: BLE001
            print(f"    fetch_spot 抛出：{type(exc).__name__}: {str(exc)[:160]}")
        n = 0 if spot is None else len(spot)
        print(f"    返回条数 = {n}")
        print(f"    结论：{'✅ 复现故障（0 条）' if n == 0 else '❌ 未复现，输入构造无效'}")
        return 0 if n == 0 else 1
    finally:
        _proxy_guard.should_force_direct = orig
        _proxy_guard.invalidate_cache()


def test_2_positive() -> int:
    """阳性：同样死代理下，修复后必须直连成功（五千量级）。"""
    print("\n=== 测 2 阳性：死代理 + 修复生效 ⇒ 期望五千量级 ===")
    os.environ["HTTP_PROXY"] = DEAD_PROXY
    os.environ["HTTPS_PROXY"] = DEAD_PROXY
    _reset_proxy_cache()

    from app.collectors import _proxy_guard, spot_adapter

    print(f"    代理状态：{_proxy_guard.describe()}")
    print(f"    should_force_direct = {_proxy_guard.should_force_direct()}")
    spot = spot_adapter.fetch_spot(require_fund=True)
    n = len(spot)
    src = spot[0]["source"] if spot else "-"
    print(f"    返回条数 = {n}（源={src}）")
    ok = n >= 4000
    print(f"    结论：{'✅ 直连绕开死代理成功' if ok else '❌ 仍被死代理拦住'}")
    return 0 if ok else 1


def test_3_scanned_zero_is_failure() -> int:
    """scanned==0 ⇒ ERROR + 告警，且不得输出「今日无入选股票」。"""
    print("\n=== 测 3 分支：scanned=0 ⇒ 必须判失败并告警 ===")
    os.environ.pop("HTTP_PROXY", None)
    os.environ.pop("HTTPS_PROXY", None)
    _reset_proxy_cache()

    import app.services.push_service as push_service
    from app.collectors import jobs

    sent: list[tuple[str, str]] = []
    orig_push = push_service.push_message
    push_service.push_message = lambda t, c: sent.append((t, c)) or {"test": True}

    _logs.clear()
    orig_screen = sys.modules.get("app.services.morning_service")
    import app.services.morning_service as ms

    orig_run = ms.run_morning_screen
    ms.run_morning_screen = lambda limit=10: {
        "date": "2026-09-24", "generated_at": "2026-09-24 09:26:01",
        "scanned": 0, "qualified": 0, "preliminary_count": 0, "results": [], "suggestion_dist": {},
    }
    try:
        jobs._run_morning()
    finally:
        ms.run_morning_screen = orig_run
        push_service.push_message = orig_push
        _ = orig_screen

    errs = [m for lv, m in _logs if lv == "ERROR" and "早盘宝" in m]
    bad = [m for lv, m in _logs if "今日无入选股票" in m]
    print(f"    ERROR 行数 = {len(errs)}")
    for m in errs:
        print(f"      · {m[:150]}")
    print(f"    推送告警 = {sent}")
    print(f"    出现「今日无入选股票」= {bool(bad)}")
    ok = bool(errs) and bool(sent) and not bad
    print(f"    结论：{'✅ 判失败 + 告警 + 未美化故障' if ok else '❌ 不合判据'}")
    return 0 if ok else 1


def test_4_no_result_is_informational() -> int:
    """scanned 正常但真的没选中 ⇒ 保留「今日无入选股票」信息态。"""
    print("\n=== 测 4 分支：scanned=5531 / results=[] ⇒ 期望正常信息态 ===")
    import app.services.push_service as push_service
    import app.services.morning_service as ms
    from app.collectors import jobs

    sent: list[tuple[str, str]] = []
    orig_push = push_service.push_message
    push_service.push_message = lambda t, c: sent.append((t, c)) or {"test": True}
    orig_run = ms.run_morning_screen
    ms.run_morning_screen = lambda limit=10: {
        "date": "2026-09-24", "generated_at": "2026-09-24 09:26:01",
        "scanned": 5531, "qualified": 271, "preliminary_count": 30, "results": [],
        "suggestion_dist": {},
    }
    _logs.clear()
    try:
        jobs._run_morning()
    finally:
        ms.run_morning_screen = orig_run
        push_service.push_message = orig_push

    info = [m for lv, m in _logs if "今日无入选股票" in m]
    errs = [m for lv, m in _logs if lv == "ERROR"]
    print(f"    信息态日志 = {info}")
    print(f"    ERROR 行数 = {len(errs)}")
    print(f"    推送告警 = {sent}")
    ok = bool(info) and not errs and not sent
    print(f"    结论：{'✅ 保留信息态、未误报故障' if ok else '❌ 误报或漏报'}")
    return 0 if ok else 1


def test_5_morning_health_alerts_when_missing() -> int:
    """§二.3 验收场景：当日锁定文件缺失 ⇒ 自检必须告警（今天这种静默缺失要必响）。"""
    print("\n=== 测 5 自检：锁定文件缺失 ⇒ 必须告警 ===")
    from pathlib import Path

    import app.services.morning_service as ms
    import app.services.push_service as push_service
    from app.collectors import jobs

    sent: list[tuple[str, str]] = []
    orig_push = push_service.push_message
    orig_path = ms._morning_cache_path
    push_service.push_message = lambda t, c: sent.append((t, c)) or {"test": True}
    ms._morning_cache_path = lambda today: Path("G:/workagent1/_tmp/__no_such_morning__.json")
    _logs.clear()
    try:
        jobs.job_morning_health()
    finally:
        ms._morning_cache_path = orig_path
        push_service.push_message = orig_push

    errs = [(lv, m) for lv, m in _logs if lv == "ERROR" and "早盘宝自检" in m]
    print(f"    ERROR 行数 = {len(errs)}")
    for _, m in errs:
        print(f"      · {m[:170]}")
    print(f"    推送告警 = {[t for t, _ in sent]}")
    ok = bool(errs) and bool(sent) and "代理状态" in sent[0][1]
    print(f"    结论：{'✅ 静默缺失被抓到（含代理状态）' if ok else '❌ 不合判据'}")
    return 0 if ok else 1


def test_6_morning_health_silent_when_present() -> int:
    """阴性对照：锁定文件存在 ⇒ 自检不得告警（防误报）。"""
    print("\n=== 测 6 自检阴性对照：锁定文件存在 ⇒ 不得告警 ===")
    from pathlib import Path

    import app.services.morning_service as ms
    import app.services.push_service as push_service
    from app.collectors import jobs

    tmp = Path("G:/workagent1/_tmp/__present_morning__.json")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text("{}", encoding="utf-8")
    sent: list[tuple[str, str]] = []
    orig_push = push_service.push_message
    orig_path = ms._morning_cache_path
    push_service.push_message = lambda t, c: sent.append((t, c)) or {"test": True}
    ms._morning_cache_path = lambda today: tmp
    _logs.clear()
    try:
        jobs.job_morning_health()
    finally:
        ms._morning_cache_path = orig_path
        push_service.push_message = orig_push
        tmp.unlink(missing_ok=True)

    errs = [m for lv, m in _logs if lv == "ERROR"]
    info = [m for lv, m in _logs if lv == "INFO" and "早盘宝自检" in m]
    print(f"    INFO 行数 = {len(info)}｜ERROR 行数 = {len(errs)}｜推送 = {sent}")
    ok = bool(info) and not errs and not sent
    print(f"    结论：{'✅ 正常态不误报' if ok else '❌ 误报'}")
    return 0 if ok else 1


def main() -> int:
    _capture_logs()
    from app.collectors import _proxy_guard

    print("=" * 70)
    print("派单 20260924-0950 验收 · 起始代理状态：", _proxy_guard.describe())
    print("=" * 70)
    fails = 0
    only = sys.argv[1:]
    tests = [
        ("1", test_1_negative_control),
        ("2", test_2_positive),
        ("3", test_3_scanned_zero_is_failure),
        ("4", test_4_no_result_is_informational),
        ("5", test_5_morning_health_alerts_when_missing),
        ("6", test_6_morning_health_silent_when_present),
    ]
    picked = [t for t in tests if not only or t[0] in only]
    for _, fn in picked:
        fails += fn()
    print("\n" + "=" * 70)
    print(f"总计：{'✅ %d/%d 全过' % (len(picked), len(picked)) if fails == 0 else f'❌ {fails} 项未过'}")
    print("=" * 70)
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
