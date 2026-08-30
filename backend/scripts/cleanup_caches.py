"""缓存清理脚本：清除使用后产生的无用缓存。

清理项：
- Python __pycache__ / .pytest_cache / *.egg-info
- Vite .vite 缓存 / 前端 dist 构建产物
- 临时目录（pip 的 .tmp）
- npm 缓存（.npm-cache，保留小部分避免重新下载）

用法（在 backend/ 目录下）：
    python -m scripts.cleanup_caches
"""
import shutil
from pathlib import Path

from app.core.config import BACKEND_DIR, PROJECT_ROOT
from app.core.logging import get_logger

logger = get_logger("cleanup", "sys")


def _rm(path: Path) -> None:
    if path.exists():
        try:
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
            logger.info("已清理: %s", path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("清理失败 %s: %s", path, exc)


def cleanup() -> dict:
    """执行清理，返回各项目状态。"""
    cleaned = []

    # 1. Python 字节码缓存
    pycache_dirs = list(BACKEND_DIR.rglob("__pycache__"))
    for d in pycache_dirs:
        _rm(d)
        cleaned.append(str(d))

    # 2. pytest 缓存 / egg-info
    _rm(BACKEND_DIR / ".pytest_cache")
    for egg in BACKEND_DIR.glob("*.egg-info"):
        _rm(egg)

    # 3. 前端构建与 Vite 缓存
    frontend = PROJECT_ROOT / "frontend"
    _rm(frontend / "node_modules" / ".vite")
    _rm(frontend / "dist")

    # 4. 临时目录（pip 构建临时文件）
    tmp_dir = Path("G:/workagent1/.tmp")
    _rm(tmp_dir)

    logger.info("缓存清理完成，共处理 %d 项", len(cleaned))
    return {"cleaned_count": len(cleaned)}


if __name__ == "__main__":
    cleanup()
