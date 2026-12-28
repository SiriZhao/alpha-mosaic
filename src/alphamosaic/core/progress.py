"""Cooperative progress for a single user-requested study. No global cancellation."""

from __future__ import annotations

import threading
from collections.abc import Callable


class InterruptedStudy(Exception):
    """Stop at a safe boundary before publishing a study or any paper evidence."""


class StudyProgress:
    def __init__(self, report: Callable[[str], None] | None = None) -> None:
        self._flag = threading.Event()
        self._lock = threading.Lock()
        self._message = "Preparing study"
        self._completed = 0
        self._report = report

    def cancel(self) -> None:
        self._flag.set()

    @property
    def cancelled(self) -> bool:
        return self._flag.is_set()

    def check(self) -> None:
        if self.cancelled:
            raise InterruptedStudy

    def pause(self, seconds: float) -> None:
        if seconds > 0:
            self.update(f"Market History rate limit · {seconds:.0f} s")
            if self._flag.wait(seconds):
                raise InterruptedStudy

    def update(self, message: str) -> None:
        with self._lock:
            self._message = message[:180]
        if self._report:
            self._report(self._message)

    def finished(self, symbol: str, status: str, total: int) -> None:
        with self._lock:
            self._completed += 1
            completed = self._completed
        self.update(f"{completed}/{total} · {symbol} · {status}")
        self.check()

    def describe(self) -> str:
        with self._lock:
            return "Cancellation requested" if self.cancelled else self._message
