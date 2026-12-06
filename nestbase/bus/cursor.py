"""Per-consumer read positions.

The cursor lives *with the session*, not with the journal: two workers reading
the same topic at different speeds must not interfere. When a session is
recycled, its successor inherits the predecessor's cursor -- so a newcomer
does not re-read the entire day's chatter (which would burn exactly the
context we just freed by recycling).
"""

import json
import os

from nestbase.core.paths import atomic_write


class Cursor(object):
    __slots__ = ("offset", "ts_ms", "read")

    def __init__(self, offset=0, ts_ms=0, read=0):
        self.offset = int(offset)
        self.ts_ms = int(ts_ms)
        self.read = int(read)

    def advance(self, offset, ts_ms=0, count=1):
        if offset > self.offset:
            self.offset = int(offset)
        if ts_ms:
            self.ts_ms = int(ts_ms)
        self.read += count
        return self

    def to_dict(self):
        return {"offset": self.offset, "ts_ms": self.ts_ms, "read": self.read}

    @classmethod
    def from_dict(cls, d):
        return cls(d.get("offset", 0), d.get("ts_ms", 0), d.get("read", 0))

    def __repr__(self):
        return "<Cursor @%d read=%d>" % (self.offset, self.read)


class CursorStore(object):
    """Cursors keyed by session id, persisted next to the run."""

    def __init__(self, path=None):
        self.path = path
        self._cursors = {}
        if path and os.path.exists(path):
            with open(path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            self._cursors = dict((k, Cursor.from_dict(v))
                                 for k, v in raw.items())

    def get(self, session_id):
        cur = self._cursors.get(session_id)
        if cur is None:
            cur = Cursor()
            self._cursors[session_id] = cur
        return cur

    def inherit(self, predecessor_id, successor_id):
        """Successor starts where the predecessor stopped."""
        cur = self.get(predecessor_id)
        self._cursors[successor_id] = Cursor(cur.offset, cur.ts_ms, 0)
        return self._cursors[successor_id]

    def flush(self):
        if not self.path:
            return self
        atomic_write(self.path, json.dumps(
            dict((k, v.to_dict()) for k, v in self._cursors.items()),
            indent=1, sort_keys=True))
        return self

    def stale(self, now_ms, ttl_ms):
        return [sid for sid, c in self._cursors.items()
                if c.ts_ms and now_ms - c.ts_ms > ttl_ms]
