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


# 熔断器（模块级共享，跨数据源/跨调用）：断网时逐股串行重试会 sleep 堵死 APScheduler
# 线程池（5000 股 × 每股 3 次 × 2s+4s 退避），连续失败达阈值即打开熔断，冷却窗口内
# 直接抛 CircuitOpenError 快速失败（不 sleep 不重试），网络恢复后自动关闭。
# ponytail: 全局单一熔断窗口、跨数据源共享——某源偶发连续失败可能误伤其他源；
#           若需按数据源隔离，改为 dict[source_name] 各自计数即可。
_CIRCUIT_THRESHOLD = 5       # 连续失败 5 次触发熔断
_CIRCUIT_COOLDOWN = 60.0     # 熔断冷却窗口（秒），期内快速失败
_circuit = {"failures": 0, "open_until": 0.0}
_circuit_lock = threading.Lock()


def _circuit_is_open() -> bool:
    """熔断是否处于打开（冷却）期。"""
    with _circuit_lock:
        return _circuit["open_until"] > 0 and time.monotonic() < _circuit["open_until"]


def _circuit_record_failure() -> None:
    """记录一次失败；连续失败达阈值则打开熔断窗口。"""
    with _circuit_lock:
        _circuit["failures"] += 1
        if _circuit["failures"] >= _CIRCUIT_THRESHOLD:
            _circuit["open_until"] = time.monotonic() + _CIRCUIT_COOLDOWN
            _circuit["failures"] = 0
            logger.error(
                "数据源连续失败 %d 次，熔断开启 %.0fs（快速失败，网络恢复后自动关闭）",
                _CIRCUIT_THRESHOLD, _CIRCUIT_COOLDOWN,
            )


def _circuit_record_success() -> None:
    """记录一次成功：清零失败计数、关闭熔断（网络已恢复）。"""
    with _circuit_lock:
        _circuit["failures"] = 0
        _circuit["open_until"] = 0.0


def retry(max_tries: int = 3, base_delay: float = 2.0):
    """指数退避 + 随机抖动重试装饰器，带断网熔断（快速失败防重试风暴）。

    max_tries 次尝试后抛最后一次异常；熔断打开时不再重试、直接抛 CircuitOpenError。
    """

    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            for attempt in range(1, max_tries + 1):
                if _circuit_is_open():
                    raise CircuitOpenError(
                        f"数据源熔断中（{_CIRCUIT_COOLDOWN:.0f}s 冷却窗口），跳过 {fn.__name__}"
                    )
                try:
                    result = fn(*args, **kwargs)
                except Exception as exc:  # noqa: BLE001
                    _circuit_record_failure()
                    if _circuit_is_open():
                        raise CircuitOpenError(
                            f"数据源连续失败触发熔断（{_CIRCUIT_COOLDOWN:.0f}s），跳过 {fn.__name__}"
                        )
                    if attempt >= max_tries:
                        logger.error("数据源调用最终失败 %s.%s: %s", fn.__module__, fn.__name__, exc)
                        raise
                    # 指数退避 + 随机抖动（[0, base*2^(n-1)] 均匀随机）：
                    # 断网时多股并发重试若同步 sleep，会在同一时刻集体重连形成二次风暴，抖动错开。
                    delay = base_delay * (2 ** (attempt - 1)) * random.random()
                    logger.warning(
                        "数据源调用失败(第 %d/%d 次) %s.%s: %s，%.1fs 后重试",
                        attempt, max_tries, fn.__module__, fn.__name__, exc, delay,
                    )
                    time.sleep(delay)
                else:
                    _circuit_record_success()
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
