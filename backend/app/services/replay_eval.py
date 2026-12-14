# -*- coding: utf-8 -*-
"""回放 → 评估通道：把回放样本的**评估读数**落成机读 JSON（E3 重定第 2 条 · 2026-09-26）。

为什么有这个模块（口径已重定，别再往权重面接）：
  - 老大 2026-09-26 18:5x 拍「重新定」：原口径「回放样本喂进化」**不成立** —— 进化三入口
    0/3 读该表，唯一读者是手动 CLI（`scripts/replay_backtest.py`）。
  - DSH 裁定：回放样本的正确用途是**校准「秤」（真样本外对照/评估）**，不是喂权重；
    理由：样本只有 24 截面 / 32 天，升档线是 ≥120 截面 ∧ ≥6 月。
    ⇒ 本模块**只做评估通道**，**不碰进化主流程的权重面**（红线，见派单 `20260926-1905`）。

三条硬约束（全部复用现有常量，本模块**不自造任何阈值**）：
  ① 三线达标判据 ← `trading_style.LINE_TARGETS` / `evaluate_line` / `ER_TARGET`
  ② 策略 → 线映射 ← `three_piece_config.HORIZON_TO_LINE`
  ③ 切分 ← `backtest_framework.run_backtest`：`E3_TRUE_OOS_SPLIT` 关（默认）= 尾部留出
    （**非真样本外**，训练段未 purge）；开 = 各线按 H 的 purge+embargo 真样本外
落盘 JSON 自带 `thresholds`（值 + `文件:行号`），供 DSH 逐字复核 —— 做法照
`scripts/paper_trading_gate.py`（E3 阶段2 A 件），**app 层不依赖 scripts 层**，故助手函数独立实现。

🔴 口径纪律（本项目已有教训，本模块必须守）：
  - **不跨口径合并**：同一线内不同策略的评估窗口可能不同（`short_mid` 用 `pct_3d`、`mid` 用
    `pct_5d`，二者都归入 `mid` 线）⇒ 混算出的「线胜率」是**口径不齐的偶然重合**
    （`AGENTS.md v1.8.76②`）。故本模块**逐策略**出读数，线级数字**仅在单策略时**引用，
    多策略一律 `None` ＋ 写明「见 strategies 逐行」。
  - **达标判定只走测试（test）段**；训练段只报数、不判达标（防过拟合自证）。
    测试段是否是**真样本外**，由 `oos_caliber()` 判定并在读数件 `window.true_oos_split` 落明。
  - **零样本 ≠ 0 值**：无样本时 `n=0`、指标置 `None`（宁缺毋滥，不编数）。
"""
from __future__ import annotations

import inspect
import json
from datetime import datetime
from pathlib import Path
from types import ModuleType

from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.models.replay import StrategyEvolutionReplay
from app.services import backtest_framework as btf
from app.services import three_piece_config as tpc
from app.services import trading_style as ts

LINES = ("short", "mid", "long")
LINE_LABEL = {"short": "短线", "mid": "波段", "long": "长线"}

# 测试段（留出）比例：直接读 split_dates 的默认参数，不手抄常量（照 paper_trading_gate.py）
TEST_RATIO_DEFAULT = float(
    inspect.signature(btf.split_dates).parameters["test_ratio"].default
)

# 机读读数落点（DSH 派单指定形状：logs/replay_eval/replay_eval_<date>.json）
DEFAULT_OUT_DIR = Path(__file__).resolve().parents[3] / "logs" / "replay_eval"

# 评估窗口长度（自然日）：end 取**回放表自身的 MAX(trade_date)**，start = end - days + 1。
# 🔴 不取「今天」（`AGENTS.md v1.8.72①`：日期必须取自其数据源，且该源此刻真有的数）。
DEFAULT_DAYS = 180


# ───────────────────────────── 出处（文件:行号） ─────────────────────────────
def _module_const_loc(module: ModuleType, name: str) -> str:
    """模块级常量的出处（`文件:行号`）—— 直读源文件逐行扫，防手抄漂移。

    注：**不能用** `inspect.getsourcelines(module)` 的起始行做基准 —— 实测它对模块返回的
    行号比真实位置小 1（`scripts/paper_trading_gate.py` 同款坑）。
    """
    try:
        path = inspect.getsourcefile(module)
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, TypeError):  # 源码取不到（已编译分发等）
        return "未找到"
    for i, ln in enumerate(text.splitlines(), start=1):
        head = ln.lstrip()
        if head.startswith(name + " =") or head.startswith(name + ":"):
            return "%s:%d" % (path, i)
    return "未找到"


def _func_loc(func) -> str:
    """函数定义的出处（`文件:行号`）。"""
    try:
        return "%s:%d" % (inspect.getsourcefile(func), inspect.getsourcelines(func)[1])
    except (OSError, TypeError):
        return "未找到"


def oos_caliber() -> dict:
    """当前评估切分口径（**单一口径源** = `oos_split.true_oos_split_enabled`）。

    `label` 用于报告/读数措辞：开关关时**不得**把尾部留出写成「样本外」。
    """
    from app.services.oos_split import purged_embargo_split, true_oos_split_enabled

    enabled = true_oos_split_enabled()
    return {
        "enabled": enabled,
        "label": "真样本外" if enabled else "尾部留出（非真样本外）",
        "split_source": _func_loc(purged_embargo_split if enabled else btf.split_dates),
    }


def thresholds_doc() -> dict:
    """判据用到的全部常量：值 + 出处（机读，供复核逐字核对）。"""
    return {
        "LINE_TARGETS": {"loc": _module_const_loc(ts, "LINE_TARGETS"), "value": ts.LINE_TARGETS},
        "ER_TARGET": {"loc": _module_const_loc(ts, "ER_TARGET"), "value": ts.ER_TARGET},
        "CRITERIA_VERSION": {"loc": _module_const_loc(ts, "CRITERIA_VERSION"),
                             "value": ts.CRITERIA_VERSION},
        "HORIZON_META": {"loc": _module_const_loc(ts, "HORIZON_META"), "value": ts.HORIZON_META},
        "STRATEGY_HORIZON": {"loc": _module_const_loc(ts, "STRATEGY_HORIZON"),
                             "value": ts.STRATEGY_HORIZON},
        "HORIZON_TO_LINE": {"loc": _module_const_loc(tpc, "HORIZON_TO_LINE"),
                            "value": tpc.HORIZON_TO_LINE},
        "split_dates": {"loc": _func_loc(btf.split_dates), "value": TEST_RATIO_DEFAULT},
        "true_oos_split": {"loc": oos_caliber()["split_source"],
                           "value": "E3_TRUE_OOS_SPLIT（默认关；关=尾部留出，非真样本外）"},
        "run_backtest": {"loc": _func_loc(btf.run_backtest), "value": "切分评估入口"},
    }


# ───────────────────────────── 判定（纯函数） ─────────────────────────────
def judge_lines(bt: dict, gates_by_line: dict | None = None) -> dict:
    """按三线达标口径判定 `run_backtest()` 的返回值。**纯函数**：不读盘、不写盘、不连库。

    `gates_by_line`：线 → 该线样本的 `gate` 列实测值（多值用 `MIXED:<a>|<b>` 表示）。
      - 传 `None` = 调用方**未提供**闸门读数 ⇒ 凡 `LINE_TARGETS` 要求闸门的线**判未达标**
        并写明原因（**不静默跳过** —— 跳过等于把判据悄悄放宽）。
    """
    results = bt.get("results") or {}
    label = oos_caliber()["label"]          # 措辞随切分口径：关 ⇒ 不写「样本外」

    # 策略 → 线（复用 three_piece_config.HORIZON_TO_LINE；未注册策略名由 horizon_of 回退 mid 并告警）
    per_line: dict[str, list] = {ln: [] for ln in LINES}
    unregistered: list[str] = []
    for stype, rec in sorted(results.items()):
        if stype not in ts.STRATEGY_HORIZON:
            unregistered.append(stype)
        line = tpc.HORIZON_TO_LINE.get(ts.horizon_of(stype), "mid")
        if line not in per_line:
            line = "mid"
        per_line[line].append((stype, rec or {}))

    lines_out: dict[str, dict] = {}
    for line in LINES:
        target = ts.LINE_TARGETS[line]
        need_gate = target.get("gate")
        if gates_by_line is None:
            gate_actual, gate_checked = None, False
            gate_reason = "闸门读数未提供（gates_by_line=None）⇒ 该项未判，按未达标处理"
            gate_ok = need_gate is None
        else:
            gate_actual = gates_by_line.get(line)
            gate_checked = need_gate is not None
            if need_gate is None:
                gate_ok, gate_reason = True, ""
            elif gate_actual is None:
                gate_ok = False
                gate_reason = "该线样本 gate 列全为空，无法核对所选闸门=%s" % need_gate
            elif str(gate_actual).startswith("MIXED:"):
                gate_ok = False
                gate_reason = "该线样本 gate 列混值（%s），与所选闸门=%s 不可比" % (gate_actual, need_gate)
            else:
                gate_ok = (gate_actual == need_gate)
                gate_reason = "" if gate_ok else "闸门口径不符：要求 %s，样本实测 %s" % (need_gate, gate_actual)

        strat_rows = []
        for stype, rec in per_line[line]:
            test = rec.get("test") or {}
            train = rec.get("train") or {}
            ev = ts.evaluate_line(line, test.get("win_rate"), test.get("payoff"), test.get("avg"))
            n_test = test.get("n") or 0
            # 评估窗口取**常量真值** `HORIZON_META`，不取上游 payload（`evaluate_records` 只回
            # `eval_field`/`hit_threshold`，**没有** `hit_field` ⇒ 直接用 payload 会静默出 None）。
            # 并对账：payload 报的 eval_field/hit_threshold 若与真值不一致 ⇒ 显式登记，不吞。
            win = ts.eval_window(stype)
            mism = []
            if test.get("eval_field") is not None and test["eval_field"] != win["eval_field"]:
                mism.append("eval_field: payload=%s vs 真值=%s" % (test["eval_field"], win["eval_field"]))
            if test.get("hit_threshold") is not None and test["hit_threshold"] != win["hit_threshold"]:
                mism.append("hit_threshold: payload=%s vs 真值=%s"
                            % (test["hit_threshold"], win["hit_threshold"]))
            reasons = []
            if not n_test:  # 零样本与「指标不达标」分开写，免得 0 值被误读成「不达标原因=数值差」
                reasons.append("%s无样本（n=%s）" % (label, test.get("n")))
            else:
                if ev["win_rate_required"] and not ev["win_rate_ok"]:
                    reasons.append("胜率 %s 未达 %s%%" % (test.get("win_rate"), ev["win_rate_target"]))
                if not ev["payoff_ok"]:
                    reasons.append("盈亏比 %s 未达 >%s" % (test.get("payoff"), ev["payoff_target"]))
                if not ev["er_ok"]:
                    reasons.append("E(R) %s 未达 >%s" % (test.get("avg"), ev["er_target"]))
            strat_rows.append({
                "strategy_type": stype,
                "horizon": ts.horizon_of(stype),
                # 该策略的**评估窗口**（口径三件：算哪个字段 / 达标看哪个字段 / 阈值多少，均取常量真值）
                "eval_field": win["eval_field"],
                "hit_field": win["hit_field"],
                "hit_threshold": win["hit_threshold"],
                "caliber_mismatch": mism,
                "n_test": n_test,
                "win_rate": test.get("win_rate"),
                "payoff": test.get("payoff"),
                "er": test.get("avg"),
                "hit_rate": test.get("hit_rate"),
                "n_train": train.get("n") or 0,
                "train_win_rate": train.get("win_rate"),
                "train_er": train.get("avg"),
                "criteria": ev["criteria"],
                "conditions_total": ev["conditions_total"],
                "passed": bool(ev["all_passed"]),
                "insufficient": (n_test == 0),
                "reasons": reasons or ([] if ev["all_passed"] else ["样本不足或指标缺失"]),
            })

        single = strat_rows[0] if len(strat_rows) == 1 else None
        line_pass = bool(strat_rows) and all(s["passed"] for s in strat_rows) and gate_ok
        fail_reasons = []
        if not strat_rows:
            fail_reasons.append(f"{label}无该线策略数据")
        if not gate_ok and gate_reason:
            fail_reasons.append(gate_reason)
        for s in strat_rows:
            if not s["passed"]:
                fail_reasons.append("%s：%s" % (s["strategy_type"], "；".join(s["reasons"])))

        lines_out[line] = {
            "line": line,
            "label": LINE_LABEL[line],
            "criteria": target.get("criteria"),
            "gate_required": need_gate,
            "gate_actual": gate_actual,
            "gate_checked": gate_checked,
            "gate_ok": gate_ok,
            # 线级数字：**仅单策略时**引用，多策略一律 None（口径不齐不合并，见模块 docstring）
            "n_test_total": sum(s["n_test"] for s in strat_rows),
            "eval_fields": sorted({s["eval_field"] for s in strat_rows if s["eval_field"]}),
            # 该线的评估窗口：日期区间（全篇同窗口，逐线写出便于单线复核）+ 评估字段见 eval_fields
            "window": {
                "test_start": (bt.get("test_dates") or [None])[0],
                "test_end": (bt.get("test_dates") or [None])[-1],
                "test_days": len(bt.get("test_dates") or []),
                "train_days": len(bt.get("train_dates") or []),
                "hit_field": single["hit_field"] if single else None,
                "hit_threshold": single["hit_threshold"] if single else None,
            },
            "aggregate": ({
                "source": "单策略直接引用（未合并）",
                "n": single["n_test"], "win_rate": single["win_rate"],
                "payoff": single["payoff"], "er": single["er"], "hit_rate": single["hit_rate"],
            } if single else None),
            "aggregate_note": ("仅一个策略 ⇒ 线级数字即该策略读数"
                               if single else
                               "多策略或零策略 ⇒ 线级数字不合并出（口径不齐/盈亏比不可由聚合值还原），"
                               "请读 strategies 逐行"),
            "strategies": strat_rows,
            "caliber_mismatch": [m for s in strat_rows for m in s["caliber_mismatch"]],
            "passed": line_pass,
            "fail_reasons": fail_reasons,
        }

    all_passed = all(v["passed"] for v in lines_out.values())
    return {
        "criteria_version": ts.CRITERIA_VERSION,
        "unregistered_strategy_types": unregistered,
        "lines": lines_out,
        "all_passed": all_passed,
        "verdict": "达标" if all_passed else "未达标",
    }


# ───────────────────────────── 组包 / 落盘 ─────────────────────────────
def build_reading(bt: dict, window_start: str, window_end: str,
                  gates_by_line: dict | None = None, days: int | None = None,
                  test_ratio: float | None = None) -> dict:
    """把回测结果 + 窗口信息 + 判定组装成机读读数（纯字典，不落盘）。"""
    judged = judge_lines(bt, gates_by_line)
    oos = oos_caliber()
    return {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "module": "app.services.replay_eval",
        "purpose": "回放样本 → %s评估读数（校准「秤」；**不喂进化权重**，DSH 2026-09-26 裁定）"
                   % oos["label"],
        "window": {
            "start": window_start,
            "end": window_end,
            "days": days,
            "test_ratio": test_ratio if test_ratio is not None else TEST_RATIO_DEFAULT,
            "end_source": "回放表 MAX(trade_date)（显式取自数据源，不取系统今天）",
            "train_dates": bt.get("train_dates") or [],
            "test_dates": bt.get("test_dates") or [],
            "split_source": oos["split_source"],
            "true_oos_split": oos["enabled"],
            "caliber": oos["label"],
        },
        "thresholds": thresholds_doc(),
        **judged,
    }


def write_reading(reading: dict, out_dir: Path | str | None = None) -> Path:
    """落盘机读读数：`logs/replay_eval/replay_eval_<窗口end>.json`（同名覆盖，幂等）。"""
    out_dir = Path(out_dir) if out_dir else DEFAULT_OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = reading.get("window", {}).get("end") or datetime.now().strftime("%Y-%m-%d")
    path = out_dir / ("replay_eval_%s.json" % stamp)
    path.write_text(json.dumps(reading, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# ──────────────────── 只读读取（供 API · 派单 20260926-2240） ────────────────────
# 定位：把盘上读数**原样**递给前端，不改造形状、不触发重算。
READING_PREFIX = "replay_eval_"
READING_SUFFIX = ".json"

# 四态（显式空态纪律，派单 §要你做的 3）：
STATUS_OK = "ok"                      # 有件 · 解析成功 · 有样本
STATUS_INSUFFICIENT = "insufficient"  # 有件 · 解析成功 · **全部线 n=0**（沿用 r459 口径）
STATUS_NO_READING = "no_reading"      # 盘上无件（或指定 date 无件）
STATUS_UNREADABLE = "unreadable"      # 件在但读不出（JSON 坏 / IO 错）


def _reading_files(out_dir: Path) -> list[Path]:
    """目录下的读数件，按**文件名里的窗口末界**字典序升序（= 时间序）。

    为什么按文件名而不是 `mtime`：文件名就是读数自身的窗口右界（`write_reading` 语义），
    而 `mtime` 会被任何 touch / 复制 / 同步改动（`AGENTS.md` 制度增补：锚点取件内自记量）。
    """
    if not out_dir.is_dir():
        return []
    return sorted(p for p in out_dir.glob(READING_PREFIX + "*" + READING_SUFFIX) if p.is_file())


def _empty_envelope(status: str, note: str, *, path: str | None = None,
                    latest: str | None = None) -> dict:
    """空态/异常态的返回体 —— **键恒齐**（不省略字段），`reading` 恒为 `None`（**不编空骨架**）。"""
    return {
        "status": status,
        "status_note": note,
        "read_only": True,
        "recompute_triggered": False,
        "reading_path": path,
        "reading_generated_at": None,
        "reading_file_mtime": None,
        "data_as_of": None,
        "latest_available_date": latest,
        "reading": None,
    }


def read_reading(date: str | None = None, out_dir: Path | str | None = None) -> dict:
    """读盘上回放评估读数，组包成 API 返回体。**纯只读：不建库连接、不重算、不写盘。**

    `date` 省略 ⇒ 取盘上**最新**一件；给定 ⇒ 只取该日的件（不存在按 `no_reading` 报，不回落）。
    """
    out_dir = Path(out_dir) if out_dir else DEFAULT_OUT_DIR
    files = _reading_files(out_dir)
    latest = None
    if files:
        latest = files[-1].name[len(READING_PREFIX):-len(READING_SUFFIX)]

    if not files and date is None:
        return _empty_envelope(
            STATUS_NO_READING,
            "盘上无读数件（%s）⇒ 显式空态；本接口只读、不触发重算。"
            "补数请走评估通道（scripts/replay_eval.py）或交由排期任务。" % out_dir,
        )

    reading_name = f"{READING_PREFIX}{date}{READING_SUFFIX}"
    target = out_dir.joinpath(reading_name) if date else files[-1]
    if not target.is_file():
        return _empty_envelope(
            STATUS_NO_READING,
            "指定 date=%s 无对应读数件 ⇒ 显式空态（**不回落**到最新件，防误读成该日读数）。"
            % date, latest=latest,
        )

    try:
        reading = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(reading, dict):
            raise ValueError("读数件顶层不是对象（实际 %s）" % type(reading).__name__)
    except (OSError, ValueError) as exc:
        return _empty_envelope(
            STATUS_UNREADABLE,
            "读数件读不出：%s: %s ⇒ 显式异常态（不编数）" % (type(exc).__name__, exc),
            path=str(target), latest=latest,
        )

    lines = reading.get("lines") or {}
    n_total = 0
    for rec in lines.values():
        try:
            n_total += int((rec or {}).get("n_test_total") or 0)
        except (TypeError, ValueError):  # 脏值不参与求和（宁缺毋滥）
            continue
    status = STATUS_OK if n_total > 0 else STATUS_INSUFFICIENT
    note = (
        "%s样本合计 n_test_total=%d" % (oos_caliber()["label"], n_total) if n_total > 0
        else "件在但全部线 n_test_total=0 ⇒ 无样本（沿用 r459 `insufficient` 口径，**不把 None 写成 0**）"
    )
    try:
        mtime = datetime.fromtimestamp(target.stat().st_mtime).astimezone().isoformat(timespec="seconds")
    except OSError:
        mtime = None
    return {
        "status": status,
        "status_note": note,
        "read_only": True,
        "recompute_triggered": False,
        "reading_path": str(target),
        # 新鲜度三件：① 件内自记落笔戳（首选锚点）② 数据日期 ③ 文件 mtime（副，仅供参考）
        "reading_generated_at": reading.get("generated_at"),
        "reading_file_mtime": mtime,
        "data_as_of": (reading.get("window") or {}).get("end"),
        "latest_available_date": latest,
        # 评估通道产出**原样**透传（派单 §要你做的 2：不许改造形状）
        "reading": reading,
    }


def _gates_by_line(start: str, end: str) -> dict:
    """窗口内各线的 `gate` 列实测值（线 → 单值 / `MIXED:a|b` / None）。

    用途：`LINE_TARGETS[line]['gate']` 是**判据的一部分**（短线要求 strict），
    必须拿数据里的真实闸门口径去核，**不能假定**。
    """
    db = SessionLocal()
    try:
        rows = db.execute(
            select(StrategyEvolutionReplay.strategy_type, StrategyEvolutionReplay.gate,
                   func.count())
            .where(StrategyEvolutionReplay.trade_date >= start,
                   StrategyEvolutionReplay.trade_date <= end)
            .group_by(StrategyEvolutionReplay.strategy_type, StrategyEvolutionReplay.gate)
        ).all()
    finally:
        db.close()

    per_line: dict[str, set] = {}
    for stype, gate, _cnt in rows:
        line = tpc.HORIZON_TO_LINE.get(ts.horizon_of(stype), "mid")
        per_line.setdefault(line, set()).add(gate)

    out: dict[str, object] = {}
    for line, gates in per_line.items():
        vals = {("" if g is None else str(g)) for g in gates}
        if len(vals) == 1:
            v = next(iter(vals))
            out[line] = v or None          # 全 NULL ⇒ None（= 无读数）
        else:
            out[line] = "MIXED:" + "|".join(sorted(vals))
    return out


def latest_sample_date() -> str | None:
    """回放表最新样本交易日（窗口右界的**唯一**来源）。"""
    db = SessionLocal()
    try:
        return db.execute(select(func.max(StrategyEvolutionReplay.trade_date))).scalar()
    finally:
        db.close()


def run_eval(days: int = DEFAULT_DAYS, test_ratio: float | None = None,
             out_dir: Path | str | None = None) -> dict:
    """跑一次评估并落盘。返回 `(reading, path)` 里的 reading（含 `reading_path`）。"""
    from datetime import date, timedelta

    test_ratio = TEST_RATIO_DEFAULT if test_ratio is None else test_ratio
    end = latest_sample_date()
    if not end:
        reading = {
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "module": "app.services.replay_eval",
            "purpose": "回放样本 → %s评估读数" % oos_caliber()["label"],
            "window": {"start": None, "end": None, "days": days, "test_ratio": test_ratio},
            "thresholds": thresholds_doc(),
            "criteria_version": ts.CRITERIA_VERSION,
            "unregistered_strategy_types": [],
            "lines": {ln: {"line": ln, "label": LINE_LABEL[ln], "strategies": [],
                           "passed": False, "fail_reasons": ["回放表无样本"]} for ln in LINES},
            "all_passed": False, "verdict": "未达标",
            "note": "回放表无样本（strategy_evolution_replay 为空）⇒ 不判达标",
        }
        reading["reading_path"] = str(write_reading(reading, out_dir))
        return reading

    y, m, d = (int(x) for x in end.split("-"))
    start = (date(y, m, d) - timedelta(days=days - 1)).isoformat()
    bt = btf.run_backtest(start, end, test_ratio=test_ratio)
    reading = build_reading(bt, start, end, gates_by_line=_gates_by_line(start, end),
                            days=days, test_ratio=test_ratio)
    reading["reading_path"] = str(write_reading(reading, out_dir))
    return reading
