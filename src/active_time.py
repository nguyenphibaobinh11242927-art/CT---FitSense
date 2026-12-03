"""Accumulate exercise time only while an activity is in progress."""

import time


class ActiveTimeTracker:
    def __init__(self) -> None:
        self.accumulated_seconds = 0.0
        self._running_since: float | None = None

    def start_or_resume(self, now: float | None = None) -> None:
        if self._running_since is None:
            self._running_since = time.monotonic() if now is None else now

    def pause(self, now: float | None = None) -> None:
        if self._running_since is None:
            return
        current = time.monotonic() if now is None else now
        self.accumulated_seconds += max(0.0, current - self._running_since)
        self._running_since = None

    def set_running(self, running: bool, now: float | None = None) -> None:
        if running:
            self.start_or_resume(now)
        else:
            self.pause(now)

    def reset(self) -> None:
        self.accumulated_seconds = 0.0
        self._running_since = None

    def get_active_seconds(self, now: float | None = None) -> float:
        if self._running_since is None:
            return self.accumulated_seconds
        current = time.monotonic() if now is None else now
        return self.accumulated_seconds + max(0.0, current - self._running_since)
