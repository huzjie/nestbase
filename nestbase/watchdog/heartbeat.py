"""Heartbeats.

A heartbeat must be emitted by the *worker*, cheaply, and must be distinguishable
from "worker is quiet because it is thinking". So the monitor checks two things:
when the last beat arrived, and whether the worker's turn count advanced since
the previous check. A worker that beats but never takes a turn is stuck in a
loop -- the most expensive failure mode there is, because it looks healthy on a
liveness dashboard.
"""


class Heartbeat(object):
    __slots__ = ("session", "ts_ms", "turns", "occupancy", "note")

    def __init__(self, session, ts_ms, turns=0, occupancy=0.0, note=""):
        self.session = session
        self.ts_ms = int(ts_ms)
        self.turns = int(turns)
        self.occupancy = float(occupancy)
        self.note = note

    def to_dict(self):
        return {"session": self.session, "ts_ms": self.ts_ms,
                "turns": self.turns, "occupancy": round(self.occupancy, 4),
                "note": self.note}


class HeartbeatMonitor(object):
    def __init__(self, ttl_ms=90000, stuck_turns=3, stuck_grace_beats=2):
        self.ttl_ms = int(ttl_ms)
        self.stuck_turns = int(stuck_turns)
        # A worker that is idle because the board handed it nothing is not
        # stuck. Only beats that follow a *work* turn count toward the check,
        # and the first `grace` beats after a work turn are always forgiven.
        self.stuck_grace_beats = int(stuck_grace_beats)
        self._last = {}
        self._history = {}

    def beat(self, session, now_ms, occupancy=None, work=False):
        hb = Heartbeat(session.id, now_ms, len(session.turns),
                       session.occupancy if occupancy is None else occupancy,
                       note="work" if work else "")
        self._last[session.id] = hb
        self._history.setdefault(session.id, []).append(hb)
        if len(self._history[session.id]) > 32:
            self._history[session.id].pop(0)
        return hb

    def check(self, session, now_ms):
        """Returns ('alive'|'stale'|'stuck'|'unknown', detail)."""
        hb = self._last.get(session.id)
        if hb is None:
            return "unknown", "no heartbeat"
        age = now_ms - hb.ts_ms
        if age > self.ttl_ms:
            return "stale", "last beat %ds ago (ttl %ds)" % (
                age // 1000, self.ttl_ms // 1000)
        hist = self._history.get(session.id, [])
        if not hist or hist[-1].note != "work":
            return "alive", "idle %ds" % (age // 1000,)
        window = hist[-self.stuck_turns:]
        if len(window) < self.stuck_turns:
            return "alive", "warming up"
        if len(set(h.turns for h in window)) == 1 and \
                len(window) > self.stuck_grace_beats:
            return "stuck", "%d work beats with no new turn" % (len(window),)
        return "alive", "age %ds" % (age // 1000,)

    def beats(self, session_id):
        return list(self._history.get(session_id, []))

    def occupancy_series(self, session_id):
        return [round(h.occupancy, 4) for h in self._history.get(session_id, [])]

    def stats(self):
        return {"tracked": len(self._last), "ttl_ms": self.ttl_ms,
                "stuck_turns": self.stuck_turns,
                "beats": sum(len(v) for v in self._history.values())}
