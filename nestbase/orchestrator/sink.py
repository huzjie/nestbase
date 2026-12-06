"""Report sink: worker replies -> graph facts + board updates.

A worker's report is prose. Banking it requires projection into two shapes:
a fact (for the graph, so successors can inherit it) and a board update (so
the dispatcher stops assigning the item). Doing this in one place is what
keeps "who owns this item" unambiguous.
"""

from nestbase.bus.message import Intent
from nestbase.planner.backlog import ItemState


class Sink(object):
    def __init__(self, fleet):
        self.fleet = fleet
        self.banked = 0
        self.ignored = 0

    def intake(self, session, reply, task_id="", status="ok", refs=None):
        """Project a raw reply into the graph and the board."""
        f = self.fleet
        item = f.backlog.maybe(task_id) if task_id else None
        title = _first_line(reply) or "finding from %s" % (session.role,)
        summary = _condense(reply, 480)
        fact, created = f.write_fact(
            session, title, summary,
            evidence=[("tool-output", session.id, _condense(reply, 1200))],
            tags=[session.role, status], )
        if item is not None:
            if status in ("ok", "partial") and _is_substantive(reply):
                item.bank(fact.id, f.clock.now_ms())
            elif status == "no-finding":
                item.block("no finding: see %s" % (fact.id,), f.clock.now_ms())
            else:
                item.release(f.clock.now_ms(), ItemState.PARTIAL)
        self.banked += 1
        return fact

    def drain_reports(self):
        """Read REPORT messages from the journal and bank them."""
        n = 0
        for entry in self.fleet.journal.after(0, intents=[Intent.REPORT]):
            m = entry.message
            if getattr(m, "_banked", False):
                continue
            m._banked = True
            self.intake(self.fleet.lifecycle.sessions.get(m.sender),
                        m.body, m.payload.get("task", ""),
                        m.payload.get("status", "ok"), m.refs)
            n += 1
        return n

    def stats(self):
        return {"banked": self.banked, "ignored": self.ignored}


def _first_line(text, n=90):
    """Pick a fact title from a worker reply.

    Must skip the mandated ``STATUS: ok`` header: it is identical on every
    reply, so using it as the title collapses every finding in the run into a
    single node, and the graph silently becomes worthless. Titles must be
    *specific*, which means the first line that is not a status line.
    """
    for raw in (text or "").splitlines():
        line = raw.strip().strip("#*- \t")
        if not line:
            continue
        if line.lower().startswith("status:"):
            continue
        if len(line) >= 8:
            return line[:n]
    return ""


def _condense(text, n=480):
    flat = " ".join((text or "").split())
    return flat[:n]


def _is_substantive(text):
    """Filter out "I am working on it" style non-answers."""
    t = (text or "").strip().lower()
    if len(t) < 24:
        return False
    hollow = ("working on", "will try", "not sure", "no idea", "thinking")
    return not any(t.startswith(h) for h in hollow)
