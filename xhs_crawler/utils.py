from __future__ import annotations

import random
import re
from datetime import datetime
from typing import Awaitable, Callable, TypeVar

T = TypeVar("T")


def rand_swing_ms(min_ms: int = 500, max_ms: int = 1500) -> int:
    return random.randint(min_ms, max_ms)


def sanitize_filename(name: str) -> str:
    return re.sub(r"[\\/:*?\"<>|]+", "_", name).strip() or "unknown"


def now_slug() -> str:
    return datetime.now().strftime("%Y%m%d%H%M%S")


async def retry_async(
    fn: Callable[[], Awaitable[T]],
    max_retries: int,
    base_delay_ms: int,
    on_retry: Callable[[int, Exception], None] | None = None,
) -> T:
    last_error: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            return await fn()
        except Exception as exc:  # noqa: PERF203
            last_error = exc
            if attempt >= max_retries:
                break
            if on_retry:
                on_retry(attempt + 1, exc)
            delay = (base_delay_ms * (2**attempt)) / 1000.0
            delay += random.uniform(0, 0.35)
            # 局部导入避免不必要启动开销
            import asyncio

            await asyncio.sleep(delay)
    if last_error:
        raise last_error
    raise RuntimeError("retry_async reached unreachable state")

