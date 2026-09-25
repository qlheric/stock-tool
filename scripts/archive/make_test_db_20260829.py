# -*- coding: utf-8 -*-
"""为 pytest 制作独立测试库副本（避免写库测试污染生产库，b17/b18 教训）。

用 sqlite3 backup API（含 WAL 一致性快照）把生产库复制到 data/stock_tool_test.db。
测试时设置环境变量 DATABASE_URL=sqlite:///.../stock_tool_test.db 即隔离。
"""
import sqlite3
import sys
from pathlib import Path

SRC = Path(r"G:\workagent1\stock-tool\data\stock_tool.db")
DST = Path(r"G:\workagent1\stock-tool\data\stock_tool_test.db")


def main() -> int:
    if not SRC.exists():
        print(f"源库不存在: {SRC}")
        return 1
    src = sqlite3.connect(str(SRC), timeout=120)
    dst = sqlite3.connect(str(DST), timeout=120)
    try:
        src.backup(dst)
        print(f"测试库副本已生成: {DST} ({DST.stat().st_size / 1e6:.1f} MB)")
    finally:
        dst.close()
        src.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
