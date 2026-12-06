"""Standing rules. Data, not code.

Every rule here exists because its absence produced a specific, expensive
failure in a long run. They are expressed as checkable predicates over (item,
context) so that a decision can be explained and audited after the fact,
rather than being buried in an if-statement.

Rule of thumb for adding one: if you cannot state the failure it prevents,
it belongs in the dispatcher's config, not in doctrine.
"""

from nestbase.planner.backlog import ItemState


class Decision(object):
    """Outcome of doctrine: what to do with an item, and why."""

    DISPATCH = "dispatch"
    ESCALATE = "escalate"      # send with a stronger tier
    DEFER = "defer"
    ABANDON = "abandon"
    RESCUE = "rescue"          # deadline close: take the partial result

    __slots__ = ("action", "reason", "tier", "item_id")

    def __init__(self, action, reason, tier=None, item_id=None):
        self.action = action
        self.reason = reason
        self.tier = tier
        self.item_id = item_id

    def __repr__(self):
        return "<Decision %s %s tier=%s (%s)>" % (
            self.action, self.item_id, self.tier, self.reason)


class Rule(object):
    """A named predicate over context. Requirements: deterministic, cheap."""

    __slots__ = ("name", "fn", "why")

    def __init__(self, name, fn, why=""):
        self.name = name
        self.fn = fn
        self.why = why

    def __call__(self, item, ctx):
        return self.fn(item, ctx)


class Doctrine(object):
    def __init__(self, max_attempts=3, cheap_first=True,
                 escalate_after=1, abort_if_budget_ratio=0.85,
                 rescue_window_ms=300000, min_value_for_expensive=1.5):
        self.max_attempts = max_attempts
        self.cheap_first = cheap_first
        self.escalate_after = escalate_after
        self.abort_if_budget_ratio = abort_if_budget_ratio
        self.rescue_window_ms = rescue_window_ms
        self.min_value_for_expensive = min_value_for_expensive
        self.log = []           # [(item_id, action, reason)]

    # -- the decision ---------------------------------------------------
    def judge(self, item, ctx):
        """ctx keys: now_ms, budget_ratio, tier_for, deadline_left_ms."""
        now = ctx.get("now_ms", 0)

        if item.state == ItemState.DONE or item.state == ItemState.ABANDONED:
            return Decision(Decision.DEFER, "terminal", item_id=item.id)

        if item.state == ItemState.BLOCKED:
            return Decision(Decision.DEFER, item.notes or "blocked",
                            item_id=item.id)

        # 1. stop-loss: repeated failure is information, not bad luck.
        if item.attempts >= self.max_attempts:
            d = Decision(Decision.ABANDON,
                         "stop-loss: %d attempts >= %d" % (
                             item.attempts, self.max_attempts),
                         item_id=item.id)
            self._note(item, d)
            return d

        # 2. budget guard: near the end, only cheap items are worth starting.
        ratio = ctx.get("budget_ratio", 0.0)
        if ratio >= self.abort_if_budget_ratio and item.difficulty > 0.35:
            d = Decision(Decision.DEFER,
                         "budget at %.0f%%: only cheap work" % (100 * ratio),
                         item_id=item.id)
            self._note(item, d)
            return d

        # 3. rescue: deadline imminent + a partial result exists -> bank it.
        left = ctx.get("deadline_left_ms")
        if left is not None and left <= self.rescue_window_ms \
                and item.findings:
            d = Decision(Decision.RESCUE,
                         "deadline in %ds, banking partial" % (left // 1000,),
                         tier=ctx.get("tier_for", lambda i, n: None)(item, 0),
                         item_id=item.id)
            self._note(item, d)
            return d

        # 4. escalation ladder: difficulty and prior failure both push up.
        tier_fn = ctx.get("tier_for")
        hard = item.difficulty >= 0.75
        escalate = hard or item.attempts >= self.escalate_after
        if escalate and tier_fn is not None:
            tier = tier_fn(item, max(1, item.attempts + (1 if hard else 0)))
            # A hard item is ESCALATE even on its first attempt: the point of
            # the rule is to skip the cheap tier entirely, not to fail upward.
            d = Decision(Decision.ESCALATE if (hard or item.attempts) else
                         Decision.DISPATCH,
                         "difficulty %.2f attempts %d" % (
                             item.difficulty, item.attempts),
                         tier=tier, item_id=item.id)
            self._note(item, d)
            return d

        tier = tier_fn(item, item.attempts) if tier_fn else None
        d = Decision(Decision.DISPATCH, "open, cheap-first", tier=tier,
                     item_id=item.id)
        self._note(item, d)
        return d

    def _note(self, item, decision):
        self.log.append((item.id, decision.action, decision.reason))

    # -- summary --------------------------------------------------------
    def counters(self):
        out = {}
        for _, action, _ in self.log:
            out[action] = out.get(action, 0) + 1
        return out

    def recent(self, n=10):
        return self.log[-n:]

    def describe(self):
        return {
            "max_attempts": self.max_attempts,
            "cheap_first": self.cheap_first,
            "escalate_after": self.escalate_after,
            "abort_if_budget_ratio": self.abort_if_budget_ratio,
            "rescue_window_ms": self.rescue_window_ms,
        }

    # -- the reference rule set (documented, not executed) --------------
    @staticmethod
    def reference_rules():
        return [
            Rule("cheapest-first",
                 lambda item, ctx: item.difficulty <= 0.4,
                 "bank certain wins while budget is cheap; fund the hard "
                 "attempt later instead of risking everything on it first"),
            Rule("stop-loss",
                 lambda item, ctx: item.attempts >= 3,
                 "a third identical failure is a strategy problem, not a "
                 "model problem -- abandon and write down why"),
            Rule("escalate-on-hard",
                 lambda item, ctx: item.difficulty >= 0.75,
                 "hard targets go straight to the strong tier; retrying a "
                 "cheap model on a hard task is the most expensive mistake"),
            Rule("rescue-partial",
                 lambda item, ctx: bool(item.findings),
                 "a banked partial is paid-for value; a deadline is not a "
                 "reason to lose it"),
            Rule("budget-tail",
                 lambda item, ctx: ctx.get("budget_ratio", 0) >= 0.85,
                 "in the last 15% of budget only near-certain work starts"),
        ]
