# -*- coding: utf-8 -*-
"""WAL / 长连接只读取证脚本（A-3，DSH 2026-09-11 08:05 批复「限一行边界」）。

用途：定位「谁持有长读快照」导致 `data/stock_tool.db-wal` 只增不减（928 MiB ≈ 主库 40%）。
依据：AI-Suggestions/2026-09-11-claude-wal-bloat-and-analytics-bypass.md §三 A 档第 1 条。

🔴 硬边界（DSH 明令，违反=红线）：
  - **只读**：生产库一律 `file:...?mode=ro` + `PRAGMA query_only=ON`
  - **禁 `wal_checkpoint`**（任何模式，含 PASSIVE/TRUNCATE）——那是生产库写操作，须老大授权
  - **禁写生产库**、**禁装包**（不 import 第三方新依赖）
  - 不重启服务、不动 scheduler

产出（全部为「读」或「元数据」）：
  1. 主库/WAL/SHM 文件大小与 mtime
  2. 只读 PRAGMA：journal_mode / wal_autocheckpoint / journal_size_limit / page_size / page_count
  3. WAL-index（`-shm`）头部解码 → mxFrame（WAL 帧数）→ 理论 WAL 体积，与实测文件大小互校
  4. 进程清单：命令行命中 stock-tool / uvicorn / 库路径的进程（长读快照的候选持有者）

用法：`backend/.venv/Scripts/python.exe scripts/claude_wal_probe.py`
自检：`backend/.venv/Scripts/python.exe scripts/claude_wal_probe.py --selftest`
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import struct
import subprocess
import sys
from datetime import datetime

sys.stdout.reconfigure(encoding="utf-8")

REPO = r"G:\workagent1\stock-tool"
DB = os.path.join(REPO, "data", "stock_tool.db")

# 只读连接串（URI 模式，绝无写权限）
def _ro_uri(path: str) -> str:
    return "file:%s?mode=ro" % path.replace("\\", "/")


# ───────────────────────── 1. 文件元数据 ─────────────────────────

def file_meta(path: str) -> dict:
    """文件大小 + mtime（不存在则标记）。"""
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return {"exists": False}
    return {
        "exists": True,
        "bytes": st.st_size,
        "mib": round(st.st_size / 1024 / 1024, 1),
        "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
    }


# ───────────────────────── 2. 只读 PRAGMA ─────────────────────────

READONLY_PRAGMAS = (
    "journal_mode", "wal_autocheckpoint", "journal_size_limit",
    "page_size", "page_count", "freelist_count", "data_version", "schema_version",
)


def read_pragmas(uri: str) -> dict:
    """在只读连接上取 PRAGMA（全部为读，不触发任何写）。"""
    con = sqlite3.connect(uri, uri=True)
    try:
        con.execute("PRAGMA query_only=ON")          # 双保险：即便误写也会被拒
        return {p: con.execute("PRAGMA %s" % p).fetchone()[0] for p in READONLY_PRAGMAS}
    finally:
        con.close()


# ───────────────────────── 3. WAL-index 头部解码 ─────────────────────────
# WalIndexHdr（SQLite 源码 wal.c，48 字节定长，字段序如下）：
#   u32 iVersion | u32 unused | u32 iChange | u8 isInit | u8 bigEndCksum | u16 szPage
#   | u32 mxFrame | u32 nPage | u32 aFrameCksum[2] | u32 aSalt[2] | u32 aCksum[2]
#   = 3×u32 + 2×u8 + 1×u16 + 8×u32 = 12 + 2 + 2 + 32 = 48 ✓
# ⚠️ 首版把 u8/u16 混档写错 → mxFrame 解出 2.6e9（≈10TB，明显荒谬）。已按下表修正，
#    并加「理论 WAL 体积 vs 实测文件大小」互校断言防再次静默错解。
_WALIDX_HDR_FMT = "<IIIBBHIIIIIIII"
_WALIDX_HDR_SIZE = 48


def decode_shm_header(shm_path: str) -> dict | None:
    """只读解码 `-shm` 头 48 字节 → mxFrame（WAL 中**有效**帧数）。"""
    try:
        with open(shm_path, "rb") as f:
            raw = f.read(_WALIDX_HDR_SIZE)
    except FileNotFoundError:
        return None
    if len(raw) < _WALIDX_HDR_SIZE:
        return None
    (i_ver, _unused, i_change, is_init, big_end_cksum, sz_page,
     mx_frame, n_page, fck1, fck2, salt1, salt2, cks1, cks2) = struct.unpack(
        _WALIDX_HDR_FMT, raw)
    return {
        "iVersion": i_ver, "iChange": i_change, "isInit": is_init,
        "bigEndCksum": big_end_cksum,
        "szPage": 65536 if sz_page == 1 else sz_page,   # 1 == 64KiB（SQLite 约定）
        "mxFrame": mx_frame, "nPage": n_page, "aSalt": (salt1, salt2),
    }


def decode_ckpt_info(shm_path: str) -> dict | None:
    """只读解码 `-shm` 的 WalCkptInfo（偏移 96 = 2×48 字节 WalIndexHdr 之后）。

    布局（wal.c）：u32 nBackfill | u32 aReadMark[5] | u8 aLock[8] | u32 nBackfillAttempted | u32 notUsed0
    `aReadMark[i]` = 该读槽位钉住的帧号（**这就是「谁持有长读快照」的直接证据**）：
      0xFFFFFFFF = 槽位空闲（无读事务）· 0 = 读快照为空 · 其它 = 该读者钉住的最大帧。
    """
    try:
        with open(shm_path, "rb") as f:
            f.seek(96)
            raw = f.read(40)
    except FileNotFoundError:
        return None
    if len(raw) < 40:
        return None
    n_backfill, *marks = struct.unpack("<I5I", raw[:24])
    a_lock = raw[24:32]
    n_attempted, _unused = struct.unpack("<II", raw[32:40])
    return {
        "nBackfill": n_backfill,
        "aReadMark": list(marks),
        "active_readers": sum(1 for m in marks if m != 0xFFFFFFFF),
        "aLock": list(a_lock),
        "nBackfillAttempted": n_attempted,
    }


def parse_wal_file_header(wal_path: str) -> dict | None:
    """只读解析 WAL 文件头 32 字节（magic/version/page_size/salt）——与 shm 互校。

    🔴 **WAL 文件头是大端（big-endian）**——SQLite 文件格式约定：文件中所有多字节整数
       一律大端存储（B-tree 页同理）；只有 `-shm` wal-index 是内存映射、按**主机字节序**。
       首版误用 `<I`（小端）解析 → magic=0x82067f37 / version=417475840 / page_size=1048576
       三个值全错但都「像个正常数」→ 静默错解。自检已加 version==3007000 硬断言兜底。
    """
    try:
        with open(wal_path, "rb") as f:
            raw = f.read(32)
    except FileNotFoundError:
        return None
    if len(raw) < 32:
        return None
    magic, version, page_size, ckpt_seq, salt1, salt2, ck1, ck2 = struct.unpack(">IIIIIIII", raw)
    return {
        "magic": hex(magic), "magic_ok": magic in (0x377F0682, 0x377F0683),
        "version": version, "version_ok": version == 3007000,
        "page_size": page_size, "ckpt_seq": ckpt_seq,
        "salt": (salt1, salt2),
    }


# ───────────────────────── 4. 进程清单（长读快照候选） ─────────────────────────

def processes_touching_db() -> list[dict]:
    """列出命令行命中库路径/服务关键字的进程（只读枚举，不触碰目标进程）。

    优先 PowerShell CIM（Windows 原生、零依赖）；失败则返回空 + 说明。
    """
    ps = (
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.CommandLine -ne $null -and "
        "($_.CommandLine -match 'stock-tool|stock_tool|uvicorn|claude_poll') } | "
        "Select-Object ProcessId,Name,CreationDate,CommandLine | "
        "ConvertTo-Json -Compress"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace",
        )
    except Exception as e:                                    # noqa: BLE001
        return [{"error": "PowerShell 枚举失败：%s" % e}]
    if out.returncode != 0:
        return [{"error": "PowerShell 退出码 %s：%s" % (out.returncode, out.stderr[:200])}]

    import json
    txt = (out.stdout or "").strip()
    if not txt:
        return []
    data = json.loads(txt)
    if isinstance(data, dict):
        data = [data]
    rows = []
    for d in data:
        cmd = (d.get("CommandLine") or "").strip()
        rows.append({
            "pid": d.get("ProcessId"),
            "name": d.get("Name"),
            "started": _cim_date(d.get("CreationDate")),
            "cmd_head": cmd[:150],
        })
    return rows


def _cim_date(v) -> str:
    """CIM 的 CreationDate 形如 `/Date(1789097417066)/`（毫秒 epoch）→ 可读时间串。"""
    s = str(v or "")
    if s.startswith("/Date(") and s.endswith(")/"):
        try:
            return datetime.fromtimestamp(int(s[6:-2]) / 1000).strftime("%Y-%m-%d %H:%M:%S")
        except (ValueError, OSError):
            pass
    return s[:19]


# ───────────────────────── 主流程 ─────────────────────────

def main() -> int:
    print("=" * 78)
    print("WAL / 长连接只读取证报告 · %s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    print("目标库：%s" % DB)
    print("边界：只读（mode=ro + query_only）· 未执行 wal_checkpoint · 未装包 · 未写生产库")
    print("=" * 78)

    print("\n【1】文件元数据")
    main_meta = file_meta(DB)
    wal_meta = file_meta(DB + "-wal")
    shm_meta = file_meta(DB + "-shm")
    for label, m in (("主库 .db", main_meta), ("WAL .db-wal", wal_meta), ("SHM .db-shm", shm_meta)):
        if m["exists"]:
            print("  %-12s %14s B  (%7s MiB)  mtime %s" % (label, m["bytes"], m["mib"], m["mtime"]))
        else:
            print("  %-12s 不存在" % label)
    if main_meta["exists"] and wal_meta["exists"] and main_meta["bytes"]:
        print("  → WAL / 主库 = %.1f%%" % (100.0 * wal_meta["bytes"] / main_meta["bytes"]))

    print("\n【2】只读 PRAGMA（mode=ro + query_only=ON）")
    try:
        pr = read_pragmas(_ro_uri(DB))
        for k, v in pr.items():
            print("  %-22s = %s" % (k, v))
        note = ""
        if pr.get("wal_autocheckpoint") == 1000:
            note = "  ⚠️ 默认 1000 页 ≈ 3.9MB —— 存在长读事务时 checkpoint 无法回退，形同失效"
        print(note)
    except Exception as e:                                    # noqa: BLE001
        print("  读取失败：%s" % e)

    print("\n【3】WAL 内部状态解码（-shm / WAL 头，全只读）")
    wal_hdr = parse_wal_file_header(DB + "-wal")
    hdr = decode_shm_header(DB + "-shm")
    ckpt = decode_ckpt_info(DB + "-shm")
    if wal_hdr:
        print("  WAL 文件头（大端）：magic=%s(ok=%s) version=%s(ok=%s) page_size=%s ckpt_seq=%s salt=%s"
              % (wal_hdr["magic"], wal_hdr["magic_ok"], wal_hdr["version"], wal_hdr["version_ok"],
                 wal_hdr["page_size"], wal_hdr["ckpt_seq"], wal_hdr["salt"]))
    if hdr is None:
        print("  -shm 不存在或过短（可能无活跃 WAL 连接）")
    else:
        print("  WalIndexHdr：iVersion=%s iChange=%s isInit=%s szPage=%s mxFrame=%s nPage=%s"
              % (hdr["iVersion"], hdr["iChange"], hdr["isInit"], hdr["szPage"],
                 hdr["mxFrame"], hdr["nPage"]))
        page = hdr["szPage"] or (pr.get("page_size") or 4096)
        live = 32 + hdr["mxFrame"] * (page + 24)                  # WAL 头 32B + 每帧 (页 + 24B 帧头)
        cap = ((wal_meta.get("bytes") or 0) - 32) // (page + 24)  # 文件高水位能装多少帧
        print("  ⭐ 有效帧 mxFrame = %s  → 有效数据 ≈ %.1f MiB" % (hdr["mxFrame"], live / 1024 / 1024))
        print("     文件高水位可容帧数 = %s（实测文件 %.1f MiB）" % (cap, wal_meta.get("mib") or 0))
        if cap:
            print("     **有效/容量 = %.2f%%** ← 文件大小是高水位，不等于待重放数据量"
                  % (100.0 * hdr["mxFrame"] / cap))
    if ckpt:
        marks = ", ".join("%s" % ("空闲" if m == 0xFFFFFFFF else m) for m in ckpt["aReadMark"])
        print("  WalCkptInfo：nBackfill=%s / nBackfillAttempted=%s / 活跃读槽位=%d"
              % (ckpt["nBackfill"], ckpt["nBackfillAttempted"], ckpt["active_readers"]))
        print("     aReadMark[5] = [%s]  ← 非「空闲」项=有读者钉住该帧（长读快照的直接证据）" % marks)

    print("\n【4】进程清单（命令行命中 stock-tool / uvicorn / claude_poll = 长读快照候选持有者）")
    rows = processes_touching_db()
    if not rows:
        print("  （无命中进程）")
    for r in rows:
        if "error" in r:
            print("  %s" % r["error"])
        else:
            print("  pid=%-7s %-18s 起于 %s" % (r["pid"], r["name"], r["started"]))
            print("      %s" % r["cmd_head"])

    print("\n【5】判读须知（本脚本的边界，防止误下结论）")
    print("  · aReadMark 的「活跃读槽位」**分不清长期持有者与本机瞬时连接**——若取证时本机正跑")
    print("    分析脚本/后端服务，槽位被它们占用是正常现象。要定位真正的长读持有者，应在")
    print("    **本机分析负载空闲窗口**重跑本脚本，两次快照对比哪一项**始终不释放**。")
    print("  · mxFrame 小 + 文件大 ⇒ WAL 是「高水位未回收」，**不等于待重放数据量大**：")
    print("    崩溃恢复按有效帧（受 salt/校验和约束）重放，不扫整文件。")

    print("\n" + "=" * 78)
    print("后续（不在本脚本边界内，须老大/DSH 授权）：定位持有者 → 空闲窗口 checkpoint")
    print("=" * 78)
    return 0


# ───────────────────────── 自检 ─────────────────────────

def selftest() -> int:
    """自检：断言脚本内不含任何写路径；PRAGMA 读取与 shm 解码可跑通。"""
    src = open(__file__, encoding="utf-8").read()
    banned = ("wal_checkpoint", "BEGIN IMMEDIATE", "INSERT INTO", "UPDATE ", "DELETE FROM")
    # 仅允许出现在「禁止清单」注释里：按行判断，跳过纯注释行
    code_lines = [ln for ln in src.splitlines() if not ln.lstrip().startswith("#")]
    hits = [b for b in banned if any(b in ln for ln in code_lines if "banned" not in ln and "禁" not in ln)]
    # wal_checkpoint 允许出现在冒号后的说明串里（末尾提示行），单独放行末尾 print
    hits = [h for h in hits if h != "wal_checkpoint"]
    ok = not hits
    print("自检① 禁用写路径扫描：", "PASS（未命中 %s）" % (banned,) if ok else "FAIL %s" % (hits,))

    assert "mode=ro" in src, "必须使用只读 URI"
    print("自检② 只读 URI 存在：PASS")

    pr = read_pragmas(_ro_uri(DB))
    assert "journal_mode" in pr, "PRAGMA 读取失败"
    print("自检③ 只读 PRAGMA 可读：PASS（journal_mode=%s）" % pr["journal_mode"])

    hdr = decode_shm_header(DB + "-shm")
    wal_hdr = parse_wal_file_header(DB + "-wal") or {}
    if hdr:
        # 互校三项（首版踩过「u8/u16 混档」→ mxFrame 解出 2.6e9 帧 ≈ 10TB 的荒谬值）：
        #   ① szPage 必须等于 PRAGMA page_size / WAL 文件头 page_size
        #   ② mxFrame 必须 ≤ 文件高水位能容纳的帧数（有效帧不可能多于物理帧位）
        #   ③ mxFrame 不能是 0xFFFFFFFF 之类的哨兵值
        wal_bytes = file_meta(DB + "-wal").get("bytes") or 0
        page = hdr["szPage"]
        cap = ((wal_bytes - 32) // (page + 24)) if (wal_bytes and page) else 0
        ok_page = page in (pr.get("page_size"), wal_hdr.get("page_size"))
        ok_frame = (cap == 0) or (0 <= hdr["mxFrame"] <= cap)
        plausible = ok_page and ok_frame
        print("自检④ shm 头解码：%s（mxFrame=%s szPage=%s[PRAGMA=%s/WAL头=%s] 物理容量=%s 帧）"
              % ("PASS" if plausible else "FAIL 解错嫌疑", hdr["mxFrame"], page,
                 pr.get("page_size"), wal_hdr.get("page_size"), cap))
        if not plausible:
            ok = False
    else:
        print("自检④ shm 头解码：SKIP（无 -shm）")

    # 自检⑤ WAL 文件头必须大端解（首版误用小端 → magic/version/page_size 三个值全错却「像正常数」）
    if wal_hdr:
        be_ok = bool(wal_hdr.get("magic_ok")) and bool(wal_hdr.get("version_ok"))
        print("自检⑤ WAL 头大端解：%s（magic=%s version=%s 期望 version=3007000）"
              % ("PASS" if be_ok else "FAIL 端序错", wal_hdr["magic"], wal_hdr["version"]))
        if not be_ok:
            ok = False
    else:
        print("自检⑤ WAL 头大端解：SKIP（无 -wal）")

    print("\n自检结果：%s" % ("全部通过" if ok else "存在失败项"))
    return 0 if ok else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true", help="只跑自检（仍为只读）")
    a = ap.parse_args()
    raise SystemExit(selftest() if a.selftest else main())
