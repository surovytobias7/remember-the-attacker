"""Token bucket that keeps live Meko calls under the documented rate limit.

Meko allows 60 requests per minute per API key with a burst of 10 (Datapack API reference). The
default here is 50 per minute, as the research report recommends, applied to MCP calls too.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Awaitable, Callable


class TokenBucket:
    def __init__(
        self,
        per_minute: float = 50,
        burst: int = 10,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if per_minute <= 0 or burst < 1:
            raise ValueError("per_minute must be positive and burst at least 1")
        self.rate = per_minute / 60  # tokens per second
        self.burst = burst
        self._tokens = float(burst)
        self._clock = clock
        self._sleep = sleep
        self._last = clock()
        # A thread lock: one bucket serves every gateway with the same key, in any event loop or
        # thread. It is never held across an await.
        self._lock = threading.Lock()

    async def acquire(self) -> None:
        """Wait until a token is free and take it. Waiters sleep outside the lock and check again
        when they wake, so no two of them can take the same token."""
        while True:
            with self._lock:
                self._refill()
                if self._tokens >= 1:
                    self._tokens -= 1
                    return
                wait = (1 - self._tokens) / self.rate
            await self._sleep(wait)

    def _refill(self) -> None:
        now = self._clock()
        self._tokens = min(self.burst, self._tokens + (now - self._last) * self.rate)
        self._last = now
