"""Hard cut-offs: the wall clock is the budget nobody budgets for.

An 8-hour window means the last assignment must finish *inside* the window,
so the useful question is not "is there budget" but "is there enough time to
start this". `admit()` answers that: it compares the median turn duration
against the remaining window and refuses work that would overrun it, which
converts a hard kill at hour 8 into a clean partial result at hour 7:50.
"""


class QuotaVerdict(object):
    ADMIT = "admit"
    DEFER = "defer"
    CLOSE = "close"

    __slots__ = ("action", "reason", "remaining_ms")

    def __init__(self, action, reason, remaining_ms=0):
        self.action = action
        self.reason = reason
        self.remaining_ms = remaining_ms

    def __repr__(self):
        return "<Quota %s (%s)>" % (self.action, self.reason)


class Quota(object):
    def __init__(self, window_ms, reserve_ms=None, deadline_ms=None):
        self.window_ms = int(window_ms)
        self.reserve_ms = int(reserve_ms if reserve_ms is not None
                              else max(60000, window_ms // 20))
        self.deadline_ms = deadline_ms
        self._durations = []

    def observe(self, duration_ms):
        if duration_ms > 0:
            self._durations.append(int(duration_ms))
            if len(self._durations) > 64:
                self._durations.pop(0)

    def median_turn_ms(self):
        if not self._durations:
            return 0
        xs = sorted(self._durations)
        mid = len(xs) // 2
        return xs[mid] if len(xs) % 2 else (xs[mid - 1] + xs[mid]) // 2

    def remaining_ms(self, now_ms):
        if not self.deadline_ms:
            return self.window_ms
        return max(0, self.deadline_ms - now_ms)

    def admit(self, now_ms, expected_turns=1):
        left = self.remaining_ms(now_ms)
        if left <= self.reserve_ms:
            return QuotaVerdict(QuotaVerdict.CLOSE,
                                "window closing: %ds left, reserve %ds" % (
                                    left // 1000, self.reserve_ms // 1000), left)
        need = max(self.median_turn_ms(), 1000) * max(1, expected_turns)
        if need > left - self.reserve_ms:
            return QuotaVerdict(QuotaVerdict.DEFER,
                                "needs ~%ds, only %ds usable" % (
                                    need // 1000,
                                    (left - self.reserve_ms) // 1000), left)
        return QuotaVerdict(QuotaVerdict.ADMIT,
                            "%ds left, need ~%ds" % (left // 1000,
                                                     need // 1000), left)

    def stats(self):
        return {"window_ms": self.window_ms, "reserve_ms": self.reserve_ms,
                "deadline_ms": self.deadline_ms,
                "median_turn_ms": self.median_turn_ms(),
                "samples": len(self._durations)}
