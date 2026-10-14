"""秒级预警 · 端到端验收（隔离造触发 · 零真实副作用）。

为什么需要它：2026-09-23 全下午 5 只白名单**都没跌破止损** ⇒ 「真触发 → 落库 + 推送」这条链路
无法用真实行情验到。本脚本**只伪造止损价**，其余**全走真路径**（真拉腾讯实时价、真比较、真落库），
并把 `push_message` 换成**间谍**（记录调用参数、不真发消息）。

副作用：会写 N 条 `[实时止损]` 记录 ⇒ **脚本结束前按 id 精确删除**，DB 复原。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text

from app.core.database import SessionLocal, engine
from app.services import realtime_alert_service as R

spy: list[tuple[str, str]] = []


def fake_push(title, content, *a, **k):
    spy.append((title, content))
    return True


def main() -> int:
    db = SessionLocal()
    with engine.connect() as c:
        before_max = c.execute(text("SELECT COALESCE(MAX(id),0) FROM alert_record")).scalar()
        before_n = c.execute(text("SELECT COUNT(*) FROM alert_record")).scalar()
    print(f"[基线] alert_record 最大 id={before_max} 总行数={before_n}")

    # ① 真白名单取 codes，但止损全部抬高到不可能价 ⇒ 必触发
    real = R.build_watchlist(db)
    codes = real["codes"]
    print(f"[白名单] 真实 {len(codes)} 只：{codes}")
    R.build_watchlist = lambda db=None: {  # type: ignore[assignment]
        "codes": codes,
        "stops": {c: 1e9 for c in codes},          # ← 唯一伪造项
        "sources": {c: real["sources"].get(c, "验收造触发") for c in codes},
    }

    # ② 推送换成间谍（本地 import 的是 push_service 模块属性 ⇒ 打那里）
    import app.services.push_service as P
    P.push_message = fake_push  # type: ignore[assignment]

    # ③ 真跑（push=True，但被间谍截住）
    print("\n[执行] check_realtime_alerts(push=True) —— 真拉价 / 真比较 / 真落库 / 假推送")
    r = R.check_realtime_alerts(push=True, db=db)
    print(f"  checked={r['checked']}  triggered={r['triggered']}  written={r['written']}")
    for h in (r.get("hits") or [])[:6]:
        print(f"    hit: {h['ts_code']} {h['name']} 现价={h['price']} 伪止损={h['stop']}")

    print("\n[落库核验] 新增记录")
    with engine.connect() as c:
        rows = c.execute(text(
            "SELECT id, rule_id, ts_code, content, triggered_at FROM alert_record WHERE id > :m ORDER BY id"
        ), {"m": before_max}).fetchall()
        for row in rows:
            print("   ", tuple(row))

    print("\n[推送核验] 间谍捕获")
    if spy:
        for t, ct in spy:
            print(f"    标题={t!r}")
            for ln in ct.splitlines():
                print("      " + ln)
    else:
        print("    ❌ 未捕获到推送调用")

    # ④ 清理（按 id 精确删除，DB 复原）
    print("\n[清理] 删除本次测试记录")
    with engine.begin() as c:
        del_n = c.execute(text("DELETE FROM alert_record WHERE id > :m"), {"m": before_max}).rowcount
        after_n = c.execute(text("SELECT COUNT(*) FROM alert_record")).scalar()
    print(f"  已删 {del_n} 条；总行数 {before_n} → {after_n}（复原={'是' if after_n == before_n else '否'})")

    # ⑤ 判定
    print("\n" + "=" * 56)
    ok = (r["checked"] == len(codes) and r["triggered"] == len(codes)
          and r["written"] == len(codes) and len(spy) == 1 and after_n == before_n)
    print("✅ 端到端验收通过：真触发 → 落库 → 推送 全链路打通，且无残留"
          if ok else "❌ 端到端验收未通过（见上）")
    # 断言式复核
    assert r["checked"] == len(codes), "checked 不等于白名单数"
    assert r["triggered"] == len(codes), "triggered 不等于白名单数"
    assert r["written"] == len(codes), "written 不等于白名单数"
    assert len(spy) == 1, "推送未捕获或重复"
    assert "实时止损预警" == spy[0][0], "推送标题不对"
    assert after_n == before_n, "DB 未复原"
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
