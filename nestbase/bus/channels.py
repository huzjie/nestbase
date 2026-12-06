"""Logical channels over the journal.

A channel is a filter, not a buffer. That distinction is the whole design:
buffers need lifecycle management (who creates, who deletes, what happens on
crash), filters need nothing. `Channels` is therefore a *view registry* -- a
name, a topic predicate, and an intent predicate.

Kinds:

  fleet      every message (the commander's dashboard)
  topic:X    everything about task/target X
  direct:A   messages addressed to session A
  intent:v   every utterance of one verb (cheap operational metrics)
"""

from nestbase.bus.message import Intent


class Channel(object):
    __slots__ = ("name", "topics", "intents", "addressed_to", "min_seq")

    def __init__(self, name, topics=None, intents=None, addressed_to=None,
                 min_seq=0):
        self.name = name
        self.topics = set(topics) if topics else None
        self.intents = set(intents) if intents else None
        self.addressed_to = addressed_to
        self.min_seq = int(min_seq)

    def accepts(self, msg):
        if msg.seq < self.min_seq:
            return False
        if self.topics is not None and msg.topic not in self.topics:
            return False
        if self.intents is not None and msg.intent not in self.intents:
            return False
        if self.addressed_to is not None and msg.to != self.addressed_to:
            return False
        return True

    def __repr__(self):
        return "<Channel %s topics=%s intents=%s>" % (
            self.name, self.topics, self.intents)


class Subscription(object):
    """A worker's view: channel + its own cursor."""

    __slots__ = ("channel", "cursor")

    def __init__(self, channel, cursor):
        self.channel = channel
        self.cursor = cursor

    def drain(self, journal, limit=None):
        out = []
        for entry in journal.after(self.cursor.offset):
            if not self.channel.accepts(entry.message):
                continue
            out.append(entry)
            if limit and len(out) >= limit:
                break
        return out


class Channels(object):
    def __init__(self):
        self._channels = {}

    def define(self, channel):
        self._channels[channel.name] = channel
        return channel

    def fleet(self):
        return self.define(Channel("fleet"))

    def topic(self, name):
        return self.define(Channel("topic:%s" % name, topics=[name]))

    def direct(self, session_id):
        return self.define(
            Channel("direct:%s" % session_id, addressed_to=session_id))

    def verb(self, intent):
        if intent not in Intent.ALL:
            raise ValueError("unknown intent: %r" % (intent,))
        return self.define(Channel("intent:%s" % intent, intents=[intent]))

    def get(self, name):
        return self._channels.get(name)

    def names(self):
        return sorted(self._channels)

    def subscribe(self, name, cursor):
        ch = self._channels.get(name)
        if ch is None:
            raise KeyError("no such channel: %r" % (name,))
        return Subscription(ch, cursor)

    def listening_to(self, session_id):
        """Which channels mention this session (for the status command)."""
        return [c.name for c in self._channels.values()
                if c.addressed_to == session_id]
