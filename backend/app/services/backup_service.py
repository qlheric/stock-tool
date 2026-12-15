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


def _source_db_path() -> Path:
    """2026-12-16 全量审查修：源库从 settings.database_url 解析，避免写死 DATA_DIR 后
    配置换了 DATABASE_URL 仍备份错文件（默认值与 DATA_DIR/stock_tool.db 一致）。"""
    try:
        from app.core.config import settings

        from sqlalchemy.engine import make_url

        url = getattr(settings, "database_url", "") or ""
        if url.startswith("sqlite"):
            u = make_url(url)
            raw = u.database or ""
            if raw and raw != ":memory:":
                return Path(raw)
    except Exception:  # noqa: BLE001
        pass
    return DATA_DIR / "stock_tool.db"


def backup_now() -> dict:
    """立即执行一次备份。返回 {path, size_mb, kept}。"""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    src = _source_db_path()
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


_SIDECAR_SUFFIXES = ("-wal", "-shm")  # SQLite WAL 模式下的附属件后缀


def _remove_sidecars(db_path: Path) -> None:
    """删除某个备份库的同名 `-wal` / `-shm` 附属件（存在才删）。

    背景：backup API 落盘的 `.db` 头继承源库 `journal_mode=WAL`，
    被任何连接打开就会生成 `-wal`/`-shm`；只删 `.db` 会留下孤儿附属件。
    """
    for suffix in _SIDECAR_SUFFIXES:
        side = db_path.with_name(db_path.name + suffix)
        try:
            side.unlink(missing_ok=True)
        except OSError as exc:  # noqa: BLE001
            logger.warning("删除附属件失败 %s: %s", side.name, exc)


def _purge_orphan_sidecars() -> int:
    """清理备份目录中「已无同名 `.db`」的孤儿 `-wal`/`-shm`，返回清理件数。

    仅处理无主孤儿：同名 `.db` 仍存在的附属件一律不动（可能正被连接持有）。
    `ponytail:` 每次轮转全目录扫一遍——目录量级 = BACKUP_KEEP，无需索引。
    """
    removed = 0
    for suffix in _SIDECAR_SUFFIXES:
        for side in BACKUP_DIR.glob(f"stock_tool_*.db{suffix}"):
            if side.with_name(side.name[: -len(suffix)]).exists():
                continue
            try:
                side.unlink()
                removed += 1
                logger.info("清理孤儿附属件：%s", side.name)
            except OSError as exc:  # noqa: BLE001
                logger.warning("清理孤儿附属件失败 %s: %s", side.name, exc)
    return removed


def _cleanup_old() -> int:
    """删除超出保留数量的最旧备份（含其同名 WAL/SHM 附属件），并清一次孤儿附属件。

    返回当前保留份数。
    """
    files = sorted(BACKUP_DIR.glob("stock_tool_*.db"))
    while len(files) > BACKUP_KEEP:
        oldest = files.pop(0)
        try:
            oldest.unlink()
            _remove_sidecars(oldest)
            logger.info("删除旧备份：%s", oldest.name)
        except OSError as exc:  # noqa: BLE001
            logger.warning("删除旧备份失败 %s: %s", oldest.name, exc)
    _purge_orphan_sidecars()
    return len(files)


def latest_backup_time() -> dt.datetime | None:
    """最新备份的落盘时间；一份都没有时返回 None。

    供调度器判"今天是否已备份"（见 app/collectors/scheduler.py 的备份补跑判据）——
    2026-09-21 加：夜间 03:30 的备份被睡眠连吃 4 晚却无人知晓，需要一个可判据的锚点。
    """
    if not BACKUP_DIR.exists():
        return None
    files = list(BACKUP_DIR.glob("stock_tool_*.db"))
    if not files:
        return None
    return dt.datetime.fromtimestamp(max(f.stat().st_mtime for f in files))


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
