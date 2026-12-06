"""Message schema.

Every field earns its place:

  seq        total order; the only thing all consumers agree on
  ts_ms      when it was said (not when it was read)
  sender     session id, so a reply can be addressed and a liar identified
  role       sender's role, so a successor can filter "only orders from cmd"
  intent     typed verb; see Intent
  topic      routing key (a task id, a target, "fleet")
  body       short human/LLM-readable text (<= 2k chars, hard cap)
  refs       fact ids this utterance is about -- the join to the graph
  cost       tokens spent to produce this utterance
"""

from nestbase.core.ids import new_id
from nestbase.core.errors import ProtocolError


class Intent(object):
    ORDER = "order"          # commander -> subordinate: do this
    REPORT = "report"        # subordinate -> commander: result / status
    QUESTION = "question"    # asking for a fact you cannot derive
    ANSWER = "answer"
    CLAIM = "claim"          # asserting a fact (goes to the graph)
    DISPUTE = "dispute"      # contesting someone's claim, with evidence
    HANDOVER = "handover"
    BUDGET = "budget"        # self-reported cost
    HEARTBEAT = "heartbeat"

    ALL = (ORDER, REPORT, QUESTION, ANSWER, CLAIM, DISPUTE, HANDOVER, BUDGET,
           HEARTBEAT)

    DIRECTED = (ORDER, REPORT, QUESTION, ANSWER, DISPUTE, HANDOVER)


class Payload(object):
    """Free-form structured body attached to a Message."""

    __slots__ = ("data",)

    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, key, default=None):
        return self.data.get(key, default)

    def to_dict(self):
        return dict(self.data)

    def __repr__(self):
        return "<Payload %s>" % (sorted(self.data),)


class Message(object):
    BODY_CAP = 2000

    __slots__ = ("seq", "ts_ms", "sender", "role", "intent", "topic", "body",
                 "refs", "payload", "cost_tokens", "to", "msg_id")

    def __init__(self, sender, role, intent, topic="fleet", body="",
                 refs=None, payload=None, cost_tokens=0, to=None, seq=0,
                 ts_ms=0, msg_id=None):
        if intent not in Intent.ALL:
            raise ProtocolError("unknown intent: %r" % (intent,))
        if intent in Intent.DIRECTED and not to:
            # Directed intents must name a recipient; otherwise a "report"
            # arrives at the fleet and everyone thinks it is about them.
            if intent != Intent.REPORT:
                raise ProtocolError(
                    "intent %r requires a recipient" % (intent,))
        self.seq = int(seq)
        self.ts_ms = int(ts_ms)
        self.sender = sender
        self.role = role
        self.intent = intent
        self.topic = topic or "fleet"
        self.body = (body or "")[:self.BODY_CAP]
        self.refs = list(refs or [])
        self.payload = payload if isinstance(payload, Payload) else Payload(
            payload)
        self.cost_tokens = int(cost_tokens)
        self.to = to
        self.msg_id = msg_id or new_id("msg", "%s|%s|%s" % (
            sender, intent, body[:40]))

    @property
    def truncated(self):
        return len(self.body) >= self.BODY_CAP

    def key(self):
        """Addressed key: (topic, sender) for directed, (topic,) otherwise."""
        return (self.topic, self.sender) if self.to else (self.topic,)

    def to_dict(self):
        return {"seq": self.seq, "ts_ms": self.ts_ms, "sender": self.sender,
                "role": self.role, "intent": self.intent, "topic": self.topic,
                "to": self.to, "body": self.body, "refs": self.refs,
                "payload": self.payload.to_dict(),
                "cost_tokens": self.cost_tokens, "msg_id": self.msg_id}

    @classmethod
    def from_dict(cls, d):
        m = cls(d["sender"], d.get("role", ""), d["intent"],
                d.get("topic", "fleet"), d.get("body", ""), d.get("refs"),
                d.get("payload"), d.get("cost_tokens", 0), d.get("to"),
                d.get("seq", 0), d.get("ts_ms", 0), d.get("msg_id"))
        return m

    def render(self):
        return "[%04d %s->%s %s] %s" % (
            self.seq, self.role or self.sender[-4:],
            (self.to or "fleet")[-4:] if self.to else "fleet",
            self.intent, self.body.replace("\n", " ")[:160])

    def __repr__(self):
        return "<Message %d %s %s>" % (self.seq, self.intent, self.topic)


def claim(sender, role, title, summary, refs=None, topic="graph"):
    """Shorthand for the message that accompanies a graph write."""
    return Message(sender, role, Intent.CLAIM, topic, "%s: %s" % (title, summary),
                   refs=refs, payload={"title": title, "summary": summary})


def report(sender, role, to, text, refs=None, cost=0, status="ok",
           task=""):
    """Build a REPORT. `status` is mandatory by schema -- defaulting it to ok
    keeps the helper usable, but callers reporting a blocker must pass it."""
    return Message(sender, role, Intent.REPORT, task or "fleet", text,
                   refs=refs, to=to, cost_tokens=cost,
                   payload={"status": status, "task": task,
                            "tokens": cost})


def order(sender, role, to, text, task_id="", priority=5):
    return Message(sender, role, Intent.ORDER, task_id or "fleet", text,
                   to=to, payload={"priority": priority, "task": task_id})
