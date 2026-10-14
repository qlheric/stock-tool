# -*- coding: utf-8 -*-
"""单 `20260924-1100` 验收：秒级预警「覆盖面可审计」（心跳必须报明细 + 期望来源）。

派单判据 §三：
  1) 构造「必然触发」输入（止损抬到不可能价）⇒ 心跳必须出现该票 + `triggered>0` + 推送含「现价 ≤ 止损」
  2) 阴性对照：止损远离现价 ⇒ `triggered=0` **但明细照打**（可审计的 0 ≠ 静默的 0）
  3) 每个数字带采集刻 + 命令原文 + 范围
  4) `pytest` 红集合零新增（DSH 另跑全量核对）

⚠ 两条安全线：
  · **告警拦截**：`push_message` 走企业微信/个人微信 ⇒ 换成记录器（只记不发），不吵老大；
  · **不写生产库**：被测代码触发时会 `INSERT alert_record` ⇒ 本探针把 session.commit 换成 no-op 并最终 rollback。

用法：python -X utf8 scripts/dsh_alert_coverage_verify.py
"""
from __future__ import annotations

import datetime as dt
import logging
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

log = lambda m: print(m, flush=True)  # noqa: E731
FAILS: list[str] = []


def check(desc: str, cond: bool, detail: str = "") -> bool:
    log(f"  {'✅' if cond else '❌'} {desc}" + (f"  ← {detail}" if detail else ""))
    if not cond:
        FAILS.append(desc)
    return cond


# --------------------------------------------------------------------------- #
SENT: list[tuple] = []


def _fake_push(title, content="", *a, **k):
    SENT.append((title, content))
    return True


def install_push_interceptor():
    import app.services.push_service as pm

    pm.push_message = _fake_push
    return ["app.services.push_service"]


class Cap(logging.Handler):
    """惰性挂载（教训同 `20260924-0950` 验收：logger 是首次 get_logger 才创建的）。"""

    def __init__(self):
        super().__init__()
        self.lines: list[str] = []
        self._attached: set[int] = set()

    def ensure_attached(self) -> None:
        for lg in list(logging.Logger.manager.loggerDict.values()):
            if isinstance(lg, logging.Logger) and id(lg) not in self._attached:
                lg.addHandler(self)
                lg.setLevel(logging.DEBUG)
                self._attached.add(id(lg))
        root = logging.getLogger()
        if id(root) not in self._attached:
            root.addHandler(self)
            root.setLevel(logging.DEBUG)
            self._attached.add(id(root))

    def emit(self, rec):
        try:
            self.lines.append(f"{rec.levelname}|{rec.name}|{rec.getMessage()}")
        except Exception:
            pass

    def clear(self):
        self.ensure_attached()
        self.lines.clear()

    def find(self, *subs):
        self.ensure_attached()
        return [ln for ln in self.lines if all(s in ln for s in subs)]

    def text(self):
        self.ensure_attached()
        return "\n".join(self.lines)


def no_commit_session():
    """生产 session + 把 commit 换成 no-op（最终 rollback）⇒ 绝不落库。"""
    from app.core.database import SessionLocal

    db = SessionLocal()
    real_commit = db.commit
    db.__dict__["_noop"] = real_commit

    def _noop_commit():
        log("      [安全] commit 已被抑制（本次为验收，不写生产库）")

    db.commit = _noop_commit
    return db


CODES12 = ["600519.SH", "000858.SZ", "601318.SH", "600036.SH", "000001.SZ", "600000.SH",
           "601988.SH", "600030.SH", "000002.SZ", "600887.SH", "601166.SH", "600276.SH"]


def run_with_watchlist(ras, cap, wl, push=True, db=None):
    orig = ras.build_watchlist
    ras.build_watchlist = lambda _db=None: wl
    SENT.clear()
    cap.clear()
    try:
        out = ras.check_realtime_alerts(push=push, db=db)
    finally:
        ras.build_watchlist = orig
    return out


def main() -> int:
    hij = install_push_interceptor()
    cap = Cap()
    logging.getLogger().setLevel(logging.DEBUG)
    cap.ensure_attached()
    log("[拦截] push_message → 记录器，覆盖：" + ", ".join(hij))

    import app.services.realtime_alert_service as ras

    # 文件指纹（防「验收对象已被事后覆盖」）
    import hashlib

    p = BACKEND / "app" / "services" / "realtime_alert_service.py"
    md5 = hashlib.md5(p.read_bytes()).hexdigest()
    log(f"[对象] {p.name} {p.stat().st_size} B  mtime={dt.datetime.fromtimestamp(p.stat().st_mtime)}")
    log(f"[对象] md5={md5}")
    check("md5 与交付自报逐位一致（未被事后覆盖）",
          md5 == "7df7e860468bb79aae9d5911ec7c8ab0", md5)

    db = no_commit_session()
    try:
        # ================= T1 必然触发 =================
        log(f"\n=== T1 · 必然触发：止损抬到 1e9（采集刻 {dt.datetime.now():%Y-%m-%d %H:%M:%S}）===")
        wl = {"codes": ["600519.SH"], "stops": {"600519.SH": 1e9}, "sources": {"600519.SH": "验收注入"}}
        out = run_with_watchlist(ras, cap, wl, db=db)
        body = cap.text()
        log("  ---- 心跳日志 ----")
        for ln in body.splitlines():
            if "覆盖明细" in ln or "现价" in ln or "最贴近" in ln or "期望来源" in ln or "心跳" in ln:
                log("  | " + ln[:150])
        log(f"  ---- 读数 ---- checked={out['checked']} triggered={out['triggered']} "
            f"covered={out['covered']} expected={out['expected']} hits={len(out['hits'])}")
        for t, c in SENT:
            log(f"  ---- 推送 [{t}] ----\n" + "\n".join("  | " + x for x in str(c).splitlines()))

        check("T1 触发数 > 0", out["triggered"] > 0, str(out["triggered"]))
        check("T1 hits 含该票", any(h["ts_code"] == "600519.SH" for h in out["hits"]), str(out["hits"])[:120])
        check("T1 心跳明细出现该票", "600519.SH" in body and "现价" in body)
        check("T1 明细距离为负", "距止损 -" in body,
              (cap.find("距止损 -") or ["-"])[0][:100])
        check("T1 已进 hits ⇒ **不得**误亮「⚠已跌破未触发」哨兵", "⚠已跌破未触发" not in body)
        check("T1 推送 1 条", len(SENT) == 1, str(len(SENT)))
        check("T1 推送含「现价 ≤ 止损」", bool(SENT) and "现价" in str(SENT[0][1]) and "≤ 止损" in str(SENT[0][1]),
              str(SENT[0][1])[:100] if SENT else "-")
        check("T1 心跳有「最贴近止损的一只」行", "最贴近止损的一只" in body)
        check("T1 心跳有「期望来源」行", "期望来源" in body)
        check("T1 判据同源恒等式 degraded == (covered < expected)",
              bool(out["degraded"]) == (out["covered"] < out["expected"]),
              f"degraded={out['degraded']} covered={out['covered']} expected={out['expected']}")

        # ================= T2 阴性对照：auditable 0 =================
        log("\n=== T2 · 阴性对照：止损远离现价（应 triggered=0 但明细照打）===")
        wl2 = {"codes": ["600519.SH", "000858.SZ"], "stops": {"600519.SH": 1.0, "000858.SZ": 1.0},
               "sources": {"600519.SH": "验收注入", "000858.SZ": "验收注入"}}
        out2 = run_with_watchlist(ras, cap, wl2, db=db)
        body2 = cap.text()
        for ln in body2.splitlines():
            if "覆盖明细" in ln or "现价" in ln or "最贴近" in ln:
                log("  | " + ln[:150])
        check("T2 triggered == 0", out2["triggered"] == 0, str(out2["triggered"]))
        check("★ T2 明细**照打**（0 是可审计的 0，不是静默的 0）",
              "覆盖明细（2/2 只）" in body2 and "600519.SH" in body2 and "000858.SZ" in body2)
        check("T2 明细含正距离", "距止损 +" in body2)
        check("T2 零触发 ⇒ 不推送", len(SENT) == 0, str(len(SENT)))

        # ================= T3 行数受控 + 无价票 =================
        log("\n=== T3 · 行数受控（13 只 ⇒ 10 行 + 余 3）与无价票照样入明细 ===")
        stops = {"999999.SZ": 1.0}  # ⚠ 必须放**首位**：截断是 §二.1 要求的功能，放末位会被 `…余 N 只` 吃掉 ⇒ 测不到该分支
        for c in CODES12:
            stops[c] = 1.0
        wl3 = {"codes": list(stops), "stops": stops,
               "sources": {c: "验收注入" for c in stops}}
        out3 = run_with_watchlist(ras, cap, wl3, db=db)
        body3 = cap.text()
        n_detail = len([ln for ln in body3.splitlines() if "现价 " in ln or "无实时行情" in ln])
        log(f"  明细行数={n_detail}  covered={out3['covered']} expected={out3['expected']}")
        check("T3 明细固定 ≤10 行", n_detail == 10, str(n_detail))
        check("T3 报「…余 3 只」", "…余 3 只" in body3,
              [ln for ln in body3.splitlines() if "余" in ln and "只" in ln][:1])
        check("T3 无价票**照样入明细**（不静默消失）", "无实时行情（未覆盖）" in body3,
              (cap.find("无实时行情") or ["-"])[0][:120])
        check("T3 degenerate 警告**点名**缺哪只（截断之外的兜底可见性）",
              "999999" in body3, (cap.find("行情缺") or ["-"])[0][:130])
        check("T3 无价票 ≤ 行情返回数 ⇒ degraded 为真/覆盖不全被看见",
              bool(out3["degraded"]) == (out3["covered"] < out3["expected"]),
              f"degraded={out3['degraded']}")

        # ================= T4 期望来源可审计（§二.2）=================
        log("\n=== T4 · §二.2 `expected` 来源（**真读**，不打桩）===")
        real_wl = ras.build_watchlist(db)
        log(f"  build_watchlist() → codes={real_wl['codes']}")
        tally: dict[str, int] = {}
        for v in (real_wl.get("sources") or {}).values():
            tally[v] = tally.get(v, 0) + 1
        log(f"  sources 汇总 = {tally}")
        from app.services.realtime_alert_service import _source_lines

        sl = _source_lines({"sources": real_wl.get("sources") or {}})
        log(f"  期望来源行 = {sl}")
        check("T4 来源可渲染出一行（含只数）", bool(sl) and "期望来源" in sl[0], sl[0] if sl else "-")

        # ================= T5 真实一轮（生产实况审计）=================
        log("\n=== T5 · 真实一轮（不打桩 watchlist，push=False）· 生产实况 ===")
        SENT.clear()
        cap.clear()
        out5 = ras.check_realtime_alerts(push=False, db=db)
        body5 = cap.text()
        log(f"  读数：checked={out5['checked']} triggered={out5['triggered']} "
            f"covered={out5['covered']} expected={out5['expected']} degraded={out5['degraded']} "
            f"note={out5.get('note')}")
        for ln in body5.splitlines():
            if "覆盖明细" in ln or "现价 " in ln or "无实时行情" in ln or "最贴近" in ln or "期望来源" in ln:
                log("  | " + ln[:150])
        check("T5 真实一轮也打明细（覆盖率 100% 时也打）",
              "覆盖明细" in body5 or out5["expected"] == 0,
              f"expected={out5['expected']}")
        check("T5 真实一轮不推送（push=False）", len(SENT) == 0, str(len(SENT)))
    finally:
        try:
            db.rollback()
            db.close()
            log("\n[安全] session 已 rollback + close ⇒ 生产库零写入")
        except Exception as exc:  # noqa: BLE001
            log(f"[安全] 收尾异常: {exc}")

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
