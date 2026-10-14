# -*- coding: utf-8 -*-
"""补拉「缺口优先 + 中断可续」验收探针（只读 + 可回滚的定点删除）。

对应单：`20260924-2255-dsh-claude-kline-backfill-order-fix`（P1）
判据（单里 §四）：
  1) **构造必然发生的输入**：删掉列表**末尾**若干票（≥3 只 688 + ≥3 只 920）的今日 kline 行
     ⇒ 跑一次补拉 ⇒ **这些票必须被优先补回**（贴补前/补后计数 + 命中清单）
  2) **中断可续**：补到一半杀进程 ⇒ 重跑 ⇒ **从剩余继续**（不是从 000001）

本探针只做「挑选 + 备份 + 删除」，**不自己跑补拉**（补拉由被验代码执行，避免两套实现）。
用法：
    python -X utf8 scripts/dsh_gap_first_acceptance.py pick     # 选出目标并备份原行
    python -X utf8 scripts/dsh_gap_first_acceptance.py delete   # 删除目标今日行（构造缺口）
    python -X utf8 scripts/dsh_gap_first_acceptance.py check    # 查目标是否已被补回
    python -X utf8 scripts/dsh_gap_first_acceptance.py restore  # 回滚（从备份写回）
"""
import datetime as dt
import json
import os
import sqlite3
import sys

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
BAK = r"G:\workagent1\stock-tool\data\_gapfirst_bak.json"
T = dt.date.today().strftime("%Y-%m-%d")
N_KC = 3   # 科创板只数
N_BJ = 3   # 北交所只数


def con(write=False):
    return sqlite3.connect(DB, uri=(None if write else "file:{}?mode=ro".format(DB)))


def pick():
    """选：今日**已有** K 线的 688 与 .BJ 各 N 只（挑代码最大的 ⇒ 最靠列表末尾）。"""
    c = con()
    kc = [r[0] for r in c.execute(
        "SELECT ts_code FROM kline_daily WHERE trade_date=? AND (ts_code LIKE '688%' OR ts_code LIKE '689%') "
        "ORDER BY ts_code DESC LIMIT ?", (T, N_KC))]
    bj = [r[0] for r in c.execute(
        "SELECT ts_code FROM kline_daily WHERE trade_date=? AND ts_code LIKE '%.BJ' "
        "ORDER BY ts_code DESC LIMIT ?", (T, N_BJ))]
    c.close()
    targets = kc + bj
    print("目标（今日已有、代码最大 ⇒ 最靠末尾）：")
    for x in targets:
        print("   ", x)
    if len(targets) < N_KC + N_BJ:
        print("⚠ 今日缺失的票不足（科创 {} / 北交 {}）⇒ 无法构造完整缺口".format(len(kc), len(bj)))
    return targets


def delete():
    targets = pick()
    c = con(write=True)
    rows = []
    for tc in targets:
        rs = c.execute("SELECT * FROM kline_daily WHERE trade_date=? AND ts_code=?", (T, tc)).fetchall()
        cols = [d[0] for d in c.execute("SELECT * FROM kline_daily LIMIT 0").description]
        for r in rs:
            rows.append(dict(zip(cols, r)))
    with open(BAK, "w", encoding="utf-8") as f:
        json.dump({"date": T, "rows": rows}, f, ensure_ascii=False)
    print("已备份 {} 行 -> {}".format(len(rows), BAK))
    n = c.execute("DELETE FROM kline_daily WHERE trade_date=? AND ts_code IN ({})".format(
        ",".join("?" * len(targets))), (T, *targets)).rowcount
    c.commit()
    c.close()
    print("已删除 {} 行（构造缺口）".format(n))
    print("⇒ 现在请跑被验代码（如 fetch_daily_kline_safe(require_today=True)），然后跑 check")


def check():
    targets = pick() if not os.path.exists(BAK) else [r["ts_code"] for r in json.load(open(BAK, encoding="utf-8"))["rows"]]
    c = con()
    print("补回情况：")
    ok = 0
    for tc in targets:
        n = c.execute("SELECT count(*) FROM kline_daily WHERE trade_date=? AND ts_code=?", (T, tc)).fetchone()[0]
        flag = "✅ 已补回" if n else "❌ 仍缺"
        ok += 1 if n else 0
        print("   {:<12s} {} 行  {}".format(tc, n, flag))
    print("⇒ {}/{} 已补回".format(ok, len(targets)))
    c.close()
    return ok == len(targets)


def restore():
    if not os.path.exists(BAK):
        print("无备份可回滚")
        return
    data = json.load(open(BAK, encoding="utf-8"))
    rows = data["rows"]
    if not rows:
        print("备份为空")
        return
    cols = list(rows[0].keys())
    c = con(write=True)
    ph = ",".join("?" * len(cols))
    for r in rows:
        c.execute("INSERT OR REPLACE INTO kline_daily ({}) VALUES ({})".format(",".join(cols), ph),
                  tuple(r[k] for k in cols))
    c.commit()
    c.close()
    print("已回滚 {} 行".format(len(rows)))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "pick"
    {"pick": pick, "delete": delete, "check": check, "restore": restore}[cmd]()
