# -*- coding: utf-8 -*-
"""进化「试验台账」（E3 口径 v2 工程件 A · 派单 20260926-2220 §一.A）。

**治的病**：每轮进化都在参数空间里搜，但**从不记录本轮试了多少组参数 `N`**、也**从不折减**
⇒ 验收无法区分「真本事」与「试出来的运气」。

本模块只做一件事：把「一轮进化」的试验事实落成**机读件**
`logs/evolution_trials/evolution_trials_<YYYY-MM-DD>.json`。

三条纪律（派单 §一.A 明文）：
  1. **落台账是主流程的一部分** —— 写失败**不许静默吞掉**（调用方记 `logger.error`）；
  2. **只加不改** —— 同日多轮追加进 `rounds[]`，绝不覆盖既有轮次；不改进化结果、不改权重；
  3. **计数必须写口径** —— `N` 的算法随数落盘（`n_caliber`），禁只给数字（`AGENTS.md v1.8.79`）。

⚠ **样本外口径的自曝（重要，禁删）**：`holdout_tail` 是「拿本轮定下的参数在窗口尾部 30% 上重算」，
   而**本轮搜索本身用的是全窗口** ⇒ 该值**含内样本污染，不是真样本外**，仅供对照。
   要真样本外，须把搜索改成只跑训练段 —— 那会**改进化结果**，属 DSH 口径面，本模块不动。
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

# 落点 = <repo>/logs/evolution_trials（与 replay_eval 同口径：parents[3] = stock-tool 根）
LEDGER_DIR = Path(__file__).resolve().parents[3] / "logs" / "evolution_trials"

SCHEMA_VERSION = 1

# `N` 的口径声明（随数落盘；改算法必须同批改这里）
N_CALIBER = (
    "N = 本轮各参数组**实际执行**的搜索评估次数之和："
    "Optuna 路径取 len(study.trials)（含被 TrialPruned 剪枝的试探）；"
    "网格回退路径取 len(variants)（含 default 基线）；"
    "组内样本不足整组跳过的组计 0 并给 reason"
)

# 「各线样本外指标」的口径声明（自曝见模块 docstring）
OOS_CALIBER = (
    "holdout_tail = 用本轮最终生效参数在回放窗口尾部 30% 交易日上重算（backtest_framework.split_dates）；"
    "⚠ 本轮搜索用的是**全窗口** ⇒ 该值含内样本污染、**不是真样本外**；"
    "n=0 时各指标为 null（零样本不写成 0 值）"
)

# 真样本外切分**激活**后的口径声明（派单 `20260926-2315` §二.1：语义改为「真样本外」）
TRUE_OOS_CALIBER = (
    "holdout_tail = 用本轮最终生效参数在**未参与搜索**的测试段上重算"
    "（搜索只用训练段；训练段已按各线持有期 H 做 purge + embargo，见 app/services/oos_split.py）；"
    "✅ 该值为真样本外，可作验收依据；"
    "n=0 时各指标为 null（零样本不写成 0 值）"
)


class TrialLedgerError(ValueError):
    """台账字段非法（缺 `N` / 缺窗口 等）—— 显式报错，禁静默补默认值。"""


def _now_s() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise TrialLedgerError(msg)


def build_round_entry(*, round_no: int, window: dict, grid: dict,
                      groups: list[dict], lines: dict,
                      oos_caliber: str | None = None) -> dict:
    """组装**一轮**台账。字段缺失一律抛 `TrialLedgerError`（禁「缺了就当没有」）。

    · `window` = `{start, end, n_dates, n_sections, n_rows}`（样本窗口：起止交易日 ＋ 截面数）
    · `grid`   = 本轮参数网格范围 `{策略: {条件.参数: [候选值]}}`
    · `groups` = 逐组明细（含 `n_trials`、in_sample、holdout_tail）
    · `lines`  = 各线样本外指标（short / mid / long）
    · `oos_caliber` = 样本外口径声明；缺省用常量 `OOS_CALIBER`（＝「非真样本外」）。
      派单 `20260926-2315` §二.1 起：真样本外切分**激活时**由调用方传入对应声明，
      **未激活必须仍写「非真样本外 · 不得作验收依据」**（口径随数落盘，禁靠人记）。
    """
    _require(isinstance(round_no, int) and round_no >= 1, "round_no 必须是 >=1 的整数")
    for k in ("start", "end", "n_dates", "n_sections", "n_rows"):
        _require(k in window, "样本窗口缺字段 %s" % k)
    _require(window["n_dates"] >= 0, "n_dates 不得为负")

    # ★ 阴性对照的锚：N 来自这里。`N=None` 必须报错 —— 正是本台账要治的那个洞。
    n_total = 0
    for g in groups:
        n = g.get("n_trials")
        _require(isinstance(n, int) and n >= 0,
                 "组 %r 的 n_trials 非法（%r）—— N 不可为 None，档上必须能读到本轮试了几组" % (
                     g.get("group"), n))
        n_total += n
    _require(n_total is not None, "N 不可为 None")

    return {
        "round_no": round_no,
        "ts": _now_s(),
        "N": n_total,
        "n_caliber": N_CALIBER,
        "n_groups": len(groups),
        "window": dict(window),
        "grid": grid,
        "groups": groups,
        "lines": lines,
        "oos_caliber": oos_caliber or OOS_CALIBER,
    }


def next_round_no(out_dir: Path | str | None = None) -> int:
    """当日台账里**下一个**轮次号（= 已有轮数 + 1）。

    ⚠ 单写者假设：进化 job 由调度器串行触发（`max_instances=1` 同族纪律）。
    并发多实例会撞号 —— 那种情形下应改为文件锁，本模块不预置（YAGNI）。
    """
    d = Path(out_dir) if out_dir else LEDGER_DIR
    path = d / ("evolution_trials_%s.json" % dt.date.today().isoformat())
    if not path.exists():
        return 1
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return len(doc.get("rounds") or []) + 1
    except Exception:  # noqa: BLE001
        return 1   # 旧件损坏 ⇒ 交给 write_round 显式报错（此处不擅自覆盖）


def write_round(entry: dict, out_dir: Path | str | None = None) -> Path:
    """**追加**一轮进当日台账文件（只加不改）。返回落盘路径。

    同名文件已存在 ⇒ 读出旧 `rounds[]` 原样保留、新轮追加在后；旧文件损坏 ⇒ **显式报错**，
    不擅自覆盖（覆盖 = 静默丢掉历史，正是「只加不改」要防的）。
    """
    d = Path(out_dir) if out_dir else LEDGER_DIR
    d.mkdir(parents=True, exist_ok=True)
    path = d / ("evolution_trials_%s.json" % dt.date.today().isoformat())

    doc: dict
    if path.exists():
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            _require(isinstance(doc.get("rounds"), list), "旧台账 rounds 字段非列表")
        except TrialLedgerError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise TrialLedgerError("旧台账 %s 不可解析（%s）—— 不覆盖，请先人工处理" % (path, exc))
    else:
        doc = {
            "schema_version": SCHEMA_VERSION,
            "date": dt.date.today().isoformat(),
            "producer": "app.services.evolution_trial_ledger",
            "rounds": [],
        }

    doc["rounds"].append(entry)
    doc["last_updated"] = _now_s()

    # 原子落盘：先写临时件再 replace ⇒ 崩在中途也不会留下半截 JSON
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    return path


def build_lines(groups: list[dict], horizon_of) -> dict:
    """把逐组明细按**线**汇总（短线 / 波段 / 长线）。

    `horizon_of` 由调用方注入（`app.services.trading_style.horizon_of`）——
    本模块不 import 业务常量，避免与进化主流程产生环。

    未注册的策略类型 ⇒ 归 「未注册」 桶并**显式登记**，不静默塞进某条线（R459 已立同规）。
    """
    lines: dict[str, dict] = {}
    unregistered: list[str] = []
    for g in groups:
        st = g.get("strategy_type")
        try:
            line = horizon_of(st)
        except Exception:  # noqa: BLE001
            line = None
        if not line:
            unregistered.append(st)
            line = "未注册"
        slot = lines.setdefault(line, {
            "n_strategies": 0, "n": 0, "n_win": 0, "n_hit": 0, "sum3": 0.0, "strategies": [],
        })
        slot["n_strategies"] += 1
        slot["strategies"].append(st)
        ho = g.get("holdout_tail") or {}
        n = ho.get("n") or 0
        slot["n"] += n
        # 池化口径：按样本数加权重算，不用「策略胜率的算术平均」（会被小样本策略带偏）
        slot["n_win"] += round((ho.get("win_rate") or 0.0) / 100.0 * n)
        slot["n_hit"] += round((ho.get("hit_rate") or 0.0) / 100.0 * n)
        slot["sum3"] += (ho.get("avg3") or 0.0) * n

    for line, slot in lines.items():
        n = slot["n"]
        slot["win_rate"] = round(slot["n_win"] / n * 100, 1) if n else None
        slot["hit_rate"] = round(slot["n_hit"] / n * 100, 1) if n else None
        slot["avg3"] = round(slot["sum3"] / n, 2) if n else None
        del slot["n_win"], slot["n_hit"], slot["sum3"]
        if not n:
            slot["reason"] = "本轮该线在窗口尾部 30%% 上零样本（不写成 0 值）"
    if unregistered:
        lines["未注册策略"] = {"strategies": unregistered,
                               "reason": "horizon_of 未注册 ⇒ 不归属任何线（须显式注册，禁回退）"}
    return lines
