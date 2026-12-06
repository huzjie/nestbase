"""Session record and its turn log."""

import json
import os

from nestbase.core.ids import new_id
from nestbase.core.paths import ensure_dir, append_jsonl, read_jsonl


class SessionState:
    SPAWNED = "spawned"
    RUNNING = "running"
    IDLE = "idle"
    SATURATED = "saturated"     # context full: must hand over and be recycled
    DEAD = "dead"
    REAPED = "reaped"
    DONE = "done"

    TERMINAL = (DEAD, REAPED, DONE)


class Turn:
    """One request/response round trip with a worker."""

    __slots__ = ("index", "prompt", "reply", "tokens_in", "tokens_out",
                 "ts_ms", "tool_calls", "error", "duration_ms")

    def __init__(self, index, prompt, reply="", tokens_in=0, tokens_out=0,
                 ts_ms=0, tool_calls=None, error="", duration_ms=0):
        self.index = index
        self.prompt = prompt
        self.reply = reply
        self.tokens_in = tokens_in
        self.tokens_out = tokens_out
        self.ts_ms = ts_ms
        self.tool_calls = list(tool_calls or [])
        self.error = error
        self.duration_ms = duration_ms

    @property
    def tokens(self):
        return self.tokens_in + self.tokens_out

    def to_dict(self):
        return {"index": self.index, "prompt": self.prompt[:400],
                "reply": self.reply[:2000], "tokens_in": self.tokens_in,
                "tokens_out": self.tokens_out, "ts_ms": self.ts_ms,
                "tool_calls": self.tool_calls, "error": self.error,
                "duration_ms": self.duration_ms}


class Session:
    """A worker's lifetime record.

    `context_tokens` tracks occupancy the way a real CLI agent's context does:
    it grows every turn and only resets when the session is *recycled* into a
    fresh session with a handover. Saturation is therefore an observable event
    with a number attached, not a guess.
    """

    def __init__(self, role, tier, session_id=None, parent=None, born_ms=0,
                 context_limit=260000, meta=None, home=None, ordinal=1):
        # Deterministic id: (role, parent, spawn ordinal *within the run*).
        # The ordinal is supplied by the owner (Lifecycle), never kept as a
        # module/class global -- a global counter would carry across runs in
        # the same process and make seeded reproducibility impossible.
        self.id = session_id or new_id(
            "sess", "%s|%s|%d" % (role, parent or "-", int(ordinal)))
        self.role = role
        self.tier = tier
        self.parent = parent          # the session that spawned me
        self.born_ms = born_ms
        self.context_limit = int(context_limit)
        self.context_tokens = 0
        self.state = SessionState.SPAWNED
        self.turns = []
        self.meta = dict(meta or {})
        self.home = home
        self.died_ms = 0
        self.successor = None
        self.handover_in = None
        self.handover_out = None

    # -- context --------------------------------------------------------
    @property
    def occupancy(self):
        return self.context_tokens / float(self.context_limit) \
            if self.context_limit else 0.0

    def saturated(self, ratio=0.95):
        return self.occupancy >= ratio

    def charge_context(self, tokens):
        self.context_tokens += int(tokens)
        if self.saturated() and self.state == SessionState.RUNNING:
            self.state = SessionState.SATURATED
        return self.context_tokens

    def alive(self):
        return self.state not in SessionState.TERMINAL

    # -- turns ----------------------------------------------------------
    def append_turn(self, turn):
        self.turns.append(turn)
        self.charge_context(turn.tokens)
        if self.state == SessionState.RUNNING and self.saturated():
            self.state = SessionState.SATURATED
        if self.home is not None:
            d = self.home.session_dir(self.id)
            ensure_dir(d)
            append_jsonl(os.path.join(d, "turns.jsonl"), turn.to_dict())
        return turn

    @property
    def tokens_used(self):
        return sum(t.tokens for t in self.turns)

    @property
    def tool_calls(self):
        return sum(len(t.tool_calls) for t in self.turns)

    def log_path(self):
        if self.home is None:
            return ""
        return os.path.join(self.home.session_dir(self.id), "stdout.log")

    def write_log(self, text):
        if self.home is None:
            return
        d = self.home.session_dir(self.id)
        ensure_dir(d)
        with open(os.path.join(d, "stdout.log"), "a", encoding="utf-8") as fh:
            fh.write(text.rstrip("\n") + "\n")

    def save_state(self):
        if self.home is None:
            return
        d = self.home.session_dir(self.id)
        ensure_dir(d)
        with open(os.path.join(d, "state.json"), "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=1, ensure_ascii=False)

    def to_dict(self):
        return {
            "id": self.id, "role": self.role, "tier": self.tier,
            "parent": self.parent, "born_ms": self.born_ms,
            "died_ms": self.died_ms, "state": self.state,
            "context_tokens": self.context_tokens,
            "context_limit": self.context_limit,
            "occupancy": round(self.occupancy, 4),
            "turns": len(self.turns), "tokens_used": self.tokens_used,
            "successor": self.successor, "meta": self.meta,
        }

    def __repr__(self):
        return "<Session %s %s %s %d/%d>" % (
            self.id, self.role, self.state, self.context_tokens,
            self.context_limit)


def load_session_turns(home, session_id):
    path = os.path.join(home.session_dir(session_id), "turns.jsonl")
    return read_jsonl(path)
