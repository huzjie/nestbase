"""Run timeline. Answers "when did it go wrong", not "what is wrong".

Every long-run postmortem starts with the same reconstruction: when did
occupancy cross 90%, when did stop-loss first fire, when did the key pool drop
to one key. Those are all event-orderings, so this builds them from the event
log rather than re-deriving state.
"""


class Timeline(object):
    def __init__(self, events):
        self.events = list(events)

    def span(self):
        if not self.events:
            return (0, 0)
        return (self.events[0].ts_ms, self.events[-1].ts_ms)

    def first(self, kind, **match):
        for e in self.events:
            if e.kind != kind:
                continue
            if all(e.fields.get(k) == v for k, v in match.items()):
                return e
        return None

    def all_of(self, kind):
        return [e for e in self.events if e.kind == kind]

    def marks(self, kinds):
        """Relative seconds since start for the first occurrence of each kind."""
        t0 = self.span()[0]
        return dict((k, round((e.ts_ms - t0) / 1000.0, 2))
                    for k in kinds
                    for e in [self.first(k)] if e is not None)

    def density(self, bucket_ms=60000):
        out = {}
        for e in self.events:
            b = (e.ts_ms // bucket_ms) * bucket_ms
            out[b] = out.get(b, 0) + 1
        return out

    def render(self, kinds=None, limit=200):
        t0 = self.span()[0]
        rows = []
        for e in self.events:
            if kinds and e.kind not in kinds:
                continue
            rows.append("%7.1fs %-10s %s" % (
                (e.ts_ms - t0) / 1000.0, e.kind,
                " ".join("%s=%s" % (k, v) for k, v in sorted(e.fields.items())
                         if v is not None)))
        return "\n".join(rows[-limit:])
