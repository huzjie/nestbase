"""Tier selection: which model does this item deserve.

The counter-intuitive finding this encodes: retrying a weak model on a hard
task is *more* expensive than escalating immediately, because every retry pays
full price for a near-certain failure plus the context it burns. Escalation
only loses when the cheap tier would have succeeded anyway -- which is exactly
what the difficulty estimate is for.

`next_tier` therefore climbs one rung per attempt, and `choose` jumps straight
to the top for anything above `hard_threshold`.
"""


class TierRouter(object):
    def __init__(self, book, hard_threshold=0.75, ladder=None):
        self.book = book
        self.hard_threshold = hard_threshold
        self.ladder = ladder or [t.name for t in book.ladder()]
        self._decisions = []

    def choose(self, item, attempts=0):
        if item.difficulty >= self.hard_threshold:
            tier = self.ladder[-1]
        elif item.difficulty <= 0.35:
            tier = self.ladder[0]
        else:
            tier = self.ladder[min(len(self.ladder) - 1, 1)]
        # each failed attempt promotes one rung, regardless of estimate
        if attempts:
            idx = min(len(self.ladder) - 1,
                      self.ladder.index(tier) + attempts)
            tier = self.ladder[idx]
        self._decisions.append((item.id, tier, attempts))
        return tier

    def next_tier(self, current):
        i = self.ladder.index(current)
        return self.ladder[min(len(self.ladder) - 1, i + 1)]

    def ladder_prices(self, spec_tokens=(6000, 900)):
        """What one attempt costs at each rung: the escalation trade-off table."""
        rows = []
        for name in self.ladder:
            spec = self.book.get(name)
            rows.append({"tier": name,
                         "usd": round(spec.price(*spec_tokens), 6),
                         "seconds": round(spec.seconds_for(spec_tokens[1]), 1),
                         "quality": spec.quality})
        return rows

    def decisions(self):
        return list(self._decisions)

    def distribution(self):
        out = {}
        for _, tier, _ in self._decisions:
            out[tier] = out.get(tier, 0) + 1
        return out
