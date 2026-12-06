"""Type checking for utterances.

Free-form chatter between agents rots fast: one worker starts sending a report
where an order was expected, the commander's prompt template silently
interprets it, and the run goes sideways in a way no log makes obvious.

This module is deliberately pedantic and deliberately small. It defines, per
intent, which payload keys are required, and refuses anything else. Cost of
enforcement: a few dict lookups. Benefit: a malformed message fails at the send
site with a named field, not three hours later inside a prompt.
"""

from nestbase.core.errors import ProtocolError
from nestbase.bus.message import Intent

SCHEMAS = {
    Intent.ORDER: {"required": ("task", "priority"), "optional": ("deadline_ms",)},
    Intent.REPORT: {"required": ("status",),
                    "optional": ("facts", "tokens", "task")},
    Intent.QUESTION: {"required": ("about",), "optional": ()},
    Intent.ANSWER: {"required": (), "optional": ("about", "refs")},
    Intent.CLAIM: {"required": ("title", "summary"), "optional": ("evidence",)},
    Intent.DISPUTE: {"required": ("target", "why"), "optional": ()},
    Intent.HANDOVER: {"required": ("done",), "optional": ("next", "traps")},
    Intent.BUDGET: {"required": ("tokens",), "optional": ("usd",)},
    Intent.HEARTBEAT: {"required": (), "optional": ("occupancy",)},
}

STATUS_VALUES = ("ok", "blocked", "failed", "partial", "no-finding")


def validate(msg):
    """Raise ProtocolError on the first problem found. Returns the message."""
    schema = SCHEMAS.get(msg.intent)
    if schema is None:
        raise ProtocolError("no schema for intent %r" % (msg.intent,))
    data = msg.payload.to_dict()
    missing = [k for k in schema["required"] if k not in data]
    if missing:
        raise ProtocolError("%s missing required payload keys: %s" % (
            msg.intent, ", ".join(missing)))
    extra = [k for k in data
             if k not in schema["required"] and k not in schema["optional"]]
    if extra:
        raise ProtocolError("%s carries undeclared keys: %s" % (
            msg.intent, ", ".join(extra)))
    if msg.intent == Intent.REPORT:
        if data["status"] not in STATUS_VALUES:
            raise ProtocolError("report status %r not in %s" % (
                data["status"], str(STATUS_VALUES)))
    if msg.intent == Intent.ORDER:
        try:
            p = int(data["priority"])
        except (TypeError, ValueError):
            raise ProtocolError("order priority must be an int")
        if not 0 <= p <= 9:
            raise ProtocolError("order priority out of range 0..9")
    if msg.intent == Intent.BUDGET:
        if int(data["tokens"]) < 0:
            raise ProtocolError("budget tokens must be >= 0")
    # A REPORT may be broadcast: it is also the way a worker tells the fleet
    # "I am done", and forcing a recipient makes that impossible for a worker
    # that has lost track of who asked. Orders and questions must be addressed.
    if msg.intent in Intent.DIRECTED and msg.intent != Intent.REPORT \
            and not msg.to:
        raise ProtocolError("%s must be addressed" % (msg.intent,))
    if len(msg.body) > msg.BODY_CAP:
        raise ProtocolError("body exceeds %d chars" % (msg.BODY_CAP,))
    return msg


def envelope(msg):
    """Wire format: schema version + message. Version bumps are breaking."""
    return {"v": 1, "message": msg.to_dict()}


def open_envelope(env):
    if env.get("v") != 1:
        raise ProtocolError("unsupported protocol version %r" % (env.get("v"),))
    from nestbase.bus.message import Message
    return validate(Message.from_dict(env["message"]))
