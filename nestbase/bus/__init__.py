"""Speech between workers.

The original framing is blunt and it is correct: worker-to-worker language in a
CLI-agent fleet *is* "one worker types into another's input box". Broadcasting
that through a shared LLM conversation is the wrong abstraction -- it makes
addressing ambiguous, delivery unordered, and replay impossible.

So the bus is a journal:

* append-only, one JSON line per utterance, monotonically sequenced;
* every consumer has a cursor, so a worker that dies and respawns reads from
  where its predecessor stopped instead of replaying history;
* delivery is *pull*, not push. No backpressure machinery needed: a slow/sick
  worker simply falls behind and the watchdog notices its cursor is stale.

`direct` channels are addressed; `broadcast` channels are per-topic; and every
utterance is typed (`intent`), which is what lets the dispatcher route work
without parsing English.
"""

from nestbase.bus.journal import Journal, JournalEntry
from nestbase.bus.message import Message, Intent, Payload
from nestbase.bus.channels import Channels, Channel, Subscription
from nestbase.bus.protocol import validate, SCHEMAS, envelope
from nestbase.bus.cursor import Cursor, CursorStore

__all__ = [
    "Journal", "JournalEntry", "Message", "Intent", "Payload",
    "Channels", "Channel", "Subscription", "validate", "SCHEMAS",
    "envelope", "Cursor", "CursorStore",
]
