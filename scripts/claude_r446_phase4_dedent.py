# -*- coding: utf-8 -*-
"""R446 一次性改写器：把原 `evolve_parameters` 里 `try:` 内的两段主体各降 4 空格缩进。

背景：原函数体是 `def`(0) → `try:`(4) → body(8 起)。拆成 `_prepare_replay` /
`_search_and_store` 两个新函数后去掉 `try` 层 ⇒ 原 body 全部减 **4** 空格。

为什么用脚本而不是手改：整块 ~70 行 dedent，手改极易劈开语句 / 漏行
（`v1.8.69①` 教训）。本脚本按**精确锚行**定区间 + 定点替换，每步断言命中数，
落盘前跑 `ast.parse` 语法闸。
"""
import ast
from pathlib import Path

P = Path(r"G:\workagent1\stock-tool\backend\app\services\strategy_evolve_params.py")
lines = P.read_text(encoding="utf-8").split("\n")
print("原始行数 %d" % len(lines))


def idx_of(needle: str) -> int:
    """返回首个**精确整行**等于 needle 的行号（0 基），未命中即抛。"""
    hits = [i for i, ln in enumerate(lines) if ln == needle]
    assert len(hits) == 1, "锚行命中 %d 次（应为 1）：%r" % (len(hits), needle)
    return hits[0]


# ---- 两个 dedent 区间（先全部定位，再统一变换：dedent 不改行数 ⇒ 行号稳定） ----
R1 = (idx_of("        dates = ["), idx_of("            pct3[d] = d_pct"))
R2 = (idx_of("            best = None  # (params, n, wr, hr, avg3, method)"),
      idx_of("                            strategy_type, (def_n or 0), (def_wr or 0))"))
for name, (a, b) in (("_prepare_replay", R1), ("_search_and_store", R2)):
    assert a < b, name
    print("  %-18s 区间 L%d..L%d（%d 行）" % (name, a + 1, b + 1, b - a + 1))

for a, b in (R1, R2):
    for i in range(a, b + 1):
        if lines[i].startswith("    ") and lines[i].strip():
            lines[i] = lines[i][4:]

# ---- 删掉原属 evolve_parameters 的收尾（已移到 dispatcher），补 _search_and_store 的 return ----
c = R2[1] + 1
assert lines[c] == "        db.commit()", "收尾锚不匹配: %r" % lines[c]
assert lines[c + 1] == "        return results", "收尾锚不匹配: %r" % lines[c + 1]
assert lines[c + 2] == "    except Exception as exc:  # noqa: BLE001", "except 锚不匹配"
assert lines[c + 7] == "        db.close()", "finally 锚不匹配: %r" % lines[c + 7]
# commit/return/except/rollback/logger/return/finally/close 共 8 行 ⇒ 换成一句 return
lines[c:c + 8] = ["    return results"]

src = "\n".join(lines)

# ---- 定点替换（缩进为 dedent **后**值：原值 − 4） ----
REPS = [
    # 三次评估都要带票池
    ("            n, wr, hr, _ = _evaluate_params(day_data, pct3, dates, conds, params)\n",
     "            n, wr, hr, _ = _evaluate_params(day_data, pct3, dates, conds, params, allow)\n"),
    ("        best_n, best_wr, best_hr, best_avg = _evaluate_params(day_data, pct3, dates, conds, bp)\n",
     "        best_n, best_wr, best_hr, best_avg = _evaluate_params(day_data, pct3, dates, conds, bp, allow)\n"),
    ("            n, wr, hr, avg3 = _evaluate_params(day_data, pct3, dates, conds, vparams)\n",
     "            n, wr, hr, avg3 = _evaluate_params(day_data, pct3, dates, conds, vparams, allow)\n"),
    # 落库：带 (environment, board) + 结果键（缩进实测：12 / 续行 24）
    ("            _save_param(db, strategy_type, best[0], best[1], best[2], best[3], best[4])\n"
     "            results[strategy_type] = {\n",
     "            _save_param(db, strategy_type, best[0], best[1], best[2], best[3], best[4],\n"
     "                        board=board, environment=environment)\n"
     "            results[_label(environment, board, strategy_type)] = {\n"),
    # 日志带组名（关闭态 _label 返回裸 strategy_type ⇒ 旧文案逐字不变）
    ("            logger.info(\"参数进化 %s：默认→最优（样本%d 胜率%.1f%% 达标%.1f%%，%s）\",\n"
     "                        strategy_type, best[1], best[2], best[3], best[5])\n",
     "            logger.info(\"参数进化 %s：默认→最优（样本%d 胜率%.1f%% 达标%.1f%%，%s）\",\n"
     "                        _label(environment, board, strategy_type),\n"
     "                        best[1], best[2], best[3], best[5])\n"),
    ("            logger.info(\"参数进化 %s：默认参数仍最优或样本不足（样本%d 胜率%.1f%%），保持\",\n"
     "                        strategy_type, (def_n or 0), (def_wr or 0))\n",
     "            logger.info(\"参数进化 %s：默认参数仍最优或样本不足（样本%d 胜率%.1f%%），保持\",\n"
     "                        _label(environment, board, strategy_type), (def_n or 0), (def_wr or 0))\n"),
]
for old, new in REPS:
    n = src.count(old)
    assert n == 1, "替换命中 %d 次（应为 1）：%r" % (n, old[:70])
    src = src.replace(old, new)

# ---- `_label` 辅助（关闭态与旧日志逐字一致） ----
anchor = ("def _search_and_store(db, day_data, pct3, dates, min_samples: int, groups: list) -> dict:")
assert src.count(anchor) == 1
src = src.replace(
    anchor,
    'def _label(environment: str, board: str, strategy_type: str) -> str:\n'
    '    """日志／结果键用组名。关闭态（env/board 均 `全部`）返回裸 `strategy_type` ⇒ 旧输出逐字不变。"""\n'
    '    if board == "全部" and environment == "全部":\n'
    '        return strategy_type\n'
    '    return f"{environment}|{board}|{strategy_type}"\n'
    '\n'
    '\n' + anchor,
    1,
)

ast.parse(src)  # 语法闸（失败直接抛，不落盘）
P.write_text(src, encoding="utf-8")
print("已写入:", P, "| 行数 %d" % len(src.split("\n")))
