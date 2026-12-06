"""Append-only cost ledger.

One entry per metered action, with the tier that produced it. Kept as a list of
plain records so it can be dumped to CSV and pasted into a spreadsheet -- which
is what actually happens when someone questions the bill.
"""

from nestbase.economy.pricing import PriceBook


class Entry(object):
    __slots__ = ("ts_ms", "session", "role", "tier", "tokens_in",
                 "tokens_out", "usd", "label", "task")

    def __init__(self, ts_ms, session, role, tier, tokens_in, tokens_out,
                 usd, label="", task=""):
        self.ts_ms = ts_ms
        self.session = session
        self.role = role
        self.tier = tier
        self.tokens_in = int(tokens_in)
        self.tokens_out = int(tokens_out)
        self.usd = float(usd)
        self.label = label
        self.task = task

    @property
    def tokens(self):
        return self.tokens_in + self.tokens_out

    def to_dict(self):
        return {"ts_ms": self.ts_ms, "session": self.session,
                "role": self.role, "tier": self.tier,
                "tokens_in": self.tokens_in, "tokens_out": self.tokens_out,
                "tokens": self.tokens, "usd": round(self.usd, 6),
                "label": self.label, "task": self.task}


class Ledger(object):
    def __init__(self, book=None):
        self.book = book or PriceBook()
        self.entries = []

    def charge(self, session, tier, tokens_in, tokens_out, ts_ms=0,
               label="", task=""):
        spec = self.book.get(tier)
        usd = spec.price(tokens_in, tokens_out)
        e = Entry(ts_ms, getattr(session, "id", session),
                  getattr(session, "role", ""), tier, tokens_in, tokens_out,
                  usd, label, task)
        self.entries.append(e)
        return e

    # -- aggregates -----------------------------------------------------
    def total(self):
        return round(sum(e.usd for e in self.entries), 6)

    def tokens(self):
        return sum(e.tokens for e in self.entries)

    def by_tier(self):
        out = {}
        for e in self.entries:
            row = out.setdefault(e.tier, {"tokens": 0, "usd": 0.0, "calls": 0})
            row["tokens"] += e.tokens
            row["usd"] += e.usd
            row["calls"] += 1
        for row in out.values():
            row["usd"] = round(row["usd"], 6)
        return out

    def by_task(self):
        out = {}
        for e in self.entries:
            if not e.task:
                continue
            row = out.setdefault(e.task, {"usd": 0.0, "tokens": 0})
            row["usd"] += e.usd
            row["tokens"] += e.tokens
        for row in out.values():
            row["usd"] = round(row["usd"], 6)
        return out

    def share_of_tier(self, tier):
        tot = self.total()
        return round(self.by_tier().get(tier, {"usd": 0})["usd"] / tot, 4) \
            if tot else 0.0

    def per_solve(self, solved):
        if not solved:
            return None
        return round(self.total() / float(solved), 6)

    def to_csv(self):
        head = "ts_ms,session,role,tier,tokens_in,tokens_out,tokens,usd,task\n"
        rows = ["%d,%s,%s,%s,%d,%d,%d,%.6f,%s" % (
            e.ts_ms, e.session, e.role, e.tier, e.tokens_in, e.tokens_out,
            e.tokens, e.usd, e.task) for e in self.entries]
        return head + "\n".join(rows) + ("\n" if rows else "")

    def summary(self, solved=None):
        t = self.by_tier()
        return {
            "entries": len(self.entries), "tokens": self.tokens(),
            "usd": self.total(), "by_tier": t,
            "usd_per_solve": self.per_solve(solved) if solved else None,
            "tokens_per_usd": round(self.tokens() / self.total(), 1)
            if self.total() else None,
        }
