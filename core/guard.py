"""Budgets and loop detection. Stops the factory from running forever.

- Run budget: minutes and tokens for the whole run (from factory.yaml, lowered by the blueprint).
- Task budget: build attempts per task.
- Loop detection: the same error text seen `same_error_limit` times in one task.
"""
from __future__ import annotations

import hashlib
import re
import time
from collections import Counter


def error_hash(text: str) -> str:
    """Stable short hash of an error, ignoring numbers, paths and timings that change between runs."""
    norm = re.sub(r"0x[0-9a-f]+|\d+(\.\d+)?", "N", text or "")
    norm = re.sub(r"[A-Za-z]:\\[^\s]+|/[^\s]+", "PATH", norm)
    norm = " ".join(norm.split())[-2000:]
    return hashlib.sha1(norm.encode()).hexdigest()[:8]


class Guard:
    def __init__(self, run_minutes: float, run_tokens: int, task_attempts: int, same_error_limit: int):
        self.deadline = time.monotonic() + run_minutes * 60
        self.run_tokens = run_tokens
        self.task_attempts = task_attempts
        self.same_error_limit = same_error_limit
        self._errors: Counter = Counter()

    def time_left(self) -> float:
        return max(0.0, self.deadline - time.monotonic())

    def out_of_time(self) -> bool:
        return self.time_left() <= 0

    def out_of_tokens(self, used: int) -> bool:
        return used >= self.run_tokens

    def record_error(self, task_id: int, text: str) -> tuple[str, bool]:
        """Returns (hash, is_loop). is_loop is True when this error repeats too often in the task."""
        h = error_hash(text)
        self._errors[(task_id, h)] += 1
        return h, self._errors[(task_id, h)] >= self.same_error_limit
