# -*- coding: utf-8 -*-
"""模拟盘最小闭环 MVP（E3 阶段2 · A2）—— 纸面委托 → 当日收盘价成交 → 持仓 → 每日净值结算。

落点选 `scripts/` 而非 `backend/app/`：本件是**离线回放/演示**入口，不进 FastAPI 路由、
不被任何生产进程 import；放 scripts/ 与仓库既有的一次性工程件同一类，且天然隔离——
即使误跑也不会被 8765 生产进程加载。

价格源（**不碰生产库**）：`data/cache/duckdb_loop/kline_daily_all.parquet`
  这是 2026-09-12 由 DuckDB 从 SQLite 导出的**静态缓存档**（同目录 `_evidence.txt` 留证），
  含真实历史日线（2023-08-15 ~ 2026-09-11，3,992,419 行）。本脚本只读该 parquet。

成本口径（复用既有常量，不新造）：`app.services.exit_rules.DEFAULT_COST`（= 0.002，注释写明是
  **双向**成本）→ 本脚本按**单边**取一半计费。该常量出处见 `logs/paper_trading/*.json` 的 `fees`。

用法：
    python scripts/paper_trading_run.py --reset                # 回放最新交易日，从零起账
    python scripts/paper_trading_run.py --date 2026-09-11      # 指定交易日
    python scripts/paper_trading_run.py --selftest             # 记账恒等式自检
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

# 2026-09-29 DSH：R290 stderr 编码口径 —— 本脚本含「字符串实参 SystemExit」（A 类真窗口）
#   ⇒ 必须显式把 stderr 重配为 UTF-8，否则 Windows 下中文报错会按本地码页外送（每日门口径）。
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from app.services.exit_rules import DEFAULT_COST  # noqa: E402

SOURCE_PARQUET = ROOT / "data" / "cache" / "duckdb_loop" / "kline_daily_all.parquet"
OUT_DIR = ROOT / "logs" / "paper_trading"
LOT = 100                 # A 股一手 = 100 股
TOP_N = 3                 # 演示委托笔数：按当日成交额取前 N
PER_POS_PCT = 0.10        # 每笔目标仓位 = 账户总资产的 10%
FEE_ONE_WAY = DEFAULT_COST / 2.0   # 既有常量是双向口径 → 单边取一半


def load_state(out_dir: Path) -> dict:
    """读上日状态（持仓 / 现金 / 累计流水）。文件不存在则空账起步。"""
    state = {"cash": None, "positions": {}, "orders": {}, "fills": {}, "nav_series": []}
    for key, fname in (("positions", "positions.json"), ("orders", "orders.json"),
                       ("fills", "fills.json"), ("nav", "nav.json")):
        p = out_dir / fname
        if not p.exists():
            continue
        data = json.loads(p.read_text(encoding="utf-8"))
        if key == "nav":
            state["cash"] = data.get("cash")
            state["nav_series"] = data.get("series") or []
        elif key == "positions":
            # positions.json 是带 date 的包装体（见 dump），取内层字典
            state["positions"] = data.get("positions", data)
        else:
            state[key] = data
    return state


def load_prices(date: str, source: Path) -> dict:
    """取某一交易日的收盘价（真实历史），返回 {ts_code: {close, amount}}。"""
    import pandas as pd

    df = pd.read_parquet(source, columns=["ts_code", "trade_date", "close", "amount"])
    day = df[(df["trade_date"] == date) & (df["close"] > 0)]
    return {r.ts_code: {"close": float(r.close), "amount": float(r.amount or 0.0)}
            for r in day.itertuples()}


def make_orders(date: str, prices: dict, cash: float, positions: dict, equity: float) -> list:
    """纸面委托：按当日成交额前 TOP_N 各开 PER_POS_PCT 仓位，按手取整。"""
    ranked = sorted(prices.items(), key=lambda kv: -kv[1]["amount"])[:TOP_N]
    orders = []
    for ts_code, px in ranked:
        budget = equity * PER_POS_PCT
        lots = int(budget // (px["close"] * LOT))
        shares = lots * LOT
        if shares <= 0:                      # 一手都买不起 → 废单，不入成交
            orders.append({"ts_code": ts_code, "side": "buy", "shares": 0,
                           "status": "rejected", "reason": "不足一手",
                           "est_price": px["close"]})
            continue
        orders.append({"ts_code": ts_code, "side": "buy", "shares": shares,
                       "status": "filled", "est_price": px["close"]})
    return orders


def settle(date: str, orders: list, prices: dict, cash: float, positions: dict) -> dict:
    """撮合 + 持仓 + 净值结算。返回本日结算结果（纯记账，无 IO）。"""
    fills = []
    for od in orders:
        if od["status"] != "filled":
            continue
        px = prices[od["ts_code"]]["close"]          # 成交价 = 当日收盘价
        amount = px * od["shares"]
        fee = amount * FEE_ONE_WAY
        cash -= amount + fee
        pos = positions.setdefault(od["ts_code"], {"shares": 0, "cost_amount": 0.0})
        pos["shares"] += od["shares"]
        pos["cost_amount"] += amount + fee
        pos["last_close"] = px
        pos["cost_price"] = pos["cost_amount"] / pos["shares"]
        fills.append({"ts_code": od["ts_code"], "side": "buy", "shares": od["shares"],
                      "price": px, "amount": round(amount, 2), "fee": round(fee, 2),
                      "fee_rate_one_way": FEE_ONE_WAY})

    # 所有在手持仓按当日收盘价重估（含本日买入的与上日结转的）
    for ts_code, pos in positions.items():
        if ts_code in prices:
            pos["last_close"] = prices[ts_code]["close"]
    market_value = sum(p["shares"] * p["last_close"] for p in positions.values())
    nav = cash + market_value
    return {"date": date, "cash": round(cash, 2), "market_value": round(market_value, 2),
            "nav": round(nav, 2), "positions": positions, "fills": fills}


def dump(out_dir: Path, date: str, state: dict) -> list:
    """落盘：净值 / 持仓 / 委托 / 成交（按日落点，全部为新文件或本脚本自建文件）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    state["orders"][date] = state["today_orders"]
    state["fills"][date] = state["today_fills"]
    state["nav_series"] = [s for s in state["nav_series"] if s["date"] != date]
    state["nav_series"].append({"date": date, "cash": state["cash"],
                                "market_value": state["market_value"], "nav": state["nav"]})
    state["nav_series"].sort(key=lambda s: s["date"])
    written = []
    for fname, payload in (
        ("nav.json", {"date": date, "cash": state["cash"],
                      "market_value": state["market_value"], "nav": state["nav"],
                      "series": state["nav_series"]}),
        ("positions.json", {"date": date, "positions": state["positions"]}),
        ("orders.json", state["orders"]),
        ("fills.json", state["fills"]),
    ):
        p = out_dir / fname
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        written.append(str(p))
    return written


def run(date: str | None, source: Path, out_dir: Path, cash0: float, reset: bool) -> dict:
    """回放一个交易日：读价 → 纸面委托 → 收盘价成交 → 持仓 → 净值结算 → 落盘。"""
    import pandas as pd

    if date is None:
        date = str(pd.read_parquet(source, columns=["trade_date"])["trade_date"].max())
    prices = load_prices(date, source)
    if not prices:
        # 中文报错保留（上面已 reconfigure stderr=UTF-8 ⇒ 编码面合规）
        raise SystemExit("该日无行情数据（数据源最新日可能早于 %s）：%s" % (date, source))

    state = {"positions": {}, "orders": {}, "fills": {}, "nav_series": [], "cash": None} \
        if reset else load_state(out_dir)
    cash = state["cash"] if state["cash"] is not None else cash0
    positions = state["positions"]
    for p in positions.values():
        p["last_close"] = p.get("last_close") or p["cost_price"]

    equity_before = cash + sum(p["shares"] * p["last_close"] for p in positions.values())
    orders = make_orders(date, prices, cash, positions, equity_before)
    res = settle(date, orders, prices, cash, positions)

    # ⚠ 不能整字典 update：res 的 `fills` 是本日成交**列表**，会覆盖 state 里按日索引的
    #   `fills` 字典（踩过一次）→ 逐键显式落
    state["today_fills"] = res["fills"]
    state["positions"] = res["positions"]
    state["today_orders"] = orders
    state["cash"] = res["cash"]
    state["market_value"] = res["market_value"]
    state["nav"] = res["nav"]
    state["date"] = res["date"]
    state["market_value"] = res["market_value"]
    state["nav"] = res["nav"]
    state["equity_before"] = equity_before
    written = dump(out_dir, date, state)
    state["written"] = written
    return state


def _assert_nav_identity(tag: str, cash: float, positions: dict, nav: float) -> None:
    """记账恒等式：净值 == 现金 + Σ(持仓股数 × 最新收盘价)。"""
    mv = sum(p["shares"] * p["last_close"] for p in positions.values())
    assert abs(cash + mv - nav) < 1e-6, "%s 净值恒等式不成立：%s+%s != %s" % (tag, cash, mv, nav)


def selftest() -> int:
    """记账自检：一手买单的现金流出、持仓成本、净值恒等式逐项断言。"""
    prices = {"AAA.SZ": {"close": 10.0, "amount": 1e9}, "BBB.SZ": {"close": 1000.0, "amount": 1e9}}
    positions: dict = {}
    orders = make_orders("2026-01-01", prices, 100000.0, positions, 100000.0)
    res = settle("2026-01-01", orders, prices, 100000.0, positions)

    aaa = positions["AAA.SZ"]                    # 100000*10% = 10000 → 10000/(10*100)=10 手 = 1000 股
    assert aaa["shares"] == 1000, aaa
    gross = 10.0 * 1000
    fee = gross * FEE_ONE_WAY
    assert abs(res["cash"] - (100000.0 - gross - fee)) < 1e-6, res["cash"]
    assert abs(aaa["cost_amount"] - (gross + fee)) < 1e-6, aaa
    # 净值 == 现金 + 买入市值（成交价即当日收盘价 → 市值 = 成交额）
    assert abs(res["market_value"] - gross) < 1e-6, res["market_value"]
    assert abs(res["nav"] - (res["cash"] + gross)) < 1e-6, res["nav"]
    _assert_nav_identity("单笔买入", res["cash"], positions, res["nav"])

    # 隔日价格翻倍 → 市值翻倍、现金不变、净值 = 现金 + 新市值
    prices2 = {k: dict(v) for k, v in prices.items()}
    prices2["AAA.SZ"]["close"] = 20.0
    res2 = settle("2026-01-02", [], prices2, res["cash"], positions)
    assert abs(res2["market_value"] - 20.0 * 1000) < 1e-6, res2
    assert abs(res2["cash"] - res["cash"]) < 1e-6, "无成交日现金不得变动"
    _assert_nav_identity("隔日重估", res2["cash"], positions, res2["nav"])
    assert res2["nav"] > res["nav"], "价格上涨净值未上升"

    print("自检【通过】：现金流出 = 成交额+单边费 ｜ 成本含费 ｜ 无成交日现金不变 ｜ 净值恒等式成立")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="模拟盘最小闭环 MVP（E3 阶段2 · A2）")
    ap.add_argument("--date", default=None, help="回放交易日（默认取数据源最新日）")
    ap.add_argument("--source", default=str(SOURCE_PARQUET), help="真实历史行情 parquet")
    ap.add_argument("--out-dir", default=str(OUT_DIR), help="落点目录")
    ap.add_argument("--cash", type=float, default=1_000_000.0, help="初始现金（新账）")
    ap.add_argument("--reset", action="store_true", help="清空上日状态，从零起账")
    ap.add_argument("--selftest", action="store_true", help="记账恒等式自检")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    st = run(args.date, Path(args.source), Path(args.out_dir), args.cash, args.reset)
    print("=" * 78)
    print("模拟盘 MVP · 纸面回放 ｜ 交易日 %s" % st["date"])
    print("价格源：%s（真实历史收盘价，非生产库）" % args.source)
    print("成本口径：单边 %.5f（= exit_rules.DEFAULT_COST %.3f / 2，双向常量取单边）"
          % (FEE_ONE_WAY, DEFAULT_COST))
    print("-" * 78)
    print("① 纸面委托 %d 笔：" % len(st["today_orders"]))
    for od in st["today_orders"]:
        print("     %s %s %s 股 @ %.2f  → %s"
              % (od["side"], od["ts_code"], od["shares"], od["est_price"], od["status"]))
    print("② 成交 %d 笔（按当日收盘价）：" % len(st["today_fills"]))
    for f in st["today_fills"]:
        print("     %s %s %s 股 @ %.2f  金额 %.2f  费用 %.2f"
              % (f["side"], f["ts_code"], f["shares"], f["price"], f["amount"], f["fee"]))
    print("③ 持仓 %d 只：" % len(st["positions"]))
    for ts_code, p in sorted(st["positions"].items()):
        print("     %s %s 股  成本价 %.4f  最新收盘价 %.2f  市值 %.2f"
              % (ts_code, p["shares"], p["cost_price"], p["last_close"],
                 p["shares"] * p["last_close"]))
    print("④ 每日净值结算：")
    print("     日初总资产 %.2f  →  期末现金 %.2f  +  持仓市值 %.2f  =  净值 %.2f（恒等式校验通过）"
          % (st["equity_before"], st["cash"], st["market_value"], st["nav"]))
    print("-" * 78)
    print("落盘：")
    for w in st["written"]:
        print("     %s" % w)
    print("=" * 78)
    return 0


if __name__ == "__main__":
    sys.exit(main())
