"""Budgets with three independent axes.

token budgets lie. A run can be inside its token budget and still be bankrupt
because the wall clock ran out, or because the dollar ceiling was hit on the
strong tier. So the budget tracks tokens, dollars and wall-clock together and
reports the *binding* constraint -- the one that will actually stop you.

`ratio()` is deliberately max() of the three, not a weighted blend: when an
operator asks "how much budget is left", the honest answer is "the worst axis".
"""

from nestbase.core.errors import BudgetExceeded


class BudgetScope(object):
    __slots__ = ("name", "tokens_limit", "usd_limit", "ms_limit",
                 "tokens_used", "usd_used", "ms_started", "refused")

    def __init__(self, name, tokens_limit=None, usd_limit=None, ms_limit=None):
        self.name = name
        self.tokens_limit = tokens_limit
        self.usd_limit = usd_limit
        self.ms_limit = ms_limit
        self.tokens_used = 0
        self.usd_used = 0.0
        self.ms_started = None
        self.refused = 0

    def ratios(self, now_ms):
        out = {}
        if self.tokens_limit:
            out["tokens"] = self.tokens_used / float(self.tokens_limit)
        if self.usd_limit:
            out["usd"] = self.usd_used / float(self.usd_limit)
        if self.ms_limit and self.ms_started is not None:
            out["clock"] = (now_ms - self.ms_started) / float(self.ms_limit)
        return out

    def binding(self, now_ms):
        r = self.ratios(now_ms)
        if not r:
            return ("none", 0.0)
        k = max(r, key=lambda kk: r[kk])
        return k, round(r[k], 4)

    def exhausted(self, now_ms):
        return self.binding(now_ms)[1] >= 1.0

    def to_dict(self, now_ms=0):
        k, v = self.binding(now_ms)
        return {"name": self.name, "tokens_used": self.tokens_used,
                "tokens_limit": self.tokens_limit, "usd_used":
                round(self.usd_used, 6), "usd_limit": self.usd_limit,
                "binding": k, "ratio": v}


class Budget(object):
    def __init__(self, now_ms=0):
        self._scopes = {}
        self.now_ms = now_ms

    def open(self, name, tokens=None, usd=None, ms=None):
        s = BudgetScope(name, tokens, usd, ms)
        s.ms_started = self.now_ms
        self._scopes[name] = s
        return s

    def get(self, name):
        return self._scopes[name]

    def charge(self, name, tokens=0, usd=0.0, now_ms=None):
        s = self._scopes.get(name)
        if s is None:
            return None
        s.tokens_used += int(tokens)
        s.usd_used += float(usd)
        if now_ms is not None:
            self.now_ms = now_ms
        return s

    def guard(self, name, tokens, now_ms=None):
        """Raise if spending `tokens` would break the scope. Call before work."""
        s = self._scopes[name]
        now = now_ms if now_ms is not None else self.now_ms
        if s.tokens_limit and s.tokens_used + tokens > s.tokens_limit:
            s.refused += 1
            raise BudgetExceeded(name, s.tokens_used + tokens, s.tokens_limit)
        if s.usd_limit and s.usd_used >= s.usd_limit:
            s.refused += 1
            raise BudgetExceeded(name, s.usd_used, s.usd_limit)
        if s.ms_limit and s.ms_started is not None:
            if now - s.ms_started >= s.ms_limit:
                s.refused += 1
                raise BudgetExceeded(name, now - s.ms_started, s.ms_limit)
        return True

    def ratio(self, name):
        s = self._scopes.get(name)
        return s.binding(self.now_ms)[1] if s else 0.0

    def exhausted(self, now_ms=None):
        """True when any scope has hit its ceiling. The worst axis wins."""
        now = now_ms if now_ms is not None else self.now_ms
        return any(s.exhausted(now) for s in self._scopes.values())

    def report(self, now_ms=None):
        now = now_ms if now_ms is not None else self.now_ms
        return [s.to_dict(now) for s in self._scopes.values()]

    def __repr__(self):
        return "<Budget %s>" % ([s.name for s in self._scopes.values()],)
