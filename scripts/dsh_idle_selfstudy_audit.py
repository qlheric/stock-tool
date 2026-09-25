# -*- coding: utf-8 -*-
"""DSH 自身空闲自学审计（2026-09-11 立 · 老大三次说「我没活了」而 DSH 只汇报不学习）

为什么要单独做：项目早有 ④空闲自学 规矩，但**只督员工**（收件巡检里只审 Claude/豆包/WorkBuddy），
DSH 自己从不执行 → 属"只督员工、不律己"的双重标准。本脚本把它变成**确定性机制**（不花 AI token、不靠自觉）。

判据（DSH 口径）：
  - **实质产出** = vault 中 `from/author: DSH` 的文件 + DSH 自有 skill 文件（~/.dsh/skills/**）的 mtime 最大值
    （轮询/审计自身产生的文件不算产出）
  - **阈值 45 分钟**（比员工的 3 小时短：DSH 与老大在线协作、等待窗口短）
  - **有活** = Dispatch-Queue 中存在已过 due 且未闭环的单（那属于"待我处置"，不算空闲）
  ⇒ 无实质产出 >45min 且无逾期单 → 写提醒件 `00-Inbox/AI-Suggestions/dsh-idle-reminder.md` 并打印证据行

用法：python scripts/dsh_idle_selfstudy_audit.py [--threshold-min 45] [--quiet]
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import sys
from pathlib import Path

VAULT = Path(r"G:\Obsidian\AI_Project_Memory")
SKILLS = Path(os.path.expanduser("~")) / ".dsh" / "skills"
QUEUE = VAULT / "00-Inbox" / "Dispatch-Queue"
REMINDER = VAULT / "00-Inbox" / "AI-Suggestions" / "dsh-idle-reminder.md"
SCAN_DIRS = [
    VAULT / "00-Inbox" / "Drafts",
    VAULT / "00-Inbox" / "Pending-Review",
    VAULT / "00-Inbox" / "AI-Suggestions",
    VAULT / "00-Inbox" / "Dispatch-Queue",
    VAULT / "01-Projects",
    VAULT / "02-Agents" / "deepseek",
]
AUTHOR_RE = re.compile(r"^\s*(?:from|author):\s*DSH\s*$", re.M)
# 自动生成物不算"实质产出"（否则本脚本写完提醒件就把锚点刷新了 → 自我抵消，2026-09-11 自测抓到）
SKIP_NAMES = {"dsh-idle-reminder.md"}

# ---- 代码面锚点（2026-09-20 补 · 治一个实测误报）----
# 原实现只扫 vault 里的 `*.md` ⇒ **DSH 写代码（.py）时对本量具完全隐形**。
# 实证：2026-09-20 19:12 它报"空闲 1h2m（锚点=18:09 的派单件）"，而我 18:2x–19:5x 一直在写
#   `stock-tool/scripts/dsh_shadow_pool_liveness.py` / `dsh_shadow_pool_writer_probe.py` / `backend/tests/test_pit_caliber_guards.py`
#   —— 全是 `.py`，一个都没被看见。
# 判据沿用既有设计（"只认 DSH 的产出"）：扫 DSH 探针区 `G:\workagent1\scripts\`，
#   **排除声明了他人署名的件**（实测该目录 226 个文件里有 3 个 `author: Claude`）。
# ⚠ 反例提醒：**文件名前缀不是署名信号** —— `stock-tool/scripts/dsh_factor_panel_refresh.py` 虽有 `dsh_` 前缀，
#   却是 Claude 在维护（2026-09-20 19:52 他刚改过）⇒ 该前缀不得当作"我的产出"判据。
CODE_DIRS = [
    # (目录, 判定模式)
    #   'noother' = 未声明**他人**署名即算我的（DSH 专属探针区）
    #   'signed'  = **必须显式**写 `author: DSH` 才认（共享目录，别人也在写）
    (Path(r"G:\workagent1\scripts"), "noother"),
    (Path(r"G:\workagent1\stock-tool\scripts"), "signed"),
    (Path(r"G:\workagent1\stock-tool\backend\tests"), "signed"),
]
CODE_SUFFIXES = {".py", ".md", ".txt"}
AUTHOR_ANY_RE = re.compile(r"^\s*#?\s*(?:from|author):\s*(\S+)", re.M)
# `.py` 里的署名**必须是注释**（裸 `author: DSH` 行是语法错误）⇒ 规则要容 `#` 与行尾补充说明。
# 2026-09-20 自测抓到：首版要求整行恰为 `author: DSH`，与 `# author: DSH  (…)` 的盖章**不匹配** ⇒ 一个都认不出。
AUTHOR_DSH_RE = re.compile(r"^\s*#?\s*(?:from|author):\s*DSH\b", re.M)


def last_code_output_time() -> tuple[float, str]:
    """DSH 代码面锚点。

    ⚠ 已知边界（2026-09-20 自测抓到，别高估本函数）：
      我把它扩到 `stock-tool/scripts` 与 `backend/tests` 后，**共享目录一律要求显式 `author: DSH`**；
      因此**没盖名的旧件不算数**。这不是 bug，是"宁可漏认、不可把别人的活当成我的产出"。
    """
    best, path = 0.0, ""
    for d, mode in CODE_DIRS:
        if not d.exists():
            continue
        for p in d.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in CODE_SUFFIXES:
                continue
            try:
                head = p.read_text(encoding="utf-8", errors="ignore")[:2000]
            except OSError:
                continue
            if mode == "signed":
                if not AUTHOR_DSH_RE.search(head):
                    continue
            else:
                mo = AUTHOR_ANY_RE.search(head)
                if mo and mo.group(1).strip().lower() != "dsh":
                    continue
            m = p.stat().st_mtime
            if m > best:
                best, path = m, str(p)
    return best, path


def last_output_time() -> tuple[float, str]:
    """返回 (mtime 时间戳, 证据路径) —— 只认"DSH 署名"的文件与自有 skill。"""
    best, path = 0.0, ""
    for d in SCAN_DIRS:
        if not d.exists():
            continue
        for p in d.rglob("*.md"):
            if p.name in SKIP_NAMES:
                continue
            try:
                if not AUTHOR_RE.search(p.read_text(encoding="utf-8", errors="ignore")[:2000]):
                    continue
                m = p.stat().st_mtime
            except OSError:
                continue
            if m > best:
                best, path = m, str(p)
    if SKILLS.exists():
        for p in SKILLS.rglob("*.md"):
            try:
                m = p.stat().st_mtime
            except OSError:
                continue
            if m > best:
                best, path = m, str(p)
    return best, path


def overdue_dispatches() -> list[str]:
    """已过 due 且未闭环的单（= 待 DSH 处置，不算空闲）。"""
    out: list[str] = []
    if not QUEUE.exists():
        return out
    now = dt.datetime.now()
    for p in QUEUE.glob("*.md"):
        try:
            head = p.read_text(encoding="utf-8", errors="ignore")[:1500]
        except OSError:
            continue
        st = re.search(r"^\s*status:\s*(\S+)", head, re.M)
        if not st or st.group(1) not in ("pending", "acknowledged"):
            continue
        due = re.search(r"^\s*due:\s*(.+)$", head, re.M)
        if not due:
            continue
        raw = due.group(1).strip().replace("（", " ").split()[0]
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                when = dt.datetime.strptime(raw[: len(fmt) + 2].strip(), fmt)
                if when < now:
                    out.append(f"{p.name}（due {raw}）")
                break
            except ValueError:
                continue
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--threshold-min", type=float, default=45.0)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    ts, path = last_output_time()
    cts, cpath = last_code_output_time()
    src = "vault 面"
    if cts > ts:
        ts, path, src = cts, cpath, "代码面"
    if not ts:
        print("⚠ 未找到 DSH 实质产出锚点（扫描目录或署名规则需复核）")
        return 0
    idle_min = (dt.datetime.now() - dt.datetime.fromtimestamp(ts)).total_seconds() / 60.0
    over = overdue_dispatches()
    h, m = divmod(int(idle_min), 60)
    # 双锚点都报（可审计：看得出是哪个面赢了，以及另一个面停在哪）
    line = (
        f"空闲计时: {h}h {m}m（锚点[{src}]: {Path(path).name} mtime "
        f"{dt.datetime.fromtimestamp(ts):%Y-%m-%d %H:%M}｜vault 面 "
        f"{dt.datetime.fromtimestamp(ts if src == 'vault 面' else last_output_time()[0]):%H:%M}"
        f" / 代码面 {dt.datetime.fromtimestamp(cts if cts else 0):%H:%M}）"
    )
    # 注：逾期单**不作为"有活"的否决项**——催办是分钟级动作，不能拿它当不学习的借口（2026-09-11 自纠）
    over_note = f"（另有 {len(over)} 张逾期单需催办：{'; '.join(over[:2])}）" if over else ""

    if idle_min <= args.threshold_min:
        print(f"{line} → ④未触发（未越 {args.threshold_min:.0f} 分钟阈值）{over_note}")
        return 0

    print(f"{line} → ④触发：空闲已超 {args.threshold_min:.0f} 分钟{over_note}，**DSH 应：先催办，再自学**")
    print("   选题原则：挑『当天真正卡住项目、且尚未验证的说法』；最低标准 = 至少改掉自己一个错误认知；")
    print("   产出落 `01-Projects/Active/stock-tool/knowledge/`（带可复跑命令）或 `Drafts/`，并回写 skill。")

    if not args.quiet:
        # 去重：距上次提醒 <90 分钟则不再追加（避免每 30 分钟刷屏），但仍打印
        last_gap = None
        if REMINDER.exists():
            try:
                last_gap = (dt.datetime.now() - dt.datetime.fromtimestamp(REMINDER.stat().st_mtime)).total_seconds() / 60.0
            except OSError:
                last_gap = None
        if last_gap is not None and last_gap < 90:
            print(f"   （距上次提醒仅 {last_gap:.0f} 分钟 <90，跳过追加）")
            return 0
        REMINDER.parent.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        body = (
            f"\n## 🔔 {stamp} DSH 空闲自学提醒（自动生成）\n\n"
            f"- {line}\n"
            f"- 状态：**空闲已越 {args.threshold_min:.0f} 分钟阈值**{over_note}\n"
            f"- 要求（2026-09-11 老大立）：先催办逾期单（分钟级），再**当轮做一次自学** → 选题=当天卡住项目且未验证的说法；\n"
            f"  产出落 `knowledge/`（带可复跑命令）或 `Drafts/`，**至少改掉自己一个错误认知**，"
            f"并在简报写证据行 `④触发: <主题> → <产物路径>`。\n"
            f"- 依据：项目早有 ④空闲自学 规矩，但只督员工不律己 —— 老大 2026-09-11 说「我没活了」三次，DSH 三次都只汇报状态。\n"
        )
        if not REMINDER.exists():
            REMINDER.write_text(
                "---\ndate: 2026-09-11\nfrom: DSH\nto: DSH\ntype: 机制\nstatus: ongoing\n---\n\n"
                "# DSH 空闲自学提醒（脚本自动追加）\n" + body,
                encoding="utf-8",
            )
        else:
            with REMINDER.open("a", encoding="utf-8") as f:
                f.write(body)
        print(f"   已追加提醒件：{REMINDER}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
