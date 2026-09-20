# -*- coding: utf-8 -*-
"""财务因子 IC/IR 校验（任务13 验收口径：先出 IC/IR 数据再谈权重）。

对已落库的 5 个财务因子逐一输出月度截面 IC/IR 表（vs 次日/3日/5日收益）。
用法（在 backend/ 目录下）：
    python -m scripts.ic_check_financial
"""
from app.core.logging import get_logger
from app.services.factor_admission import admission_check
from app.services.financial_factor_service import FACTOR_FIELDS, compute_factor_ic

logger = get_logger("ic_check_financial", "calc")


def main() -> None:
    print("因子\t周期\t截面数\tIC均值\tIC标准差\tIR\tt值\tp值")
    for factor in FACTOR_FIELDS:
        result = compute_factor_ic(factor, horizons=(1, 3, 5), min_stocks=20)
        if "error" in result:
            print(f"{factor}\t-\t-\t{result['error']}")
            continue
        cross = result["cross_sections"]
        for h, s in result["horizons"].items():
            def fmt(v):
                return "-" if v is None else f"{v:.4f}"

            print(
                f"{factor}\t{h}日\t{cross}\t{fmt(s['mean'])}\t{fmt(s['std'])}\t"
                f"{fmt(s['ir'])}\t{fmt(s['t'])}\t{fmt(s['p'])}"
            )
        # 显著性准入表（先数据后权重闸门）：因子 × 窗口 × 判定 × 方向
        gate = admission_check(result["horizons"])
        for h, j in sorted(gate["horizons"].items()):
            print(f"{factor}\t{h}日准入\t{j['verdict']}\t方向{j['direction'] or '-'}")
        print(f"{factor}\t整体准入\t{gate['verdict']}\t方向{gate['direction'] or '-'}"
              + (f"\t{'；'.join(gate['reasons'])}" if gate["reasons"] else ""))


if __name__ == "__main__":
    main()
