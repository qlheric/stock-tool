# -*- coding: utf-8 -*-
"""量价因子 IC/IR 校验（8 因子：上下影线/动量/振幅/球队硬币/MACD/买卖压力/特质波动率/凸显性 STR）。

对每个因子输出每日截面 IC/IR 表（vs 未来 1/3/5/10/20 日收益）+ 五分组收益 + 显著性准入表。
收益口径 = Π(1+pct_chg/100) 累计净值比值（`decisions/2026-09-11-price-caliber-adjustment.md` 铁律）。

用法（在 backend/ 目录下）：
  ① 打测试库（默认，走 app SessionLocal，需 DATABASE_URL 指测试库）：
    DATABASE_URL="sqlite:///G:/workagent1/stock-tool/data/stock_tool_test.db" \
      SCHEDULER_ENABLED=false .venv/Scripts/python.exe -m scripts.ic_check_volume_price
  ② 打生产库取真实 IC（**只读**，mode=ro，绝不写）：
    SCHEDULER_ENABLED=false .venv/Scripts/python.exe -m scripts.ic_check_volume_price \
      G:/workagent1/stock-tool/data/stock_tool.db
"""
import sys

from app.core.logging import get_logger
from app.services.volume_price_factor import FACTOR_FIELDS, QUINTILES, compute_factor_ic

logger = get_logger("ic_check_volume_price", "calc")

HORIZONS = (1, 3, 5, 10, 20)


def _readonly_session(path: str):
    """以只读方式打开任意 SQLite 库（生产库红线：mode=ro + uri=true，只 SELECT 不写）。"""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    url = "sqlite:///file:%s?mode=ro&uri=true" % path.replace("\\", "/")
    engine = create_engine(url, connect_args={"check_same_thread": False})
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _fmt(v) -> str:
    return "-" if v is None else f"{v:.4f}"


def main(db=None) -> None:
    print("因子\t周期\t截面数\tIC均值\tIC标准差\tIR\tt值\tp值")
    for factor in FACTOR_FIELDS:
        result = compute_factor_ic(factor, horizons=HORIZONS, min_stocks=20, db=db)
        if "error" in result:
            print(f"{factor}\t-\t-\t{result['error']}")
            continue
        cross = result["cross_sections"]
        print(f"### 因子 {factor}（样本池 {result['sample_pool']}，口径 {result['caliber']}）")
        for h, s in result["horizons"].items():
            print(
                f"{factor}\t{h}日\t{cross}\t{_fmt(s['mean'])}\t{_fmt(s['std'])}\t"
                f"{_fmt(s['ir'])}\t{_fmt(s['t'])}\t{_fmt(s['p'])}"
            )
        # 五分组：Q1 = 因子值最低组 ... Q5 = 最高组；价差 = Q5 - Q1（均值 / 中位各一）
        # 均值价差与中位价差符号背离 → 该因子分组价差被右尾（彩票效应）主导，不可只看均值
        for h, q in result["quintiles"].items():
            grp = "\t".join(_fmt(m) for m in q["mean"])
            print(f"{factor}\t{h}日分组\tQ1..Q{QUINTILES}\t{grp}\t价差均值Q{QUINTILES}-Q1\t{_fmt(q['spread'])}"
                  f"\t价差中位\t{_fmt(q['spread_median'])}\t截面{q['n']}")
        # 显著性准入表（先数据后权重闸门，复用 factor_admission.admission_check）
        gate = result["admission"]
        for h, j in sorted(gate["horizons"].items()):
            print(f"{factor}\t{h}日准入\t{j['verdict']}\t方向{j['direction'] or '-'}")
        print(f"{factor}\t整体准入\t{gate['verdict']}\t方向{gate['direction'] or '-'}"
              + (f"\t{'；'.join(gate['reasons'])}" if gate["reasons"] else ""))


if __name__ == "__main__":
    _db = _readonly_session(sys.argv[1]) if len(sys.argv) > 1 else None
    try:
        main(_db)
    finally:
        if _db is not None:
            _db.close()
