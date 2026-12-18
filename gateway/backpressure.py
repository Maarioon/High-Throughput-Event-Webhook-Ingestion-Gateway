"""Concurrency limiter and sizing helper."""
from __future__ import annotations


class Limiter:
    def __init__(self, max_in_flight: int):
        self.max, self.in_flight = max_in_flight, 0

    def try_acquire(self) -> bool:
        if self.in_flight >= self.max:
            return False
        self.in_flight += 1
        return True

    def release(self) -> None:
        self.in_flight = max(0, self.in_flight - 1)


def visibility_timeout(per_message_s: float, batch: int, safety: float = 2.0) -> int:
    """SQS visibility timeout must exceed worst-case batch processing time or messages are redelivered mid-flight."""
    return int(per_message_s * batch * safety) + 1
