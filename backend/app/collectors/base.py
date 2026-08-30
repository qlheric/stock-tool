"""数据源适配器基类。

提供：
- 限流（_throttle，控制对第三方接口的请求频率）
- 重试装饰器（retry，指数退避）
- 降级约定（主源失败时由调用方切换到备用源）
"""
import functools
import time

from app.core.logging import get_logger

logger = get_logger("collector", "data")


def retry(max_tries: int = 3, base_delay: float = 2.0):
    """指数退避重试装饰器。max_tries 次尝试后抛最后一次异常。"""

    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            for attempt in range(1, max_tries + 1):
                try:
                    return fn(*args, **kwargs)
                except Exception as exc:  # noqa: BLE001
                    if attempt >= max_tries:
                        logger.error("数据源调用最终失败 %s.%s: %s", fn.__module__, fn.__name__, exc)
                        raise
                    delay = base_delay * (2 ** (attempt - 1))
                    logger.warning(
                        "数据源调用失败(第 %d/%d 次) %s.%s: %s，%.1fs 后重试",
                        attempt, max_tries, fn.__module__, fn.__name__, exc, delay,
                    )
                    time.sleep(delay)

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
