"""Fault injection.

The fault that matters for a fleet is not "the network was slow" -- it is
"the worker died between banking a fact and reporting it", because that is the
window where work is lost. Injection therefore targets specific points in the
turn, and the reaper's job is to make the loss recoverable.

All fault decisions are seeded. A flaky run that is not reproducible is not a
test, it is an anecdote.
"""

from nestbase.core.hashing import uniform


class FaultKind(object):
    CRASH = "crash"                 # session dies, no reply
    SLOW = "slow"                   # very long turn
    RATE_LIMIT = "rate-limit"       # 429 -> key rotation
    CONTEXT_BLOWOUT = "blowout"     # jumps to saturation in one turn
    HANG = "hang"                   # beats but never advances

    ALL = (CRASH, SLOW, RATE_LIMIT, CONTEXT_BLOWOUT, HANG)


class FailureInjector(object):
    def __init__(self, kinds=None, rate=0.1, every=0, seed=20261206):
        self.kinds = list(kinds or [FaultKind.CRASH])
        self.rate = float(rate)
        self.every = int(every or 0)
        self.seed = seed
        self.turns = 0
        self.fired = []

    def maybe(self, session, prompt):
        """Return a fault dict or None. Call once per turn, before sending."""
        self.turns += 1
        if self.every and self.turns % self.every == 0:
            kind = self.kinds[(self.turns // self.every) % len(self.kinds)]
            self.fired.append((self.turns, kind))
            return self._payload(kind)
        if uniform(self.seed, "fault", "%s|%d" % (session.id, self.turns)) \
                < self.rate:
            kind = self.kinds[int(uniform(
                self.seed, "faultkind", self.turns) * len(self.kinds))]
            self.fired.append((self.turns, kind))
            return self._payload(kind)
        return None

    def _payload(self, kind):
        return {"kind": kind, "fail": "injected:%s" % kind}

    def stats(self):
        by = {}
        for _, k in self.fired:
            by[k] = by.get(k, 0) + 1
        return {"turns": self.turns, "fired": len(self.fired), "by_kind": by,
                "rate": self.rate}


class FaultyScript(object):
    """Wrap a Script and inject faults before delegating."""

    def __init__(self, script, injector):
        self.script = script
        self.injector = injector

    def __call__(self, session, prompt, hint=None):
        if (hint or {}).get("purpose") == "handover":
            return self.script(session, prompt, hint)
        fault = self.injector.maybe(session, prompt)
        if fault and fault["kind"] == FaultKind.CRASH:
            return {"fail": fault["fail"], "fail_hard": True}
        result = self.script(session, prompt, hint)
        if fault:
            if fault["kind"] == FaultKind.SLOW:
                result["duration_s"] = 30.0
            elif fault["kind"] == FaultKind.CONTEXT_BLOWOUT:
                result["saturate_after"] = 900000
            elif fault["kind"] == FaultKind.RATE_LIMIT:
                result["rate_limit"] = True
        return result
