"""真样本外切分（purged + embargo）—— 派单 `20260926-2315` §二.1/§二.2。

**为什么要有这个模块**：原 `backtest_framework.split_dates` 只把窗口尾部 30% 划出来**当对照**，
而**搜索本身用的是全窗口** ⇒ 台账里的 `holdout_tail` 是「样本内自证」，
`PBO/DSR` 的折减前提不成立（员工 `r460` 自曝，DSH 裁定「改」）。

**口径**（López de Prado 一系时序 CV 的通行要求，出处见
`03-Knowledge/2026-09-26-回测过拟合规范学习与E3口径v2草案-dsh.md` §一.3）：

- **purge**：训练样本 `t` 的**标签窗口**为 `[t, t+H]`（H 根 bar）；
  若该窗口与测试段**重叠**（`idx(t) + H >= 测试段起点`）⇒ 该训练样本**剔除**。
- **embargo**：测试段**结束后** `H` 根（含）内的样本，不得回到训练段 ⇒ 剔除。
  单折「训练在前、测试在尾」的切分里测试段之后没有样本 ⇒ 该步**天然空**；
  它的实际作用是卡住多折 / walk-forward 误把测试段邻后样本放回训练（见 `embargo_violations`）。
- **`H` 随线取值**：不另立口径 —— 直接取该策略 `eval_window()` 的 `eval_field` 根数
  （`pct_1d`→1 / `pct_3d`→3 / `pct_5d`→5）。**短线 1 / 波段 5 / 长线 5**。

**默认不激活**：`true_oos_split_enabled()` 读环境变量 `E3_TRUE_OOS_SPLIT`；
未设置或非真值 ⇒ `False` ⇒ 调用方保持现行为（搜索用全窗口）。
激活与否**只由 DSH 决定**，本模块不自行开启。

一次 `selftest()` 覆盖绿屏 + 两处必红的自检（`python -m app.services.oos_split`）：
构造「训练段含测试段标签窗口重叠样本」与「embargo 内样本被放进训练」两个脏输入，
**必须各自判红**；干净输入必须绿。**只绿不红 = 判据无效。**
"""
from __future__ import annotations

import os
import sys

# ── 开关（默认关；激活权归 DSH）───────────────────────────────────────────────
ENV_FLAG = "E3_TRUE_OOS_SPLIT"
_TRUTHY = {"1", "true", "yes", "on"}


def true_oos_split_enabled() -> bool:
    """真样本外切分是否激活。

    2026-12-16 收口：环境变量 `E3_TRUE_OOS_SPLIT` 存在时以它为准（watchdog 给 uvicorn 注入 "1"；测试 delenv/on 用法不变）；
    环境变量**未设**时回退 `settings.e3_true_oos_split`（pydantic-settings 会读项目环境文件，但不会写 os.environ）。
    """
    if ENV_FLAG in os.environ:
        return str(os.environ.get(ENV_FLAG, "")).strip().lower() in _TRUTHY
    try:
        from app.core.config import settings
        return bool(getattr(settings, "e3_true_oos_split", False))
    except Exception:  # noqa: BLE001
        return False


# ── H（持有期根数，随线取值）─────────────────────────────────────────────────
def horizon_bars(strategy_type: str) -> int:
    """该策略所在线的标签窗口根数 `H`。

    **一处口径**：不另立表，直接由 `trading_style.eval_window()` 的 `eval_field`
    （`pct_1d`/`pct_3d`/`pct_5d`）反解 ⇒ 与「评估窗口」永远同源。
    未注册的策略名走 `horizon_of` 的同一条归一/回退规则（会回退到 `mid`），
    这与评估窗口本身的口径一致 —— **不在这里另造第二套归属**。
    """
    from app.services.contracts.trading_contracts import eval_window  # P1-a: 只依赖契约层

    field = eval_window(strategy_type)["eval_field"]      # pct_1d / pct_3d / pct_5d
    tail = field.rsplit("_", 1)[-1]                       # 1d / 3d / 5d
    if not tail.endswith("d") or not tail[:-1].isdigit():
        raise ValueError("无法从 eval_field=%r 解出持有期根数" % field)
    return int(tail[:-1])


# ── 切分 ─────────────────────────────────────────────────────────────────────
def purged_embargo_split(dates: list, strategy_type: str, test_ratio: float = 0.3,
                         embargo_h: int | None = None) -> dict:
    """把 `dates`（升序交易日）切成**已 purge/embargo** 的训练段 + 测试段。

    返回：`{train, test, purged, embargoed, h, embargo_h, test_start_idx, test_end_idx}`。
    · `train` / `test` 为可直接喂给搜索与评估的日期列表；
    · `purged` / `embargoed` 为**被剔除的日期**（供台账与自检核对，不参与计算）；
    · 段不足（切完训练或测试为空）⇒ 两者之一为空列表，**由调用方判退**，本函数不编造。

    ⚠ 测试段取**尾部** `test_ratio`（与 `backtest_framework.split_dates` 同规则），
    差别只在训练段**多剔了 purge/embargo 的边界样本**。
    """
    ds = list(dates)
    n = len(ds)
    if n == 0:
        return {"train": [], "test": [], "purged": [], "embargoed": [],
                "h": 0, "embargo_h": 0, "test_start_idx": 0, "test_end_idx": -1}

    h = horizon_bars(strategy_type)
    emb = h if embargo_h is None else int(embargo_h)

    n_test = max(1, int(round(n * test_ratio)))
    n_test = min(n_test, n)                    # 防 test_ratio 过大把训练段挤空
    test_start = n - n_test
    test_end = n - 1

    test = ds[test_start:]
    # purge：idx + H >= test_start 的训练样本，其标签窗口会伸进测试段 ⇒ 剔除
    cut = max(0, test_start - h)
    purged = ds[cut:test_start]
    train = ds[:cut]
    # embargo：测试段之后 H 根内的样本不得回训练段（单折尾部切分下天然为空）
    emb_end = min(n - 1, test_end + emb)
    embargoed = ds[test_end + 1: emb_end + 1] if emb > 0 else []

    return {"train": train, "test": test, "purged": purged, "embargoed": embargoed,
            "h": h, "embargo_h": emb, "test_start_idx": test_start, "test_end_idx": test_end}


# ── 两处自检判据（能红才算数）────────────────────────────────────────────────
def purge_violations(train: list, test: list, h: int, all_dates: list | None = None) -> list[str]:
    """训练段里**标签窗口与测试段重叠**的样本（泄漏）。

    判据用**全序位置**（`all_dates`，缺省取 `train + test` 的并集序）：训练样本 `t` 的位置
    `i` 满足 `i + h >= 测试段起点` ⇒ 泄漏。返回违规清单（空 = 干净）。
    """
    seq = list(all_dates) if all_dates is not None else list(train) + list(test)
    pos = {d: i for i, d in enumerate(seq)}
    if not test:
        return []
    test_start = min(pos[d] for d in test if d in pos)
    out = []
    for d in train:
        i = pos.get(d)
        if i is None:
            out.append("%s：不在 all_dates 里，位置不可定 ⇒ 判违规（宁严勿松）" % d)
        elif i + h >= test_start:
            out.append("%s：位置 %d，标签窗口 [%d,%d] 与测试段（起点 %d）重叠"
                       % (d, i, i, i + h, test_start))
    return out


def embargo_violations(train: list, test: list, h: int, embargo_h: int | None = None,
                       all_dates: list | None = None) -> list[str]:
    """训练段里落在**测试段之后 embargo 窗内**的样本（多折/WFV 的典型泄漏）。

    单折尾部切分下测试段之后再无样本 ⇒ 恒返回空 —— 这正是「embargo 天然空」的**机械表述**；
    它真正的用途是卡住「把测试段邻后样本放回训练」的写法。
    """
    seq = list(all_dates) if all_dates is not None else list(test) + list(train)
    pos = {d: i for i, d in enumerate(seq)}
    emb = h if embargo_h is None else int(embargo_h)
    if not test:
        return []
    test_end = max(pos[d] for d in test if d in pos)
    out = []
    for d in train:
        i = pos.get(d)
        if i is None:
            out.append("%s：不在 all_dates 里，位置不可定 ⇒ 判违规（宁严勿松）" % d)
        elif test_end < i <= test_end + emb:
            out.append("%s：位置 %d，落在测试段（止于 %d）之后 embargo %d 根窗内"
                       % (d, i, test_end, emb))
    return out


def check_split(dates: list, split: dict) -> list[str]:
    """对一次切分跑**全部门禁**（purge + embargo），返回全部违规（空 = 绿）。"""
    ds = list(dates)
    h = int(split.get("h") or 0)
    emb = int(split.get("embargo_h") or 0)
    train, test = list(split.get("train") or []), list(split.get("test") or [])
    return (purge_violations(train, test, h, ds)
            + embargo_violations(train, test, h, emb, ds))


# ── 自检（绿屏 + 两处必红）───────────────────────────────────────────────────
def selftest() -> int:
    """绿一例、红两例。返回 0 = 全绿。**只绿不红视为判据无效**。"""
    if hasattr(sys.stdout, "reconfigure"):        # 中文 Windows 控制台默认 GBK，防崩栈
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    fails = []

    dates = ["2026-08-%02d" % d for d in range(1, 21)]        # 20 个交易日（示意）

    # 甲 绿屏：干净输入必须过
    sp = purged_embargo_split(dates, "screener_oversold_bounce")   # 短线 ⇒ H=1
    bad = check_split(dates, sp)
    ok = (sp["h"] == 1 and len(sp["test"]) == 6 and len(sp["train"]) == 13
          and len(sp["purged"]) == 1 and bad == [])
    print("[%s] 绿屏 短线 H=%d 训练=%d 测试=%d purge=%d 违规=%d"
          % ("PASS" if ok else "FAIL", sp["h"], len(sp["train"]), len(sp["test"]),
             len(sp["purged"]), len(bad)))
    if not ok:
        fails.append("绿屏：%r" % (bad or sp))

    # 乙 必红①：训练段里含「标签窗口与测试段重叠」的样本
    dirty_train = sp["train"] + sp["purged"]           # 把被 purge 的样本塞回训练
    v1 = purge_violations(dirty_train, sp["test"], sp["h"], dates)
    print("[%s] 红屏① purge 违规 %d 条（例：%s）"
          % ("PASS" if v1 else "FAIL", len(v1), v1[0] if v1 else "—"))
    if not v1:
        fails.append("红屏①：脏训练段未判红 ⇒ 判据无效")

    # 丙 必红②：多折形状 —— 测试段在**中间**，训练段里混进了「测试段之后 embargo 窗内」的样本。
    #   注：单折尾部切分下测试段之后再无样本 ⇒ 该判据天然恒绿（见 `embargo_violations` docstring）；
    #   所以这里必须用**中间测试段**构造，否则是「绿了但没测到」。
    mid_test = dates[8:14]                        # 位置 8..13
    dirty2 = dates[:6] + dates[14:]               # 训练段同时含测试段**之前**与**之后**的样本
    v2 = embargo_violations(dirty2, mid_test, 1, 1, dates)
    print("[%s] 红屏② embargo 违规 %d 条（例：%s）"
          % ("PASS" if v2 else "FAIL", len(v2), v2[0] if v2 else "—"))
    if not v2:
        fails.append("红屏②：embargo 脏训练段未判红 ⇒ 判据无效")

    if fails:
        print("SELFTEST FAIL: " + "；".join(fails))
        return 1
    print("SELFTEST OK（绿 1 / 红 2，均符合预期）")
    return 0


if __name__ == "__main__":
    raise SystemExit(selftest())
