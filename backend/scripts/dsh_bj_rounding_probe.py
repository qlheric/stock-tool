"""北交所涨跌停价取整口径 —— 独立实证复算（2026-09-23 DSH 亲验）。

背景：Claude R365 复核查出 `app/quant/market_rules._round_price` 恒用 ROUND_HALF_UP，
与 `app/services/emotion_service._limit_price`（北交所 ROUND_DOWN）不一致
⇒ 北交所一字板被判「可买」= 回测伪造成交（方向系统性乐观）。

`emotion_service` 注释里的「22 家北交所成员中 13 家只被截断命中、0 家只被 half-up 命中」
是**上一轮的自报**。本脚本用官方 `zt_pool`（涨停池）/ `dt_pool`（跌停池）**全窗口独立复算**，
把结论变成可复现读数 —— 遵守 2026-09-23 新立纪律「作者不能自证」。

只读，不写任何数据。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal  # noqa: E402

from sqlalchemy import text  # noqa: E402

from app.core.database import engine  # noqa: E402


def rp(v, mode):
    return Decimal(str(v)).quantize(Decimal("0.01"), rounding=mode)


def board_of(symbol: str) -> str:
    s = (symbol or "").zfill(6)
    if s.startswith(("8", "4", "92", "920")) or s[:2] == "92":
        return "bj"
    if s.startswith("30"):
        return "gem"
    if s.startswith("68"):
        return "star"
    return "main"


def pct_for(board: str, side: str) -> Decimal:
    """按板块给涨/跌停乘数（修正：各板涨跌幅不同，不能全用 1.30）。
    涨停：主板×1.10 / 创业板·科创板×1.20 / 北交所×1.30
    跌停：主板×0.90 / 创业板·科创板×0.80 / 北交所×0.70
    """
    up = {"main": "1.10", "gem": "1.20", "star": "1.20", "bj": "1.30"}[board]
    if side == "up":
        return Decimal(up)
    return Decimal("2") - Decimal(up)  # 1-(pct-1)


def run_pool(conn, table: str, side: str, label: str):
    print(f"\n{'='*72}\n【{label}】官方池 `{table}`\n{'='*72}")
    print(f"  窗口: {conn.execute(text(f'SELECT COUNT(*), MIN(trade_date), MAX(trade_date) FROM {table}')).fetchone()}")

    rows = conn.execute(
        text(
            f"""
            SELECT p.symbol, p.trade_date, p.price AS pool_price, p.name,
                   k.pre_close AS pre_close, k.close AS close, k.ts_code AS ts_code
            FROM {table} p
            JOIN kline_daily k
              ON substr(k.ts_code, 1, 6) = p.symbol
             AND k.trade_date = p.trade_date
            WHERE p.price IS NOT NULL AND p.price > 0
            """
        )
    ).fetchall()
    print(f"  可复算（池⋈K线 有昨收）: {len(rows)} 行")

    stat: dict[str, dict[str, int]] = {}
    samples: dict[str, list] = {}
    for r in rows:
        sym, pdate, pool_price, name, pre_close, close, ts_code = r
        if not pre_close or pre_close <= 0:
            continue
        if "ST" in (name or "").upper():
            continue  # ST ±5%，不属本对照
        b = board_of(sym)
        pct = pct_for(b, side)
        rd = rp(Decimal(str(pre_close)) * pct, ROUND_DOWN)
        rhu = rp(Decimal(str(pre_close)) * pct, ROUND_HALF_UP)
        pp = rp(pool_price, ROUND_HALF_UP)
        s = stat.setdefault(b, {"only_rd": 0, "only_rhu": 0, "both": 0, "neither": 0, "n": 0})
        s["n"] += 1
        if rd == rhu:
            s["both" if rd == pp else "neither"] += 1
        elif rd == pp:
            s["only_rd"] += 1
            samples.setdefault(b + "/only_rd", []).append((ts_code, pdate, pre_close, pool_price, str(rd), str(rhu)))
        elif rhu == pp:
            s["only_rhu"] += 1
            samples.setdefault(b + "/only_rhu", []).append((ts_code, pdate, pre_close, pool_price, str(rd), str(rhu)))
        else:
            s["neither"] += 1

    names = {"bj": "北交所", "gem": "创业板", "star": "科创板", "main": "主板/其它"}
    print(f"\n  {'板块':<10} {'样本':>6} {'只被截断':>8} {'只被half-up':>12} {'两者同价':>9} {'都不中':>7}   判定")
    for b in ("bj", "main", "gem", "star"):
        if b not in stat:
            continue
        s = stat[b]
        if s["only_rd"] > s["only_rhu"]:
            verdict = "⇒ 截断(ROUND_DOWN)"
        elif s["only_rhu"] > s["only_rd"]:
            verdict = "⇒ half-up(ROUND_HALF_UP)"
        else:
            verdict = "⇒ 无区分度" if s["only_rd"] == s["only_rhu"] == 0 else "⇒ 打平/存疑"
        print(
            f"  {names[b]:<10} {s['n']:>6} {s['only_rd']:>8} {s['only_rhu']:>12} {s['both']:>9} {s['neither']:>7}   {verdict}"
        )

    for k in sorted(samples):
        print(f"\n  --- {k} 样例（最多 6 条）---")
        for row in samples[k][:6]:
            print(f"    {row[0]}  {row[1]}  昨收={row[2]}  官方池价={row[3]}  截断={row[4]}  half-up={row[5]}")


def main():
    with engine.connect() as conn:
        tabs = [r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))]
        for t in ("zt_pool", "dt_pool"):
            if t not in tabs:
                print(f"[skip] 无表 {t}")
                continue
            cols = [r[1] for r in conn.execute(text(f"PRAGMA table_info({t})"))]
            print(f"[{t}] cols={cols}")
        if "zt_pool" in tabs:
            run_pool(conn, "zt_pool", "up", "涨停侧（按板取阈值：主板×1.10 / 双创×1.20 / 北交所×1.30）")
        if "dt_pool" in tabs:
            run_pool(conn, "dt_pool", "down", "跌停侧（按板取阈值：主板×0.90 / 双创×0.80 / 北交所×0.70）")
    print("\n[完成] 只读探针，未写任何数据。")


if __name__ == "__main__":
    main()
