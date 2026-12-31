import threading
import time
from collections import defaultdict, deque


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter.

    In multi-instance production deployments, swap the backing store with Redis.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int, int]:
        """Returns (allowed, remaining, reset_in_seconds)."""
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            dq = self._buckets[key]
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                reset_in = max(1, int(window_seconds - (now - dq[0])))
                return False, 0, reset_in
            dq.append(now)
            remaining = max(0, limit - len(dq))
            reset_in = max(1, int(window_seconds - (now - dq[0])))
            return True, remaining, reset_in

    def clear(self) -> None:
        with self._lock:
            self._buckets.clear()


rate_limiter = SlidingWindowRateLimiter()
