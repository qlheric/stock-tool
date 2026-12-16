# -*- coding: utf-8 -*-
r"""战报生成器（重建版 · 2026-11-21 老大拍板「重新生成」）。

背景：原主链脚本 `G:\work1\scoreboard\scoreboard.py` 随 `G:\work1` 目录一起消失
（2026-11-11 起战报断更 10 天，failsafe 每天 22:05 报 `can't open file`）。
本脚本是**重建版**，不追求与原 v2.4.19 评分器逐字等价，原则是：
  ① 能取到的真数据一律用真数据，取不到显「—」，**绝不编造**；
  ② 原评分器（六维团队打分 v2.4.19）规则随脚本丢失 ⇒ 团队评分段**明写待恢复**，不伪造成绩；
  ③ 口径尽量复用仓库内唯一真源（`trading_style.py` / `evolution_service.line_progress`），不另造一套。

用法：
  python scripts/scoreboard_rebuild.py                 # 生成今日战报
  python scripts/scoreboard_rebuild.py --date 2026-11-20 --force
  python scripts/scoreboard_rebuild.py --all-missing    # 补生成 11-11~今天缺的战报
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "stock_tool.db"
SCHEDULE_MD = ROOT / "knowledge" / "schedule.md"
OUT_DIR = Path(r"G:\Obsidian\AI_Project_Memory\05-Scoreboard\daily")
CRON_TASKS = Path.home() / ".dsh" / "data" / "cron" / "tasks.json"
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

VERSION = "v2.4.19-rebuild.1"
GENERATOR = "scoreboard_rebuild.py"


def _conn():
    if not DB.exists():
        print(f"❌ 数据库不存在：{DB}")
        raise SystemExit(2)
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


# ───────────────────────── 各段取数 ─────────────────────────
def sec_project_health() -> str:
    """项目健康：解析 schedule.md 的延时工作状态列。"""
    if not SCHEDULE_MD.exists():
        return "## 项目健康（schedule.md）\n\n- `—`（schedule.md 不可读）\n"
    text = SCHEDULE_MD.read_text(encoding="utf-8", errors="replace")
    lines = [l for l in text.splitlines() if l.strip().startswith("|")]
    # 状态词按行计（D1 这类「Phase 0-3 done + Phase 4 pending」混合态两边都计，见脚注）
    done = sum(1 for l in lines if ("**done**" in l or " done**" in l))
    pending = sum(1 for l in lines if "**pending**" in l)
    overdue = 0
    today = date.today().isoformat()
    for line in lines:
        if "**pending**" not in line:
            continue
        m = re.search(r"(20\d{2}-\d{2}-\d{2})", line)
        if m and m.group(1) < today:
            overdue += 1
    return (
        "## 项目健康（schedule.md）\n\n"
        f"- 已完成 {done} · 进行中 {pending} · **里程碑逾期 {overdue}**\n"
        "- 口径（重建版）：按 schedule.md 表格行内的 `**done**` / `**pending**` 状态词计数；"
        "混合态（如「Phase 0-3 done + Phase 4 pending」）两边各计一次。\n"
    )


def sec_automation_health() -> str:
    """自动化健康：dsh-cron 任务按 lastStatus 计数（原版读 timer 台账，本版读 cron tasks.json）。"""
    if not CRON_TASKS.exists():
        return "## 🤖 自动化健康区\n\n- `—`（cron 台账不可读）\n"
    try:
        d = json.loads(CRON_TASKS.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return f"## 🤖 自动化健康区\n\n- `—`（cron 台账解析失败：{exc}）\n"
    tasks = d.get("tasks") if isinstance(d, dict) else d
    if isinstance(tasks, dict):
        tasks = list(tasks.values())
    active = [t for t in tasks if isinstance(t, dict) and t.get("status") == "active"]
    ok = sum(1 for t in active if t.get("lastStatus") == "success")
    bad = [t for t in active if t.get("lastStatus") in ("error", "failed")]
    skipped = [t for t in active if t.get("lastStatus") == "skipped"]
    lines = [
        "## 🤖 自动化健康区",
        "",
        f"- 在役任务 {len(active)}：success {ok} · error {len(bad)} · skipped {len(skipped)}",
    ]
    if bad:
        lines.append("- error 任务：" + "；".join(f"`{t.get('id')}` {str(t.get('title'))[:22]}" for t in bad[:6]))
    if skipped:
        lines.append("- skipped 任务（需看 nextRunAt 是否卡住）：" + "；".join(
            f"`{t.get('id')}` {str(t.get('title'))[:20]}" for t in skipped[:6]))
    lines.append("")
    return "\n".join(lines)


def _effective_date(con, d: str) -> str:
    """报告日若非交易日（或当天数据未落），回落取「≤d 的最近一个有K线的交易日」。

    原战报周末也出（11-07/08 都有），内容用的是前一交易日数据；这里同样处理并显式标注。
    """
    r = con.execute("SELECT MAX(trade_date) FROM kline_daily WHERE trade_date<=?", (d,)).fetchone()
    eff = r[0] if r and r[0] else d
    return str(eff)[:10]


def sec_strategy_signal(d: str, con) -> str:
    """策略信号区：三线（复用 evolution_service.line_progress）+ 情绪四态 + 当日候选/判断事实。"""
    out = ["## 🎯 策略信号区（重建版 · 复用 line_progress 真源）", ""]
    eff = _effective_date(con, d)
    if eff != d:
        out.append(f"> 数据基准日：**{eff}**（报告日 {d} 非交易日或无当日数据，按原战报口径回落前一交易日）")
        out.append("")

    # 三线
    try:
        from app.core.database import SessionLocal
        from app.services.evolution_service import line_progress

        db = SessionLocal()
        try:
            data = line_progress()
        finally:
            db.close()
        rows = data.get("lines") if isinstance(data, dict) else data
        out.append("### 三线达标（口径：实盘记录口径 · strategy_evolution）")
        out.append("")
        out.append("| 线 | 样本 | 胜率 | 盈亏比 | 均收益(裸) | 达标 |")
        out.append("|---|---|---|---|---|---|")
        for r in (rows or []):
            out.append(
                f"| {r.get('label', r.get('line'))} | {r.get('n','—')} | "
                f"{r.get('win_rate','—')}% | {r.get('payoff','—')} | {r.get('avg_ret','—')}% | "
                f"{'✅' if r.get('all_passed') else '❌'} |")
        out.append("")
        out.append("> 口径：`evolution_service.line_progress`（与前端三线仪表盘同源）；样本 <20 视为不足。")
        out.append("")
    except Exception as exc:  # noqa: BLE001
        out.append(f"- 三线：`—`（调用 line_progress 失败：{exc}）")
        out.append("")

    # 情绪
    emo = con.execute(
        "SELECT trade_date, emotion_score, emotion_phase, limit_up_count, limit_down_count, "
        "up_count, down_count FROM emotion_daily WHERE trade_date<=? "
        "ORDER BY trade_date DESC LIMIT 5", (eff,)).fetchall()
    if emo:
        e = emo[0]
        out.append("### 情绪四态（当日 + 近 5 日）")
        out.append("")
        out.append(f"- **今日（{e['trade_date']}）**：{e['emotion_score']} 分 · {e['emotion_phase']}"
                   f"｜涨停 {e['limit_up_count']} / 跌停 {e['limit_down_count']}，"
                   f"上涨 {e['up_count']} / 下跌 {e['down_count']}")
        out.append("- 近 5 日：" + "，".join(
            f"{r['trade_date']} {r['emotion_score']}分({r['emotion_phase']})" for r in emo))
        out.append("")

    # 当日事实（新段：原版没有，重建版补，便于一眼看当天产出了什么）
    wp = con.execute("SELECT rank, name, regime, stop_pct FROM winning_pick WHERE pick_date=? "
                     "ORDER BY rank LIMIT 5", (eff,)).fetchall()
    mj = con.execute("SELECT model, target FROM model_judgment WHERE judge_date=? "
                     "ORDER BY id DESC LIMIT 2", (eff,)).fetchall()
    cnt = {}
    for tbl, col in (("morning_pick", "pick_date"), ("tail_pick", "pick_date"),
                     ("dragon_pick", "pick_date"), ("rebound_watch", "last_check_date")):
        cnt[tbl] = con.execute(f"SELECT COUNT(*) FROM {tbl} WHERE {col}=?", (eff,)).fetchone()[0]

    out.append("### 当日产出事实（重建版新增）")
    out.append("")
    if wp:
        out.append(f"- 必胜候选（{wp[0]['regime']}，止损 {wp[0]['stop_pct']}%）：" +
                   "、".join(f"{r['name']}" for r in wp))
    else:
        out.append("- 必胜候选：`—`（该日无记录）")
    out.append(f"- 早盘宝 {cnt['morning_pick']} 只 · 尾盘宝 {cnt['tail_pick']} 只 · "
               f"微龙 {cnt['dragon_pick']} 只 · A杀观察 {cnt['rebound_watch']} 只")
    if mj:
        for r in mj:
            tgt = (r["target"] or "").strip()
            out.append(f"- 模型判断（{r['model']}）：{tgt[:90] if tgt else '`—`（空）'}")
    else:
        out.append("- 模型判断：`—`（该日无记录）")
    out.append("")
    return "\n".join(out)


def sec_evolution(con) -> str:
    """进化效能区：evolution_round 近 12 轮。"""
    rows = con.execute(
        "SELECT round_no, trade_date, filled_records, skill_stats FROM evolution_round "
        "ORDER BY round_no DESC LIMIT 12").fetchall()
    if not rows:
        return "## 🧬 进化效能区\n\n- `—`（evolution_round 无数据）\n"
    out = ["## 🧬 进化效能区（v2.4.4 · 回放样本 / 技能分布）", "",
           "| 轮次 | 交易日 | 回放样本(累计) | 强化 | 稳定 | 观察 | 淘汰 | 独立 |",
           "|---|---|---|---|---|---|---|---|"]
    prev = None
    for i, r in enumerate(rows):  # rows 已按轮次倒序：rows[0] 最新
        try:
            st = json.loads(r["skill_stats"] or "{}")
        except Exception:  # noqa: BLE001
            st = {}
        sample = r["filled_records"]
        older = rows[i + 1] if i + 1 < len(rows) else None  # 更早一轮（无则「—」）
        inc = "—" if older is None else f"({sample - older['filled_records']:+d})"
        out.append(f"| R{r['round_no']} | {r['trade_date']} | {sample} {inc} | "
                   f"{st.get('强化','—')} | {st.get('稳定','—')} | {st.get('观察','—')} | "
                   f"{st.get('淘汰','—')} | {st.get('独立','—')} |")
        prev = sample
    latest = rows[0]
    try:
        lst = json.loads(latest["skill_stats"] or "{}")
    except Exception:  # noqa: BLE001
        lst = {}
    total = sum(v for v in lst.values() if isinstance(v, int)) or 1
    upgrade = (lst.get("强化", 0) + lst.get("稳定", 0)) / total * 100
    out.append("")
    out.append(f"- **最新轮 R{latest['round_no']}（{latest['trade_date']}）**：升格率 **{upgrade:.1f}%**，"
               f"回放样本 {latest['filled_records']}")
    out.append("")
    return "\n".join(out)


def sec_stage_validity() -> str:
    """阶段有效性标注（2026-11-26 老大拍板「加」）：不改选股、不加闸门，只标注历史胜率。"""
    try:
        from app.services.stage_validity import current_warnings, phase_validity

        ph = current_warnings().get("phase")
        if not ph:
            return ""
        res = phase_validity(ph)
        st = res.get("phase_stats", {}).get(ph, {})
        items = res.get("data", {}).get(ph, [])
        if not items:
            return ""
        lines = ["## 🎯 阶段有效性（只标注 · 不改选股）", ""]
        if st.get("warning"):
            lines.append(f"> ⚠️ **当前阶段「{ph}」**：{st['warning']}")
        else:
            lines.append(f"> 当前阶段「{ph}」：历史全策略平均胜率 {st.get('avg_win_rate')}%、"
                         f"均收益 {st.get('avg_ret')}%")
        lines += ["", "| 策略 | 样本 | 5日胜率 | 5日均收益 | 标注 |", "|---|---|---|---|---|"]
        for x in items[:10]:
            mark = "🔴 警戒" if x.get("verdict") == "警戒" else ("—" if x.get("verdict") == "正常" else "样本不足")
            lines.append(f"| {x.get('label')} | {x.get('n')} | {x.get('win_rate')}% | "
                         f"{x.get('avg_ret')}% | {mark} |")
        lines += ["", f"> 判据：{res.get('verdict_rule')}", ""]
        return "\n".join(lines)
    except Exception as exc:  # noqa: BLE001
        return f"## 🎯 阶段有效性\n\n- `—`（取数失败：{exc}）\n"


def sec_team_placeholder() -> str:
    r"""团队评分卡：老大 2026-11-21 拍板「清除掉」⇒ 永久移除，只留一行历史说明。

    原 v2.4.19 六维评分器规则随旧 `scoreboard.py`（G:\work1）丢失；老大评估三条路后
    选择路③「永久放弃打分，战报只留项目面」，故本段不再占版面，也不再标「待恢复」。
    """
    return (
        "## 团队评分卡（已移除）\n\n"
        "> 2026-11-21 老大拍板：原 v2.4.19 六维评分器随旧脚本丢失，**不重建、永久移除**；\n"
        "> 本战报自此只保留「项目面 + 策略面」事实。历史分数见 `history.json`（只读留档）。\n"
    )


def build(d: str) -> str:
    con = _conn()
    try:
        parts = [
            "---",
            f"date: {d}",
            "type: scoreboard",
            "period: daily",
            f"generator: {GENERATOR}",
            f"version: {VERSION}",
            "rebuild: true",
            "---",
            "",
            f"# stock-tool 团队战报 · DAILY · {d}",
            "",
            f"> 生成：DSH · **重建版 {VERSION}**（原 `scoreboard.py` 已随 `G:\\work1` 消失，"
            "本文件由 `scripts/scoreboard_rebuild.py` 从生产库重建）。",
            "> 原则：**能取到真数据就用真数据，取不到显「—」，团队评分段不编造**。",
            "",
            sec_project_health(),
            sec_automation_health(),
            sec_strategy_signal(d, con),
            sec_stage_validity(),
            sec_evolution(con),
            sec_team_placeholder(),
            "> 生成时刻：" + datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "",
        ]
        return "\n".join(parts)
    finally:
        con.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=date.today().isoformat())
    ap.add_argument("--force", action="store_true", help="已存在也覆盖（默认覆盖；保留参数兼容）")
    ap.add_argument("--all-missing", action="store_true", help="补生成 2026-11-11~今天缺的战报")
    ap.add_argument("--out-dir", default=str(OUT_DIR))
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    targets: list[str] = []
    if args.all_missing:
        start = date(2026, 11, 11)
        end = date.today()
        cur = start
        while cur <= end:
            targets.append(cur.isoformat())  # 原战报每日都出（含周末，用前一交易日数据）
            cur = date.fromordinal(cur.toordinal() + 1)
    else:
        targets = [args.date]

    wrote = 0
    for d in targets:
        out = out_dir / f"score-{d.replace('-', '')}.md"
        if out.exists() and not args.force and not args.all_missing:
            print(f"[skip] 已存在：{out.name}（要覆盖加 --force）")
            continue
        text = build(d)
        out.write_text(text, encoding="utf-8", newline="")
        wrote += 1
        print(f"[wrote] {out} ({out.stat().st_size} B)")
    print(f"[done] 生成 {wrote} 份")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
