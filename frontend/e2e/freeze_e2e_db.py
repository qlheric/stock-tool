# -*- coding: utf-8 -*-
"""E6 基线「冻结数据态」· 母本冻结 + 每轮工作副本（派单 `20260919-1758` 第二段 · 甲案）

问题：隔离栈原先把 `DATABASE_URL` 指向 `data\\stock_tool_test.db`，该库**每天都变**
⇒ 像素基线的读数 `sameDims` **恒为假 ⇒ 作为诊断量已失效**（重采只是把「已知差异」换成另一个）。
治本 = 把基线绑到一个**冻结的数据态**：母本只读、每轮从母本复制一份工作副本给隔离栈用。

落点（均在 `logs_e2e\\` 下，**不落 `data\\`** —— 否则会顶破 `start_isolated_backend.ps1`
自己的「生产 data/ 零新件」断言）：
    母本     logs_e2e\\frozen\\e6-frozen.db     （只读，`--refreeze` 才重写）
    状态件   logs_e2e\\frozen\\state.json      （母本名 + 字节 + md5 + frozenState 标识）
    工作副本 logs_e2e\\work\\e2e-work.db       （每轮覆盖重写，跑脏了不影响冻结态）

用法：
    python frontend/e2e/freeze_e2e_db.py             # 无母本则冻结；有则只刷新工作副本
    python frontend/e2e/freeze_e2e_db.py --refreeze  # 重新冻结（母本升级 ⇒ 基线须重采）
    python frontend/e2e/freeze_e2e_db.py --status    # 只打印当前冻结态（不落盘）

冻结口径：`sqlite3` 官方 **backup API**（一致快照、单文件、不带 -wal/-shm），源库以 `mode=ro`
打开（只读 ⇒ 不在生产 `data\\` 里生成 sidecar，`start_isolated_backend.ps1` 的断言不受影响）。
"""
import hashlib
import io
import json
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows 控制台 GBK

E2E = Path(__file__).resolve().parent
REPO = E2E.parent.parent
SRC = Path(os.environ.get("E2E_FREEZE_SRC", REPO / "data" / "stock_tool_test.db"))
FROZEN_DIR = REPO / "logs_e2e" / "frozen"
MASTER = FROZEN_DIR / "e6-frozen.db"
STATE = FROZEN_DIR / "state.json"
WORK = REPO / "logs_e2e" / "work" / "e2e-work.db"


def md5_of(path: Path, chunk: int = 1 << 22) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def freeze_snapshot() -> None:
    """从源库取一致快照写入母本（backup API；源库只读打开）。"""
    FROZEN_DIR.mkdir(parents=True, exist_ok=True)
    tmp = MASTER.with_suffix(".db.tmp")  # 同卷临时件（`v1.8.26①`）
    if tmp.exists():
        tmp.unlink()
    src = sqlite3.connect(f"file:{SRC.as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(str(tmp))
    try:
        src.backup(dst)          # 一致快照：不需要 -wal 伴随件，不锁生产库
    finally:
        dst.close()
        src.close()
    os.replace(tmp, MASTER)      # 同卷原子替换（`v1.8.26①`）
    assert not tmp.exists(), "临时件未消失 ⇒ 写后复核失败"


def load_state() -> dict:
    return json.loads(io.open(STATE, encoding="utf-8").read())


def main() -> int:
    argv = sys.argv[1:]
    if "--status" in argv:
        if not STATE.exists():
            print("冻结态：未冻结（无 state.json）⇒ backstop 侧 frozenState = unfrozen")
            return 1
        st = load_state()
        print(f"冻结态：{st['frozenState']} · 母本 {st['bytes']:,} B · 冻结于 {st['created']}")
        return 0

    if not SRC.exists():
        print(f"❌ 源库不存在：{SRC}")
        return 1

    if "--refreeze" in argv or not MASTER.exists():
        t0 = time.time()
        print(f"冻结中：{SRC} → {MASTER}（backup API 一致快照，{SRC.stat().st_size:,} B）…")
        freeze_snapshot()

    # 状态件（母本 md5 = 冻结态标识的内容锚，防「同名不同内容」的重冻）
    m_md5 = md5_of(MASTER)
    st = {"file": MASTER.name, "bytes": MASTER.stat().st_size, "md5": m_md5,
          "frozenState": f"{MASTER.name}@{m_md5[:12]}",
          "created": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(MASTER.stat().st_mtime)),
          "src": str(SRC)}
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")

    # 每轮工作副本：从母本整份复制（隔离栈只写这一份，母本保持只读）
    WORK.parent.mkdir(parents=True, exist_ok=True)
    wtmp = WORK.with_suffix(".db.tmp")
    shutil.copy2(MASTER, wtmp)
    os.replace(wtmp, WORK)

    # 写后复核：三处同源（母本字节 · 工作副本字节 · 工作副本 md5 == 母本 md5）
    w_md5, w_size = md5_of(WORK), WORK.stat().st_size
    ok = (w_md5 == m_md5) and (w_size == st["bytes"]) and not wtmp.exists()
    print(f"母本     ：{MASTER}  {st['bytes']:,} B  md5 {m_md5}")
    print(f"工作副本 ：{WORK}  {w_size:,} B  md5 {w_md5}")
    print(f"写后复核 ：字节一致 {w_size == st['bytes']} · md5 一致 {w_md5 == m_md5} "
          f"· 临时件已消失 {not wtmp.exists()} ⇒ {'PASS ✅' if ok else 'FAIL ❌'}")
    print(f"冻结态标识（frozenState）：{st['frozenState']}")
    print("\n起栈（另开终端）：")
    print("  $env:E2E_FROZEN_STATE = '%s'" % st["frozenState"])
    print("  .\\start_isolated_backend.ps1 -FrozenDb")
    print("跑回归：")
    print("  $env:E2E_FROZEN_STATE = '%s'; python backstop.py --mode test" % st["frozenState"])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
