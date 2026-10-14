# -*- coding: utf-8 -*-
"""单 `20260924-0950` 验收：①`scanned==0` 判失败并告警 ②外部源不依赖系统代理 ③09:45 自检告警。

对应派单判据 §三：
  1) 构造「必然发生」的输入 ⇒ 必须看到 ERROR + 告警，**而不是**「今日无入选股票」
  2) 恢复对照：直连 ⇒ scanned 五千量级
  3) `pytest` 红集合零新增（由 DSH 另跑全量核对，见回执）
  4) 每个数字带采集刻 + 命令原文 + 范围

⚠ **告警必须拦截**：`push_message` 走企业微信 + 个人微信，午夜发真告警会吵到老大。
   本探针把 `app.services.push_service.push_message` 换成记录器，**只记不发**。

用法：
  python -X utf8 scripts/dsh_morning_fix_verify.py                # 阶段 0-3（不动代理）
  python -X utf8 scripts/dsh_morning_fix_verify.py --dead-proxy    # 阶段 4（需外部先设死代理环境变量）
退出码：0=全过，1=有未过，2=环境不满足。
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

log = lambda m: print(m, flush=True)  # noqa: E731
NOW = lambda: dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731

FAILS: list[str] = []


def check(desc: str, cond: bool, detail: str = "") -> bool:
    tag = "✅" if cond else "❌"
    log(f"  {tag} {desc}" + (f"  ← {detail}" if detail else ""))
    if not cond:
        FAILS.append(desc)
    return cond


# --------------------------------------------------------------------------- #
# 拦截推送 + 捕获日志
# --------------------------------------------------------------------------- #
SENT: list[tuple] = []


def _fake_push(title, content="", *a, **k):
    SENT.append((title, content))
    return True


def install_push_interceptor() -> list[str]:
    """把 push_message 换成记录器 —— 覆盖「函数内延迟 import」与「模块级引用」两种写法。"""
    import app.services.push_service as push_mod

    push_mod.push_message = _fake_push
    hijacked = ["app.services.push_service"]
    for name, mod in list(sys.modules.items()):
        if mod is None or mod is push_mod:
            continue
        fn = getattr(mod, "push_message", None)
        if fn is not None and getattr(fn, "__module__", "") == "app.services.push_service":
            try:
                setattr(mod, "push_message", _fake_push)
                hijacked.append(name)
            except Exception:
                pass
    return hijacked


class Cap(logging.Handler):
    """日志捕获。⚠ 必须**惰性挂载**：app 的 logger 是首次 `get_logger()` 时才创建的，
    在进程早期遍历 `loggerDict` 会挂空 ⇒ 后面才建的 logger 一条都收不到
    （本探针首版即栽于此：ERROR 行确实打出来了，量具却看不见 ⇒ 假 ❌）。"""

    def __init__(self):
        super().__init__()
        self.lines: list[str] = []
        self._attached: set[int] = set()

    def ensure_attached(self) -> int:
        n = 0
        for lg in list(logging.Logger.manager.loggerDict.values()):
            if isinstance(lg, logging.Logger) and id(lg) not in self._attached:
                lg.addHandler(self)
                lg.setLevel(logging.DEBUG)
                self._attached.add(id(lg))
                n += 1
        root = logging.getLogger()
        if id(root) not in self._attached:
            root.addHandler(self)
            root.setLevel(logging.DEBUG)
            self._attached.add(id(root))
            n += 1
        return n

    def emit(self, rec):
        try:
            self.lines.append(f"{rec.levelname}|{rec.name}|{rec.getMessage()}")
        except Exception:
            pass

    def clear(self):
        self.ensure_attached()  # 每次清空前补挂（覆盖「清空之后才创建的 logger」）
        self.lines.clear()

    def find(self, *subs) -> list[str]:
        self.ensure_attached()
        return [ln for ln in self.lines if all(s in ln for s in subs)]


def install_log_capture() -> Cap:
    cap = Cap()
    logging.getLogger().setLevel(logging.DEBUG)
    cap.ensure_attached()
    return cap


# --------------------------------------------------------------------------- #
def phase0_real_call(cap: Cap) -> None:
    """真实调用（当下 00:3x < 09:25 ⇒ 应返回 pending、不落盘、不告警）——防「当下误报」的阳性对照。"""
    log(f"\n=== 阶段0 · 真实 run_morning_screen()（采集刻 {NOW()}）===")
    from app.services.morning_service import run_morning_screen

    SENT.clear()
    cap.clear()
    res = run_morning_screen(limit=10)
    log(f"  status={res.get('status')!r} scanned={res.get('scanned')} "
        f"is_trade_day={res.get('is_trade_day')} results={len(res.get('results') or [])}")
    import app.collectors.jobs as jobs

    judged = jobs._morning_is_source_failure(res)
    check("真实调用未被误判为源故障（当下 00:3x，窗口外 ⇒ 应判「非源故障」）", judged is False,
          f"judge={judged} status={res.get('status')!r}")
    check("真实调用未触发告警（防误报）", len(SENT) == 0, f"推送数={len(SENT)}")


def phase1_truth_table() -> None:
    log("\n=== 阶段1 · `_morning_is_source_failure` 真值表（含 4 条正常路径的阴性对照）===")
    import app.collectors.jobs as jobs

    cases = [
        ("非交易日（is_trade_day=False）", {"is_trade_day": False, "scanned": 0}, False),
        ("竞价未开始（status=pending）", {"is_trade_day": True, "status": "pending", "scanned": 0}, False),
        ("错过窗口（status=missed）", {"is_trade_day": True, "status": "missed", "scanned": 0}, False),
        ("情绪闸门（status=emotion_blocked）", {"is_trade_day": True, "status": "emotion_blocked", "scanned": 0}, False),
        ("扫描正常、只是没选中（scanned=5531）", {"is_trade_day": True, "scanned": 5531}, False),
        ("★ 走完流程却一只没扫到（无 status）", {"is_trade_day": True, "scanned": 0}, True),
        ("★ 无 status、无 is_trade_day 键、scanned=0", {"scanned": 0}, True),
    ]
    for desc, inp, want in cases:
        got = jobs._morning_is_source_failure(inp)
        check(f"{desc} ⇒ 期望 {want}", got == want, f"实测 {got}")


def phase2_e2e(cap: Cap) -> None:
    log("\n=== 阶段2 · 端到端「必然发生」输入：源故障 vs 正常无选中 ===")
    import app.collectors.jobs as jobs
    import app.services.morning_service as ms

    # 形状取自 morning_service 真实返回（同键集），只是把 scanned 置 0
    def _shape(scanned, **extra):
        d = {
            "date": dt.date.today().isoformat(),
            "generated_at": NOW(),
            "is_trade_day": True,
            "scanned": scanned,
            "qualified": 0,
            "preliminary_count": 0,
            "results": [],
            "suggestion_dist": {},
        }
        d.update(extra)
        return d

    orig = ms.run_morning_screen
    try:
        # --- 2a 源故障（必然发生输入：一只都没扫到）---
        ms.run_morning_screen = lambda limit=10: _shape(0)
        SENT.clear()
        cap.clear()
        jobs._run_morning()
        errs = cap.find("ERROR", "scanned=0")
        mislead = cap.find("今日无入选股票")
        log(f"  [2a] 推送 {len(SENT)} 条；ERROR 行 {len(errs)} 条；误导文案 {len(mislead)} 条")
        for t, _ in SENT:
            log(f"       ↳ 推送标题: {t}")
        check("2a 触发告警（源故障必有告警）", len(SENT) == 1, f"推送={len(SENT)}")
        check("2a 告警标题含「源故障」", bool(SENT) and "源故障" in str(SENT[0][0]),
              str(SENT[0][0]) if SENT else "-")
        check("2a 打 ERROR 且含 scanned=0", bool(errs), errs[0][:90] if errs else "-")
        check("2a **不再**输出误导文案「今日无入选股票」", not mislead,
              f"命中 {len(mislead)} 条")

        # --- 2b 正常无选中（阴性对照：不得误报）---
        ms.run_morning_screen = lambda limit=10: _shape(5531)
        SENT.clear()
        cap.clear()
        jobs._run_morning()
        info = cap.find("今日无入选股票", "scanned=5531")
        log(f"  [2b] 推送 {len(SENT)} 条；信息态文案 {len(info)} 条")
        if info:
            log(f"       ↳ {info[0][:110]}")
        check("2b 正常无选中**不得**告警（阴性对照）", len(SENT) == 0, f"推送={len(SENT)}")
        check("2b 输出信息态文案且带 scanned 值", bool(info),
              info[0][:90] if info else "未找到")

        # --- 2c 非交易日（阴性对照）---
        ms.run_morning_screen = lambda limit=10: _shape(0, is_trade_day=False)
        SENT.clear()
        cap.clear()
        jobs._run_morning()
        check("2c 非交易日 scanned=0 **不得**告警（阴性对照）", len(SENT) == 0, f"推送={len(SENT)}")

        # --- 2d pending / missed（阴性对照）---
        for st in ("pending", "missed", "emotion_blocked"):
            ms.run_morning_screen = lambda limit=10, _s=st: _shape(0, status=_s)
            SENT.clear()
            cap.clear()
            jobs._run_morning()
            check(f"2d status={st} **不得**告警（阴性对照）", len(SENT) == 0, f"推送={len(SENT)}")
    finally:
        ms.run_morning_screen = orig


def phase3_health(cap: Cap) -> None:
    log("\n=== 阶段3 · `job_morning_health`（09:45 自检：锁定文件缺失 ⇒ 必响）===")
    import app.collectors.jobs as jobs
    import app.services.morning_service as ms

    orig_path = ms._morning_cache_path
    orig_trade = jobs.is_trade_day
    tmp = Path(os.environ.get("TEMP", ".")) / "_dsh_morning_health_probe.json"
    try:
        # 3a 非交易日 ⇒ 不查、不响
        jobs.is_trade_day = lambda *a, **k: False
        SENT.clear()
        cap.clear()
        jobs.job_morning_health()
        check("3a 非交易日 ⇒ 不告警", len(SENT) == 0, f"推送={len(SENT)}")

        # 3b 交易日 + 锁定文件缺失 ⇒ 必响（**这就是 2026-09-24 事故的验收场景**）
        jobs.is_trade_day = lambda *a, **k: True
        ms._morning_cache_path = lambda today: Path(os.environ.get("TEMP", ".")) / "_dsh_not_exist_9f3a.json"
        SENT.clear()
        cap.clear()
        jobs.job_morning_health()
        log(f"  [3b] 推送 {len(SENT)} 条")
        for t, _ in SENT:
            log(f"       ↳ 推送标题: {t}")
        check("3b 交易日 + 文件缺失 ⇒ 告警必响", len(SENT) == 1, f"推送={len(SENT)}")
        check("3b 标题含「早盘宝未生成」", bool(SENT) and "早盘宝未生成" in str(SENT[0][0]),
              str(SENT[0][0]) if SENT else "-")
        check("3b 打 ERROR", bool(cap.find("ERROR", "早盘宝自检不通过")),
              (cap.find("ERROR", "早盘宝自检不通过") or ["-"])[0][:90])

        # 3c 交易日 + 文件存在 ⇒ 不响（阴性对照）
        tmp.write_text("{}", encoding="utf-8")
        ms._morning_cache_path = lambda today: tmp
        SENT.clear()
        cap.clear()
        jobs.job_morning_health()
        check("3c 锁定文件存在 ⇒ 不告警（阴性对照）", len(SENT) == 0, f"推送={len(SENT)}")
    finally:
        ms._morning_cache_path = orig_path
        jobs.is_trade_day = orig_trade
        tmp.unlink(missing_ok=True)


def phase4_dead_proxy() -> None:
    """死代理注入（由外部环境变量提供）：断言强制直连 + 真网络仍拿到五千量级。"""
    log("\n=== 阶段4 · 死代理注入（环境变量）· 真网络 ===")
    from urllib.request import getproxies

    log(f"  getproxies() = {getproxies()}")
    log(f"  env: HTTP_PROXY={os.environ.get('HTTP_PROXY')!r} HTTPS_PROXY={os.environ.get('HTTPS_PROXY')!r} "
        f"NO_PROXY={os.environ.get('NO_PROXY')!r}")

    from app.collectors import _proxy_guard

    _proxy_guard.invalidate_cache()
    eps = _proxy_guard._proxy_endpoints()
    alive = _proxy_guard.system_proxy_alive()
    force = _proxy_guard.should_force_direct()
    log(f"  解析端点={eps}  代理可达={alive}  强制直连={force}")
    log(f"  describe() = {_proxy_guard.describe()}")
    check("识别出死代理端点", len(eps) >= 1, str(eps))
    check("代理端口不可达（死代理）", alive is False, f"alive={alive}")
    check("★ 判定「强制直连」", force is True, f"force={force}")

    # 真网络：死代理下必须仍拿到数据（§二.2 的核心主张）
    from app.collectors.spot_adapter import fetch_spot

    rows = fetch_spot()
    log(f"  fetch_spot() 在死代理下返回 {len(rows)} 条（采集刻 {NOW()}）")
    check("★ 死代理下真网络仍取到 ≥4000 条（直连优先生效）", len(rows) >= 4000, f"{len(rows)} 条")
    if rows:
        log(f"     样本: {rows[0].get('ts_code') or rows[0].get('code')} close={rows[0].get('close')}")

    # 「绝不静默变 0」：直连失败且代理不可达 ⇒ 必须 raise，不得吞掉
    from app.collectors import _timeout_patch

    def _boom(*a, **k):
        raise ConnectionError("模拟直连也失败")

    _proxy_guard.invalidate_cache()
    raised = False
    try:
        _timeout_patch._call_with_proxy_policy(_boom, "http://x")
    except ConnectionError:
        raised = True
    check("★ 直连失败 + 代理不可达 ⇒ 异常向上冒（绝不静默变 0）", raised, f"raised={raised}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dead-proxy", action="store_true")
    args = ap.parse_args()

    hij = install_push_interceptor()
    cap = install_log_capture()
    log("[拦截] push_message 已替换为记录器（只记不发）—— 覆盖模块：" + ", ".join(hij))

    if args.dead_proxy:
        phase4_dead_proxy()
    else:
        phase0_real_call(cap)
        phase1_truth_table()
        phase2_e2e(cap)
        phase3_health(cap)

    log("\n" + "=" * 66)
    if FAILS:
        log(f"验收结论：❌ 未通过（{len(FAILS)} 项）")
        for f in FAILS:
            log("  ❌ " + f)
    else:
        log("验收结论：✅ 全部通过")
    log("=" * 66)
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
