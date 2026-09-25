# -*- coding: utf-8 -*-
"""本单 20260924-2255 验收：`backfill_today_gaps` 是否真的「缺口优先 + 中断可续」。

对应单：`20260924-2255-dsh-claude-kline-backfill-order-fix`（P1）
作者（CC）交了实现、**没跑过、没回执**就掉线 ⇒ 由 DSH 亲跑验收。

**为什么不测「补回来了」**：全表扫描也能补回来，那是弱证据。
本单的两个真主张是：
  主张1「688/920 排最前」：首只被拉的必须是科创/北交所，**绝不许 000001 插队**。
  主张2「中断可续、不从 000001 重来」：被打断后再跑，起点 = 剩余缺口。
  主张3「补齐」：断点续跑后目标被真实写回库。

**时间注入**（关键）：现在已过午夜，`dt.date.today()` = 次交易日，而库里的 K 线是**最近交易日**。
被测逻辑是日期无关的，故把 `app.*` 各模块的 `dt` 换成「假今天 = 最近交易日」的 shim，
使 `today_missing_codes / backfill_today_gaps / adapter.end_date` 全部对齐同一交易日。
`--asof` 可显式指定；缺省取库中最新 trade_date。

用法：
    python -X utf8 scripts/dsh_gapfirst_verify.py                # 自动取最新交易日
    python -X utf8 scripts/dsh_gapfirst_verify.py --asof 2026-09-24
退出码：0=通过，1=未通过，2=环境不满足无法判定。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from sqlalchemy import inspect as sa_inspect  # noqa: E402

# ---- 先取 asof（要连库，但还不能打 dt 补丁）----
from app.collectors import akshare_adapter as aka_mod  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.models.kline import KlineDaily  # noqa: E402
from app.models.stock import StockBasic  # noqa: E402
from app.services import fetch_service as fs  # noqa: E402

BAK = Path(__file__).resolve().parent / "_gapfirst_verify_bak.json"
STATE_BAK = Path(__file__).resolve().parent / "_gapfirst_verify_state.bak.json"

log = lambda m: print(m, flush=True)  # noqa: E731


# --------------------------------------------------------------------------- #
# 时间注入
# --------------------------------------------------------------------------- #
def make_shim(asof: str):
    """返回一个「今天 = asof」的 dt 替身。子类化以覆盖 today()/now()，其余全部继承。"""
    d = dt.date.fromisoformat(asof)

    class _D(dt.date):
        @classmethod
        def today(cls):
            return cls(d.year, d.month, d.day)

    class _DT(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(d.year, d.month, d.day, 16, 0, 0)  # 盘后 16:00 ⇒ expect_today 天然为真

    class _Shim:
        date = _D
        datetime = _DT
        time = dt.time
        timedelta = dt.timedelta
        timedelta_ = dt.timedelta
        timezone = dt.timezone
        MINYEAR = dt.MINYEAR
        MAXYEAR = dt.MAXYEAR

    return _Shim()


def patch_dt(shim) -> list[str]:
    """把 app.* 下所有持有 `dt`（且原本就是 datetime 模块）的模块换成 shim。"""
    hit = []
    for name, mod in list(sys.modules.items()):
        if not name.startswith("app.") or mod is None:
            continue
        if getattr(mod, "dt", None) is dt:
            setattr(mod, "dt", shim)
            hit.append(name)
    return sorted(hit)


# --------------------------------------------------------------------------- #
# 目标挑选 / 快照 / 删除
# --------------------------------------------------------------------------- #
def pick_targets(db, asof: str, n_ke=3, n_bj=3) -> list[str]:
    """挑**该交易日有行**的活跃票：n_ke 只 688/689、n_bj 只北交所（.BJ）。"""
    act = [r[0] for r in db.query(StockBasic.ts_code).filter(StockBasic.is_active == 1).all()]
    have = {r[0] for r in db.query(KlineDaily.ts_code).filter(KlineDaily.trade_date == asof).all()}
    pool = [c for c in act if c in have]
    # 取代码**最大**的几只 ⇒ 模拟「排在列表末尾」，与真实缺口形态一致（缺口全在 688/920 尾部）
    ke = sorted([c for c in pool if c.split(".")[0].startswith(("688", "689"))], reverse=True)[:n_ke]
    bj = sorted([c for c in pool if c.endswith(".BJ")], reverse=True)[:n_bj]
    return ke + bj


def snapshot(db, codes, asof: str) -> None:
    cols = [c.key for c in sa_inspect(KlineDaily).mapper.column_attrs if c.key != "id"]
    out = {}
    for code in codes:
        rows = (
            db.query(KlineDaily)
            .filter(KlineDaily.ts_code == code, KlineDaily.trade_date == asof)
            .all()
        )
        out[code] = [
            {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in
             ((c, getattr(r, c)) for c in cols)}
            for r in rows
        ]
    BAK.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"[备份] {BAK.name}：{ {k: len(v) for k, v in out.items()} }")


def delete_rows(db, codes, asof: str) -> int:
    n = (
        db.query(KlineDaily)
        .filter(KlineDaily.ts_code.in_(codes), KlineDaily.trade_date == asof)
        .delete(synchronize_session=False)
    )
    db.commit()
    return int(n)


def restore(db, asof: str) -> int:
    """从备份把该交易日行灌回（仅验收失败时用）。"""
    if not BAK.exists():
        return 0
    data = json.loads(BAK.read_text(encoding="utf-8"))
    n = 0
    for code, rows in data.items():
        for row in rows:
            if db.query(KlineDaily).filter(
                KlineDaily.ts_code == code, KlineDaily.trade_date == asof
            ).first():
                continue
            db.add(KlineDaily(**row))
            n += 1
    db.commit()
    return n


class SpyAdapter:
    """转发真 adapter，记录调用顺序；kill_at=N 时在第 N 次调用**抛 KeyboardInterrupt**
    （模拟进程被杀 —— `except Exception` 抓不住它，正是真实 kill 的形态）。"""

    def __init__(self, real, kill_at: int = 0):
        self.real, self.kill_at, self.calls = real, kill_at, []

    def __getattr__(self, name):
        return getattr(self.real, name)

    def get_kline_daily(self, symbol, start, expect_today=False):
        self.calls.append(symbol)
        if self.kill_at and len(self.calls) == self.kill_at:
            raise KeyboardInterrupt(f"模拟被杀（第 {self.kill_at} 次调用时）")
        return self.real.get_kline_daily(symbol, start, expect_today=expect_today)


def _probe_rank(sym: str) -> int:
    """**独立实现**的缺口优先级量具（刻意不调用被测代码的 `_gap_rank`，避免自证）。

    注意口径：探针抓到的 `spy.calls` 是**去掉后缀的 symbol**（如 `920992`），
    而 `today_missing_codes` 返回的是**带后缀的 ts_code**（如 `920992.BJ`）—— 两者必须分别处理。
    """
    s = sym.split(".")[0]
    if s.startswith(("688", "689")):
        return 0  # 科创板
    if s.startswith(("920", "43", "83", "87", "88")):
        return 1  # 北交所（920 新代码段 + 43/83/87/88 老代码段）
    return 2  # 其余（沪深主板/中小板/创业板）


def _is_tail_board(sym: str) -> bool:
    return _probe_rank(sym) <= 1


# --------------------------------------------------------------------------- #
def main() -> int:
    argv = sys.argv[1:]
    asof = ""
    if "--asof" in argv:
        asof = argv[argv.index("--asof") + 1]

    db = SessionLocal()
    if not asof:
        asof = (
            db.query(KlineDaily.trade_date)
            .order_by(KlineDaily.trade_date.desc())
            .limit(1)
            .scalar()
        )
    log(f"[asof] 以 {asof} 为「今日」（库中最新交易日）")

    shim = make_shim(asof)
    hit = patch_dt(shim)
    log(f"[注入] dt 已替换 {len(hit)} 个模块：{hit}")
    assert "app.services.fetch_service" in hit, "注入失败：fetch_service 未替换"
    assert "app.collectors.akshare_adapter" in hit, "注入失败：adapter 未替换"
    log(f"[自检] shim.date.today() = {shim.date.today()} ｜ "
        f"shim.datetime.now() = {shim.datetime.now()} ｜ "
        f"fs.dt 是 shim = {fs.dt is shim}")

    start = (shim.date.today() - dt.timedelta(days=5)).strftime("%Y-%m-%d")
    verdict: list[str] = []
    ok_all = True

    # ---- 0. 清场 ----
    sp = fs._backfill_state_path()
    if os.path.exists(sp):
        STATE_BAK.write_text(Path(sp).read_text(encoding="utf-8"), encoding="utf-8")
        os.remove(sp)
        log(f"[清场] 旧进度 → {STATE_BAK.name} 并移除")
    else:
        log(f"[清场] 无旧进度文件")

    targets = pick_targets(db, asof)
    log(f"[目标] {len(targets)} 只（尾部末段）：{targets}")
    if len(targets) < 6:
        log("[中止] 该交易日有行的 688/920 不足 6 只，无法构造确定性缺口")
        return 2
    snapshot(db, targets, asof)

    try:
        # ---- 1. 构造缺口 ----
        n = delete_rows(db, targets, asof)
        missing = fs.today_missing_codes(db)
        missing_before = set(missing)
        act_cnt = db.query(StockBasic.ts_code).filter(StockBasic.is_active == 1).count()
        log(f"[缺口] 已删 {n} 行；此刻全市场缺口 {len(missing)}/{act_cnt} = "
            f"{len(missing)/act_cnt:.2%}，前 8 = {missing[:8]}")
        if not all(t in missing for t in targets):
            log("[中止] 目标未全部落入缺口，环境异常")
            return 2
        if len(missing) > act_cnt * 0.5:
            log("[中止] 缺口 >50% 属「源未就绪」形态，会被守门短路 ⇒ 本次测不到排序")
            return 2

        # ---- 2. Phase A2：跑到第 3 只时被杀 ----
        spy1 = SpyAdapter(aka_mod.AkshareAdapter(), kill_at=3)
        log("\n=== Phase A2：真 adapter，跑到第 3 只时模拟被杀 ===")
        try:
            fs.backfill_today_gaps(db, spy1, start, True)
            log("[!] 未被打断 —— kill_at 未生效")
            ok_all = False
        except KeyboardInterrupt as exc:
            log(f"[中断] {exc}")
        log(f"[PhaseA2 调用顺序] {spy1.calls}")
        st = fs._load_backfill_state(sp)
        log(f"[落盘] date={st.get('date')} total={st.get('total')} "
            f"pending={len(st.get('pending') or [])} attempts={st.get('attempts')}")

        # 主张1：被杀之前，被调用的每一只都必须是尾部板块
        head = spy1.calls
        c1 = bool(head) and all(_is_tail_board(c) for c in head)
        log(f"\n【主张1 缺口优先：688/920 排最前】被杀前共调 {len(head)} 只 = {head}")
        log("  ⇒ " + ("✅ 通过：无一只主板票插队（改前第 1 只必是 000001）" if c1
                      else "❌ 失败：出现主板票插队"))
        verdict.append(f"主张1 缺口优先（首只即 688/920）：{'✅' if c1 else '❌'}")
        ok_all &= c1

        # ---- 3. Phase B：续跑，断言起点是剩余缺口 ----
        before2 = set(fs.today_missing_codes(db))
        filled_in_a2 = {c.split(".")[0] for c in (missing_before - before2)}
        interrupted = spy1.calls[-1]  # 被杀那一刻正要拉的那只
        remain = sorted(fs.today_missing_codes(db))
        log(f"\n=== Phase B：续跑。A2 已补完 {sorted(filled_in_a2)}；被杀那一只 = {interrupted}；"
            f"此刻剩余缺口 {len(remain)} 只，前 6 = {remain[:6]} ===")
        spy2 = SpyAdapter(aka_mod.AkshareAdapter())
        res2 = fs.backfill_today_gaps(db, spy2, start, True)
        log(f"[PhaseB 调用顺序] {spy2.calls}")
        log(f"[PhaseB 结果] " + str({k: v for k, v in res2.items() if k != "done"}))

        seq = list(spy2.calls)  # 已是去后缀 symbol
        ranks = [_probe_rank(c) for c in seq]
        tail_idx = [i for i, r in enumerate(ranks) if r <= 1]
        main_idx = [i for i, r in enumerate(ranks) if r == 2]
        # 2a：首只必须是尾部板块（不是 000001）
        c2a = bool(seq) and _probe_rank(seq[0]) <= 1
        # 2b：严格分区 —— 所有 688/920 必须排在所有主板票之前
        c2b = (not tail_idx or not main_idx) or (max(tail_idx) < min(main_idx))
        # 2c：续跑精确性 —— A2 已补完的不得重拉；被杀那一只必须在列
        c2c = all(f not in seq for f in filled_in_a2) and (interrupted in seq)
        # 交叉核对：量具与被测代码的 `_gap_rank` 对同一批票必须给出同一序（防量具自身跑偏）
        oracle = [(fs._gap_rank(t)[0], t.split(".")[0]) for t in remain]
        agree = all(_probe_rank(s) == r for r, s in oracle)
        log(f"\n【主张2 中断可续、不从 000001 重来】共调 {len(seq)} 只，"
            f"首只 = {seq[0] if seq else '-'}")
        log(f"  2a 首只即尾部板块（rank≤1）：{'✅' if c2a else '❌'}")
        log(f"  2b 尾部板块严格先于主板（末尾部 idx={max(tail_idx) if tail_idx else '-'}"
            f" < 首主板 idx={min(main_idx) if main_idx else '-'}）：{'✅' if c2b else '❌'}")
        log(f"  2c A2已补完 {sorted(filled_in_a2)} 未重拉、被杀只 {interrupted} 在列："
            f"{'✅' if c2c else '❌'}")
        log(f"  量具交叉核对（探针 rank vs 被测 _gap_rank，{len(oracle)} 只）："
            f"{'✅ 完全一致' if agree else '❌ 不一致'}")
        log(f"  rank 序列 = {ranks}")
        success_ln = "✅ 通过：精确从断点续，未回到 000001 重扫" if (c2a and c2b and c2c) \
            else "❌ 失败"
        log(f"  ⇒ {success_ln}")
        verdict.append(f"主张2 中断可续（首只=尾部板块/严格分区/不重拉）："
                       f"{'✅' if (c2a and c2b and c2c) else '❌'}")
        verdict.append(f"量具交叉核对 _gap_rank：{'✅' if agree else '❌'}")
        ok_all &= (c2a and c2b and c2c and agree)

        # ---- 4. Phase C：补齐 ----
        final_missing = set(fs.today_missing_codes(db))
        not_filled = [t for t in targets if t in final_missing]
        ke_missing = [c for c in not_filled if c.startswith(("688", "689"))]
        log(f"\n【主张3 缺口被真实补齐】目标 {len(targets)} 只，未补回 = {not_filled}")
        log(f"  ⇒ 科创板未补回 {len(ke_missing)} 只；北交所未补回 "
            f"{len([c for c in not_filled if c.endswith('.BJ')])} 只（源侧永久缺口属已知形态）")
        verdict.append(f"主张3 科创板 3/3 补齐：{'✅' if not ke_missing else '❌ ' + str(ke_missing)}")
        ok_all &= not ke_missing

        if not_filled:
            n_r = restore(db, asof)
            log(f"[回滚] 对未补回的 {len(not_filled)} 只从备份回灌 {n_r} 行")

        log("\n" + "=" * 64)
        log("验收结论：" + ("✅ 通过" if ok_all else "❌ 未通过"))
        for v in verdict:
            log("  " + v)
        log("=" * 64)
        return 0 if ok_all else 1

    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
