"""分级日志系统。

按类别分文件：sys.log（系统）/ data.log（数据采集）/ calc.log（指标计算）。
同时输出到控制台。用法：get_logger("模块名", "data")

多进程安全（重要）：uvicorn 0.52.3 + Python 3.14 在 Windows 上以父子双进程运行，
RotatingFileHandler 轮转时 os.rename 会被另一进程的句柄占用而抛 PermissionError
→ 日志写不进（丢失）。改用按天切分的 DayRotatingFileHandler：每天一个文件
（如 sys-20260821.log），永不 rename，双进程各自追加写当天文件，天然安全；
超过保留天数的旧文件自动清理。
"""
import datetime as dt
import logging
from pathlib import Path

from app.core.config import LOG_DIR, settings

LOG_DIR.mkdir(parents=True, exist_ok=True)

_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"

# 日志保留天数（超期自动清理）
_KEEP_DAYS = 30


class DayRotatingFileHandler(logging.Handler):
    """按天切分文件日志：每天一个文件（xxx-YYYYMMDD.log），永不 rename，多进程安全。

    双进程/多进程各自以追加模式打开当天文件，短行原子追加，互不阻塞；
    切天时直接开新文件；旧文件按 _KEEP_DAYS 清理。
    """

    def __init__(self, filename: str, level: int = logging.INFO):
        super().__init__(level)
        self._path = Path(filename)
        self._dir = self._path.parent
        self._base = self._path.name
        self._stream = None
        self._day = None
        self._open()

    def _daily_path(self, day: str) -> Path:
        stem, suffix = self._path.stem, self._path.suffix
        return self._dir / f"{stem}-{day}{suffix}"

    def _open(self) -> None:
        day = dt.date.today().strftime("%Y%m%d")
        path = self._daily_path(day)
        self._stream = open(path, "a", encoding="utf-8")
        self._day = day
        self._cleanup()

    def _cleanup(self) -> None:
        """清理 _KEEP_DAYS 天前的同前缀日志文件。"""
        try:
            cutoff = (dt.date.today() - dt.timedelta(days=_KEEP_DAYS)).strftime("%Y%m%d")
            prefix = f"{self._path.stem}-"
            for f in self._dir.glob(f"{prefix}*{self._path.suffix}"):
                tag = f.name[len(prefix):-len(self._path.suffix)]
                if tag.isdigit() and tag < cutoff:
                    f.unlink(missing_ok=True)
        except Exception:  # noqa: BLE001
            pass

    def emit(self, record: logging.LogRecord) -> None:
        try:
            day = dt.date.today().strftime("%Y%m%d")
            if day != self._day or self._stream is None:
                if self._stream:
                    self._stream.close()
                self._open()
            self._stream.write(self.format(record) + "\n")
            self._stream.flush()
        except Exception:  # noqa: BLE001
            self.handleError(record)

    def close(self) -> None:
        if self._stream:
            self._stream.close()
            self._stream = None
        super().close()


def _build_file_handler(filename: str, level: int) -> logging.Handler:
    handler = DayRotatingFileHandler(LOG_DIR / filename, level=level)
    handler.setFormatter(logging.Formatter(_FORMAT))
    return handler


# 日志类别 -> 文件名（实际文件按天切分：sys-20260821.log）
_CATEGORY_FILE = {
    "sys": "sys.log",
    "data": "data.log",
    "calc": "calc.log",
}


def get_logger(name: str = "sys", category: str = "sys") -> logging.Logger:
    """获取分类日志器。category ∈ {sys, data, calc}"""
    logger = logging.getLogger(f"stocktool.{category}.{name}")
    if logger.handlers:  # 已初始化过则直接复用
        return logger

    level = logging.DEBUG if settings.debug else logging.INFO
    logger.setLevel(level)
    logger.propagate = False

    # 控制台
    console = logging.StreamHandler()
    console.setLevel(level)
    console.setFormatter(logging.Formatter(_FORMAT))
    logger.addHandler(console)

    # 分类文件（按天切分，多进程安全）
    filename = _CATEGORY_FILE.get(category, "sys.log")
    logger.addHandler(_build_file_handler(filename, level))
    return logger
