"""数据库备份服务：SQLite 在线备份（正确处理 WAL）+ 保留策略。

备份方式：使用 sqlite3 的 backup API（在线备份，不会锁库、不会丢失 WAL 未落盘数据），
比直接复制 .db 文件（会丢 WAL）或 checkpoint（会短暂锁写）更安全。

保留策略：BACKUP_KEEP 份，超出删除最旧的。
"""
import datetime as dt
import sqlite3
from pathlib import Path

from app.core.config import DATA_DIR, PROJECT_ROOT
from app.core.logging import get_logger

logger = get_logger("backup", "sys")

BACKUP_DIR = PROJECT_ROOT / "backups"
BACKUP_KEEP = 7  # 保留最近 7 份


def backup_now() -> dict:
    """立即执行一次备份。返回 {path, size_mb, kept}。"""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    src = DATA_DIR / "stock_tool.db"
    if not src.exists():
        logger.warning("备份跳过：数据库文件不存在 %s", src)
        return {"path": "", "size_mb": 0, "kept": 0}

    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = BACKUP_DIR / f"stock_tool_{ts}.db"

    # 在线备份（处理 WAL）
    src_con = sqlite3.connect(str(src))
    dst_con = sqlite3.connect(str(dst))
    try:
        with dst_con:
            src_con.backup(dst_con)
    finally:
        dst_con.close()
        src_con.close()

    size_mb = round(dst.stat().st_size / 1024 / 1024, 2)
    kept = _cleanup_old()
    logger.info("备份完成：%s（%.1f MB），保留 %d 份", dst.name, size_mb, kept)
    return {"path": str(dst), "size_mb": size_mb, "kept": kept}


def _cleanup_old() -> int:
    """删除超出保留数量的最旧备份。返回当前保留份数。"""
    files = sorted(BACKUP_DIR.glob("stock_tool_*.db"))
    while len(files) > BACKUP_KEEP:
        oldest = files.pop(0)
        try:
            oldest.unlink()
            logger.info("删除旧备份：%s", oldest.name)
        except OSError as exc:  # noqa: BLE001
            logger.warning("删除旧备份失败 %s: %s", oldest.name, exc)
    return len(files)


def list_backups() -> list[dict]:
    """列出所有备份（按时间倒序）。"""
    if not BACKUP_DIR.exists():
        return []
    files = sorted(BACKUP_DIR.glob("stock_tool_*.db"), reverse=True)
    return [
        {
            "name": f.name,
            "size_mb": round(f.stat().st_size / 1024 / 1024, 2),
            "modified": dt.datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        }
        for f in files
    ]
