"""Append-only speech journal.

Delivery model: pull with per-consumer cursors.

Push-based delivery (call the handler when a message lands) looks nicer in a
demo and fails in production for the reason every message queue eventually
rediscovers: a slow handler blocks the producer, and a dead handler takes its
unprocessed messages with it. A journal makes the recovery story trivial --
"read from your last cursor" -- and the ordering story trivial -- "seq is the
order".

`JournalEntry` is what a consumer sees: a message plus the cursor it produced.
"""

import json
import os

from nestbase.core.paths import append_jsonl, read_jsonl, ensure_dir
from nestbase.bus.message import Message


class JournalEntry(object):
    __slots__ = ("message", "offset")

    def __init__(self, message, offset):
        self.message = message
        self.offset = offset

    def to_dict(self):
        d = self.message.to_dict()
        d["offset"] = self.offset
        return d


class Journal(object):
    """File-backed, append-only log of utterances."""

    def __init__(self, path=None, autoload=True):
        self.path = path
        self._entries = []
        self._seq = 0
        self._topics = {}
        if path and autoload:
            self.load()

    # -- io -------------------------------------------------------------
    def load(self):
        self._entries.clear()
        self._topics.clear()
        self._seq = 0
        for i, rec in enumerate(read_jsonl(self.path)):
            try:
                msg = Message.from_dict(rec)
            except Exception:
                continue
            msg.seq = msg.seq or (self._seq + 1)
            self._seq = max(self._seq, msg.seq)
            self._append_mem(JournalEntry(msg, i + 1))
        return self

    def _append_mem(self, entry):
        self._entries.append(entry)
        self._topics.setdefault(entry.message.topic, []).append(entry)

    # -- write ----------------------------------------------------------
    def emit(self, message):
        """Append a message. Returns the stored JournalEntry."""
        if not isinstance(message, Message):
            raise TypeError("emit expects a Message")
        self._seq += 1
        message.seq = self._seq
        entry = JournalEntry(message, len(self._entries) + 1)
        if self.path:
            append_jsonl(self.path, message.to_dict())
        self._append_mem(entry)
        return entry

    # -- read -----------------------------------------------------------
    def after(self, cursor, limit=None, topics=None, intents=None,
              to_me=None):
        """Entries with offset > cursor, filtered. The universal read call."""
        out = []
        start = max(0, int(cursor))
        for entry in self._entries[start:]:
            m = entry.message
            if topics and m.topic not in topics:
                continue
            if intents and m.intent not in intents:
                continue
            if to_me is not None and m.to not in (to_me, None):
                continue
            out.append(entry)
            if limit and len(out) >= limit:
                break
        return out

    def since(self, ts_ms):
        return [e for e in self._entries if e.message.ts_ms >= ts_ms]

    def of_topic(self, topic):
        return list(self._topics.get(topic, []))

    def last(self, n=1):
        return self._entries[-n:]

    def head(self):
        return self._entries[0] if self._entries else None

    def tail_offset(self):
        return len(self._entries)

    # -- stats ----------------------------------------------------------
    def stats(self):
        by_intent = {}
        by_topic = {}
        tokens = 0
        for e in self._entries:
            by_intent[e.message.intent] = by_intent.get(
                e.message.intent, 0) + 1
            by_topic[e.message.topic] = by_topic.get(e.message.topic, 0) + 1
            tokens += e.message.cost_tokens
        return {"messages": len(self._entries), "by_intent": by_intent,
                "by_topic": by_topic, "cost_tokens": tokens,
                "bytes": (os.path.getsize(self.path)
                          if self.path and os.path.exists(self.path) else 0)}

    def __len__(self):
        return len(self._entries)

    def __iter__(self):
        return iter(self._entries)


class ReplayJournal(Journal):
    """Journal that holds messages in memory only (tests, dry runs)."""

    def __init__(self):
        Journal.__init__(self, path=None, autoload=False)
