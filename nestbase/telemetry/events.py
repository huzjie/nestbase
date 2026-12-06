"""Structured event log.

`emit()` takes a kind plus kwargs and writes one JSON line. Everything else in
the package funnels through the small shim object stored as `journal` on the
lifecycle/dispatcher, so a run has exactly one event stream even though five
subsystems produce events.
"""

import json

from nestbase.core.paths import append_jsonl, read_jsonl


class Event(object):
    __slots__ = ("ts_ms", "kind", "fields")

    def __init__(self, ts_ms, kind, fields):
        self.ts_ms = ts_ms
        self.kind = kind
        self.fields = fields

    def to_dict(self):
        d = {"ts_ms": self.ts_ms, "kind": self.kind}
        d.update(self.fields)
        return d

    def line(self):
        f = " ".join("%s=%s" % (k, v) for k, v in sorted(self.fields.items())
                     if v is not None)
        return "%8.3fs %-10s %s" % (self.ts_ms / 1000.0, self.kind, f)


class EventLog(object):
    def __init__(self, path=None, clock=None, echo=False):
        self.path = path
        self.clock = clock
        self.echo = echo
        self.events = []

    def emit(self, _kind=None, **fields):
        """Emit an event. Callers pass the kind positionally or as `kind=`."""
        if _kind is None:
            _kind = fields.pop("kind", "event")
        ts = self.clock.now_ms() if self.clock else 0
        ev = Event(ts, _kind, fields)
        self.events.append(ev)
        if self.path:
            append_jsonl(self.path, ev.to_dict())
        if self.echo:
            print(ev.line())
        return ev

    def kinds(self):
        out = {}
        for e in self.events:
            out[e.kind] = out.get(e.kind, 0) + 1
        return out

    def of_kind(self, kind):
        return [e for e in self.events if e.kind == kind]

    def load(self):
        for rec in read_jsonl(self.path):
            ts = rec.pop("ts_ms", 0)
            kind = rec.pop("kind", "")
            self.events.append(Event(ts, kind, rec))
        return self

    def render(self, limit=None):
        evs = self.events[-limit:] if limit else self.events
        return "\n".join(e.line() for e in evs)

    def __len__(self):
        return len(self.events)
