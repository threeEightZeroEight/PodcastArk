"""Bounded, process-local successful-search latency observations."""
from collections import deque
from math import ceil
from threading import Lock


class SearchMetrics:
    def __init__(self, capacity: int = 1000):
        self._values = deque(maxlen=capacity)
        self._lock = Lock()

    def observe(self, elapsed_ms: float) -> None:
        with self._lock:
            self._values.append(elapsed_ms)

    def snapshot(self) -> dict:
        with self._lock:
            values = sorted(self._values)
        return {
            "search_latency_p95_ms": round(values[ceil(len(values) * 0.95) - 1], 2) if values else None,
            "search_sample_count": len(values),
            "search_latency_scope": "process_last_1000_successful_searches",
        }
