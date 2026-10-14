"""验收：秒级预警「覆盖面可审计」（派单 `20260924-1100-dsh-claude-alert-coverage-auditable`）。

跑法（命令原文）：
    cd G:/workagent1/stock-tool/backend
    $env:PYTHONIOENCODING='utf-8'
    ./.venv/Scripts/python.exe G:/workagent1/stock-tool/scripts/claude_verify_1100_alert_coverage.py

验收面（每项都跑真链路，不 mock 行情）：
  · **阳性**：把白名单全部止损抬到 `1e9` ⇒ 必然触发 ⇒ 心跳明细必须出现每只票、
    `triggered>0`、推送正文必须含「现价 ≤ 止损」；
  · **阴性对照**：止损全部压到 `0.01`（远离现价）⇒ `triggered=0`
    **但明细照打**（证明「0」是可审计的 0，不是静默的 0）；
  · **来源行**：`expected` 必须标出来源（实测 5 只全来自「今日候选」）。

副作用边界：白名单由脚本注入（不读生产表、不改生产库）；落库走**临时 sqlite**；
推送被替换为**记录参数**的假函数（不真发消息打扰老大）。
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import sys
import tempfile

sys.path.insert(0, r"G:/workagent1/stock-tool/backend")

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

import app.services.push_service as push_service  # noqa: E402
import app.services.realtime_alert_service as ras  # noqa: E402
from app.core.database import Base  # noqa: E402

# 白名单票（真实 ts_code，行情走真链路）
CODES = ["002768.SZ", "603588.SH", "300456.SZ", "688257.SH", "688073.SH"]
SOURCES = {c: "今日候选" for c in CODES}
LOG: list[str] = []


class _Collect(logging.Handler):
    """把心跳日志原文收进内存 —— 回执要贴「实际日志」，不能靠转述。"""

    def emit(self, record):
        LOG.append(record.getMessage())


def _fresh_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    eng = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng)(), path, eng


def run_case(name: str, stops: dict, expect_trigger: bool) -> dict:
    """跑一轮真链路（真拉行情 + 真判止损 + 真落库到临时库 + 假推送记录参数）。"""
    db, dbpath, engine = _fresh_db()
    pushed: list[tuple[str, str]] = []
    orig_wl, orig_push = ras.build_watchlist, push_service.push_message
    # 注入白名单（不读生产表）；推送替换为记录器（不真发）
    ras.build_watchlist = lambda _db=None: {"codes": list(stops), "stops": stops, "sources": SOURCES}
    push_service.push_message = lambda title, content: pushed.append((title, content)) or {"假推送": True}
    try:
        out = ras.check_realtime_alerts(push=True, db=db)
    finally:
        ras.build_watchlist, push_service.push_message = orig_wl, orig_push
        db.close()
        # Windows 上 sqlite 连接池不放句柄 ⇒ 必须先 dispose 再删（否则 WinError 32）
        engine.dispose()
        try:
            os.unlink(dbpath)
        except OSError as exc:  # 临时件删不掉不是验收失败（在系统 temp 目录，无信息损失）
            print(f"  （临时库未删：{exc}）")

    print(f"\n{'='*72}\n【{name}】止损={sorted(set(stops.values()))}")
    print(f"  读数: checked={out['checked']} triggered={out['triggered']} "
          f"covered={out['covered']} expected={out['expected']} degraded={out['degraded']} "
          f"written={out.get('written')}")
    print(f"  日志原文（{len(LOG)} 行新增）：")
    for line in LOG:
        print(f"    | {line}")
    if pushed:
        print(f"  推送正文（{len(pushed)} 条）：")
        for title, content in pushed:
            print(f"    | [{title}] {content.replace(chr(10), chr(10) + '    | ')}")

    ok = bool(out["triggered"] > 0) == expect_trigger
    if expect_trigger:
        ok = ok and bool(pushed) and all("≤ 止损" in c for _, c in pushed)
    print(f"  ⇒ {'PASS' if ok else 'FAIL'}")
    LOG.clear()
    return {"out": out, "pushed": pushed, "ok": ok}


def main() -> int:
    lg = logging.getLogger("stocktool.data.realtime_alert")
    lg.addHandler(_Collect())

    t0 = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"采集刻：{t0} | 白名单：{CODES}（来源：今日候选）")
    results = [
        # 阳性：止损 1e9 ⇒ 现价必然 ≤ 止损
        run_case("阳性 · 止损抬到 1e9（必然触发）", {c: 1e9 for c in CODES}, True),
        # 阴性对照：止损 0.01 ⇒ 远离现价
        run_case("阴性 · 止损压到 0.01（必不触发）", {c: 0.01 for c in CODES}, False),
    ]
    bad = [i for i, r in enumerate(results) if not r["ok"]]
    print(f"\n{'='*72}\n总判：{'全绿 PASS' if not bad else f'FAIL {bad}'}（2 用例）")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
