"""Injectable clock.

Long-horizon orchestration code is full of timeouts, heartbeats and TTLs.
If those read `time.time()` directly, no test can exercise the timeout path
without sleeping for real. So every module takes a clock. `FakeClock` also
gives us reproducible traces: same seed, same timestamps, byte-identical logs.
"""

import time


class Clock:
    """Wall clock (monotonic for durations, wall for human-readable stamps)."""

    __slots__ = ()

    def now_ms(self):
        return int(time.time() * 1000)

    def mono_ms(self):
        return int(time.monotonic() * 1000)

    def sleep(self, seconds):
        if seconds > 0:
            time.sleep(seconds)

    def iso(self):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class FakeClock:
    """Deterministic clock. `advance()` moves time without sleeping."""

    __slots__ = ("_base_ms", "_mono_ms", "_jitter")

    def __init__(self, start_ms=1764547200000, jitter=0):
        self._base_ms = int(start_ms)
        self._mono_ms = 0
        self._jitter = int(jitter)

    def now_ms(self):
        return self._base_ms

    def mono_ms(self):
        return self._mono_ms

    def advance(self, seconds):
        delta = int(round(float(seconds) * 1000))
        if delta < 0:
            raise ValueError("cannot go backwards in time")
        self._base_ms += delta
        self._mono_ms += delta

    def sleep(self, seconds):
        self.advance(seconds)

    def iso(self):
        t = time.gmtime(self._base_ms / 1000.0)
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", t)


def now_ms(clock=None):
    return (clock or Clock()).now_ms()
