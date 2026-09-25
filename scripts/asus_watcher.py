# -*- coding: utf-8 -*-
"""华硕全家桶被动观察哨兵（派单 20260909-1520 第一步，2026-09-10 交付）。

背景
----
8765 死亡循环已归案为华硕 PersonalStorage 组件（已删除）。剩余 12 个华硕组件
仍周期性重启，可能再触发 uvicorn(8765) 优雅关闭。本脚本「被动观察」：只记录
时间线，不卸载/不停止任何组件、不 kill 任何进程。

监控内容
--------
1. uvicorn(8765) 生命周期：解析 watchdog.log（GBK，含 uvicorn 启停 + watchdog
   拉起事件）与 sys-*.log（UTF-8，含「应用启动完成 / 应用关闭」事件），提取启停
   时间戳。
2. 12 个华硕进程启停：用 Windows 自带 tasklist 周期轮询 PID / 出现 / 消失。

产出
----
- logs/asus_watch_timeline.log  每行「时间戳 | 事件类型 | 详情」（UTF-8）
- logs/asus_watch_state.json    各日志已读字节偏移 + 上轮华硕 PID 快照

用法（零第三方依赖，只用系统 python）
------------------------------------
# 自检 / 单次轮询（跑一次，适合 Windows 计划任务周期托管）
python -X utf8 scripts/asus_watcher.py --once

# 常驻 48h（循环轮询，默认每 30 秒；Ctrl+C 退出）
python -X utf8 scripts/asus_watcher.py --loop 30

# 只读回放历史，打印最近 N 条生命周期事件（不推进偏移，供 DSH 事后相关性分析）
python -X utf8 scripts/asus_watcher.py --backfill 20

# 正式启动 48h 观察前，删除 logs/asus_watch_state.json（首次运行会自动在
# 当前时刻建基线：日志偏移置 EOF、记录 12 组件当前 PID），确保从启动点前向观察。

事后分析
--------
把 asus_watch_timeline.log 按时间排序，找 UVICORN_DOWN / UVICORN_EXIT /
WATCHDOG_PULLUP 前后 ±1~2 分钟内的 ASUS_UP / ASUS_PID_CHANGE，即可锁定「哪个
组件重启与 uvicorn 死亡同现」。铁律：只读，卸载等报告后由 DSH 决策。
"""
import argparse
import csv
import glob
import json
import os
import re
import subprocess
import sys
import time

LOGS = r"G:\workagent1\stock-tool\logs"
WATCHDOG_LOG = os.path.join(LOGS, "watchdog.log")
TIMELINE = os.path.join(LOGS, "asus_watch_timeline.log")
STATE = os.path.join(LOGS, "asus_watch_state.json")

# 12 个待观察华硕组件（进程镜像名 = 名称 + ".exe"）
ASUS_NAMES = [
    "AsusAppService", "AsusDialPadService", "AsusOptimization",
    "AsusOptimizationStartupTask", "AsusProArtHost", "AsusProArtService",
    "AsusProArtUpdateService", "AsusSoftwareManager",
    "AsusSoftwareManagerAgent", "AsusSwitch", "AsusSystemAnalysis",
    "AsusSystemDiagnosis",
]
ASUS_EXES = {n.lower() + ".exe" for n in ASUS_NAMES}

# 时间戳正则：匹配 "2026-09-08 21:48:36" 或带毫秒 "2026-09-08 21:48:38,330"
TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")
# uvicorn 裸行（无自带时间戳）里的 PID，靠相邻时间戳行回填时间
STARTED_RE = re.compile(r"Started server process \[(\d+)\]")
FINISHED_RE = re.compile(r"Finished server process \[(\d+)\]")

# 增量读日志时向前多读 8KB，用于给「跨块边界的裸 uvicorn 行」补 last_ts
LOOKBACK = 8192


# --------------------------------------------------------------------------
# 时间线落盘
# --------------------------------------------------------------------------
def emit(ts: str, etype: str, detail: str) -> str:
    """追加一行时间线到 UTF-8 文件，并返回该行（供控制台回显）。"""
    line = f"{ts or '?'} | {etype} | {detail}"
    with open(TIMELINE, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    return line


# --------------------------------------------------------------------------
# 日志解析
# --------------------------------------------------------------------------
def parse_line(line: str, last_ts, source: str = ""):
    """解析单行日志，返回 (事件列表, 新的 last_ts)。

    事件为 (ts, etype, detail)。last_ts 采用「最近一条时间戳行」启发式：
    裸 uvicorn 行（Started/Finished server process）本身无时间戳，用其上方
    最近的日志时间戳近似（误差 < 1s，对观察窗足够）。
    source 用于给 UVICORN_UP/DOWN 打来源标记（watchdog.log 为 8765 控制台，
    sys-*.log 可能混入 8766 测试实例事件，靠 db=test/prod 区分）。
    """
    line = line.strip()
    if not line:
        return [], last_ts
    evs = []
    m = TS_RE.match(line)
    if m:
        last_ts = m.group(1)

    if "[watchdog]" in line:
        if "port 8765 down" in line:
            evs.append((last_ts, "WATCHDOG_PULLUP", "port 8765 down -> watchdog 拉起 uvicorn"))
        elif "stale" in line and "restarting" in line:
            evs.append((last_ts, "WATCHDOG_STALL", line))

    m2 = STARTED_RE.search(line)
    if m2:
        evs.append((last_ts, "UVICORN_START", "pid=" + m2.group(1)))
    m3 = FINISHED_RE.search(line)
    if m3:
        evs.append((last_ts, "UVICORN_EXIT", "pid=" + m3.group(1)))

    if "应用启动完成" in line:
        kind = "test" if "_test.db" in line else "prod"
        evs.append((last_ts, "UVICORN_UP", f"source={source} db={kind}"))
    elif "应用关闭" in line:
        evs.append((last_ts, "UVICORN_DOWN", f"source={source} graceful"))
    return evs, last_ts


def parse_text(text: str, source: str = ""):
    """解析整段日志文本，返回按 (ts, etype) 去重后的有序事件列表。"""
    evs, last_ts = [], None
    for line in text.split("\n"):
        cur, last_ts = parse_line(line, last_ts, source)
        evs.extend(cur)
    # watchdog.log(GBK) 与 sys-*.log(UTF-8) 会重复出现「应用启动完成/应用关闭」，
    # 按 (ts, etype) 去重（同一日志记录在两文件里秒级时间戳一致）。
    seen, out = set(), []
    for ts, etype, detail in evs:
        if (ts, etype) in seen:
            continue
        seen.add((ts, etype))
        out.append((ts, etype, detail))
    return out


def iter_lines_with_offset(raw: bytes, base: int, encoding: str):
    """按行切分原始字节，yield (行首字节偏移, 解码后的行)。"""
    pos = base
    for line_bytes in raw.split(b"\n"):
        yield pos, line_bytes.decode(encoding, errors="replace")
        pos += len(line_bytes) + 1


def read_new_events(path: str, encoding: str, offset: int, source: str = ""):
    """增量读日志：返回 (新偏移, 事件列表)。只看 offset 之后的新行。"""
    if not os.path.exists(path):
        return offset, []
    size = os.path.getsize(path)
    if size == offset:
        return offset, []
    if size < offset:
        # 文件被轮转/截断，从 0 重扫，避免漏事件
        offset = 0
    start = max(0, offset - LOOKBACK)
    with open(path, "rb") as f:
        f.seek(start)
        raw = f.read()
    if start == 0 and raw[:3] == b"\xef\xbb\xbf":
        raw = raw[3:]
    evs, last_ts = [], None
    for pos, line in iter_lines_with_offset(raw, start, encoding):
        if pos < offset:
            # 回看区：只推进 last_ts，不产出事件
            m = TS_RE.match(line)
            if m:
                last_ts = m.group(1)
            continue
        cur, last_ts = parse_line(line, last_ts, source)
        evs.extend(cur)
    return size, evs


def active_sys_log():
    """当前活动的 sys-*.log（按文件名字典序最大 = 日期最新）。"""
    files = glob.glob(os.path.join(LOGS, "sys-*.log"))
    return max(files) if files else None


# --------------------------------------------------------------------------
# 华硕进程轮询
# --------------------------------------------------------------------------
def poll_asus():
    """tasklist 一次快照，返回 {进程名小写: [pid, ...]}，只含 12 个名单内进程。"""
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True, creationflags=flags).stdout
    result = {}
    for row in csv.reader(out.splitlines()):
        if not row:
            continue
        img = row[0].strip('"').lower()
        if img in ASUS_EXES:
            result.setdefault(img, []).append(int(row[1]))
    return result


def diff_asus(prev: dict, cur: dict):
    """对比前后两次快照，产出 (etype, detail) 事件列表。

    prev 为空 => 首次基线，只产出一条 ASUS_BASELINE。
    """
    events = []
    if not prev:
        detail = "; ".join(f"{k}={','.join(map(str, v))}" for k, v in sorted(cur.items())) or "全部未运行"
        events.append(("ASUS_BASELINE", detail))
        return events
    for name in sorted(set(prev) | set(cur)):
        p, c = sorted(prev.get(name, [])), sorted(cur.get(name, []))
        if not p and c:
            events.append(("ASUS_UP", f"{name} pid={','.join(map(str, c))}"))
        elif p and not c:
            events.append(("ASUS_DOWN", f"{name} was pid={','.join(map(str, p))}"))
        elif p != c:
            events.append(("ASUS_PID_CHANGE",
                           f"{name} {','.join(map(str, p))} -> {','.join(map(str, c))}"))
    return events


# --------------------------------------------------------------------------
# 状态持久化
# --------------------------------------------------------------------------
def load_state():
    if os.path.exists(STATE):
        try:
            with open(STATE, encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return {"offsets": {}, "asus_pids": {}}


def save_state(state):
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def init_offset(state, key, path):
    """首次见到某日志时，偏移置为当前 EOF（跳过历史，只做前向观察）。"""
    if key not in state["offsets"]:
        state["offsets"][key] = os.path.getsize(path) if os.path.exists(path) else 0


# --------------------------------------------------------------------------
# 单次轮询
# --------------------------------------------------------------------------
def poll_once(state, backfill=False):
    """一轮观察：扫日志新增事件 + 华硕进程快照，返回本轮产出的 (ts,etype,detail) 列表。"""
    events = []

    if backfill:
        # 只读回放：不碰 state，全量扫 watchdog.log（含全部历史生命周期事件）
        with open(WATCHDOG_LOG, "rb") as f:
            raw = f.read()
        text = raw.decode("gbk", errors="replace")
        return parse_text(text, source="watchdog")

    # 前向观察：watchdog.log（GBK，8765 控制台全量）+ 活动 sys-*.log（UTF-8，时间戳事件）
    init_offset(state, "watchdog.log", WATCHDOG_LOG)
    off = state["offsets"]["watchdog.log"]
    new_off, evs = read_new_events(WATCHDOG_LOG, "gbk", off, source="watchdog")
    state["offsets"]["watchdog.log"] = new_off
    events.extend((ts, e, d) for ts, e, d in evs)

    syslog = active_sys_log()
    if syslog:
        key = os.path.basename(syslog)
        init_offset(state, key, syslog)
        off = state["offsets"][key]
        new_off, evs = read_new_events(syslog, "utf-8", off, source="sys")
        state["offsets"][key] = new_off
        events.extend((ts, e, d) for ts, e, d in evs)

    # 去重（watchdog 与 sys 双源会重复 UVICORN_UP/DOWN）
    seen, deduped = set(), []
    for ts, etype, detail in events:
        if (ts, etype) in seen:
            continue
        seen.add((ts, etype))
        deduped.append((ts, etype, detail))
    events = deduped

    # 华硕进程快照对比
    cur = poll_asus()
    prev = state.get("asus_pids", {})
    for etype, detail in diff_asus(prev, cur):
        events.append((time.strftime("%Y-%m-%d %H:%M:%S"), etype, detail))
    state["asus_pids"] = cur
    return events


# --------------------------------------------------------------------------
# 入口
# --------------------------------------------------------------------------
def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

    ap = argparse.ArgumentParser(description="华硕全家桶被动观察哨兵")
    ap.add_argument("--once", action="store_true", help="单次轮询后退出（计划任务托管用）")
    ap.add_argument("--loop", type=int, metavar="SEC", help="常驻循环轮询，SEC 为间隔秒数")
    ap.add_argument("--runs", type=int, default=0, metavar="N", help="--loop 下最多轮询 N 次（0=无限）")
    ap.add_argument("--backfill", nargs="?", const=20, type=int, metavar="N",
                    help="只读回放历史，打印最近 N 条生命周期事件（默认 20），不推进偏移")
    args = ap.parse_args()

    if args.backfill is not None:
        # 只读：只打印不落盘，避免污染前向观察的 timeline 文件
        events = poll_once(None, backfill=True)
        for ts, etype, detail in events[-args.backfill:]:
            print(f"{ts or '?'} | {etype} | {detail}")
        print(f"[backfill] 共解析出 {len(events)} 条生命周期事件，展示最近 {args.backfill} 条")
        return 0

    state = load_state()
    started = emit(time.strftime("%Y-%m-%d %H:%M:%S"), "WATCHER_START",
                   f"pid={os.getpid()} mode={'loop' if args.loop else 'once'}")
    print(started)

    runs = 0
    while True:
        for ts, etype, detail in poll_once(state):
            print(emit(ts, etype, detail))
        save_state(state)
        runs += 1
        if args.once or (args.loop and args.runs and runs >= args.runs):
            break
        if args.loop:
            time.sleep(args.loop)
        else:
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
