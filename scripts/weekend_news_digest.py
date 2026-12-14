# -*- coding: utf-8 -*-
"""周末新闻总结（每周日 21:00 · 纯本地规则汇总，不耗 AI 额度）。

背景（2026-11-08 老大拍板）：
- **一周一份、周日晚上出**（周六出会漏掉周日消息；这份东西的用处是给周一开盘做输入）。
- 交易日已有 21:00 复盘 + 22:00 战报 + 21:50 监听三件，周末再加日报＝刷屏，故只出周报。
- 纯本地：只读 `news_flash`（快讯）+ 库内市场上下文，按关键词分组成 5–7 条主线，
  不做模型总结（零额度）。产物落 vault，并推一条 PushPlus 摘要。

用法：
  python scripts/weekend_news_digest.py            # 正常跑（写文件 + 推送）
  python scripts/weekend_news_digest.py --dry      # 只打印，不写文件不推送
  python scripts/weekend_news_digest.py --date 20261108   # 指定锚点日（默认今天）
"""
from __future__ import annotations

import argparse
import os
import re
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "stock_tool.db"
OUT_DIR = Path(r"G:\Obsidian\AI_Project_Memory\05-Scoreboard\weekend")

sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# 主线分组：顺序即展示顺序；(组名, 关键词)
GROUPS: list[tuple[str, tuple[str, ...]]] = [
    ("政策 / 资金面", ("五部门", "政策", "举措", "部署", "规划", "会议", "证监会", "央行", "财政部",
                   "发改委", "国务院", "国资委", "编制方案", "入市", "增量资金", "公募", "外资投行",
                   "存单", "降准", "降息", "利率")),
    ("AI / 算力 / 半导体", ("AI", "人工智能", "算力", "芯片", "GPU", "半导体", "大模型", "数据中心",
                        "OpenAI", "英伟达", "微软", "谷歌", "Alphabet", "台积电", "存储", "光模块")),
    ("机器人 / 具身智能 / 低空", ("机器人", "具身", "无人机", "低空", "eVTOL", "智舱", "自动驾驶")),
    ("贵金属 / 大宗 / 能源", ("黄金", "金价", "白银", "铜", "锡", "锂", "原油", "油价", "煤炭",
                          "天然气", "猪价", "氢氧化锂", "稀土", "OPEC")),
    ("海外宏观 / 地缘", ("非农", "美联储", "加息", "降息", "通胀", "日本央行", "欧洲央行", "伊朗",
                     "俄乌", "霍尔木兹", "关税", "欧盟", "选举", "IMF", "评级")),
    ("公司 / 产业事件", ("中标", "签约", "订单", "回购", "增持", "举牌", "立案", "业绩预告",
                     "停产", "收购", "股权", "IPO", "融资")),
]

SUPPLEMENT = "其他要闻"  # 未命中任何组的 important 快讯兜底


def _weekend_window(anchor: date) -> tuple[str, str]:
    """返回本周末窗口 [周六 00:00, 锚点日次日 00:00) 的 ISO 字符串。"""
    # 锚点日所在周的周六（weekday: 周一=0 … 周六=5）
    offset = (anchor.weekday() - 5) % 7
    saturday = anchor - timedelta(days=offset)
    start = datetime(saturday.year, saturday.month, saturday.day)
    end = datetime(anchor.year, anchor.month, anchor.day) + timedelta(days=1)
    return start.strftime("%Y-%m-%d %H:%M:%S"), end.strftime("%Y-%m-%d %H:%M:%S")


# 归类优先级：先认海外宏观（含「央行/利率」这类词会被政策组抢走），再按展示顺序
_PRIORITY = ("海外宏观 / 地缘", "政策 / 资金面", "AI / 算力 / 半导体",
             "机器人 / 具身智能 / 低空", "贵金属 / 大宗 / 能源", "公司 / 产业事件")


def _classify(title: str) -> str | None:
    by_name = dict(GROUPS)
    for name in _PRIORITY:
        keys = by_name.get(name, ())
        if any(k in title for k in keys):
            return name
    return None


def _load_news(start: str, end: str) -> list[tuple]:
    if not DB.exists():
        # stderr 口径（2026-11-09 修）：原 `raise SystemExit(字符串)` 会把消息写到 stderr，
        # 触发 stderr 编码口径门 RED（scripts/dsh_stderr_caliber_gate.py 实测命中 L77）。
        # 改成先 print 到 stdout、再带数字退出码。
        print(f"❌ 数据库不存在：{DB}")
        raise SystemExit(2)
    con = sqlite3.connect(str(DB))
    try:
        cur = con.cursor()
        rows = cur.execute(
            "SELECT publish_time, title, IFNULL(sector,''), IFNULL(direction,''), "
            "IFNULL(important,0), IFNULL(score,0) FROM news_flash "
            "WHERE publish_time >= ? AND publish_time < ? "
            "ORDER BY IFNULL(important,0) DESC, IFNULL(score,0) DESC, publish_time DESC",
            (start, end),
        ).fetchall()
        return rows
    finally:
        con.close()


def _market_context() -> dict:
    """库内市场上下文（非交易日：各表停在最后交易日）。"""
    out: dict = {}
    con = sqlite3.connect(str(DB))
    try:
        cur = con.cursor()
        r = cur.execute("SELECT trade_date, emotion_score, emotion_phase FROM emotion_daily "
                        "ORDER BY trade_date DESC LIMIT 1").fetchone()
        out["情绪"] = r if r else None
        r = cur.execute("SELECT pick_date, regime, stop_pct, position_cap FROM winning_pick "
                        "ORDER BY pick_date DESC, rank ASC LIMIT 1").fetchone()
        out["最新候选锚点"] = r if r else None
        names = cur.execute(
            "SELECT rank, name FROM winning_pick WHERE pick_date="
            "(SELECT MAX(pick_date) FROM winning_pick) ORDER BY rank"
        ).fetchall()
        out["候选"] = names
        return out
    finally:
        con.close()


def build(anchor: date) -> tuple[str, dict]:
    start, end = _weekend_window(anchor)
    rows = _load_news(start, end)
    ctx = _market_context()

    buckets: dict[str, list[tuple]] = {name: [] for name, _ in GROUPS}
    buckets[SUPPLEMENT] = []
    seen: set[str] = set()
    for pub, title, sector, direction, important, score in rows:
        key = re.sub(r"\s+", "", title)[:40]
        if key in seen:
            continue
        seen.add(key)
        group = _classify(title)
        if group is None:
            if not important:
                continue
            group = SUPPLEMENT
        buckets[group].append((pub, title, sector, direction, important, score))

    lines: list[str] = []
    lines.append(f"# 周末新闻总结 · {anchor.isoformat()}")
    lines.append("")
    lines.append(f"- 覆盖窗口：{start} → {end}（周六 00:00 起，含周日全天）")
    lines.append(f"- 快讯总数：{len(rows)} 条（去重后 {len(seen)}）")
    lines.append("- 生成方式：纯本地关键词分组（零 AI 额度），非模型总结")
    lines.append("")

    lines.append("## 市场上下文（非交易日，数据停在最后交易日）")
    e = ctx.get("情绪")
    if e:
        lines.append(f"- 情绪：{e[0]} {e[1]} 分 · {e[2]}")
    w = ctx.get("最新候选锚点")
    if w:
        lines.append(f"- 最新候选锚点：{w[0]} · regime={w[1]} · stop={w[2]}% · 单票上限={w[3]}%")
    cands = ctx.get("候选") or []
    if cands:
        lines.append("- 候选：" + "、".join(f"{n}" for _, n in cands))
    lines.append("")

    lines.append("## 主线")
    total_shown = 0
    for name, _ in GROUPS:
        items = buckets[name][:6]
        if not items:
            continue
        lines.append("")
        lines.append(f"### {name}（{len(buckets[name])} 条）")
        for pub, title, sector, direction, important, score in items:
            tag = "🔴" if important else "·"
            lines.append(f"- {tag} `{pub[5:16]}` {title.strip()}")
            total_shown += 1
    sup = buckets[SUPPLEMENT][:5]
    if sup:
        lines.append("")
        lines.append(f"### {SUPPLEMENT}（{len(buckets[SUPPLEMENT])} 条）")
        for pub, title, *_ in sup:
            lines.append(f"- 🔴 `{pub[5:16]}` {title.strip()}")
            total_shown += 1

    lines.append("")
    lines.append("## 周一开盘前要盯的")
    lines.append("- 竞价能否修复（情绪分与昨日冰点相比）")
    lines.append("- 候选 regime 是否仍为冰点（ice_only 闸门＝冰点空仓，候选只看不追）")
    lines.append("- 周末消息落在哪些板块：看是否出现「政策/算力」方向的高开放量")
    lines.append("")
    lines.append(f"*weekend_news_digest · {datetime.now().strftime('%Y-%m-%d %H:%M')} · 本地生成*")
    return "\n".join(lines), {"rows": len(rows), "shown": total_shown, "start": start, "end": end}


def push_summary(text: str, anchor: date) -> bool:
    """推一条 PushPlus 摘要（取『主线』段落前若干行）。"""
    try:
        from app.services.push_service import push_message  # 惰性导入，--dry 不碰
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ push_service 不可用：{exc}")
        return False
    digest = [f"周末新闻总结 {anchor.isoformat()}", ""]
    for line in text.splitlines():
        if line.startswith("### ") or (line.startswith("- ") and "`" in line):
            digest.append(line)
        if len(digest) >= 22:
            break
    digest.append("")
    digest.append("全文：05-Scoreboard/weekend/")
    try:
        push_message("周末新闻总结", "\n".join(digest))
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ 推送失败：{exc}")
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=date.today().isoformat(), help="锚点日 YYYY-MM-DD")
    ap.add_argument("--dry", action="store_true", help="只打印，不写文件不推送")
    args = ap.parse_args()

    anchor = datetime.strptime(args.date, "%Y-%m-%d").date()
    text, meta = build(anchor)

    print(text)
    print(f"\n[meta] {meta}")

    if args.dry:
        return 0

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"weekend-news-{anchor.strftime('%Y%m%d')}.md"
    out.write_text(text, encoding="utf-8")
    print(f"[wrote] {out} ({out.stat().st_size} bytes)")

    pushed = push_summary(text, anchor)
    print(f"[push] {'ok' if pushed else 'skipped/failed'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
