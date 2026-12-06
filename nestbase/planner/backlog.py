"""The work board.

Every item carries an explicit `state` and a `attempts` counter, because the
two most useful operational questions are "what is left" and "what has been
tried and failed" -- and the second one is what prevents a successor worker
from re-walking a dead end.
"""

import time

from nestbase.core.ids import short_id


class ItemState(object):
    OPEN = "open"
    ACTIVE = "active"
    BLOCKED = "blocked"        # waiting on something external
    PARTIAL = "partial"        # half a result banked
    DONE = "done"
    ABANDONED = "abandoned"    # stop-loss fired; the *reason* is recorded
    TERMINAL = (DONE, ABANDONED)


class WorkItem(object):
    __slots__ = ("id", "title", "kind", "difficulty", "state", "attempts",
                 "assigned_to", "findings", "notes", "created_ms",
                 "updated_ms", "deadline_ms", "value", "blocked_by",
                 "abandon_reason", "parent")

    def __init__(self, title, kind="task", difficulty=0.5, value=1.0,
                 deadline_ms=0, parent=None, notes="", item_id=None):
        self.id = item_id or short_id("task", title)
        self.title = title
        self.kind = kind
        self.difficulty = float(difficulty)
        self.value = float(value)
        self.state = ItemState.OPEN
        self.attempts = 0
        self.assigned_to = None
        self.findings = []
        self.notes = notes
        self.created_ms = 0
        self.updated_ms = 0
        self.deadline_ms = int(deadline_ms or 0)
        self.blocked_by = []
        self.abandon_reason = ""
        self.parent = parent

    # -- transitions ----------------------------------------------------
    def claim(self, session_id, now_ms, new_attempt=True):
        """Take ownership.

        `new_attempt=False` is for succession: the successor continues the
        same attempt rather than starting a new one. Without this distinction,
        two recycles exhaust a three-attempt stop-loss and the item is
        abandoned by bookkeeping rather than by failure.
        """
        self.state = ItemState.ACTIVE
        self.assigned_to = session_id
        if new_attempt:
            self.attempts += 1
        self.updated_ms = now_ms
        return self

    def release(self, now_ms, back_to=ItemState.OPEN):
        self.state = back_to
        self.assigned_to = None
        self.updated_ms = now_ms
        return self

    def bank(self, finding, now_ms):
        """Record progress. A partial result is worth keeping, always."""
        if finding:
            self.findings.append(finding)
        self.state = ItemState.DONE if finding else ItemState.PARTIAL
        self.updated_ms = now_ms
        return self

    def partial(self, finding, now_ms):
        if finding:
            self.findings.append(finding)
        self.state = ItemState.PARTIAL
        self.updated_ms = now_ms
        return self

    def block(self, reason, now_ms):
        self.state = ItemState.BLOCKED
        self.notes = reason
        self.updated_ms = now_ms
        return self

    def abandon(self, reason, now_ms):
        self.state = ItemState.ABANDONED
        self.abandon_reason = reason
        self.updated_ms = now_ms
        return self

    # -- derived --------------------------------------------------------
    @property
    def terminal(self):
        return self.state in ItemState.TERMINAL

    @property
    def open(self):
        return self.state in (ItemState.OPEN, ItemState.BLOCKED,
                              ItemState.PARTIAL)

    def expired(self, now_ms):
        return bool(self.deadline_ms) and now_ms > self.deadline_ms

    def to_dict(self):
        return {k: getattr(self, k) for k in self.__slots__}

    @classmethod
    def from_dict(cls, d):
        it = cls(d["title"], d.get("kind", "task"), d.get("difficulty", 0.5),
                 d.get("value", 1.0), d.get("deadline_ms", 0),
                 d.get("parent"), d.get("notes", ""), d.get("id"))
        for k in ("state", "attempts", "assigned_to", "findings",
                  "created_ms", "updated_ms", "abandon_reason", "blocked_by"):
            if k in d:
                setattr(it, k, d[k])
        return it

    def __repr__(self):
        return "<WorkItem %s %s %s a=%d>" % (
            self.id, self.state, self.title[:28], self.attempts)


class Backlog(object):
    """Ordered board of work items."""

    def __init__(self):
        self._items = {}
        self._order = []

    def add(self, item_or_title, **kw):
        if isinstance(item_or_title, WorkItem):
            item = item_or_title
        else:
            item = WorkItem(item_or_title, **kw)
        if item.id in self._items:
            raise ValueError("duplicate item id: %s" % (item.id,))
        self._items[item.id] = item
        self._order.append(item.id)
        return item

    def add_many(self, titles, difficulty=0.5, kind="task"):
        return [self.add(t, difficulty=difficulty, kind=kind) for t in titles]

    def get(self, item_id):
        return self._items[item_id]

    def maybe(self, item_id):
        return self._items.get(item_id)

    def all(self):
        return [self._items[i] for i in self._order]

    def by_state(self, *states):
        return [i for i in self.all() if i.state in states]

    def open_items(self):
        return [i for i in self.all() if i.open]

    def unclaimed(self):
        return [i for i in self.all()
                if i.state in (ItemState.OPEN, ItemState.PARTIAL)
                and not i.assigned_to]

    def claimed_by(self, session_id):
        return [i for i in self.all() if i.assigned_to == session_id]

    def remove(self, item_id):
        if item_id in self._items:
            del self._items[item_id]
            self._order.remove(item_id)

    def done_fraction(self):
        items = self.all()
        if not items:
            return 0.0
        return round(len([i for i in items if i.state == ItemState.DONE]) /
                     float(len(items)), 4)

    def value_captured(self):
        total = sum(i.value for i in self.all())
        got = sum(i.value for i in self.all() if i.state == ItemState.DONE)
        return {"value_total": round(total, 3), "value_captured": round(got, 3),
                "value_ratio": round(got / total, 4) if total else 0.0}

    def stats(self):
        by_state = {}
        for i in self.all():
            by_state[i.state] = by_state.get(i.state, 0) + 1
        return {"items": len(self._items), "by_state": by_state,
                "attempts": sum(i.attempts for i in self.all()),
                "done_fraction": self.done_fraction(),
                "value": self.value_captured()}
