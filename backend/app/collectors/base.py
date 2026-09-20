"""数据源适配器基类。

提供：
- 限流（_throttle，控制对第三方接口的请求频率）
- 重试装饰器（retry，指数退避 + 随机抖动 + 断网熔断）
- 降级约定（主源失败时由调用方切换到备用源）
"""
import functools
import random
import threading
import time

from app.core.logging import get_logger

logger = get_logger("collector", "data")


class CircuitOpenError(RuntimeError):
    """熔断打开：数据源连续失败进入冷却窗口，调用直接快速失败不再重试。"""


class SourceFormatError(RuntimeError):
    """**数据源格式/接口变更**（≠ 网络抖动）：不重试、**不计入熔断**。

    2026-09-11 事故：新浪分钟线接口返回体变更 → akshare 内部
    `data_text.split("=(")[1]` 抛 `IndexError`；而该调用带 `@retry(max_tries=3)`，
    于是**每只股票算 3 次"失败"**，两只股票就攒够阈值 5 → 打开**全局熔断**
    （熔断器跨数据源共享）→ 连正常的腾讯快照源也被挡掉，首页显示「数据源失败 / 数据源熔断中」。

    区分原则：**传输层抖动（超时/连接断开）才该重试并受熔断保护；解析层失败重试没有意义，
    还会把别的数据源一起误伤 → 一律抛本异常，快速失败、只记日志。**
    """


# 熔断器（**按数据源隔离**）：断网时逐股串行重试会 sleep 堵死 APScheduler 线程池
# （5000 股 × 每股 3 次 × 2s+4s 退避），连续失败达阈值即打开该源的熔断窗口，冷却期内
# 直接抛 CircuitOpenError 快速失败（不 sleep 不重试），网络恢复后自动关闭。
#
# 2026-09-11 事故教训：原实现是**模块级单一窗口、跨数据源共享**——新浪分钟线接口返回体
# 异常 → 该源连失败 5 次 → 全局熔断 → 连当时正常的腾讯快照源（5560 只可用）也被挡掉，
# 首页全盘「数据源失败」。改造后每个源的失败计数/冷却窗口**各自独立**，A 源坏了不影响 B 源。
_CIRCUIT_THRESHOLD = 5       # 单源连续失败 5 次触发该源熔断
_CIRCUIT_COOLDOWN = 60.0     # 单源熔断冷却窗口（秒），期内该源快速失败
_GLOBAL_TRIP_SOURCES = 3     # **不同适配器**同时熔断数达此值 → 判定全网故障，全局快速失败

# source_key -> {"failures": int, "open_until": float}，各源自负其责，互不牵连。
_circuits: dict[str, dict] = {}
# 兼容层/诊断：旧回归脚本（scripts/dsh_circuit_breaker_check.py）与 tests/test_resilience.py
# 直接读写 base._circuit 的 failures/open_until，故保留该字段；注意它**不再驱动熔断判定**
# （熔断已下沉到 _circuits 按源判定），仅作全局累计失败计数与旧脚本的可观测锚点。
_circuit = {"failures": 0, "open_until": 0.0}
_circuit_lock = threading.Lock()


def _source_key(fn) -> str:
    """数据源标识：`模块.函数名`（适配器方法级，如 app.collectors.akshare_adapter.get_kline_minute）。

    粒度取到"方法"而非"适配器模块"：一个适配器内部可能同时访问多个上游（如
    akshare_adapter 的日线走新浪、备用走腾讯），按方法隔离才能让坏掉的上游不牵连同模块
    内的其它上游。至于"同一上游的多个方法一起坏"，由下方 _global_is_open() 按**模块**
    去重后的全局快速失败兜底（见该函数注释）。
    """
    return f"{fn.__module__}.{fn.__name__}"


def _source_is_open(source_key: str) -> bool:
    """该数据源自身是否处于熔断冷却期。"""
    with _circuit_lock:
        entry = _circuits.get(source_key)
        return bool(entry and entry["open_until"] > time.monotonic())


def _global_is_open() -> bool:
    """全局快速失败：**跨适配器**同时熔断的适配器数 ≥ 阈值时判定为全网故障。

    这是"重试风暴"的最后一道闸：真正的断网会让所有适配器在数秒内相继熔断（每个源各自
    5 次失败即对自己开闸），此时全局快速失败接管，避免 5000 只股票 × N 个源继续逐次退避。

    关键设计：按**适配器模块去重**计数，而非按 source_key 计数。否则同一个上游的多个方法
    一起失败会被误算成"多个源故障"→ 全局熔断 → 又回到 2026-09-11 那种"一个上游坏了、
    其它源被一起挡掉"的老路。单选一个源头坏了（如新浪分钟线）绝不会触发全局闸门。
    """
    now = time.monotonic()
    with _circuit_lock:
        modules = {
            key.rsplit(".", 1)[0]
            for key, entry in _circuits.items()
            if entry["open_until"] > now
        }
    return len(modules) >= _GLOBAL_TRIP_SOURCES


def _circuit_record_failure(source_key: str) -> None:
    """记录该源的一次失败；该源连续失败达阈值则打开**该源**的熔断窗口。"""
    with _circuit_lock:
        _circuit["failures"] += 1  # 兼容层：全局累计计数（不驱动判定）
        entry = _circuits.setdefault(source_key, {"failures": 0, "open_until": 0.0})
        entry["failures"] += 1
        if entry["failures"] >= _CIRCUIT_THRESHOLD:
            entry["open_until"] = time.monotonic() + _CIRCUIT_COOLDOWN
            entry["failures"] = 0
            logger.error(
                "数据源 %s 连续失败 %d 次，该源熔断开启 %.0fs（其它数据源不受影响）",
                source_key, _CIRCUIT_THRESHOLD, _CIRCUIT_COOLDOWN,
            )


def _circuit_record_success(source_key: str | None = None) -> None:
    """记录一次成功：清零该源失败计数、关闭该源熔断（网络已恢复）。

    source_key 为空（旧脚本/旧调用）时按全局语义处理：清空所有源窗口 + 兼容层计数。
    """
    with _circuit_lock:
        if source_key is None:
            _circuits.clear()
        else:
            _circuits.pop(source_key, None)
        _circuit["failures"] = 0
        _circuit["open_until"] = 0.0


def retry(max_tries: int = 3, base_delay: float = 2.0):
    """指数退避 + 随机抖动重试装饰器，带断网熔断（快速失败防重试风暴）。

    max_tries 次尝试后抛最后一次异常；熔断打开时不再重试、直接抛 CircuitOpenError。
    """

    def decorator(fn):
        source_key = _source_key(fn)  # 装饰期算一次：数据源标识 = 模块.函数名

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            for attempt in range(1, max_tries + 1):
                # 全局闸门（全网故障）或本源闸门（单源故障）任一打开 → 快速失败，不 sleep 不重试
                if _global_is_open():
                    raise CircuitOpenError(
                        f"全局熔断中（≥{_GLOBAL_TRIP_SOURCES} 个数据源同时故障，"
                        f"{_CIRCUIT_COOLDOWN:.0f}s 冷却窗口），跳过 {source_key}"
                    )
                if _source_is_open(source_key):
                    raise CircuitOpenError(
                        f"数据源熔断中（{_CIRCUIT_COOLDOWN:.0f}s 冷却窗口），跳过 {source_key}"
                    )
                try:
                    result = fn(*args, **kwargs)
                except Exception as exc:  # noqa: BLE001
                    # 解析/接口格式类失败：重试无意义，且**不得计入熔断**（否则误伤其它数据源）
                    if isinstance(exc, SourceFormatError):
                        logger.warning(
                            "数据源格式异常（不重试·不计熔断）%s: %s",
                            source_key, exc,
                        )
                        raise
                    _circuit_record_failure(source_key)
                    if _source_is_open(source_key):
                        raise CircuitOpenError(
                            f"数据源连续失败触发熔断（{_CIRCUIT_COOLDOWN:.0f}s），跳过 {source_key}"
                        )
                    if attempt >= max_tries:
                        logger.error("数据源调用最终失败 %s: %s", source_key, exc)
                        raise
                    # 指数退避 + 随机抖动（[0, base*2^(n-1)] 均匀随机）：
                    # 断网时多股并发重试若同步 sleep，会在同一时刻集体重连形成二次风暴，抖动错开。
                    delay = base_delay * (2 ** (attempt - 1)) * random.random()
                    logger.warning(
                        "数据源调用失败(第 %d/%d 次) %s: %s，%.1fs 后重试",
                        attempt, max_tries, source_key, exc, delay,
                    )
                    time.sleep(delay)
                else:
                    _circuit_record_success(source_key)
                    return result

        return wrapper

    return decorator


class BaseAdapter:
    """适配器基类：统一限流策略。"""

    name: str = "base"

    def __init__(self, rate_limit_interval: float = 1.0):
        self._interval = rate_limit_interval
        self._last_call = 0.0

    def _throttle(self) -> None:
        """控制请求间隔，避免触发第三方限流。"""
        elapsed = time.monotonic() - self._last_call
        if elapsed < self._interval:
            time.sleep(self._interval - elapsed)
        self._last_call = time.monotonic()
