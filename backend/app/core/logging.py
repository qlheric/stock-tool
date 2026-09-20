"""分级日志系统。

按类别分文件：sys.log（系统）/ data.log（数据采集）/ calc.log（指标计算）。
同时输出到控制台（可用环境变量 STOCKTOOL_CONSOLE=0 关闭，见下方「控制台输出静音闸」）。
用法：get_logger("模块名", "data")

多进程安全（重要）：uvicorn 0.52.3 + Python 3.14 在 Windows 上以父子双进程运行，
RotatingFileHandler 轮转时 os.rename 会被另一进程的句柄占用而抛 PermissionError
→ 日志写不进（丢失）。改用按天切分的 DayRotatingFileHandler：每天一个文件
（如 sys-20260821.log），永不 rename，双进程各自追加写当天文件，天然安全；
超过保留天数的旧文件自动清理。
"""
import contextlib
import contextvars
import datetime as dt
import functools
import logging
import os
from pathlib import Path

from app.core.config import LOG_DIR, settings

LOG_DIR.mkdir(parents=True, exist_ok=True)

# 🔴 2026-09-14 DSH：控制台输出静音闸（`watchdog.log` 7 小时涨到 ≈60MB 的根因修复的一半）
# 背景：backend 由 scripts/watchdog.py 拉起，stdout/stderr 曾直挂 logs\watchdog.log ⇒
#   ① app 日志「控制台 + 分类文件」双写，控制台那份是纯重复（分类文件已含全部记录）；
#   ② 第三方 akshare 的 tqdm 进度条逐帧写 \r，实测占该文件尾部 3000 行的 80%。
#   ⇒ 文件涨到 59.6MB，且后端句柄常驻 ⇒ watchdog 每分钟 rename 轮转失败（WinError 32）。
# 口径（**默认 = 原行为不变**，手动在命令行跑服务照旧看得到控制台输出）：
#   STOCKTOOL_CONSOLE=0 → 不挂控制台 handler（日志只进分类文件）
#   STOCKTOOL_TQDM=0    → 静音 tqdm 进度条
# watchdog 拉起后端时会显式置这两个变量为 0。
_QUIET_CONSOLE = os.environ.get("STOCKTOOL_CONSOLE", "1").strip() == "0"
_QUIET_TQDM = os.environ.get("STOCKTOOL_TQDM", "1").strip() == "0"


def _silence_tqdm() -> None:
    """静音 tqdm 进度条（第三方 akshare 内部调用；其 disable 默认 False，不看 isatty）。

    只把默认值改成 True，不改语义：调用方显式传 disable=False 时仍会显示。
    幂等（重复导入不叠加包装）。失败静默 —— 进度条静音绝不允许影响业务。
    """
    try:
        import functools

        import tqdm as _tqdm

        if getattr(_tqdm.tqdm, "_stocktool_quiet", False):
            return
        _orig_init = _tqdm.tqdm.__init__

        @functools.wraps(_orig_init)
        def _init(self, *args, **kwargs):
            kwargs.setdefault("disable", True)
            return _orig_init(self, *args, **kwargs)

        _tqdm.tqdm.__init__ = _init
        _tqdm.tqdm._stocktool_quiet = True
    except Exception:  # noqa: BLE001
        pass


if _QUIET_TQDM:
    _silence_tqdm()

_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"

# 日志保留天数（超期自动清理）
_KEEP_DAYS = 30

# ===================== 任务级 task_id（DSH 2026-09-18 09:18:19 §B-1 裁甲） =====================
# 病灶：同一个「任务」的执行行被劈成两份 —— 任务起止 + 结果落 data-*.log，其内部调用的告警
#   落 calc-*.log（emotion_service 走 calc、market_service 走 data）⇒ 两处告警**文本同形**，
#   按告警文本 grep 必然串源（v1.8.17⑤）。
# 修法：给任务体内产生的**所有**日志行挂同一个 `task_id`，跨分类文件可按该字段 join。
#   检索姿势：先 grep 任务名定位「任务开始」行 → 取下其 `task_id` → 跨文件 grep 该 id。
# 口径（**只加字段，不改分类映射**）：分类文件结构保持现状；**非任务上下文的日志行字节不变**
#   （`_TaskIdFilter` 挂字段、`_TaskIdFormatter` 仅在字段非空时才追加尾巴）。
_TASK_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar("stocktool_task_id", default=None)


def new_task_id(name: str, at: dt.datetime | None = None) -> str:
    """生成任务标识 `<任务名>@<YYYYMMDD-HHMMSS.mmm>`。

    ⚠ 必须带毫秒：只到秒时，同一秒内两次运行（自检实测：连跑两次 `_safe`）**会撞同一个 id**
    ⇒ join 键不唯一、跨任务的日志被混为一次。
    """
    at = at or dt.datetime.now()
    return f"{name}@{at:%Y%m%d-%H%M%S}.{at.microsecond // 1000:03d}"


@contextlib.contextmanager
def task_scope(task_id: str):
    """在任务体内绑定 task_id：任务起止行 + 其内部**跨服务**日志自动带上该字段。"""
    token = _TASK_ID.set(task_id)
    try:
        yield task_id
    finally:
        _TASK_ID.reset(token)


def task_logged(name: str):
    """装饰器版 `task_scope`：给「任务级入口函数」整体套一层作用域（一行接入）。"""

    def _deco(fn):
        @functools.wraps(fn)
        def _wrapper(*args, **kwargs):
            with task_scope(new_task_id(name)):
                return fn(*args, **kwargs)

        return _wrapper

    return _deco


class _TaskIdFilter(logging.Filter):
    """把当前上下文的 task_id 挂到 record（不在任何任务内 = None）。"""

    def filter(self, record: logging.LogRecord) -> bool:
        record.task_id = _TASK_ID.get()
        return True


class _TaskIdFormatter(logging.Formatter):
    """任务内日志**首行**行尾追加 ` | task_id=…`；非任务行与原格式**逐字节相同**（不动既有解析面）。

    ⚠ 必须追加到**首行**、不能追加到整段末尾：`logger.exception` 的记录是多行（正文 + traceback），
    追加到末尾会把字段落到 traceback 的最后一行 ⇒ **该记录的正文行不可 join**（自检实测）。
    """

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        tid = getattr(record, "task_id", None)
        if not tid:
            return line
        head, sep, tail = line.partition("\n")
        return f"{head} | task_id={tid}{sep}{tail}"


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
    handler.setFormatter(_TaskIdFormatter(_FORMAT))
    handler.addFilter(_TaskIdFilter())  # task_id 注入（见上方「任务级 task_id」段）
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

    # 控制台（STOCKTOOL_CONSOLE=0 时静音，见文件头「控制台输出静音闸」）
    if not _QUIET_CONSOLE:
        console = logging.StreamHandler()
        console.setLevel(level)
        console.setFormatter(_TaskIdFormatter(_FORMAT))
        console.addFilter(_TaskIdFilter())
        logger.addHandler(console)

    # 分类文件（按天切分，多进程安全）
    filename = _CATEGORY_FILE.get(category, "sys.log")
    logger.addHandler(_build_file_handler(filename, level))
    return logger
