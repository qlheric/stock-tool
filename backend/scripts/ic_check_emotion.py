# -*- coding: utf-8 -*-
"""情绪因子滚动时序 IC/IR 校验跑批（任务18 P0-2，验收口径：先出 IC/IR 数据再谈权重）。

对 6 个情绪因子（赚钱效应/亏钱效应/1进2/跌停家数/涨跌比/净涨停占比）vs 全市场等权收益
的次日/3日/5日前向收益跑滚动时间序列 IC（window=60 / min_obs=20 / horizons 1-3-5），
输出 IC/IR/p 表 + admission_check 准入判定（|t|≥2 且 p<0.05 且 1/3/5 日同向）。

基准 = 全市场等权收益（本地 KlineDaily 逐日等权 pct_chg 均值），零新源、可回放。
用法（backend/ 目录下，隔离测试库）：
    DATABASE_URL=sqlite:///G:/workagent1/stock-tool/data/stock_tool_test.db \
      .venv/Scripts/python.exe scripts/ic_check_emotion.py
"""
import sqlite3
import sys
from pathlib import Path

# 直接 `python scripts/x.py` 时 sys.path 只含 scripts/，补 backend/ 使 app 可导入
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import settings
from app.services.emotion_factor_batch import (
    FACTOR_NAMES,
    build_emotion_factor_series,
    build_frames,
    market_equal_weight_return,
)
from app.services.emotion_factor_ic import emotion_factor_ic, forward_returns

HORIZONS = (1, 3, 5)
WINDOW = 60
MIN_OBS = 20


def _sqlite_path(database_url: str) -> Path:
    """settings.database_url（sqlite:///...）→ 文件路径。非 sqlite 直接报错退出。"""
    if not database_url.startswith("sqlite:///"):
        print(f"仅支持 sqlite，当前 DATABASE_URL={database_url}")
        sys.exit(1)
    return Path(database_url[len("sqlite:///"):])


def _load(path: Path) -> tuple[list, dict]:
    con = sqlite3.connect(path, timeout=120)
    rows = con.execute(
        "SELECT ts_code, trade_date, pct_chg, close, pre_close FROM kline_daily"
    ).fetchall()
    names = {r[0]: r[1] for r in con.execute("SELECT ts_code, name FROM stock_basic").fetchall()}
    con.close()
    return rows, names


def main() -> int:
    db_path = _sqlite_path(settings.database_url)
    print(f"数据库: {db_path}")
    rows, names = _load(db_path)
    print(f"K 线行数: {len(rows)}，股票数: {len(names)}")
    frames = build_frames(rows, names)
    print(f"交易日数: {len(frames)}")

    market_daily = market_equal_weight_return(frames)
    fwd_by_h = {h: forward_returns(market_daily, h) for h in HORIZONS}
    series = build_emotion_factor_series(frames)

    print("\n因子\t周期\t观测\tIC均值\tIC标准差\tIR\tt值\tp值")
    for factor in FACTOR_NAMES:
        factor_daily = {d: v for d, v in series[factor].items() if v is not None}
        result = emotion_factor_ic(factor_daily, fwd_by_h, horizons=HORIZONS, window=WINDOW, min_obs=MIN_OBS)
        if "error" in result:
            print(f"{factor}\t-\t-\t{result['error']}")
            continue
        for h in HORIZONS:
            s = result["horizons"][h]
            def fmt(v):
                return "-" if v is None else f"{v:.4f}"

            print(
                f"{factor}\t{h}日\t{result['observations']}\t{fmt(s['mean'])}\t{fmt(s['std'])}\t"
                f"{fmt(s['ir'])}\t{fmt(s['t'])}\t{fmt(s['p'])}"
            )
        gate = result["admission"]
        for h, j in sorted(gate["horizons"].items()):
            print(f"{factor}\t{h}日准入\t{j['verdict']}\t方向{j['direction'] or '-'}")
        print(
            f"{factor}\t整体准入\t{gate['verdict']}\t方向{gate['direction'] or '-'}"
            + (f"\t{'；'.join(gate['reasons'])}" if gate["reasons"] else "")
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
