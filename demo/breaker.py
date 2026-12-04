"""模型调用的三态熔断器：纯状态机，无 IO，时钟可注入（测试不必 sleep）。"""
import math
import threading
import time


class Breaker:
    """closed → open → half_open →（成功）closed /（失败）open。"""

    def __init__(self, failures_threshold=5, cooldown=60.0, clock=time.monotonic):
        self.failures_threshold = failures_threshold
        self.cooldown = cooldown
        self._clock = clock
        self._lock = threading.Lock()
        self._state = "closed"
        self._failures = 0
        self._open_until = 0.0
        self._probe_in_flight = False

    @property
    def state(self) -> str:
        return self._state

    def allow(self) -> tuple[bool, int]:
        """放行时返回 (True, 0)；拒绝时返回 (False, 建议等待秒数)。"""
        with self._lock:
            if self._state == "closed":
                return True, 0
            if self._state == "half_open":
                # 冷却后只放一个探测；探测未回话前其余请求一律拒绝。
                return False, 1
            remaining = self._open_until - self._clock()
            if remaining > 0:
                return False, max(1, math.ceil(remaining))
            self._state = "half_open"
            self._probe_in_flight = True
            return True, 0

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._state = "closed"
            self._open_until = 0.0
            self._probe_in_flight = False

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._state == "half_open":
                self._trip()
            elif self._state == "closed" and self._failures >= self.failures_threshold:
                self._trip()

    def snapshot(self) -> dict:
        with self._lock:
            retry_after = 0
            if self._state == "open":
                retry_after = max(0, math.ceil(self._open_until - self._clock()))
            return {
                "state": self._state,
                "failures": self._failures,
                "open_until": self._open_until or None,
                "retry_after": retry_after,
            }

    def _trip(self) -> None:
        self._state = "open"
        self._open_until = self._clock() + self.cooldown
        self._probe_in_flight = False
